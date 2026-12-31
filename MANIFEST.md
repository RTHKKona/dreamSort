# Manifest data

How dreamSort reads mod manifests. Start from `manifest_blank.txt` or `manifest_blank.json` (every key present, nothing to comment out), or read the annotated `manifest_template.txt` / `manifest_template.json` for the target-scope examples.

A manifest sits at the romfs folder's depth (`/modName/manifest_dreamsort.json` beside `/modName/romfs/...`). A plugin picks up the manifest at or above its `.nro`.

```
manifest_version=4
id=author/mod-name
version=1.0.0
name=My Mod
authors=Author
description=lorem ipsum
GameBanana Page=link.com
GitHub Link=https://github.com/author/mod
category=gameplay
targets=game+recomp
requires=author/library>=1.3
conflicts=author/other-mod
load_after=
load_before=
```

* `id` is the canonical lowercase `author/mod-name` and must not change between versions; capitals are lowercased on read.
* `gamebananalink` and `github_link` are optional page links; details shows clickable GameBanana and GitHub links. Accepted spellings include `GameBanana Page`, `github_url`, and `GitHub Page`.
* `category` is an optional preset-folder hint, one of `frameworks`, `ui`, `qol`, `gameplay`, `quests`, `weapons`, `monsters`, `follower`, `textures`, `skins`, `music`, `bugfixes` (display names such as `Frameworks/Libraries` are accepted). Unknown values warn and are ignored. A user's manual folder placement wins, and curated known-mod rules beat the manifest, so authors cannot override established load-priority exceptions.
* `targets` is the optional list of content families the mod supports: `game` (CFW Switch, Ryujinx and Eden) and/or `recomp` (Morerokk's port). Omit it to allow every target; unknown target names warn and fail open. The details sheet shows the declared targets, and **Apply Changes** warns when an enabled mod targets another mode without blocking it.
* JSON manifests may contain `//` and `/* */` comments; they are stripped before parsing, so `manifest_template.json` can be copied as-is.
* A missing comma between two members is repaired and logged with the line (at most 16 per file). A missing colon, a trailing comma or any other JSON mistake still rejects the file as invalid.
* `requires` / `conflicts` take an `id` plus a constraint (`>=`, `>`, `<=`, `<`, `==`, `!=`, `*`). A bare version is a floor; an unknown installed version only warns.
* A missing or mismatched requirement blocks **Apply Changes**. That dialog offers **Run Anyway**, which applies the load order with the requirement unmet so you can see the result. Conflicts and dependency cycles still block outright.
* A requirement can be scoped to one content family. There are two: `game` covers CFW Switch, Ryujinx and Eden (they read the same trees), and `recomp` is Morerokk's port. JSON uses `{"version": ">=2.0", "targets": ["game"]}`; text manifests use `fexty12573/forge>=2.0@game` (separate several targets with `+`). An entry without `targets` applies everywhere. Common names such as `switch`, `ryujinx` and `eden` normalize to `game`; an unrecognized target fails closed and keeps the requirement visible.
* Recomp provides Forge and partial-arc loading itself, so `fexty12573/forge` is dropped from `requires` and `conflicts` there at any version — the details sheet says *provided by the Recomp* instead of asking for an install — while `morerokk/partial-arc-support` still resolves as present when unversioned. The same plugin under its older `morerokk/partial-archives` or `arcbarber/partial-arc-support` id counts too. On CFW, Ryujinx and Eden the requirement stands and is checked against the installed loader.
* `load_after` / `load_before` only order two enabled mods; they are not requirements.

Formats (in read-priority order): `manifest_dreamsort.json`, `manifest.json`, `manifest.txt`, `mod.txt`, `info.txt`, `mod.json`, `info.json`, `plugin.json`.

Common Options: `fexty12573/forge`, `katt404/katlib`, `purplefinneptuna/purple-lib`, `morerokk/partial-arc-support`

## Mutual exclusion

`conflicts` is how two mods say they cannot be enabled together; load order never makes them compatible. Either side may declare it, and declaring it on both is the convention:

```json
"conflicts": { "author/other-mod": "*" }
```

```
conflicts=author/other-mod
```

* `*` means every version. A constraint such as `>=2.0` limits the conflict to those versions; an unknown installed version does not trigger it, so keep `*` unless the clash is version-specific.
* `targets` (JSON) and `@game` / `@recomp` (text) scope the entry exactly like `requires`.
* Write the other mod's exact lowercase `id`. Name-tail fallback exists for folder renames, but the id is the stable reference.
* Both enabled is a hard error at **Apply Changes**; unlike a missed requirement there is no **Run Anyway**. Disabling either mod clears it, and the details sheet lists the entry as *active* under Conflicts.
* Two mods that conflict with each other make a multi-file GameBanana bundle read as alternative flavours (pick one) instead of parts to merge.
* `load_after` / `load_before` only order two mods that are both enabled; they are not exclusion.

## Manifest versions

| `manifest_version` | Meaning |
| --- | --- |
| 4 | Current. Adds optional `category` and mod-level `targets`; new manifests should write this. |
| 3 | Legacy. Adds per-requirement `targets` (`game` / `recomp`); still read unchanged. |
| 2 | Legacy flat layout; read unchanged. |
| 1 | Original layout; read unchanged. |

A missing number is read as version 1. Versions 1, 2 and 3 keep working exactly as before; object-form requirements in a v1/v2 file are still parsed with a warning that they are a v3 feature, and `category` or mod-level `targets` in a pre-v4 file are parsed with a warning that they are v4 fields. A number above 4 warns but still parses every field it shares, so newer files do not disappear.

The old three-key text manifest still works and only feeds the details panel:

```
mod_name="My Mod"
version="v3.0"
author(s)="Handburger"
```

Key spelling is forgiving (`mod_name`/`name`, `author(s)`/`authors`, `GameBanana Page`/`gamebanana_link`, `GitHub Page`/`github_link`); quotes are optional and a UTF-8 BOM is ignored. A generic `.json` counts only when it has `manifest_version` or `id`.
