"""
core.py - settings and the high-level actions shared by the CLI and the service.

Trimmed copy for minipantalla (Linux only): the Windows bits of upstream (autostart in the
registry, single-instance socket, GUI labels, simulator) were removed. Settings are written
atomically, because the service watches this file and must never read half of it.
"""
import configparser
import json
import os
import queue
import tempfile
import time

import media
from lcdproto import Lcd, LcdError, MediaError

MEDIA_TYPES = "*.png *.jpg *.jpeg *.bmp *.gif *.avi *.mp4 *.mkv *.mov *.webm *.wmv *.flv"

DEFAULTS = dict(OffMode=1, WorkMode=1, LcdDir=0, ResPath="", Fit="cover", Fps=15, HwDecode=1, Colores=128,
                Lista="[]", Cada=30, ListaDesde=0, Encima="", ApagarBloqueo=1)
INT_KEYS = ("OffMode", "WorkMode", "LcdDir", "Fps", "HwDecode", "Colores", "Cada", "ListaDesde", "ApagarBloqueo")


# --------------------------------------------------------------------------- settings file
def config_path():
    base = os.environ.get("MINIPANTALLA_CONFIG") or os.path.join(
        os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config"), "AppotechLCD")
    os.makedirs(base, exist_ok=True)
    return os.path.join(base, "settings.ini")


def load_cfg(path=None):
    path = path or config_path()
    cfg = dict(DEFAULTS)
    cp = configparser.ConfigParser(interpolation=None)
    cp.optionxform = str
    try:
        cp.read(path, encoding="utf-8")
    except configparser.Error:
        return cfg
    sec = cp["settings"] if cp.has_section("settings") else {}
    for k in DEFAULTS:
        if k in sec:
            try:
                cfg[k] = int(sec[k]) if k in INT_KEYS else sec[k]
            except ValueError:
                pass
    return cfg


def save_cfg(cfg, path=None):
    """Write settings.ini in one step: a temporary file in the same folder, then rename over the old one."""
    path = path or config_path()
    cp = configparser.ConfigParser(interpolation=None)
    cp.optionxform = str
    cp["settings"] = {k: str(cfg.get(k, DEFAULTS[k])) for k in DEFAULTS}
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".settings-", suffix=".ini")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            cp.write(f)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def playlist(cfg):
    """The files of the playlist ("Lista", a JSON list of paths), or []."""
    try:
        items = json.loads(cfg.get("Lista") or "[]")
    except ValueError:
        return []
    return [p for p in items if isinstance(p, str) and p] if isinstance(items, list) else []


# --------------------------------------------------------------------------- actions
def do_write(path, cfg, fit="cover", raw=False, activate=False, progress=None, lcd=None):
    """Save a file into the screen's own memory (persists after power-off)."""
    own = lcd is None
    lcd = lcd or Lcd()
    try:
        w, h = lcd.get_info()
        blob = media.build_resource(path, w, h, fit=fit, raw=raw, hwaccel=bool(cfg.get("HwDecode", 1)))
        lcd.flash_write(blob, progress)
        if activate:
            lcd.write_settings(1, 1, cfg["LcdDir"])
        return len(blob)
    finally:
        if own:
            lcd.close()


def exit_off_mode(lcd, cfg):
    """Tell the screen what to show now that the PC is no longer driving it (the vendor app sends this
    when it exits). With 'Show saved media' the screen goes back to what is stored in its memory."""
    try:
        lcd.set_off_mode(cfg["OffMode"])
        return True
    except LcdError:
        return False


