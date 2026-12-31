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

Early development; the first pre-release is
[v0.1.0](https://github.com/Mezigore/decky-xess/releases/tag/v0.1.0). Tested on one device only: an
Acer Predator Atlas 8 (Intel Arc B390, Panther Lake) on Bazzite. The aim: XeSS on the XMX units in any
game, also in games with only DLSS or FSR, never quietly on XeSS's slower DP4a path.

v0.1.1: GPU spoofing always comes with fakenvapi (without it Alone in the Dark ran at 3.9 fps); a game set
up with spoofing and without fakenvapi shows a failed Upscaler check with **Repair replacement**.

## What you need

- An Intel GPU with XMX units that xess-xmx-linux supports: Xe2 or Xe3 (Lunar Lake, Battlemage,
  Panther Lake).
- Mesa 26.1, 26.3 or 27.0 (the system's, or a Mesa build of your own, see "Drivers" below).
- Bazzite's Game Mode (`gamescope-session-plus@ogui-steam`; **Restart Game Mode** restarts that
  session) and Proton games.
- [Decky Loader](https://github.com/SteamDeckHomebrew/decky-loader) with developer mode on.

## Install

1. In Game Mode, open Decky's settings (the plug icon in Quick Access, then the gear) → **General** →
   switch on **Developer mode**.
2. **Developer** → **Install plugin from URL**, and enter
   `https://github.com/Mezigore/decky-xess/releases/download/v0.1.1/decky-xess.zip`
   (or download that zip and use **Install plugin from ZIP file**).
3. Open Quick Access → Decky → **XeSS (XMX)**.
4. Switch on **XMX for every game**. The first time it asks before downloading: xess-xmx-linux (26 MB),
   Intel's graphics compiler (35 MB) and the XeSS SDK (77 MB), each pinned by sha256. Then press
   **Restart Game Mode** when the panel asks: Steam and Game Mode restart (close your game first).
5. Start a game. Afterwards the panel's **Run** check says what really ran, e.g. "XeSS ran on XMX".

The plugin's backend runs as your user, not as root.

## Use

**Quick Access** shows the running game, or the one you played last, with one card of five checks:

| Check | Means |
|---|---|
| Driver | the Intel driver the game gets, and whether the XMX layer supports it |
| XMX | the layer is active in Game Mode |
| Proton | the game's Proton lets XeSS see the Intel GPU (Proton 11.0's DXVK hides it; the plugin offers Proton Experimental) |
| Path | how XeSS gets into the game: its own XeSS, or XeSS in place of DLSS/FSR |
| Run | what the last run really did: XeSS on XMX, a fallback (e.g. "OptiScaler used FSR 2.2, not XeSS"), or a GPU reset in the kernel log during the run |

Each check has one short reason and at most one fix button. **View checks** opens the full page:

- **Games**: every installed game with its state.
- **Game settings**: the checks with their fixes, the game's driver, and its switches:
  - **XeSS in place of DLSS/FSR**: puts OptiScaler next to the game so that the game's DLSS or FSR runs
    as XeSS on XMX (with xess-xmx-linux's DirectX 11 bridge for DirectX 11 games). Then pick DLSS or FSR
    in the game's own settings.
  - **Upscaler overlay**: one line in the corner, e.g. `DLSS -> XeSS 2.0.2 (XMX) · Quality · 1280×800 -> 1920×1200`.
- **Installed**: every part the plugin downloaded or changed, with version, size and Update / Repair /
  Remove; the default driver for every game; per game exactly which files and Steam settings the plugin
  changed, with "Remove changes for this game"; **Remove everything** at the bottom.
- **Diagnostics**: the evidence behind the checks (logs, driver lists, the last run).

Every change says when it applies: now, at the next launch, or after Game Mode restarts. Games that ship
their own XeSS need nothing per game: with XMX for every game on, they use XMX (and newer XeSS where
it is safe).

**Drivers.** Per game or as the default for every game: **System** (your distribution's Mesa),
**Stable** (xess-xmx-linux's unpatched Mesa 26.3.3) or **Mesa main** (a build of your own in your home
folder: `~/mesa-main*/share/vulkan/icd.d/intel_icd.x86_64.json`). A game's choice goes into its launch
options as `VK_DRIVER_FILES=<ICD> %command%`; a path you typed yourself is recognised and kept. On the
Atlas 8, Bazzite's Mesa 26.3.3 hung the GPU in two Unreal Engine 4.27 games (Alone in the Dark,
Ghostrunner 2) that run fine on Mesa main.

## Uninstall

Use **Installed → Remove everything** first: it switches XMX off, undoes the plugin's changes in Steam
and in game folders, and removes its downloads (games and your preferences stay). Then uninstall the
plugin in Decky. Uninstalling in Decky alone removes only the panel (see "Removing the plugin" below).

## Known limits

- Games with anti-cheat: the plugin never changes their folders (no OptiScaler); the session layer
  still applies.
- Proton 11.0's DXVK reports the Intel GPU as AMD when a `libxess` module is loaded, so XeSS would run on
  DP4a there: the plugin refuses it and offers Proton Experimental.
- Frame generation is off by default (at most 4× when switched on), and not together with OptiScaler in
  the same game.
- Tested on one device only (above).

## Tested

First device test, 2026-12-20: Acer Predator Atlas 8 (Arc B390, PCI ID 0xb082), Bazzite, the system's
Mesa 26.3.2 as the session driver and a Mesa main build (27.0-devel, `c3d4571`) as the games' own
`VK_DRIVER_FILES`; 35 W, 1920×1200, on the charger; one run per line.

- Global mode: with its check forced to fail, Game Mode started without the layer and the reason was
  recorded; with the check passing, Steam's environment had the layer. No short-session entries.
- A Plague Tale: Requiem (DLSS only) with OptiScaler 0.9.5 and OptiPatcher v0.42: the game's DLSS
  Quality ran as XeSS 2.0.2 on XMX (render 1280×800 to 1920×1200; the layer answered XeSS's
  self-test; no image errors in the screenshots): 78.4 fps (1 % low 62.4). Same render size with
  TAA: 84.5. XeSS forced to DP4a: 75.6 (XMX 3.7 % faster). The game's own settings (TAA, 85 % scale)
  under the global mode: 71.5, against 70.9–71.0 before. Switching OptiScaler off put the launch
  options back byte for byte and removed every file.
- Upscaler overlay (same day): in A Plague Tale: Requiem the line read
  `DLSS -> XeSS 2.0.2 (XMX) · Quality · 1280×800 -> 1920×1200`, in Cyberpunk 2077
  `XeSS 2.0.2.68 (XMX) · size n/a`; Cyberpunk's benchmark gave 81.0 fps with the
  line on (81.1 without).
- Cyberpunk 2077 under the global mode, nothing XeSS-related in its launch options: its XeSS
  2.0.1.41 swapped for 2.0.2.68 for the run, XeSS on XMX, built-in benchmark 81.1 fps (1 % low 66.8).
- God of War: 42.4 fps on the second run (the first, compiling shaders after the change, 39.6),
  against 42.2 before; Horizon Zero Dawn: 47.8 (42.4–43.0 before, other conditions).

DLSS-only games, 2026-12-20 (OptiScaler 0.9.5, fakenvapi 1.4.1.0 from its archive):

- A Plague Tale: Requiem with GPU spoofing (`Dxgi=true`) and without OptiPatcher: DLSS still offered,
  and the shim's trace and the layer's self-test show XeSS on XMX (OptiScaler turns spoofing off
  while XeSS starts).
- God of War (DX11, Proton 11.0): with fakenvapi the game offered DLSS and its DLSS Quality ran as
  XeSS through xess-xmx-linux's D3D11 bridge (1280×800 to 1920×1200, 48 fps against 42.2 native),
  but on DP4a: Proton 11.0's DXVK reports the Intel GPU as AMD whenever a `libxess` module is loaded.
  The plugin now detects such a Proton and refuses XeSS there instead of running it on DP4a; one tap
  (`SteamClient.Apps.SpecifyCompatTool(appId, "proton_experimental")`, read back from the game's
  `strCompatToolName`) switches the game to Proton Experimental, and the tool it had comes back when
  XeSS in place of DLSS/FSR is switched off.
- Horizon Zero Dawn (DX12, Proton 11.0): with fakenvapi alone the game never initialised DLSS; with
  `Dxgi=true` it offered DLSS and XeSS started, on DP4a for the same Proton reason.
- Both switched to Proton Experimental with the plugin's switch (same day, 22:2x UTC): XeSS on XMX
  in both (the shim's `InitExtensions` trace from `libxess.dll`, the layer's self-test answered).
  God of War, DLSS Quality as XeSS through the D3D11 bridge: 48.4 fps (1 % low 46.6; 47.9–48.1 on
  DP4a, 42.2 native), image clean. Horizon Zero Dawn with spoofing, DLSS Quality as XeSS: 47.9 fps
  (48.0 on DP4a; the benchmark is CPU-bound), palms and bushes unchanged between consecutive frames
  apart from camera motion.

2026-12-29, xess-xmx-linux 20261226, Mesa main as the default driver for every game:

- Alone in the Dark (Unreal Engine 4.27, DirectX 11) with XeSS in place of DLSS/FSR: OptiScaler loaded
  xess-xmx-linux's DirectX 11 bridge and created XeSS on XMX (the layer's self-test answered); all
  five checks passed and Quick Access showed "XeSS ran on XMX".
- Ghostrunner 2 (Unreal Engine 4.27): 46 minutes of play with no GPU reset, where Bazzite's Mesa
  26.3.3 had hung the GPU.

## What the plugin changes

The plugin saves the last run result per game. On load it updates installed launch helpers and game
configs. With global mode on, it also updates its unchanged Proton hooks and installed systemd units,
reloading unit definitions if needed without restarting anything. Read-only mode skips these updates,
setup and saving results. The plugin writes its settings, launch
option backups, manifest and run records for the current user only. Downloads are pinned by version and
sha256 and checked before use; everything it changes in Steam's folders is listed in
`~/.local/share/decky-xess/installed.json` and undone file by file (a file goes back only when it is
still the one the plugin wrote; if a replaced file changed, its backup stays too).

1. **Set up xess-xmx-linux**: release 20261226 (25,856,941 bytes, sha256 `3bf1542a…1f58ed0`) into
   `~/.local/share/decky-xess/pkg/`; its `tools/get-igc.sh` and `tools/get-xess.sh` fetch Intel's
   graphics compiler and XeSS SDK 3.0.2, checked by sha256 in those scripts. Over an older release
   it goes into a folder of its own and takes the compiler and SDK from the older one when its
   scripts are the same; after the session check passes with it, the shims, hooks and launch
   wrapper settings move to it, and the older folder goes once nothing uses it any more.
2. **Set up OptiScaler**: OptiScaler 0.9.5 (`Optiscaler_0.9.5-final.20261116.7z`, sha256
   `77e3ed76…6761662`, unpacked with the system's `7z`) and OptiPatcher v0.42 (`OptiPatcher_v0.42.asi`,
   sha256 `2a6e033a…ade75f1b`) into `~/.local/share/decky-xess/tools/`.
3. **XMX for every game**:
   - the shim `igdext64.dll` in every Proton (the original kept as `igdext64.dll.stock`) and in every
     prefix's driver store, `ControlLib.dll` in every prefix, and the package's launch hook as each
     Proton's `user_settings.py` (a `user_settings.py` of your own becomes `user_settings.user.py`);
   - `~/.config/systemd/user/gamescope-session-plus@.service.d/50-decky-xess.conf`: before each start
     of Game Mode a check (`decky-xess-global check`) writes the session's environment file
     (`~/.local/share/decky-xess/run/session.env`): the layer (`VK_ADD_LAYER_PATH`,
     `VK_LOADER_LAYERS_ENABLE=VK_LAYER_XESS_xmx`), the compiler, the vkd3d-proton extensions the
     layer needs off, and `VK_DRIVER_FILES` when you picked a driver other than the system's. When
     the driver, the layer or the GPU would not work, the file stays empty, Game Mode starts as
     without the plugin, and the panel shows the reason as an error. A default driver chosen while
     XMX is off keeps this drop-in, with only `VK_DRIVER_FILES` in the file;
   - `decky-xess-shim.path` and `.service`: put the shim back after a Proton update and into new
     prefixes.
   A game's own `VK_DRIVER_FILES` keeps working; the layer goes with that driver when the layer
   serves its Mesa version.
   The drivers offered: the system's (Bazzite's Mesa), Stable (the package's unpatched
   `lib/mesa-stock-26.3.3/`, through `~/.local/share/decky-xess/run/intel_icd.stable.x86_64.json`) and
   Mesa main (a build in the home folder, `~/mesa-main*/share/vulkan/icd.d/intel_icd.x86_64.json`). A
   game's own choice is `VK_DRIVER_FILES=<ICD> %command%` in its launch options, without the launch
   wrapper. A default driver for every game keeps a 32-bit Intel driver in the session's list (the
   build's own `intel_icd.i686.json`, else the system's), so 32-bit games don't fall back to llvmpipe.
