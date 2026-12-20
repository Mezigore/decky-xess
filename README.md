# decky-xess

A [Decky Loader](https://github.com/SteamDeckHomebrew/decky-loader) plugin that runs XeSS on the XMX
units of Intel Xe2 and Xe3 GPUs (Lunar Lake, Battlemage, Panther Lake) per game, from Steam's Quick
Access menu. It uses the community project
[xess-xmx-linux](https://github.com/HHHHanasak1/xess-xmx-linux) and its Vulkan layer on the Mesa driver
the game already uses.

## How this code is written

The code in this repository is written with an LLM coding assistant. David Melikidze reviews it and
tests it on his own device.

The Decky plugin store does not accept plugins with LLM-written code, so decky-xess is not in the
store. It installs from GitHub only, through Decky's developer mode ("Install plugin from URL", or
from a zip file).

## Status

Early development; nothing here is released or tried on a device yet.

- **M1, the read-only panel**: for the running game, or one picked from the installed games, it
  shows the Vulkan driver the game loads and its Mesa version, whether xess-xmx-linux's layer can
  run XeSS on the XMX units with it (and why not), the game's XeSS, DLSS and FSR libraries with their
  versions, anti-cheat found in the game folder, the xess-xmx-linux install and the result of the
  game's last run.
- **M2, XeSS on XMX per game** (code and tests): set up the pinned xess-xmx-linux release and switch
  the layer on or off for one game. Every change is behind the panel's "Developer: enable writes"
  switch, which is off by default.
- Later: XeSS in place of DLSS or FSR through OptiScaler.

## Install

There is no release yet. To try it: build the zip (`python3 tools/package.py`, or the `decky-xess`
artifact of a CI run), then in Decky's settings switch on developer mode and use "Install plugin
from ZIP file". Releases built by CI will give a URL for "Install plugin from URL".

## What the plugin changes

Nothing until "Developer: enable writes" is on. Then:

1. **Set up xess-xmx-linux** (once): downloads `xess-xmx-linux-20261219.zip` (33,885,355 bytes,
   sha256 `e450271f…a8439de`) from the project's GitHub release, unpacks it to
   `~/.local/share/decky-xess/pkg/`, and runs its `tools/get-igc.sh` (Intel's graphics compiler,
   about 95 MB) and `tools/get-xess.sh` (Intel's XeSS SDK 3.0.2), which check their own downloads by
   sha256. It puts the launch wrapper `decky-xess-run` into `~/.local/share/decky-xess/bin/`.
2. **XeSS on XMX for a game** (its Proton and prefix must exist: start it once first):
   - the Proton the game ran with: its `igdext64.dll` becomes the package's shim (the original stays
     as `igdext64.dll.stock`), and `user_settings.py` runs the package's launch hook (a
     `user_settings.py` of your own becomes `user_settings.user.py` and still runs);
   - the game's prefix: the shim in the driver store folder `igd_faux.inf_1`, `ControlLib.dll` in
     `system32`;
   - `~/.local/share/decky-xess/games/<appid>.conf`: the game's settings for the wrapper;
   - the launch options: the wrapper in front of `%command%`, and `XMX_STOCK_ICD=` next to a
     `VK_DRIVER_FILES=` of the game's own (both stay; with `XMX_STOCK_ICD` alone xess-xmx-linux would
     load the system's Intel driver as well). Everything else in the string stays as it was, byte
     for byte. Example:
     `VK_DRIVER_FILES=<icd> XMX_STOCK_ICD=<icd> ~/.local/share/decky-xess/bin/decky-xess-run %command% -FastLaunch`.
   The same files are the ones xess-xmx-linux's `install.sh` writes, with its conventions, but only
   for this one Proton and prefix, without a session environment file or a watcher service.
   Other games on that Proton get the shim in their prefix too (Proton copies it); without the layer
   it stays inactive and their XeSS runs as before.
3. **Switching off** puts the launch options back: exactly as they were when nothing changed them
   since, else only the plugin's two words come out. The files stay until **Remove xess-xmx-linux**,
   which undoes them: each file goes back only when it is still the one the plugin wrote (a list in
   `~/.local/share/decky-xess/installed.json`).

Defaults: frame generation at most 4× (the game's own choice unless set); the newer XeSS libraries
(`XESS=latest`) only for a game whose XeSS is older than 2.0.2.68 and with no anti-cheat found; the
game's driver is never switched. When anything is missing at the start (package, compiler, layer,
the shim in the game's Proton), the wrapper starts the game unchanged and says why on stderr.

## What the panel reads

- Steam's libraries (`steamapps/libraryfolders.vdf`, `appmanifest_*.acf`), the game folder, its
  Proton prefix (`compatdata/<appid>`) and the Proton that ran it last (`config_info`).
- The driver: `VK_DRIVER_FILES`, `VK_ICD_FILENAMES` or `XMX_STOCK_ICD` before `%command%` in the
  game's launch options, else the same variables in Steam's environment, else the system's
  `/usr/share/vulkan/icd.d/intel_icd.x86_64.json`. The Mesa version comes from the strings of the
  library that ICD names; the GPU's PCI ID from `/sys/class/drm/card*/device/device`.
- Support: xess-xmx-linux release 20261219 has layer tables for Mesa 26.1, 26.3 and 27.0 and serves
  the GPU IDs in its `layer/gpu-ids.txt` (read from the installed package).
- Library versions come from each DLL's version resource (`VS_FIXEDFILEINFO`).
- After a run: `drive_c/igdext_kernels/anv_canary` and `compile_failed.txt` in the prefix,
  `~/.cache/xess-xmx/hook-<appid>.log`, and xess-xmx-linux's `xess-xmx: xmx-stock:` lines in the
  journal.

## Requirements

- An Intel GPU in xess-xmx-linux's list (Xe2 or Xe3) with Mesa 26.1, 26.3 or 27.0.
- Steam installed natively (xess-xmx-linux does not support Flatpak Steam), Proton games.
- Decky Loader with developer mode on.

## Third-party software

Nothing third-party is bundled. xess-xmx-linux (MIT) is downloaded at run time from its GitHub
release, pinned by version and sha256 (`py_modules/decky_xess/package.py`); its own scripts then
download Intel's graphics compiler and the XeSS SDK from Intel's GitHub releases, pinned by sha256 in
those scripts. The launch hook the plugin writes into a Proton (`user_settings.py`) only runs the
package's `tools/proton-hook.py`.

## Development

```sh
pnpm install
pnpm build                 # dist/index.js
python3 -m pytest -q       # backend tests (Python 3.9 or newer, pytest)
python3 tools/package.py   # out/decky-xess.zip, the layout Decky installs
```

The backend is plain Python without third-party modules (`py_modules/decky_xess/`); `main.py` is
the Decky entry point; `bin/decky-xess-run` is the launch wrapper (bash). GitHub Actions builds the frontend and the zip, runs the tests on Python 3.9
and 3.12, and runs shellcheck.

## License

BSD-3-Clause (see `LICENSE`), based on Steam Deck Homebrew's
[decky-plugin-template](https://github.com/SteamDeckHomebrew/decky-plugin-template).
