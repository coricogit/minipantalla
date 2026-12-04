#!/usr/bin/env python3
"""Servicio de minipantalla: transmite en vivo lo que toca.

Lo arranca systemd (unidad de usuario minipantalla.service). Lee de
~/.config/AppotechLCD/settings.ini (lo escribe el CLI `minipantalla`):

  * ResPath          el archivo elegido (`minipantalla poner`)
  * Lista + Cada     una lista que va rotando sola (`minipantalla lista`)
  * Encima           un archivo que se pone por encima de lo demás mientras
                     esté puesto (`minipantalla encima`; lo usa "lo que suena")
  * Fit, LcdDir      ajuste y rotación
  * ApagarBloqueo    apagar el panel mientras la sesión está bloqueada

Prioridad: Encima > Lista > ResPath. Cambia de archivo sin cortar la
transmisión. Si el archivo que se transmite cambia en disco (una esfera que se
redibuja), lo vuelve a mandar en cuanto termina de escribirse. Se entera de los
cambios con inotify (vigia.py), sin preguntar a ciegas.

La pantalla queda en modo "Off Lcd":
  * al arrancar se graban sus ajustes como WorkMode=0 (al encenderse espera al
    PC, no reproduce lo guardado) y OffMode=0 (si el PC deja de mandar imagen,
    apaga el panel);
  * al parar el servicio (apagar el PC, cerrar sesión, `systemctl --user stop`)
    se le envía "off mode = apagar", que deja el panel negro al momento.
Al suspender, logind avisa antes (bloqueo "delay" de systemd-inhibit, permitido
a cualquier usuario): se deja de transmitir, se apaga el panel y solo entonces se
suelta el bloqueo. Al despertar se vuelve a transmitir. Al bloquear la sesión
(hyprlock, swaylock, la de KDE...) se apaga igual y vuelve al desbloquear.
Si la pantalla se desconecta, reintenta cada pocos segundos.

Lo que se ve en cada momento queda en $XDG_RUNTIME_DIR/minipantalla/estado.json
(para el panel y las esferas).
"""
import json
import os
import queue
import signal
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "vendor"))
sys.path.insert(0, HERE)

import core  # noqa: E402
import vigia  # noqa: E402
from lcdproto import Lcd, LcdError, MediaError  # noqa: E402

OFF_LCD = 0          # OffMode: 0 = apagar el panel, 1 = reproducir lo guardado
LIVE = 0             # WorkMode al encender: 0 = esperar al PC, 1 = lo guardado
RETRY_S = 3
LOCK_POLL_S = 2
IDLE_WAKE_S = 60     # sin lista, el vigilante despierta igualmente de vez en cuando
LOCKERS = {"hyprlock", "swaylock", "gtklock", "waylock", "i3lock", "kscreenlocker_g", "xsecurelock"}
RUNTIME = os.environ.get("XDG_RUNTIME_DIR") or "/run/user/%d" % os.getuid()
ESTADO = os.path.join(RUNTIME, "minipantalla", "estado.json")

stop = threading.Event()        # parar el servicio
sleeping = threading.Event()    # el PC está suspendiéndose / suspendido
locked = threading.Event()      # la sesión está bloqueada
halt = threading.Event()        # cortar la transmisión en curso (stop, sleeping o locked)
in_session = threading.Event()


def log(msg):
    print(msg, flush=True)               # va al journal: journalctl --user -u minipantalla


def update_halt():
    if stop.is_set() or sleeping.is_set() or locked.is_set():
        halt.set()
    else:
        halt.clear()


# --------------------------------------------------------------------------- estado para el panel
_estado = {}
_estado_lock = threading.Lock()


def estado(**kw):
    """Apunta qué se ve ahora (solo escribe si algo cambió)."""
    with _estado_lock:
        new = dict(_estado, **kw)
        if new == _estado:
            return
        _estado.clear()
        _estado.update(new)
        try:
            os.makedirs(os.path.dirname(ESTADO), exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(ESTADO), prefix=".estado-")
            with os.fdopen(fd, "w") as f:
                json.dump(dict(new, desde=time.time()), f)
            os.replace(tmp, ESTADO)
        except OSError:
            pass