4. **XeSS in place of DLSS or FSR** (refused with anti-cheat found, or with another OptiScaler, fakenvapi
   (also as `nvapi64.dll`) or proxy DLL in the game folder; needs XMX on): next to the game's executable
   `dxgi.dll` (OptiScaler), `OptiScaler.ini` (`Dx12Upscaler=xess`, `[Spoofing] Dxgi=false`, frame generation
   off, a log), OptiScaler's `libxess.dll` only if the game's own is missing or known to be older, and
   `plugins/OptiPatcher.asi` for games in OptiPatcher's list; `fakenvapi.dll` and `fakenvapi.ini`
   from OptiScaler's archive when the game asks NVAPI for DLSS, and always with GPU spoofing (OptiScaler
   0.9.5 answers the game's `nvapi64.dll` with it); for a game that may run DirectX 11 also
   `Dx11Upscaler=xess` and xess-xmx-linux's D3D11 bridge as `libxess_dx11.dll` (refused when the folder has a
   `libxess_dx11.dll` of its own). What a game gets comes from a short list of known games (God of War:
   fakenvapi, DX11, no spoofing) or from its executable (`NVSDK_NGX_D3D11/D3D12_Init`,
   `D3D11/D3D12CreateDevice`, `sl.interposer.dll`, `nvapi64.dll`): DirectX 12 alone when it names only
   D3D12, otherwise DX11 + DX12 (Unreal Engine 4 executables name both and run DirectX 11 by default;
   without the bridge OptiScaler upscales DirectX 11 with its FSR 2.2). Switching XeSS in place of
   DLSS/FSR off and on, or changing a setting in Game settings, brings an older injection up to this plan;
   loading the plugin never changes a game folder. GPU spoofing (`[Spoofing] Dxgi=true`) defaults to on for Horizon Zero Dawn, which
   hides DLSS without it, and off otherwise. Changing the executable, spoofing or OptiPatcher in
   Game settings reapplies the settings without changing Proton. The launch wrapper in the launch options sets
   `WINEDLLOVERRIDES=dxgi=n,b`. Example (A Plague Tale: Requiem, whose own
   options stay):
   `VK_DRIVER_FILES=<icd> intel_storage_cache_policy_wt=false VKD3D_SHADER_QUIRKS=<file> ~/.local/share/decky-xess/bin/decky-xess-run %command% -FastLaunch`.
