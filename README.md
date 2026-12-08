# dreamSort Mod Manager

<img src="./icon.png" alt="Definitely-not-Yoohyeon from Dreamcatcher" width="40%"/>

## A mod manager designed to simplify modding Monster Hunter Generations Ultimate (MHGU) on Ryujinx, Eden (portable & installed), and morerokk's Recompilation.

> Developed by [Handburger](https://github.com/RTHKKona)
>
> Presented by definitely not Yoohyeon


> Contributors:
> - Janthor: GameBanana Updater and Downloader integrator
> - jSQrD (jSQrD-dev): Linux Instructions and Support
> - qishiqi: Previous Application Logo Artist

## Repository Layout

| Path | Contents |
| --- | --- |
| `dreamsort/` | Application package: `analyzers/` (Ryujinx + Recomp), `eden.py` overriding Eden's differences, `storage/`, `helpers/`, `ui/`, `workers/`. |
| `dreamSort.py` | Entry point. `python dreamSort.py` (or `python -m dreamsort`). |

```bash
pip install -r requirements.txt
python dreamSort.py
```

Key Features:

* GameBanana catalog opens with all mods, category filtering, date, name and file-size sorting, pages, and a clickable mod title. Images load progressively and sensitive images are obscured by default. HTML descriptions render with scripts and remote resources stripped.
* Dark Qt (PySide6) UI that paints on first show and stays smooth on large mod folders.
* Drag-drop folders and 7z/zip/rar. Conflicts resolve by load order, committed by a backup swap that rolls back on failure; leftover staging is swept next scan.
* Every install is screened for `.bat`/`.cmd`/`.ps1` first, the warning names what it found, and nothing unpacks until you tick the box. Executables are refused except a Recomp module's `.dll`/`.so`.
* Scans, installs and staging cleanup run on workers, so the window stays usable, and the progress bar counts archive entries and copied files instead of jumping to 100%.
* **Refresh** drops the cached rules, manifests and folder sizes and re-reads the current mode from disk.
* Trimmed mods are caught before they land: arcBarber's partial `.arc` files need the Partial Arc Support Forge plugin (`morerokk/partial-archives`) on Switch and emulators, so the install is flagged and the mod keeps that requirement until the plugin is enabled. The Recomp merges partial arcs itself, so it never asks for the plugin.
* Three modes — Ryujinx, Eden and morerokk's Recomp — each remembering its own mod folder.
* Eden works installed or portable, parks disabled entries as folders, offers to switch `enable_cheats_by_default` back on, and can launch Eden.
* Warns when Ryujinx is still running at Apply.
* Link mods to their GameBanana page and install the offered update from the row menu.
* Update checks show progress after a scan. The updates window offers per-mod actions and **Update all**, with file selection per mod. It excludes unknown versions and prefers GameBanana when both sources offer an update for the same mod. Replacement requires confirmation unless **Always replace old version** is enabled; content selection and rollback still apply. Conflicting files abort without replacing the installed mod.
* Manually installed mods are checked too when their manifest carries a GameBanana page. An unknown version reads as unknown instead of an invented number.
* **Download from GameBanana** searches all MHGU categories with per-file and per-folder selection, installs through the same checks and rollback, generates a manifest from the page when one is missing, and takes `drmsrt:` 1-click links. Picking several files of one mod queues them as a single batch, keeps each file's own name in the queue, and merges every archive into one mod folder instead of asking to overwrite it once per file. `.rar` needs 7-Zip or unrar.
* A page carrying `<&*hotdog^>` is the author marking it unfinished. The GameBanana text and the description are both checked, the download is refused as still under construction, and the marker is stripped from the details sheet and from a generated manifest, so it is never shown to you.
* The downloads drawer opens when a new download is queued; closing it keeps it closed until another download is added.
* Cheats install from a checkbox into Ryujinx and Eden. Ryujinx state is per entry: one tick per `[Name]` block, written as `<build id>-<name> Cheat` in `enabled.txt`.
* Recomp cheats are `.txt` packs in `<recomp folder>/cheats`, disabled by a `_` prefix. **Import Cheat** checks the headers before saving.
* The game version is checked, because mods and cheats target MHGU `1.4.0` and a `1.0.0` install ignores both. **Help → Check MHGU Version** shows what was read and where from.
* Mods that only ship on GitHub Releases are linked by repo and get the same update badge and install path. Checks are one per repo per 24h anonymously; **File → GitHub token** lifts that.
* Launch the game from dreamSort: Ryujinx with your game file, the recomp executable, or Eden.
* Known modpacks are flagged by packaging (component set, HUD `layout_cfg`, zip comment) rather than by name; the banner asks again on Apply and Launch.
* Dependencies resolve by manifest id, folder name or the forge `.nro`, with `>=`-style constraints; an installed mod whose manifest is missing still counts.
* Forge itself ships no manifest, so a folder carrying `exefs/subsdk9` and `romfs/nativeNX/forge/` is recognized as Forge: the version is read from the loader binary, then the release folder name, then a linked GitHub tag, and shown in the details sheet instead of an error.
* Renames mods to align with your sorting, sorts by importance and conflicts, and clears all mods and cheats from the UI.
* Ctrl-click for multi-select, then right-click for bulk Enable / Disable / Delete.
* Outlines: green wins the conflict, red loses, light blue loaded, teal engine module (Recomp only), yellow selected, grey disabled.
* Ticks, drags and cheat switches only change intent; **Apply Changes** writes to disk and turns orange while something is unapplied.
* Layout profiles save order and enabled states; **Mod sets** remember installed files by md5.
* List View and Tree View, an in-app cheat editor, and right-click delete.
* Forge plugins (`.nro`) read the same manifest a romFS mod does. One details sheet covers plugins, romFS, Ryujinx/Eden mods and engine modules.
* Engine modules are `engine_modules/<name>/` and load only when `enabled.txt` lists the folder; Apply writes that list and never enables one for you.
* Paths show `[Username]` instead of your name, and typing it back still resolves to the real folder.
* The icon is an edited image of definitely-not-Yoohyeon from Dreamcatcher. :)

