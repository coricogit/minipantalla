# minipantalla — ahora también para KDE Plasma 6

Soporte en Linux para la **mini pantalla USB redonda de 2.1"** que se vende como
QTKeJi / "SmatCool" / AX206 (480×480). El fabricante solo trae
programa para Windows. Este repo incluye:

- un CLI, `minipantalla`, para poner GIFs, imágenes y videos en la pantalla y girarlos
- un servicio de usuario que transmite en vivo, a todo color y fluido. La pantalla
  se apaga cuando apagas o suspendes el PC.
- un plugin para la barra de [Omarchy](https://omarchy.org/), **Mini Screen**, para elegir el archivo y girarlo con un clic
- el mismo widget para **KDE Plasma 6** (CachyOS, Arch + Plasma...)

## ¿Es compatible mi pantalla?

Conéctala y ejecuta:

```bash
lsusb | grep 2a55:9990
```

Si sale una línea, es el mismo chip con el que se probó. Otras pantallas AX206
(otro tamaño u otro ID USB) **no están probadas** y seguramente necesiten cambios.

## Instalación

Necesitas una distro basada en Arch (Arch, Omarchy, CachyOS...). El widget de la barra
necesita Omarchy o KDE Plasma 6; sin ninguno, el CLI y el servicio funcionan igual.

```bash
git clone https://github.com/coricogit/minipantalla.git ~/minipantalla
cd ~/minipantalla
./install.sh
```

El instalador pide `sudo` para instalar los paquetes que falten
(`python-pyusb python-pillow ffmpeg python-dbus python-gobject`) y la regla udev
que deja a tu usuario usar la pantalla. Además:

- enlaza `~/.local/bin/minipantalla` a esta carpeta (no la muevas después de clonarla)
- crea `~/Pictures/minipantalla` para tus archivos (se cambia con `MINIPANTALLA_DIR`)
- en Omarchy, copia el plugin a `~/.config/omarchy/plugins/corico.minipantalla` y lo activa
- en KDE Plasma, instala el widget **Mini pantalla**. Añádelo con clic derecho en el panel > *Añadir widgets*.
  Muestra tus archivos con miniaturas redondas, como la pantalla (los videos con un fotograma),
  y deja elegir la rotación y el encaje (recortar, encajar o estirar). El botón *Apagar* para
  el servicio y apaga la pantalla, y el punto del icono dice si transmite (verde), está parada (ámbar)
  o desconectada (rojo)
- instala y arranca `minipantalla.service` (unidad de usuario de systemd)

Para actualizar: `git pull && ./install.sh`. Para quitarlo: `./install.sh --uninstall`.

### Como paquete

[`aur/PKGBUILD`](aur/PKGBUILD) construye `minipantalla-git` (el CLI en `/usr/bin`, el servicio como
unidad de usuario, la regla udev y el widget de Plasma). Desde el clon: `cd aur && makepkg -si` y
luego `systemctl --user enable --now minipantalla`. No lo mezcles con `./install.sh`: quita uno antes.

## Uso

| Comando | Qué hace |
|---|---|
| `minipantalla poner <archivo>` | Muestra un GIF, imagen o video (lo transmite el servicio) |
| `minipantalla lista <archivos...> [--cada 30s]` | Va rotando sola entre varios archivos (`2m`, `1h`...) |
| `minipantalla encima <archivo>` / `encima --quitar` | Pone un archivo por encima de lo elegido o la lista, hasta quitarlo |
| `minipantalla rotar 0\|90\|180\|270` | Gira la imagen |
| `minipantalla bloqueo si\|no` | Apaga la pantalla mientras la sesión está bloqueada (sí por defecto) |
| `minipantalla estado` | Qué se ve ahora y cómo va el servicio |
| `minipantalla iniciar` / `parar` | Arranca o para el servicio (al parar, la pantalla se apaga) |
| `minipantalla guardar <archivo>` | Graba el archivo en la memoria de la pantalla para que se vea sin PC |
| `minipantalla transmitir <archivo>` | Transmite a mano en la terminal (con el servicio parado) |
| `minipantalla info` | Muestra la resolución (prueba la conexión) |

`--fit cover|contain|stretch` elige cómo encajar un archivo que no sea de 480×480.
Cada comando tiene también nombre en inglés: `set`, `playlist`, `overlay`, `rotate`, `lock on|off`,
`status`, `start`, `stop`, `install`, `stream`.

El servicio se entera de los cambios con inotify, y si el archivo en pantalla se reescribe (una
esfera de reloj que redibuja otro programa) lo vuelve a mandar en cuanto termina de escribirse. Lo
que se ve ahora queda en `$XDG_RUNTIME_DIR/minipantalla/estado.json`. Pruebas:
`python3 -m unittest discover -s tests`.

## Límites conocidos

- **Lo grabado con `guardar` se traba con GIFs pesados**, porque el chip los decodifica por
  software. Los GIFs sencillos (≈15–20 KB por fotograma) van bien; los de tipo foto, no.
  `--colores N` reduce la paleta para ayudar. La transmisión en vivo (lo normal) no tiene este límite.
- **El AVI no se reproduce** desde la memoria de la pantalla. No se sabe qué formato
  exacto espera el firmware, así que `--avi` es experimental.
- Mientras el servicio está activo, ocupa el USB: `info` y `transmitir` te piden pararlo antes.

## Créditos y licencia

El código del protocolo USB en [`vendor/`](vendor/) es una copia revisada de
[caioklein/AX206-LCD-Screen](https://github.com/caioklein/AX206-LCD-Screen)
(el commit exacto está en `vendor/UPSTREAM`). Gracias a su autor por
descifrar la pantalla.

Por eso todo el proyecto se publica bajo la [GNU GPL v3](LICENSE).
