"""Despertar cuando cambia un archivo, con inotify (sin preguntar cada medio segundo).

    v = Vigia()
    v.vigilar(["/ruta/settings.ini", "/ruta/imagen.png"])
    v.esperar(30)        # vuelve antes si cambia alguno de esos archivos

Vigila las carpetas, no los archivos: así también se entera cuando un programa
escribe un archivo nuevo y lo renombra encima del viejo (lo que hacen los que
guardan de forma atómica). Es solo un despertador: quien llama compara después
fechas y tamaños para saber qué cambió. Sin inotify, `esperar` duerme un poco
y vuelve, como el sondeo de antes.
"""
import ctypes
import ctypes.util
import os
import select
import struct
import time

IN_MODIFY = 0x002
IN_ATTRIB = 0x004
IN_CLOSE_WRITE = 0x008
IN_MOVED_FROM = 0x040
IN_MOVED_TO = 0x080
IN_CREATE = 0x100
IN_DELETE = 0x200
IN_NONBLOCK = 0o4000
IN_CLOEXEC = 0o2000000
MASK = IN_CLOSE_WRITE | IN_MOVED_TO | IN_MOVED_FROM | IN_CREATE | IN_DELETE | IN_ATTRIB | IN_MODIFY
HEADER = struct.Struct("iIII")
POLL_S = 0.5             # sin inotify


class Vigia:
    def __init__(self):
        self.fd = None
        self.dirs = {}        # carpeta -> wd
        self.names = {}       # wd -> nombres de archivo que interesan
        try:
            libc = ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6", use_errno=True)
            fd = libc.inotify_init1(IN_NONBLOCK | IN_CLOEXEC)
            if fd >= 0:
                self.libc, self.fd = libc, fd
        except (OSError, AttributeError):
            pass

    @property
    def activo(self):
        return self.fd is not None

    def vigilar(self, paths):
        """Vigila exactamente estos archivos (los de antes que no estén dejan de vigilarse)."""
        if self.fd is None:
            return
        want = {}
        for p in paths:
            if p:
                d, n = os.path.split(os.path.abspath(p))
                want.setdefault(d, set()).add(n)
        for d in list(self.dirs):
            if d not in want:
                self.libc.inotify_rm_watch(self.fd, self.dirs.pop(d))
        self.names = {}
        for d, names in want.items():
            wd = self.dirs.get(d)
            if wd is None:
                wd = self.libc.inotify_add_watch(self.fd, os.fsencode(d), MASK)
                if wd < 0:
                    continue
                self.dirs[d] = wd
            self.names.setdefault(wd, set()).update(names)

    def esperar(self, timeout):
        """Duerme hasta `timeout` segundos; True si cambió algún archivo vigilado."""
        if self.fd is None:
            time.sleep(min(timeout, POLL_S) if timeout > 0 else 0)
            return True
        end = time.monotonic() + max(0.0, timeout)
        while True:
            left = end - time.monotonic()
            try:
                ready, _, _ = select.select([self.fd], [], [], max(0.0, left))
            except InterruptedError:
                continue
            if not ready:
                return False
            if self._leer():
                return True
            if left <= 0:
                return False

    def _leer(self):
        hit = False
        while True:
            try:
                buf = os.read(self.fd, 64 * 1024)
            except BlockingIOError:
                return hit
            except OSError:
                return True
            i = 0
            while i + HEADER.size <= len(buf):
                wd, _mask, _cookie, n = HEADER.unpack_from(buf, i)
                name = buf[i + HEADER.size:i + HEADER.size + n].split(b"\0", 1)[0].decode(errors="replace")
                i += HEADER.size + n
                if name in self.names.get(wd, ()):
                    hit = True

    def cerrar(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None


def firma(path):
    """(fecha en ns, tamaño) del archivo, o None si no está."""
    try:
        st = os.stat(path)
        return st.st_mtime_ns, st.st_size
    except OSError:
        return None


def estable(path, pausa=0.15, maximo=2.0):
    """Espera a que el archivo deje de cambiar (para no leer uno a medio escribir).
    Devuelve su firma final, o None si desapareció."""
    antes = firma(path)
    end = time.monotonic() + maximo
    while time.monotonic() < end:
        time.sleep(pausa)
        ahora = firma(path)
        if ahora == antes:
            return ahora
        antes = ahora
    return antes
