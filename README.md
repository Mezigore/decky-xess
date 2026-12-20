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

Early development; nothing here is released yet.

- **M1, the read-only panel** (done): for the running game, or one picked from the installed games,
  it shows the Vulkan driver the game loads and its Mesa version, whether xess-xmx-linux's layer can
  run XeSS on the XMX units with it (and why not), the game's XeSS, DLSS and FSR libraries with their
  versions, anti-cheat found in the game folder, the xess-xmx-linux install and the result of the
  game's last run. It changes nothing.
- M2, XeSS on XMX per game (next): set up the pinned xess-xmx-linux release and switch the layer on
  for one game.
- Later: XeSS in place of DLSS or FSR through OptiScaler.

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
those scripts.

## Development

```sh
pnpm install
pnpm build                 # dist/index.js
python3 -m pytest -q       # backend tests (Python 3.9 or newer, pytest)
python3 tools/package.py   # out/decky-xess.zip, the layout Decky installs
```

The backend is plain Python without third-party modules (`py_modules/decky_xess/`); `main.py` is
the Decky entry point. GitHub Actions builds the frontend and the zip, runs the tests on Python 3.9
and 3.12, and runs shellcheck.

## License

BSD-3-Clause (see `LICENSE`), based on Steam Deck Homebrew's
[decky-plugin-template](https://github.com/SteamDeckHomebrew/decky-plugin-template).
