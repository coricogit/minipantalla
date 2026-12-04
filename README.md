# minipantalla — now for KDE Plasma 6 too

Linux support for the cheap **2.1" round USB mini screen** sold as
QTKeJi / "SmatCool" / AX206 (480×480). The vendor only ships a
Windows app. This repo gives you:

- a CLI, `minipantalla`, to show GIFs, images and videos on the screen and to rotate them
- a user service that streams to the screen live, at full color and smooth framerate.
  The screen turns off when the PC shuts down or suspends.
- an [Omarchy](https://omarchy.org/) bar plugin, **Mini Screen**, to pick a file and rotate it with one click ([also on its own repo](https://github.com/coricogit/omarchy-mini-screen))
- the same widget for **KDE Plasma 6** (CachyOS, Arch + Plasma...)

*[Leer en español](README.es.md)*

## Is my screen supported?

Plug it in and run:

```bash
lsusb | grep 2a55:9990
```

If a line shows up, it is the same chip this was tested on. Other AX206
screens (other sizes or USB IDs) are **untested** and probably need changes.

## Install

Requires an Arch-based distro (Arch, Omarchy, CachyOS...). The bar widget needs
Omarchy or KDE Plasma 6; without either, the CLI and the service still work.

```bash
git clone https://github.com/coricogit/minipantalla.git ~/minipantalla
cd ~/minipantalla
./install.sh
```

The installer asks for `sudo` to install the missing packages
(`python-pyusb python-pillow ffmpeg python-dbus python-gobject`) and the udev rule
that lets your user talk to the screen. It also:

- links `~/.local/bin/minipantalla` to this folder (keep the folder where you cloned it)
- creates `~/Pictures/minipantalla` for your media (override it with `MINIPANTALLA_DIR`)
- on Omarchy, copies the bar plugin to `~/.config/omarchy/plugins/corico.minipantalla` and enables it
- on KDE Plasma, installs the **Mini Screen** widget. Add it with right-click on the panel > *Add Widgets*.
  It shows your files as round thumbnails, like the screen (videos with one frame), and lets you
  pick the rotation and the fit (crop, fit or stretch). *Turn off* stops the service and turns the
  screen off, and the dot on the icon says whether it is streaming (green), stopped (amber) or
  unplugged (red)
- installs and starts `minipantalla.service` (systemd user unit)

Update with `git pull && ./install.sh`. Remove it with `./install.sh --uninstall`.

### As a package

[`aur/PKGBUILD`](aur/PKGBUILD) builds `minipantalla-git` (CLI in `/usr/bin`, service as a systemd
user unit, udev rule and the Plasma widget). From a clone: `cd aur && makepkg -si`, then
`systemctl --user enable --now minipantalla`. Don't mix it with `./install.sh`: uninstall one first.

## Usage

The CLI messages are in Spanish. The commands:

| Command | What it does |
|---|---|
| `minipantalla poner <file>` | Show a GIF, image or video (streamed live by the service) |
| `minipantalla lista <files...> [--cada 30s]` | Rotate through several files on its own (`2m`, `1h`...) |
| `minipantalla encima <file>` / `encima --quitar` | Put a file on top of the chosen one or the playlist, until removed |
| `minipantalla rotar 0\|90\|180\|270` | Rotate the picture |
| `minipantalla bloqueo si\|no` | Turn the screen off while the session is locked (on by default) |
| `minipantalla estado` | What is on the screen now and the service status |
| `minipantalla iniciar` / `parar` | Start / stop the service (stopping turns the screen off) |
| `minipantalla guardar <file>` | Store the file in the screen's own memory so it plays without a PC |
| `minipantalla transmitir <file>` | Stream manually in the terminal (service must be stopped) |
| `minipantalla info` | Show the resolution (connection test) |

`--fit cover|contain|stretch` chooses how a file that isn't 480×480 is fitted.
Every command also has an English name: `set`, `playlist`, `overlay`, `rotate`, `lock on|off`,
`status`, `start`, `stop`, `install`, `stream`.

The service notices changes with inotify, and if the file on screen is rewritten (a clock face
redrawn by another program) it sends it again as soon as it is fully written. What is shown right
now is in `$XDG_RUNTIME_DIR/minipantalla/estado.json`. Tests: `python3 -m unittest discover -s tests`.

## Known limits

- **Stored media (`guardar`) is choppy for heavy GIFs.** The chip decodes them in
  software. Simple GIFs (≈15–20 KB per frame) play fine; photo-like ones don't.
  `--colores N` reduces the palette to help. Live streaming (the default) has no such limit.
- **AVI does not play** from the screen's memory. The exact format the firmware
  expects is unknown, so `--avi` is experimental.
- While the service is running it owns the USB device, so `info` and `transmitir`
  ask you to stop it first.

## Credits and license

The USB protocol code in [`vendor/`](vendor/) is a reviewed copy of
[caioklein/AX206-LCD-Screen](https://github.com/caioklein/AX206-LCD-Screen)
(see `vendor/UPSTREAM` for the exact commit). Thanks to its author for
reverse-engineering the screen.

Because of that, the whole project is released under the
[GNU GPL v3](LICENSE).