5. **XMX for one game**: the shim in that game's Proton and prefix, the wrapper in its launch
   options with `XMX_STOCK_ICD=` next to a `VK_DRIVER_FILES=` of the game's own.

6. **Upscaler overlay** for a game: the launch wrapper in its launch options; at the game's start it
   loads MangoHud in the game (`MANGOHUD=1`) with the plugin's own config for that game
   (`~/.local/share/decky-xess/run/overlay-<appid>.conf`: `legacy_layout=0`,
   `position=bottom-right`, one `custom_text` line) and starts an updater that rewrites it while the
   game runs (MangoHud reloads a changed config file). Steam's performance overlay (mangoapp, its
   own config) is left alone. Switch the overlay off in the panel to hide it on the next launch.
   OptiScaler's log gives the two resolutions and XeSS version; the input appears only when named.
   Native XeSS reports no sizes. XMX means the layer answered the self-test, not that the game
   enabled upscaling. DP4a means compilation failed or eight seconds passed after OptiScaler created
   XeSS without a self-test answer. When OptiScaler created another upscaler the line names it, e.g.
   `DLSS -> FSR 2.2 · not XeSS · 1279×800 -> 1920×1200`. The FSR line shows the hook's swaps and the requested FG multiplier.
   Not shown when the launch options set `MANGOHUD_CONFIG` themselves.

