#!/usr/bin/env python3
"""Estado de la mini pantalla para el panel, sin tocar el USB.

    lcdstate.py state   -> JSON: conectada, carpeta, archivos, actual, rotación, ajuste
    lcdstate.py thumb <video> <png>   (interno) saca un fotograma con ffmpeg

Solo lee sysfs y los ajustes que guarda `minipantalla`; nunca abre el
dispositivo, así que es seguro llamarlo a menudo y mientras se guarda algo.
Las miniaturas de los videos se crean en segundo plano y quedan en caché en
~/.cache/minipantalla/thumbs.
"""
import configparser
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

VID, PID = "2a55", "9990"
HOME = os.path.expanduser("~")
FOLDER = os.environ.get("MINIPANTALLA_DIR") or os.path.join(HOME, "Pictures", "minipantalla")
RUNTIME = os.environ.get("XDG_RUNTIME_DIR") or "/run/user/%d" % os.getuid()
ESTADO = os.path.join(RUNTIME, "minipantalla", "estado.json")


def find_tool():
    """El CLI: el de ./install.sh (~/.local/bin) o el del paquete (/usr/bin)."""
    local = os.path.join(HOME, ".local", "bin", "minipantalla")
    if os.access(local, os.X_OK):
        return local
    return shutil.which("minipantalla") or local


TOOL = find_tool()
SETTINGS = os.path.join(HOME, ".config", "AppotechLCD", "settings.ini")
EXTS = {".gif", ".png", ".jpg", ".jpeg", ".bmp", ".mp4", ".mkv", ".webm", ".mov", ".avi"}
VIDEO = {".mp4", ".mkv", ".webm", ".mov", ".avi"}
FITS = ("cover", "contain", "stretch")
THUMBS = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.join(HOME, ".cache"), "minipantalla", "thumbs")


def connected():
    for vendor in glob.glob("/sys/bus/usb/devices/*/idVendor"):
        base = os.path.dirname(vendor)
        try:
            with open(vendor) as f, open(os.path.join(base, "idProduct")) as g:
                if f.read().strip() == VID and g.read().strip() == PID:
                    return True
        except OSError:
            continue
    return False


def streaming():
    """¿Está en marcha el servicio que transmite a la pantalla?"""
    try:
        r = subprocess.run(["systemctl", "--user", "-q", "is-active", "minipantalla.service"],
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=3)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def settings():
    cp = configparser.ConfigParser()
    cp.optionxform = str
    try:
        cp.read(SETTINGS, encoding="utf-8")
    except (OSError, configparser.Error):
        return {}
    return dict(cp["settings"]) if cp.has_section("settings") else {}


def media_files():
    """(archivos válidos, nombres ignorados por no tener una extensión conocida)."""
    try:
        os.makedirs(FOLDER, exist_ok=True)
        entries = list(os.scandir(FOLDER))
    except OSError:
        return [], []
    out, ignored = [], []
    for e in entries:
        if not e.is_file() or e.name.startswith("."):
            continue
        ext = os.path.splitext(e.name)[1].lower()
        if ext not in EXTS:
            ignored.append(e.name)
            continue
        st = e.stat()
        video = ext in VIDEO
        out.append({"path": e.path, "name": e.name, "video": video,
                    "size": st.st_size, "mtime": st.st_mtime,
                    "thumb": video_thumb(e.path, st) if video else e.path})
    out.sort(key=lambda f: f["mtime"], reverse=True)
    return out, sorted(ignored)


def video_thumb(path, st):
    """Ruta de la miniatura del video, o "" si todavía no está (la pide en segundo plano)."""
    key = hashlib.sha1(("%s|%s|%s" % (path, st.st_size, st.st_mtime)).encode()).hexdigest()[:16]
    png = os.path.join(THUMBS, key + ".png")
    if os.path.exists(png):
        return png
    lock = png + ".part"
    try:
        if time.time() - os.path.getmtime(lock) < 60:
            return ""                                   # ya se está creando
    except OSError:
        pass
    if not shutil.which("ffmpeg"):
        return ""
    try:
        os.makedirs(THUMBS, exist_ok=True)
        open(lock, "w").close()
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "thumb", path, png],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass
    return ""


def make_thumb(path, png):
    tmp = png + ".tmp.png"
    try:
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", "0.5", "-i", path, "-frames:v", "1",
                        "-vf", "scale=192:192:force_original_aspect_ratio=increase,crop=192:192",
                        tmp], stdin=subprocess.DEVNULL, timeout=20, check=True)
        os.replace(tmp, png)
    except (OSError, subprocess.SubprocessError):
        try:
            os.remove(tmp)
        except OSError:
            pass
    finally:
        try:
            os.remove(png + ".part")
        except OSError:
            pass


def showing():
    """Lo que el servicio tiene en la pantalla ahora mismo (puede ser de una lista)."""
    try:
        with open(ESTADO, encoding="utf-8") as f:
            e = json.load(f)
        return e.get("archivo") or "" if isinstance(e, dict) else ""
    except (OSError, ValueError):
        return ""


def state():
    s = settings()
    try:
        rotation = int(s.get("LcdDir", 0)) & 3
    except ValueError:
        rotation = 0
    files, ignored = media_files()
    return {
        "connected": connected(),
        "folder": FOLDER,
        "files": files,
        "ignored": ignored,
        "current": s.get("ResPath", ""),
        "showing": showing(),
        "rotation": rotation,
        "fit": s.get("Fit") if s.get("Fit") in FITS else "cover",
        "streaming": streaming(),
        "installed": os.access(TOOL, os.X_OK),
        "tool": TOOL,
    }


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "thumb":
        make_thumb(sys.argv[2], sys.argv[3])
        sys.exit(0)
    if sys.argv[1:] != ["state"]:
        print("uso: lcdstate.py state", file=sys.stderr)
        sys.exit(2)
    print(json.dumps(state()))
