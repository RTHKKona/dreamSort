# dreamSort — Features

The full feature list. For the short intro see [README.md](./README.md); for a walkthrough see [TUTORIAL.md](./TUTORIAL.md).

## Key Features

* **Download** opens one shelf for GameBanana mods and GitHub releases. The source switch swaps between them, and the layout switch keeps the original table (`List`) or uses 2- or 3-column cards with preview, title and version. The right rail holds a bigger image (game artwork, rotating every 10 s when a mod has several screenshots), the title bar, a minimisable description and the file/asset picker. Images load progressively and sensitive images are obscured by default. HTML descriptions render with scripts and remote resources stripped.
* GameBanana keeps all MHGU categories, category filtering, date/name/size sorting and pages; the pager sits centred under the results.
* The **Mod Sites** button (hover: **GameBanana, GitHub**) opens the **Mods** side, which also lists mods from the [MHGU mod list](https://huss3a.github.io/mhgu-mod-registry/) kept in their authors' own GitHub repos and marked **GitHub**. The source box shows both sites or just one, and a mod that is on both shows once, under its GameBanana page. Files are checked against the list's SHA-256 before they install, and updates use the normal GitHub release check. If one site cannot be reached, the other still works. In Recomp mode it also has the list's engine modules, under the **Engine Modules** category; they install into `engine_modules/` (ZIP only) with the same update check. The **Tools** side is GameBanana only.
* GitHub sources are built in for MHGU Definitive Edition, Forge, dreamSort and MHGU Custom Quest Generator, and **Add repository…** links any other repo. Release assets are classified: installable archives install through the same checks and rollback as GameBanana (and are linked for GitHub update checks), installers are only saved to `downloads/`, installer update bundles and icon packs stay muted, metadata is hidden.
* Forge is installable from its GitHub releases on every mode. Installing it into a Recomp mods folder warns first — the Recomp links its own Forge build, and the Switch loader can break every mod — and installs only if you confirm; some niche mods need standalone Forge on Recomp.
* dreamSort releases offer a **Portable folder** archive first on each platform — `.7z` (Windows/Linux) — built from the release file on download with the app at the archive root next to empty `downloads/` and `update_cache/` folders; the raw release file stays as the second option. Every GitHub download is verified against the asset's SHA-256 digest.
* The GitHub asset picker for updates matches the installed asset's family (version numbers stripped), so a release with an icons pack or installer-only bundle never offers those as the update.
* Custom themes live in a `themes/` folder next to the executable: the stock palette ships as `dreamSort_darkTheme.json`, and you can drop in another JSON theme (or a folder with `theme.json` and a background image) to override colours, fonts (family, monospace family, base size, bold) and a background image with cover/contain/stretch/tile/center fit, opacity and veil. **View → Theme** lists them, saves the active choice and reloads without restarting; see [THEMES.md](./THEMES.md).
* Dark Qt (PySide6) UI that paints on first show and stays smooth on large mod folders.
* Drag-drop folders and 7z/zip/rar. Conflicts resolve by load order, committed by a backup swap that rolls back on failure; leftover staging is swept next scan.
* Every install is screened for `.bat`/`.cmd`/`.ps1` first, the warning names what it found, and nothing unpacks until you tick the box. Executables are refused except a Recomp module's `.dll`/`.so`.
* Scans, installs and staging cleanup run on workers, so the window stays usable, and the progress bar counts archive entries and copied files instead of jumping to 100%.
* **Refresh** drops the cached rules, manifests and folder sizes and re-reads the current mode from disk.
* Trimmed mods are caught before they land: arcBarber's partial `.arc` files need the Partial Arc Support Forge plugin (`morerokk/partial-arc-support`) on Switch and emulators, so the install is flagged and the mod keeps that requirement until the plugin is enabled. The same plugin under its older `morerokk/partial-archives` or `arcbarber/partial-arc-support` id counts too, and so does an install whose folder still carries the renamed *Partial Arc Support (EMULATORS) - Partial Archives* name with no readable manifest. The Recomp merges partial arcs itself, so it never asks for the plugin.
* Three modes — Ryujinx, Eden and morerokk's Recomp — each remembering its own mod folder.
* Eden works installed or portable, parks disabled entries as folders, offers to switch `enable_cheats_by_default` back on, and can launch Eden.
* Warns when Ryujinx is still running at Apply.
* Link mods to their GameBanana page and install the offered update from the row menu.
* Update checks show progress after a scan. The updates window offers per-mod actions and **Update all**, with file selection per mod. It excludes unknown versions and prefers GameBanana when both sources offer an update for the same mod. Replacement requires confirmation unless **Always replace old version** is enabled; content selection and rollback still apply. Conflicting files abort without replacing the installed mod. A page that ships several separate parts (base, DLC, compat patches) tracks each part by its own upload: only the part whose file was replaced gets its successor offered, a hotfix bump (`v1.4` to `v1.4.1`) keeps sibling parts on the same line installable, and tags that cannot be ordered (`alpha`, `r17`) hide nothing.
* Manually installed mods are checked too when their manifest carries a GameBanana page. An unknown version reads as unknown instead of an invented number.
* **Download from GameBanana** searches all MHGU categories with per-file and per-folder selection, installs through the same checks and rollback, generates a manifest from the page when one is missing, and takes `drmsrt:` 1-click links. Picking several files of one mod queues them as a single batch, keeps each file's own name in the queue, and installs each file that carries its own manifest as its own mod folder; parts sharing one manifest, or carrying none, fold into the first one instead, so nothing is overwritten once per file. `.rar` needs 7-Zip or unrar.
* A page carrying `<&*hotdog^>` is the author marking it unfinished. The GameBanana text and the description are both checked, the download is refused as still under construction, and the marker is stripped from the details sheet and from a generated manifest, so it is never shown to you.
* The downloads drawer opens when a new download is queued; closing it keeps it closed until another download is added.
* Cheats install from a checkbox into Ryujinx and Eden. Ryujinx state is per entry: one tick per `[Name]` block, written as `<build id>-<name> Cheat` in `enabled.txt`.
* Recomp cheats are `.txt` packs in `<recomp folder>/cheats`, disabled by a `_` prefix. **Import Cheat** checks the headers before saving.
* The game version is checked, because mods and cheats target MHGU `1.4.0` and a `1.0.0` install ignores both. **Help → Check MHGU Version** shows what was read and where from.
* Mods that only ship on GitHub Releases are linked by repo and get the same update badge and install path. Manifests that declare a `github_url` and a version are also checked, so a newer release is offered even without an explicit link. Checks are one per repo per 24h anonymously; **File → GitHub token** lifts that.
* Launch the game from dreamSort: Ryujinx with your game file, the recomp executable, or Eden.
* Known modpacks are flagged by packaging (component set, HUD `layout_cfg`, zip comment) rather than by name; the banner asks again on Apply and Launch.
* Dependencies resolve by manifest id, folder name or the forge `.nro`, with `>=`-style constraints; an installed mod whose manifest is missing still counts.
* Forge itself ships no manifest, so a folder carrying `exefs/subsdk9` and `romfs/nativeNX/forge/` is recognized as Forge: the version is read from the loader binary, then the release folder name, then a linked GitHub tag, and shown in the details sheet instead of an error.
* Preset folders sort mods and plugins into load-priority categories: Frameworks/Libraries (Forge, KatLib, Purple-lib and 0-mhgu-sdk first), then UI and QoL, Gameplay with nested Quests, Weapons and Monsters, Follower, Textures, Skins, Music and Bugfixes. Known MHGU mods land automatically, v4 manifests can declare their own `category`, unclassified mods stay at the top, and **Update Folders from GameBanana** refreshes categories from linked pages.
* Manifest v4 adds an optional preset `category` and mod-level `targets` (`game` / `recomp`), shown in details with a non-blocking warning when a mod targets another mode; manifests can also declare a GitHub link alongside GameBanana, shown as a clickable link in details. v1–v3 manifests keep parsing unchanged.
* Renames mods to align with your sorting, sorts by importance and conflicts, and clears all mods and cheats from the UI.
* Ctrl-click for multi-select, then right-click for bulk Enable / Disable / Delete.
* Outlines: green wins the conflict, red loses, light blue loaded, teal engine module (Recomp only), yellow selected, grey disabled.
* Ticks, drags and cheat switches only change intent; **Apply Changes** writes to disk and turns orange while something is unapplied.
* Layout profiles save order and enabled states; **Mod sets** remember installed files by md5. Applying a set queues its missing downloads per page, each entry as its own upload (or that part's replacement upload) in one batch, so several parts of one page install as separate folders instead of the page's first file repeated.
* List View and Tree View, an in-app cheat editor, and right-click delete.
* Forge plugins (`.nro`) read the same manifest a romFS mod does. One details sheet covers plugins, romFS, Ryujinx/Eden mods and engine modules.
* JSON manifests may carry `//` and `/* */` comments, and a missing comma between members is inserted and logged with its line. Every other JSON mistake still rejects the file.
* Engine modules are `engine_modules/<name>/` and load only when `enabled.txt` lists the folder; Apply writes that list and never enables one for you.
* Paths show `[Username]` instead of your name, and typing it back still resolves to the real folder.
* The icon is an edited image of definitely-not-Yoohyeon from Dreamcatcher. :)

## Modes and Folder Layouts

| Mode | Where mods live | How a disabled entry is stored |
| --- | --- | --- |
| Ryujinx | `Ryujinx/mods/contents/<title-id>` (or a bare `mods/contents`) | `~` prefix on the folder name; cheats are individual `<build id>-<name> Cheat` lines in `<title-id>/cheats/enabled.txt` |
| Eden, installed | `AppData/Roaming/eden/load/0100770008DD8000` | folder moved into `disabled_mods/` or `disabled_cheats/` |
| Eden, portable | `<eden folder>/user/load/0100770008DD8000` | same as Eden installed |
| Morerokk's Recomp | `<recomp folder>/mods` | `load_order.txt`; cheats are `.txt` files one level up in `<recomp folder>/cheats`, disabled by a `_` prefix on the file name |

Eden mods get a `NN_` prefix to match load order (stripped for display). Eden folders aren't touched until Apply, and Apply parks rather than deletes.

## In-app updater

Frozen builds update themselves: **Help → Check for Updates…**, plus a quiet background check once per 24 hours. The updater only follows stable `vX.Y.Z` releases; automatic builds from `main` are published as prereleases and are never offered. The platform asset is downloaded into `update_cache/`, its SHA-256 is verified against the release (the GitHub asset digest, falling back to `SHA256SUMS`), and a build with no published checksum or a mismatched hash is refused. After verification, the release file is swapped in place (a detached helper on Windows, a verified AppImage copied beside the running one and replaced with `execv` on Linux); installs whose folder is not writable fall back to opening the release page. Preferences live under the `app_update` key in `config.json`. The single-file self-update design is adapted from [MHGU Definitive Edition](https://github.com/Scrimas/MHGU-Definitive-Edition) (GPL-3.0-or-later; see [LICENSE-DE.txt](./LICENSE-DE.txt)).

Payloads go through a backend chain: **BITS** on Windows (a foreground OS job, so a download keeps going if dreamSort closes and is re-attached to by name on the next attempt), **curl** on Linux with `-C -` range resume, and the stdlib stream as a last resort. A backend that is missing, blocked by policy, or not installed is skipped instead of failing the update. A `.part` file is only continued when `update_cache/transfers.json` still records the same release and checksum, so a stale or foreign partial can never be assembled into a build. `app_update.backend` accepts `auto`, `bits`, `curl`, or `urllib` to pick a starting point (the fallbacks behind it stay), and `DREAMSORT_UPDATE_BACKEND` overrides it for a single run. `DREAMSORT_UPDATE_ROOT` relocates all of it — cache, ledger, and the BITS job name — so a test run or a portable copy can never collide with an installed build.

## Tech Stack

* Coding Language - Python
* Front-end UI - PySide6 (Qt 6)
* Background work - QThread workers (scan, install, apply)
* Executable Packaging - PyInstaller
* CI/CD - GitHub Actions
* Hotel? Trivago
* Ryze? qeqeq
* Tung Tung Tung Sahur

## External Sources

* Used AI to help move the slow customtkinter UI to PySide6, and for advice on splitting the old single-file Python into something maintainable.
* https://www.instagram.com/p/DeTSAIAgeWT/?img_index=6 for the Yoohyeon source image
* https://cdn11.bigcommerce.com/s-sqin45el/images/stencil/original/products/7972/175812/20240615_150029_025__90588.1718743213.jpg?c=2 for the Yukumo hat source image