7. **A game uninstalled since**: cleanup needs a known, available library and no game manifest.
   Forget removes only the plugin's launch edits and restores the previous compatibility tool only
   if Steam still has the one the plugin set. It keeps the record until Steam confirms. The default
   removes only recorded files. Whole-folder removal is optional and refused for links or a folder
   used by another installed game. A prefix alone never makes a game a cleanup candidate.

**Anti-cheat**: the session layer and shared Proton files still apply. If the game folder has known
anti-cheat markers or the scan cannot finish, the Proton hook skips library swaps. The plugin refuses
OptiScaler injection and FSR replacement, and the wrapper checks again at launch. The hook reuses a
clear wrapper scan only for the exact same install path in that launch. Switch those features
off before starting the game if the check fails.

**Launch checks**: for per-game XMX, injection and frame generation the wrapper refuses to start
when it finds XMX unavailable (session layer off when needed, layer or compiler missing, Proton's
own `igdext64.dll` back after an update, DXVK hiding the Intel GPU, OptiScaler's files gone).
Native XeSS in global mode needs no wrapper: the panel says it is unverified until a run. The plugin
reports failures every time and success on the first run after a change. The XMX self-test can pass
when a game loads XeSS without upscaling with it. With XeSS in place of DLSS/FSR, OptiScaler's log of
the run tells which upscaler it created: anything other than XeSS is a failure, named with its reason
when the log shows one (e.g. "OptiScaler used FSR 2.2, not XeSS (DirectX 11 without the bridge)"),
shown as a failed Run check with its fix in Quick Access.

**Switching off**: switch off injection and frame generation before removing their last XMX source.
The panel restores the original launch options when they are unchanged, otherwise it takes out only
its own words. Restart Game Mode to apply a global change.

**Removing the plugin**: close games and restore Steam settings through the panel before uninstalling
in Decky. Decky uninstall removes the panel only. Launch options, Proton choices, game DLLs, Proton and
prefix changes, the session drop-in and watcher, and `~/.local/share/decky-xess/` (settings, records,
wrapper, CLI, downloads, package and tools) can all persist. Keep the wrapper until Steam no longer
refers to it. Reinstall the panel for the full undo, including game files.

Without the panel, the installed helper can list games to check and turn off global mode:

```sh
~/.local/share/decky-xess/bin/decky-xess-global status --games
~/.local/share/decky-xess/bin/decky-xess-global off
```

`status --games` lists saved Steam entries and labels plugin records that still need checking. Steam's
saved file can lag the client. In each game's Properties → General → Launch Options, check for the
`decky-xess-run` path and any `XMX_STOCK_ICD=` added by the plugin. Keep the game's other options.
`off` cannot edit Steam settings or undo OptiScaler. Games still set to use global XMX for injection
or frame generation can refuse to start after the restart. Restore those through the panel first.

Defaults: frame generation at most 4× (the game's own choice unless set); global mode requests newer XeSS
(`XESS=latest`) automatically for a known older version than 2.0.2.68 with no anti-cheat found. Outside
global mode, Game settings saves the preference for per-game XMX. The session keeps the system's driver unless
you pick another.

## What the panel reads

- Steam's libraries (`steamapps/libraryfolders.vdf`, `appmanifest_*.acf`), the game folder, its
  Proton prefix (`compatdata/<appid>`) and the selected Proton, or the Proton that ran it last
  (`config_info`) when Steam gives no selection.
- The driver: `VK_DRIVER_FILES`, `VK_ICD_FILENAMES` or `XMX_STOCK_ICD` before `%command%` in the
  game's launch options, else the same variables in Steam's environment, else the system's
  `/usr/share/vulkan/icd.d/intel_icd.x86_64.json`. The Mesa version comes from the strings of the
  library that ICD names; the GPU's PCI ID from `/sys/class/drm/card*/device/device`.
- Support: xess-xmx-linux releases 20261219 and 20261226 have layer tables for Mesa 26.1, 26.3 and
  27.0 and serve the GPU IDs in their `layer/gpu-ids.txt` (read from the installed package).
- Library versions come from each DLL's version resource (`VS_FIXEDFILEINFO`).
- After a run: `drive_c/igdext_kernels/anv_canary` and `compile_failed.txt` in the prefix,
  `~/.cache/xess-xmx/hook-<appid>.log`, and xess-xmx-linux's `xess-xmx: xmx-stock:` lines in the
  journal. The last result for each game is saved in `~/.local/share/decky-xess/runs/<appid>.result.json`
  unless read-only mode is on, including for games without a launch wrapper.

## Third-party software

Nothing third-party is bundled. xess-xmx-linux (MIT), OptiScaler (GPL-3.0) and OptiPatcher (MIT)
are downloaded at run time from their GitHub releases, pinned by version and sha256
(`py_modules/decky_xess/package.py`, `optiscaler.py`); xess-xmx-linux's own scripts then download
Intel's graphics compiler and the XeSS SDK from Intel's GitHub releases, pinned by sha256 in those
scripts. The launch hook the plugin writes into a Proton (`user_settings.py`) checks for anti-cheat
before running the package's `tools/proton-hook.py`, then loads `user_settings.user.py` if present.

## Development

```sh
pnpm install
pnpm build                 # dist/index.js
python3 -m pytest -q       # backend tests (Python 3.9 or newer, pytest)
python3 tools/package.py   # out/decky-xess.zip, the layout Decky installs
```

`tools/steam-js.py` and `tools/panel-flow.py` drive Steam's JavaScript context and the plugin over
SSH for device tests (they use Steam's CEF remote debugging, which Decky Loader turns on).

Off-device preview (`tools/preview/`, adapted from decky-atlas8's): after `pnpm build`, install
`react@19.1.1 react-dom@19.1.1 esbuild playwright-core` in a separate folder (not this project) and
run `PREVIEW_DEPS=<absolute-folder> pnpm preview` (Node 22 or newer). Chromium imports the built
`dist/index.js` directly, with frozen JSX, stand-ins for Steam's controls (their measured CSS),
Steam's running game and lifetime notifications, and Decky's loader answering every backend method
from `tools/preview/fixtures.json`. It writes `out/preview/qam-s1.png` … `qam-s11.png` (300 CSS px
wide, full panel height, scale 2.0812) and `page-{settings,diagnostics,games}-923x{519,577}.png`
(Steam's picture at 1920×1080 and 1920×1200), plus `page-games-filling-*.png` with only three game cards
answered, and fails on horizontal overflow, controls cut off or
out of reach under Steam's header and footer, console errors, a backend method without an answer,
listeners left after dismount, or a panel that does not follow a game start after a manual choice
(S10). Optional: `CHROME=<Chromium binary>` (default: playwright-core's own) and
`PREVIEW_ONLY=s2,s10,page`. The scenarios are in `tools/preview/scenarios.ts`; the backend answers
come from the plugin's own Python code on a made-up Steam folder:
`python3 tools/preview/fixtures.py` writes them again (with pytest installed: it uses the test helpers
in `tests/`).

The backend is plain Python without third-party modules (`py_modules/decky_xess/`); `main.py` is
the Decky entry point; `bin/decky-xess-run` is the launch wrapper (bash). GitHub Actions builds the frontend and the zip, runs the tests on Python 3.9
and 3.12, and runs shellcheck.

## License

BSD-3-Clause (see `LICENSE`), based on Steam Deck Homebrew's
[decky-plugin-template](https://github.com/SteamDeckHomebrew/decky-plugin-template).
