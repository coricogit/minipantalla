"""Pruebas sin pantalla: ajustes, lista, encima, vigilante y GIF para la memoria.

    python3 -m unittest discover -s tests
"""
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "vendor")]
TMP = tempfile.mkdtemp(prefix="minipantalla-test-")
os.environ["MINIPANTALLA_CONFIG"] = TMP
os.environ["XDG_RUNTIME_DIR"] = TMP

from PIL import Image  # noqa: E402

import acciones  # noqa: E402
import core  # noqa: E402
import servicio  # noqa: E402
import vigia  # noqa: E402


def png(name, color=(255, 0, 0)):
    path = os.path.join(TMP, name)
    Image.new("RGB", (32, 32), color).save(path)
    return path


class Ajustes(unittest.TestCase):
    def setUp(self):
        if os.path.exists(core.config_path()):
            os.remove(core.config_path())

    def test_ida_y_vuelta(self):
        cfg = core.load_cfg()
        cfg.update(ResPath="/a b/c%d.png", LcdDir=2, Lista=json.dumps(["/x", "/y"]))
        core.save_cfg(cfg)
        back = core.load_cfg()
        self.assertEqual(back["ResPath"], "/a b/c%d.png")     # sin interpolación de configparser
        self.assertEqual(back["LcdDir"], 2)
        self.assertEqual(core.playlist(back), ["/x", "/y"])

    def test_guardado_atomico_no_deja_temporales(self):
        for i in range(20):
            core.save_cfg(dict(core.load_cfg(), Cada=5 + i))
        self.assertEqual([f for f in os.listdir(TMP) if f.startswith(".settings-")], [])

    def test_lector_nunca_ve_el_archivo_a_medias(self):
        stop, bad = threading.Event(), []

        def reader():
            while not stop.is_set():
                if core.load_cfg()["ResPath"] not in ("", "/uno.png", "/dos.png"):
                    bad.append(1)
                if core.load_cfg()["LcdDir"] not in (0, 3):
                    bad.append(2)
        t = threading.Thread(target=reader)
        t.start()
        for i in range(300):
            core.save_cfg(dict(core.load_cfg(), ResPath="/uno.png" if i % 2 else "/dos.png", LcdDir=3))
        stop.set()
        t.join()
        self.assertEqual(bad, [])

    def test_valores_rotos_usan_el_defecto(self):
        with open(core.config_path(), "w") as f:
            f.write("[settings]\nLcdDir = x\nLista = {roto\n")
        cfg = core.load_cfg()
        self.assertEqual(cfg["LcdDir"], 0)
        self.assertEqual(core.playlist(cfg), [])


class QueTransmitir(unittest.TestCase):
    def setUp(self):
        self.a, self.b, self.c = png("a.png"), png("b.png"), png("c.png")
        core.save_cfg(dict(core.DEFAULTS))

    def test_archivo_elegido(self):
        acciones.elegir(self.a, "contain")
        w, nxt = servicio.wanted(core.load_cfg())
        self.assertEqual(w, (self.a, "contain", 0))
        self.assertIsNone(nxt)

    def test_lista_rota_con_el_tiempo(self):
        acciones.lista([self.a, self.b, self.c], 10)
        cfg = core.load_cfg()
        t0 = cfg["ListaDesde"]
        self.assertEqual(servicio.wanted(cfg, t0 + 1)[0][0], self.a)
        self.assertEqual(servicio.wanted(cfg, t0 + 11)[0][0], self.b)
        self.assertEqual(servicio.wanted(cfg, t0 + 25)[0][0], self.c)
        self.assertEqual(servicio.wanted(cfg, t0 + 31)[0][0], self.a)
        self.assertAlmostEqual(servicio.wanted(cfg, t0 + 12)[1], 8)

    def test_lista_salta_los_que_faltan(self):
        gone = png("borrado.png")
        acciones.lista([gone, self.b], 10)
        os.remove(gone)
        cfg = core.load_cfg()
        w, nxt = servicio.wanted(cfg, cfg["ListaDesde"] + 1)
        self.assertEqual(w[0], self.b)
        self.assertIsNone(nxt)                         # queda uno: no hay nada que rotar

    def test_encima_gana_y_se_quita(self):
        acciones.lista([self.a, self.b], 10)
        acciones.encima(self.c)
        self.assertEqual(servicio.wanted(core.load_cfg())[0][0], self.c)
        acciones.encima(None)
        self.assertIn(servicio.wanted(core.load_cfg())[0][0], (self.a, self.b))

    def test_poner_quita_lista_y_encima(self):
        acciones.lista([self.a, self.b], 10)
        acciones.encima(self.c)
        acciones.elegir(self.b, "cover")
        cfg = core.load_cfg()
        self.assertEqual(core.playlist(cfg), [])
        self.assertEqual(cfg["Encima"], "")

    def test_formato_no_soportado(self):
        txt = os.path.join(TMP, "nota.txt")
        open(txt, "w").close()
        with self.assertRaises(acciones.MediaError):
            acciones.elegir(txt, "cover")

    def test_segundos(self):
        self.assertEqual(acciones.segundos("45"), 45)
        self.assertEqual(acciones.segundos("2m"), 120)
        self.assertEqual(acciones.segundos("1h"), 3600)
        with self.assertRaises(Exception):
            acciones.segundos("1s")


class Vigilante(unittest.TestCase):
    def test_despierta_con_reemplazo_atomico(self):
        path = png("vigilado.png")
        v = vigia.Vigia()
        if not v.activo:
            self.skipTest("sin inotify")
        v.vigilar([path])
        threading.Timer(0.2, lambda: (png(".tmp.png", (0, 255, 0)),
                                      os.replace(os.path.join(TMP, ".tmp.png"), path))).start()
        t0 = time.monotonic()
        self.assertTrue(v.esperar(5))
        self.assertLess(time.monotonic() - t0, 2)
        v.cerrar()

    def test_ignora_otros_archivos(self):
        path = png("quieto.png")
        v = vigia.Vigia()
        if not v.activo:
            self.skipTest("sin inotify")
        v.vigilar([path])
        threading.Timer(0.1, lambda: png("otro.png")).start()
        self.assertFalse(v.esperar(0.5))
        v.cerrar()

    def test_estable_espera_a_que_termine(self):
        path = os.path.join(TMP, "lento.bin")
        open(path, "wb").close()

        def writer():
            with open(path, "ab") as f:
                for _ in range(5):
                    f.write(b"x" * 100)
                    f.flush()
                    time.sleep(0.05)
        t = threading.Thread(target=writer)
        t.start()
        sig = vigia.estable(path, pausa=0.12)
        t.join()
        self.assertEqual(sig[1], 500)


class Gif(unittest.TestCase):
    def test_timeline(self):
        self.assertEqual(acciones.timeline(["a", "b"], [100, 300], 10), ["a", "b", "b", "b"])

    def test_simple_gif_se_lee(self):
        rgb = [Image.new("RGB", (16, 16), c) for c in ((255, 0, 0), (0, 0, 255))]
        both = Image.new("RGB", (16, 32))
        both.paste(rgb[0], (0, 0))
        both.paste(rgb[1], (0, 16))
        pal_img = both.quantize(4)
        pal = pal_img.getpalette()[:12]
        frames = [f.quantize(palette=pal_img) for f in rgb]
        data = acciones.simple_gif(frames, [100, 100], pal)
        im = Image.open(io.BytesIO(data))
        self.assertEqual(im.n_frames, 2)
        self.assertEqual(im.size, (16, 16))


if __name__ == "__main__":
    unittest.main()