### Modes and Folder Layouts

| Mode | Where mods live | How a disabled entry is stored |
| --- | --- | --- |
| Ryujinx | `Ryujinx/mods/contents/<title-id>` (or a bare `mods/contents`) | `~` prefix on the folder name; cheats are individual `<build id>-<name> Cheat` lines in `<title-id>/cheats/enabled.txt` |
| Eden, installed | `AppData/Roaming/eden/load/0100770008DD8000` | folder moved into `disabled_mods/` or `disabled_cheats/` |
| Eden, portable | `<eden folder>/user/load/0100770008DD8000` | same as Eden installed |
| Morerokk's Recomp | `<recomp folder>/mods` | `load_order.txt`; cheats are `.txt` files one level up in `<recomp folder>/cheats`, disabled by a `_` prefix on the file name |

Eden mods get a `NN_` prefix to match load order (stripped for display). Eden folders aren't touched until Apply, and Apply parks rather than deletes.

### Downloads

[from GitHub Releases (Windows, Linux, macOS)](https://github.com/RTHKKona/dreamSort/releases)

[from GitHub Actions (Windows, Linux, macOS)](https://github.com/RTHKKona/dreamSort/actions/workflows/build.yml)

[from Gamebanana (Windows Only)](https://gamebanana.com/tools/20124)

Builds: Windows x64, Linux x64, macOS Intel (Apple Silicon runs it under Rosetta).

### In-app updater

Frozen builds update themselves: **Help → Check for Updates…**, plus a quiet background check once per 24 hours. The updater only follows stable `vX.Y.Z` releases; automatic builds from `main` are published as prereleases and are never offered. The platform asset is downloaded into `update_cache/`, its SHA-256 is verified against the release (the GitHub asset digest, falling back to `SHA256SUMS.txt`), and a build with no published checksum or a mismatched hash is refused. After verification, a restart swaps the running binary in place (a detached helper on Windows and macOS, an in-place `execv` on Linux); installs whose folder is not writable fall back to opening the release page. Preferences live under the `app_update` key in `config.json`.

Payloads go through a backend chain: **BITS** on Windows (a foreground OS job, so a download keeps going if dreamSort closes and is re-attached to by name on the next attempt), **curl** on Linux and macOS with `-C -` range resume, and the stdlib stream as a last resort. A backend that is missing, blocked by policy, or not installed is skipped instead of failing the update. A `.part` file is only continued when `update_cache/transfers.json` still records the same release and checksum, so a stale or foreign partial can never be assembled into a build. `app_update.backend` accepts `auto`, `bits`, `curl`, or `urllib` to pick a starting point (the fallbacks behind it stay), and `DREAMSORT_UPDATE_BACKEND` overrides it for a single run. `DREAMSORT_UPDATE_ROOT` relocates all of it — cache, ledger, and the BITS job name — so a test run or a portable copy can never collide with an installed build.

### Troubleshooting

Every run writes `dreamsort.log` next to the executable: version, OS build, admin state, executable path, environment variables that change Qt's behaviour, Qt platform/style/plugin path, per-screen geometry and DPI, startup stage timings, request and download activity, and full tracebacks. **Help → Open dreamsort.log** opens it.

A new launch deletes the previous log, so the file never grows across sessions; within one session it rotates at 2 MB and keeps two backups. If the previous session died without shutting down (crash, kill, power loss), its log is kept as `dreamsort.previous.log` — that is the file to attach to a bug report when the app closes or refuses to open.

Logging is on by default. **File → Enable File Logging** toggles it, or set `"logging_enabled": false` in `config.json`.

---

### For Compiling

Everything comes from pip; there is no Qt SDK to install.

#### Step 1: System Packages (Linux only)

Qt's xcb plugin links the whole xcb utility set, which minimal images leave out.

##### For Ubuntu/Debian

```bash
apt-get install libegl1 libgl1 libglib2.0-0 libdbus-1-3 libfontconfig1 libxkbcommon-x11-0 \
  libxcb1 libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0 \
  libxcb-render-util0 libxcb-shape0 libxcb-shm0 libxcb-sync1 libxcb-xfixes0 \
  libxcb-xinerama0 libxcb-xkb1
```

##### For Fedora

```bash
dnf install mesa-libEGL libxkbcommon-x11 glib2 fontconfig
```

##### For Arch

```bash
pacman -S mesa xcb-util-cursor
```

#### Step 2: Virtual Environment

```bash
python3 -m venv venv --system-site-packages
source venv_name/bin/activate
```

#### Step 3: Install Python Libraries

```bash
pip install -r requirements.txt pyinstaller
# or
uv pip install -r requirements.txt pyinstaller
```

#### Step 4: Compile the Binary

`dreamSort.py` is the entry point; the application itself lives in `dreamsort/`. The result is a standalone executable in `dist/`.

```Bash
pyinstaller --onefile --windowed --noconfirm --icon="icon.ico" --add-data="icon.ico:." --add-data="icon.png:." dreamSort.py
```

For Windows Python Pyinstaller compilation

```powershell
pyinstaller --onefile --windowed --noconfirm --icon="icon.ico" --add-data="icon.ico;." --add-data="icon.png;." dreamSort.py
```

Frozen builds include certifi's CA certificates alongside the system trust store; if `SSL_CERT_FILE` or `SSL_CERT_DIR` is set, that OpenSSL configuration is used instead.

`--onefile` unpacks the Qt libraries to a temp folder on every launch, which costs a second or two. Build with `--onedir` if startup latency matters more than shipping a single file.

#### Running from source

```bash
python dreamSort.py
# or
python -m dreamsort
# repair a stale drmsrt: handler (also runs without Qt loaded)
python -m dreamsort --register-protocol
```

---

### More Info

#### Adding Manifest Data

A manifest sits at the romfs folder's depth (`/modName/manifest.txt` beside `/modName/romfs/...`). A plugin picks up the manifest at or above its `.nro`. Start from `manifest_blank.txt` or `manifest_blank.json` (every key present, nothing to comment out), or read the annotated `manifest_template.txt` / `manifest_template.json` for the target-scope examples.

```
manifest_version=3
id=author/mod-name
version=1.0.0
name=My Mod
authors=Author
description=lorem ipsum
GameBanana Page=link.com
requires=author/library>=1.3
conflicts=author/other-mod
load_after=
load_before=
```

* `id` is the canonical lowercase `author/mod-name` and must not change between versions; capitals are lowercased on read.
* JSON manifests may contain `//` and `/* */` comments; they are stripped before parsing, so `manifest_template.json` can be copied as-is.
* `requires` / `conflicts` take an `id` plus a constraint (`>=`, `>`, `<=`, `<`, `==`, `!=`, `*`). A bare version is a floor; an unknown installed version only warns.
* A missing or mismatched requirement blocks **Apply Changes**. That dialog offers **Run Anyway**, which applies the load order with the requirement unmet so you can see the result. Conflicts, dependency cycles and group-exclusivity errors still block outright.
* A requirement can be scoped to one content family. There are two: `game` covers CFW Switch, Ryujinx and Eden (they read the same trees), and `recomp` is Morerokk's port. JSON uses `{"version": ">=2.0", "targets": ["game"]}`; text manifests use `fexty12573/forge>=2.0@game` (separate several targets with `+`). An entry without `targets` applies everywhere. Common names such as `switch`, `ryujinx` and `eden` normalize to `game`; an unrecognized target fails closed and keeps the requirement visible.
* Recomp provides Forge and partial-arc loading itself, so `fexty12573/forge` is dropped from `requires` and `conflicts` there at any version — the details sheet says *provided by the Recomp* instead of asking for an install — while `morerokk/partial-archives` still resolves as present when unversioned. On CFW, Ryujinx and Eden the requirement stands and is checked against the installed loader.
* `load_after` / `load_before` only order two enabled mods; they are not requirements.

Formats: `manifest.json`, `manifest.txt`, `mod.txt`, `info.txt`, `mod.json`, `info.json`, `plugin.json`.

Manifest versions:

| `manifest_version` | Meaning |
| --- | --- |
| 3 | Current. Adds per-requirement `targets` (`game` / `recomp`); new manifests should write this. |
| 2 | Legacy flat layout; read unchanged. |
| 1 | Original layout; read unchanged. |

A missing number is read as version 1. Versions 1 and 2 keep working exactly as before; object-form requirements in a v1/v2 file are still parsed, with a warning that they are a v3 feature. A number above 3 warns but still parses every field it shares, so newer files do not disappear.

The old three-key text manifest still works and only feeds the details panel:

```
mod_name="My Mod"
version="v3.0"
author(s)="Handburger"
```

Key spelling is forgiving (`mod_name`/`name`, `author(s)`/`authors`, `GameBanana Page`/`gamebanana_link`); quotes are optional and a UTF-8 BOM is ignored. A generic `.json` counts only when it has `manifest_version` or `id`.

#### Tech Stack

* Coding Language - Python
* Front-end UI - PySide6 (Qt 6)
* Background work - QThread workers (scan, install, apply)
* Executable Packaging - PyInstaller
* CI/CD - GitHub Actions
* Hotel? Trivago
* Ryze? qeqeq
* Tung Tung Tung Sahur

#### External Sources

* Used AI to help move the slow customtkinter UI to PySide6, and for advice on splitting the old single-file Python into something maintainable.
* https://www.instagram.com/p/DeTSAIAgeWT/?img_index=6 for the Yoohyeon source image
* https://cdn11.bigcommerce.com/s-sqin45el/images/stencil/original/products/7972/175812/20240615_150029_025__90588.1718743213.jpg?c=2 for the Yukumo hat source image

### Contribution

Feel free to fork the repo and open a pull request with a clear description of the improvements.