def do_play(path, cfg, stop, loop=False, fps=15, fit="cover", hold=True, lcd=None, on_frame=None, cmds=None,
            exit_mode=False, on_error=None):
    """Cast a file live from the PC until `stop` is set. Nothing is stored on the screen.

    CPU use: the first pass decodes the file and records the encoded JPEG frames in a FrameCache while streaming;
    every later loop replays the cache, so ffmpeg is not running at all in steady state.

    `cmds` is an optional queue.Queue the GUI uses while casting:
        ("offset", x, y)             shift the picture
        ("media", path, fit, fps)    switch to another file / setting WITHOUT stopping (the screen keeps receiving
                                     frames; if the new file cannot be decoded, `on_error(msg)` is called and the
                                     previous file keeps playing)
    """
    own = lcd is None
    lcd = lcd or Lcd()
    fails = 0
    accepted = 0                                         # frames the screen actually took
    failed = False

    def send(jpg):
        nonlocal fails, accepted
        try:
            lcd.blit_jpeg(jpg)
            fails = 0
            accepted += 1
            if on_frame:
                on_frame()
        except LcdError:
            fails += 1                                   # the vendor app tolerates 2 failures, gives up on the 3rd
            if fails >= 3:
                raise

    def media_pending():
        if cmds is None:
            return False
        with cmds.mutex:
            return any(c[0] == "media" for c in cmds.queue)

    def take_commands():
        """Run queued commands on THIS connection; return the newest requested media tuple or None."""
        newest = None
        while cmds is not None:
            try:
                kind, *args = cmds.get_nowait()
            except queue.Empty:
                break
            if kind == "offset":
                lcd.set_offset(*args)
            elif kind == "media":
                newest = tuple(args) + (None,) * (3 - len(args))
        return newest

    def nap(seconds):                                    # sleep, but wake up for stop / a media switch
        end = time.time() + seconds
        while not stop.is_set() and not media_pending():
            left = end - time.time()
            if left <= 0:
                return
            time.sleep(min(left, 0.05))

    try:
        w, h = lcd.get_info()
        cur, prev = (path, fit, fps), None
        while not stop.is_set():
            switched, bad = None, None
            cache = media.FrameCache()
            try:
                while switched is None and bad is None and not stop.is_set():
                    replay = cache.complete
                    recording = not replay and not cache.overflow
                    source = cache.frames() if replay else media.frames(
                        cur[0], w, h, cfg["LcdDir"], cur[1], cur[2], hwaccel=bool(cfg.get("HwDecode", 1)))
                    n, last, natural = 0, None, False
                    try:
                        while True:
                            try:
                                jpg, dur = next(source)
                            except StopIteration:
                                natural = True
                                break
                            except Exception as e:       # noqa: BLE001 - the file could not be decoded
                                bad = e
                                break
                            if stop.is_set():
                                break
                            switched = take_commands()
                            if switched:
                                break
                            t0 = time.time()
                            send(jpg)
                            n, last = n + 1, jpg
                            if recording:
                                cache.add(jpg, dur)
                            nap(dur - (time.time() - t0))
                    finally:
                        source.close()                   # stops ffmpeg when we leave a video early
                    if switched or bad is not None or stop.is_set():
                        break
                    if n == 0:
                        bad = MediaError("Could not read any frames from this file")
                        break
                    if accepted == 0:
                        raise LcdError("The screen did not accept any frames")
                    if n == 1 and hold:                  # a still picture: keep it alive until stopped/switched
                        while not stop.is_set() and switched is None:
                            nap(1.0)
                            if stop.is_set():
                                break
                            switched = take_commands()
                            if switched is None:
                                send(last)
                        break
                    if not loop:
                        return
                    if natural and recording and not cache.overflow and len(cache) > 1:
                        cache.complete = True            # from now on: replay, no decoding
            finally:
                cache.close()
            if bad is not None:
                if prev is None:                         # the very first file: nothing to fall back to
                    raise bad if isinstance(bad, LcdError) else MediaError("Cannot play this file: %s" % bad)
                if on_error:
                    on_error("Cannot play %s (%s). Still casting the previous file." % (os.path.basename(cur[0]), bad))
                cur, prev = prev, None
            elif switched:
                prev, cur = cur, (switched[0], switched[1], switched[2] or cur[2])
    except Exception:
        failed = True
        raise
    finally:
        if exit_mode and not failed:                     # a failed stream must not wait on more USB timeouts
            exit_off_mode(lcd, cfg)
        if own:
            lcd.close()