# --------------------------------------------------------------------------- suspensión y bloqueo
class SleepGuard:
    """Bloqueo 'delay' de logind: el PC espera a que apaguemos el panel antes de dormir."""

    def __init__(self):
        self.fd = None
        self.lock = threading.Lock()
        self.manager = None

    def start(self):
        try:
            import dbus
            from dbus.mainloop.glib import DBusGMainLoop
            from gi.repository import GLib
            DBusGMainLoop(set_as_default=True)
            bus = dbus.SystemBus()
            obj = bus.get_object("org.freedesktop.login1", "/org/freedesktop/login1")
            self.manager = dbus.Interface(obj, "org.freedesktop.login1.Manager")
            bus.add_signal_receiver(self.on_prepare, "PrepareForSleep", "org.freedesktop.login1.Manager",
                                    "org.freedesktop.login1", "/org/freedesktop/login1")
            self.take()
            threading.Thread(target=GLib.MainLoop().run, daemon=True).start()
        except Exception as e:                 # noqa: BLE001 - sin D-Bus el resto sigue funcionando
            log("aviso: no se podrá apagar la pantalla al suspender (%r)" % e)

    def take(self):
        with self.lock:
            if self.fd is None and self.manager is not None:
                try:
                    self.fd = self.manager.Inhibit("sleep", "minipantalla", "Apagar la mini pantalla",
                                                   "delay").take()
                except Exception as e:         # noqa: BLE001
                    log("aviso: no se pudo pedir el bloqueo de suspensión (%r)" % e)

    def release(self):
        with self.lock:
            if self.fd is not None:
                os.close(self.fd)
                self.fd = None

    def on_prepare(self, going):
        if going:
            log("suspendiendo: apago la pantalla")
            sleeping.set()
            update_halt()
            if not in_session.is_set():        # no se estaba transmitiendo: nada que esperar
                self.release()
        else:
            log("despertando")
            sleeping.clear()
            self.take()
            update_halt()


guard = SleepGuard()


