# dreamSort Mod Manager
<img width="2000" height="1125" alt="dreamSort8 1 1" src="https://github.com/user-attachments/assets/9fbce915-ae85-44cc-b91d-8e3f9ebd5789" />

<img src="./icon.png" alt="Definitely-not-Yoohyeon from Dreamcatcher" width="180"/>

A mod manager for **Monster Hunter Generations Ultimate** on Ryujinx, Eden (installed or portable), and morerokk's Recompilation.

Pick a mode → point it at the mod folder → **Scan** → tick and reorder → **Apply Changes**.

## Install

```bash
pip install -r requirements.txt
python dreamSort.py        # or: python -m dreamsort
```

Prebuilt binaries:

- [GitHub Releases](https://github.com/RTHKKona/dreamSort/releases) — Windows, Linux
- [GitHub Actions builds](https://github.com/RTHKKona/dreamSort/actions/workflows/build.yml) — Windows, Linux
- [GameBanana](https://gamebanana.com/tools/20124) — Windows only

Builds: Windows (`.exe`) and Linux (`.AppImage`), each for x86_64 and ARM64. The ARM64 AppImage needs glibc 2.39 (Ubuntu 24.04 or newer).

## macOS (unsupported)

dreamSort no longer ships macOS builds or CI. If you want to try it on a Mac, run it from source:

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python dreamSort.py
```

Set the mode folders manually: auto-find, emulator launching and the in-app updater target Windows/Linux setups. No `.app` bundle or macOS support is provided.

## Modes

| Mode | Mod folder |
| --- | --- |
| Ryujinx | `Ryujinx/mods/contents/<title-id>` |
| Eden, installed | `%APPDATA%/eden/load/<title-id>` |
| Eden, portable | `<eden>/user/load/<title-id>` |
| Morerokk's Recomp | `<recomp>/mods` |

Each mode keeps its own folder and settings. How a disabled entry is parked in each mode: [FEATURES.md](./FEATURES.md#modes-and-folder-layouts).

## Documentation

| Doc | Contents |
| --- | --- |
| [TUTORIAL.md](./TUTORIAL.md) | First-run walkthrough and quick fixes |
| [FEATURES.md](./FEATURES.md) | Full feature list, updater, theme system, tech stack |
| [THEMES.md](./THEMES.md) | Custom theme JSON format, colours, fonts and background images |
| [BUILDING.md](./BUILDING.md) | Build from source, PyInstaller flags |
| [MANIFEST.md](./MANIFEST.md) | Manifest format for mod authors |
| [TRANSLATING.md](./TRANSLATING.md) | JSON locale files and contributor translation guide |

## Logs

Every run writes `dreamsort.log` next to the executable — version, OS, Qt paths, startup timings, request activity, full tracebacks. **Help → Open dreamsort.log** opens it. It rotates at 2 MB within a session and keeps two backups. A session that dies without shutting down keeps its log as `dreamsort.previous.log`; that is the file to attach to a bug report. Logging is on by default — **File → Enable File Logging** toggles it, or set `"logging_enabled": false` in `config.json`.

## Credits

Developed by [Handburger](https://github.com/RTHKKona), presented by definitely not Yoohyeon.

- Janthor — GameBanana updater and downloader
- pauloaires — Portuguese (Brazil) translation improvements
- jSQrD (jSQrD-dev) — Linux instructions and support
- qishiqi — previous application logo
- Scrimas — [MHGU Definitive Edition](https://github.com/Scrimas/MHGU-Definitive-Edition); the single-file self-update flow (raw executable replacement, SHA-256 verification and restart) is adapted from its installer under GPL-3.0-or-later ([LICENSE-DE.txt](./LICENSE-DE.txt))
- Lucide Icons — [Lucide](https://lucide.dev); UI icon set under the ISC License, with Feather-derived icons under the MIT License ([LICENSE-lucide.txt](./dreamsort/assets/icons/LICENSE-lucide.txt))
- Everyone who helped with reporting bugs

## Contributing

Fork the repo and open a pull request with a clear description of the changes.

Translations are plain JSON and welcome from contributors — see [TRANSLATING.md](./TRANSLATING.md).

## License

dreamSort is distributed under [CC BY-NC-ND 4.0](./LICENSE).

The self-update approach in `dreamsort/app_update/` is adapted from [MHGU Definitive Edition](https://github.com/Scrimas/MHGU-Definitive-Edition) by Scrimas and contributors, licensed under GPL-3.0-or-later. That license is included verbatim in [LICENSE-DE.txt](./LICENSE-DE.txt).