def locker_running():
    """¿Hay un bloqueador de pantalla en marcha? (para los que no avisan a logind)"""
    try:
        pids = [p for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        return False
    for pid in pids:
        try:
            with open("/proc/%s/comm" % pid) as f:
                if f.read().strip() in LOCKERS:
                    return True
        except OSError:
            continue
    return False


class LockWatch:
    """Apaga el panel mientras la sesión está bloqueada. Mira el LockedHint de
    logind (KDE, GNOME...) y si corre un bloqueador como hyprlock (Omarchy)."""

    def __init__(self):
        self.session = None

    def locked_hint(self):
        try:
            import dbus
            if self.session is None:
                bus = dbus.SystemBus(private=True)
                manager = dbus.Interface(bus.get_object("org.freedesktop.login1", "/org/freedesktop/login1"),
                                         "org.freedesktop.login1.Manager")
                user = bus.get_object("org.freedesktop.login1", manager.GetUser(os.getuid()))
                _sid, path = user.Get("org.freedesktop.login1.User", "Display",
                                      dbus_interface="org.freedesktop.DBus.Properties")
                if path == "/":
                    return False
                self.session = dbus.Interface(bus.get_object("org.freedesktop.login1", path),
                                              "org.freedesktop.DBus.Properties")
            return bool(self.session.Get("org.freedesktop.login1.Session", "LockedHint"))
        except Exception:                      # noqa: BLE001 - sin logind: solo se mira el bloqueador
            self.session = None
            return False

    def run(self):
        while not stop.is_set():
            on = bool(core.load_cfg().get("ApagarBloqueo", 1))
            now = on and (locker_running() or self.locked_hint())
            if now != locked.is_set():
                log("sesión bloqueada: apago la pantalla" if now else "sesión desbloqueada")
                (locked.set if now else locked.clear)()
                update_halt()
            stop.wait(LOCK_POLL_S)

    def start(self):
        threading.Thread(target=self.run, daemon=True).start()


# --------------------------------------------------------------------------- qué transmitir
def load():
    cfg = core.load_cfg()
    cfg["OffMode"] = OFF_LCD            # lo usa do_play al terminar (exit_off_mode)
    return cfg


def wanted(cfg, now=None):
    """((archivo, ajuste, rotación) que hay que transmitir o None, segundos hasta el próximo cambio de la lista o None)."""
    now = time.time() if now is None else now
    fit, rot = cfg.get("Fit") or "cover", cfg["LcdDir"] & 3
    top = cfg.get("Encima") or ""
    if top and os.path.isfile(top):
        return (top, fit, rot), None
    items = [p for p in core.playlist(cfg) if os.path.isfile(p)]
    if items:
        every = max(5, cfg.get("Cada") or 30)
        n = int(max(0.0, now - (cfg.get("ListaDesde") or 0)) // every)
        nxt = (cfg.get("ListaDesde") or 0) + (n + 1) * every - now
        return (items[n % len(items)], fit, rot), (nxt if len(items) > 1 else None)
    path = cfg.get("ResPath") or ""
    if os.path.isfile(path):
        return (path, fit, rot), None
    return None, None


def candidates(cfg):
    """Archivos de los que depende `wanted` (para despertar si aparecen o cambian)."""
    return [core.config_path(), cfg.get("Encima") or "", cfg.get("ResPath") or ""] + core.playlist(cfg)


def watch(shared, cmds, current, done):
    """Hilo: si cambian los ajustes, toca el siguiente de la lista o se reescribe
    el archivo en pantalla, pide a do_play que cambie, sin cortar la transmisión.
    `shared` es el dict de ajustes que usa do_play: de él lee la rotación."""
    v = vigia.Vigia()
    conf = load()
    cfg_seen = vigia.firma(core.config_path())
    file_seen = vigia.firma(current[0][0])
    try:
        while not halt.is_set() and not done.is_set():
            _, nxt = wanted(conf)
            v.vigilar(candidates(conf) + [current[0][0]])
            timeout = min(IDLE_WAKE_S, nxt + 0.05) if nxt is not None else IDLE_WAKE_S
            v.esperar(timeout if v.activo else min(timeout, vigia.POLL_S))
            if halt.is_set() or done.is_set():
                return
            sig = vigia.firma(core.config_path())
            if sig != cfg_seen:
                cfg_seen, conf = sig, load()
            w, _ = wanted(conf)
            if w is not None and w != current[0]:
                file_seen = vigia.firma(w[0])
                shared["LcdDir"] = w[2]
                current[0] = w
                log("cambio a %s (rotación %d°)" % (os.path.basename(w[0]), w[2] * 90))
                estado(archivo=w[0])
                cmds.put(("media", w[0], w[1], None))
                continue
            f = vigia.firma(current[0][0])
            if f is not None and f != file_seen:
                file_seen = vigia.estable(current[0][0])   # que termine de escribirse antes de leerlo
                if file_seen is not None:
                    cmds.put(("media", current[0][0], current[0][1], None))
    finally:
        v.cerrar()


def session():
    """Una conexión: transmite hasta que se pide parar o falla el USB."""
    cfg = load()
    w, _ = wanted(cfg)
    if w is None:
        return "sin archivo"
    with Lcd() as lcd:
        lcd.write_settings(LIVE, OFF_LCD, 0)   # la rotación va en el contenido; el panel siempre a 0
        cfg["LcdDir"] = w[2]
        cmds, current, done = queue.Queue(), [w], threading.Event()
        threading.Thread(target=watch, args=(cfg, cmds, current, done), daemon=True).start()
        log("transmitiendo %s" % os.path.basename(w[0]))
        estado(estado="transmitiendo", archivo=w[0])
        try:
            core.do_play(w[0], cfg, halt, loop=True, fps=cfg.get("Fps") or 15, fit=w[1], lcd=lcd, cmds=cmds,
                         exit_mode=True, on_error=lambda m: log("aviso: " + m))
        finally:
            done.set()
    return None


def wait_change(seconds):
    """Espera `seconds` o hasta que cambien los ajustes o aparezca/cambie un archivo del que dependen."""
    cfg = core.load_cfg()
    paths = candidates(cfg)
    before = [vigia.firma(p) for p in paths]
    v = vigia.Vigia()
    v.vigilar(paths)
    end = time.time() + seconds
    try:
        while not halt.is_set() and time.time() < end:
            v.esperar(min(1.0, end - time.time()))
            if [vigia.firma(p) for p in paths] != before:
                return
    finally:
        v.cerrar()


def main():
    def quit_(*_):
        stop.set()
        update_halt()
    signal.signal(signal.SIGTERM, quit_)
    signal.signal(signal.SIGINT, quit_)
    guard.start()
    LockWatch().start()
    last = None
    while not stop.is_set():
        if sleeping.is_set() or locked.is_set():    # panel ya apagado: esperar a que vuelva
            estado(estado="suspendida" if sleeping.is_set() else "bloqueada")
            if sleeping.is_set():
                guard.release()                      # dejar dormir al PC
            while (sleeping.is_set() or locked.is_set()) and not stop.is_set():
                time.sleep(vigia.POLL_S)
            last = None
            continue
        try:
            in_session.set()
            try:
                why = session()
            finally:
                in_session.clear()
            if sleeping.is_set() or locked.is_set():
                continue
            if why:
                if why != last:
                    log("en espera: " + why)
                    estado(estado="en espera", archivo="")
                last = why
                wait_change(3600)
                continue
        except MediaError as e:                # archivo que no se puede reproducir: esperar a otro
            log("no se puede reproducir: %s" % e)
            estado(estado="error", archivo="")
            last = None
            wait_change(3600)
            continue
        except LcdError as e:                  # desconectada, sin permiso todavía o USB ocupado
            msg = str(e)
            if msg != last:
                log("pantalla no disponible: %s" % msg)
                estado(estado="desconectada", archivo="")
            last = msg
        except Exception as e:                 # noqa: BLE001 - que el servicio no muera por un fallo raro
            log("error: %r" % e)
            last = None
        wait_change(RETRY_S)
    estado(estado="parada", archivo="")
    log("parado: pantalla apagada")
    return 0


if __name__ == "__main__":
    sys.exit(main())
