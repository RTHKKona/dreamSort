# Auto-Sort

Design draft v5.5, 2026-12-31. Supersedes v4 and turns the v4 sketch into an internally consistent contract. v5 keeps the dedicated sorter package, Sort Results dialog, bundled masterlist, three phases, standard folder-order restoration, Joke/Funny as the 13th preset folder, and MHXX-Recomp as a blocked category. It fixes the contradictions found in a line-by-line audit of v4 against the current code. v5.1 added the drag-to-top reorder defect found in v8.0.10 (10.1). v5.2 adds the theme backdrop and toolbar clipping fixes (10.2), the Download Mods button wording and locale refresh (10.3), and the pauloaires pt-BR translation merge in Phase 1. v5.3 adds the fourth downloader layout and the active-file filter fix (10.4). v5.4 records the Phase 3 implementation details: learned rules, baseline/pending accent state, optional Auto-Sort after install, and per-mode masterlist tweaks. v5.5 moves unclassified loose mods and custom root blocks to the tail of P so Auto-Sort loads non-sorted mods last on Recomp/Eden instead of no-oping when they sit at the top.

## 0. v5 audit: what was wrong in v4 and what changed

| v4 flaw | v5 fix |
| --- | --- |
| Ryujinx is defined as screen order = reverse(P), but `_apply_manifest_load_order` and `validate` compare screen indexes directly. Auto-Sort's Ryujinx output would be reordered back on the next scan, and ORDER_VIOLATION warnings would fire on a correct list. | Add one mode-aware P/screen order wrapper used by `_manifest_sorted_ids`, `_apply_manifest_load_order` and `_rule_violations`; scan parity is a Phase 1 exit test. See 3, 11, 12. |
| "Preset folders always return to standard order" and "every kept edge is satisfied" cannot both hold when a cross-block edge forces a mod between two members of another preset block, or when a block-level edge contradicts the standard block order. | Standard layout is a strong preference in P, not an absolute. Blocks are ordered as units; edges above strength 0 can reorder blocks as listed folder exceptions. Only a strength-100 manifest rule can force a folder split, and that split is listed before apply. See 4, 5, 7. |
| Anchors "keep their exact screen index" is false once folders re-render or a folder block moves. A disabled member of a moved folder cannot stay at the old screen index and still render inside its folder. Keeping it there can make `project_flat_order` fail and trigger `trim_to_flat_order`, dissolving folder membership. | Anchors are fixed ordinal slots among the direct mods of their container, not absolute screen indexes. Folder moves carry their anchors. See 3, 5. |
| "Custom folders never dissolve" is not guaranteed by a per-mod Kahn sort. Unit-less sorting can demand interleaving `F1, A, F2`; `project_flat_order` then returns None and `trim_to_flat_order` demotes members, and a later scan can do the same. | The solver orders child folders as units recursively. Soft edges that would split a block are dropped with a warning. A hard manifest rule that forces a split produces an explicit folder split entry; nothing is demoted silently. See 5, 7, 13. |
| Preferred key `(tier_rank, current_index)` has no valid tier for a custom folder block, and per-mod tier bias contradicts "custom folder is an opaque block". | Tier is a container property (preset folder rank). Preset sibling folders are ordered by canonical slot; custom blocks and unclassified entries use current order preference in the tail zone. There is no per-mod tier rank. See 5, 7. |
| "Same snapshot same plan / second run 0 moves" and "only the new mods move" overclaim. A first run legitimately renormalizes folder layout, classification and member order; changing a folder baseline moves mods even with unchanged rules. | Contract is: same snapshot plus same choices gives the same plan; applying a plan and immediately re-running gives an empty plan. First-run normalization churn is expected and counted. See 1, 5, 15. |
| Exclusive-conflict scoring uses "more enabled dependents" from a set that the conflict choices themselves change, so defaults can oscillate. Per-pair radios allow contradictory choices when one mod conflicts with two others. Disabling a dependency fights the "propose enable" step forever. | Scores are computed once on the pre-conflict enabled set. Each conflict component is solved as one independent-set choice; invalid selections are flagged. Dependency enables run after conflict decisions and are suppressed for mods force-disabled by a choice. See 5, 6. |
| Shared-file winner ranking with `patch_for` is not a total order and can create cycles. Dropping an edge or letting a stronger edge win can flip the actual winner without updating the dialog row. User-chosen winners have no defined strength. | One total winner key per mod (`patch_depth`, tier, priority, current P index, id) chooses the winner on every path, so conflict edges cannot contradict each other. User choices use strength 65. Effective winners are recomputed from the solved order and shown. See 6. |
| Cycle handling drops a strength-100 manifest edge, contradicting "manifest rules are hard; scan re-applies them". | Soft cycles drop the weakest soft edge. Pure manifest cycles are delegated to the resolver's existing stable fallback (current relative order plus ORDER_VIOLATION warnings); Auto-Sort never invents a different order for them. See 5, 13. |
| Masterlist `requires` and `conflicts` cannot affect the Apply gate because `rules_resolver.validate` only sees manifest rules and user overrides. Masterlist load edges and manifest load edges were blurred in the strength table. | Curated masterlist requires/conflicts are merged into effective rules used by validation and the rule gate. Manifest load rules stay in the scan-time resolver; masterlist load edges are Auto-Sort soft preferences only. Merge and target rules are defined in 8. |
| `priority` direction, ties, and ambiguous substring aliases are underspecified. Alias substrings of 5+ characters can false-match unrelated names. | Priority is defined once as lower loads earlier in P and higher wins shared files, with explicit tie breaks. Names match exactly by default; substrings are opt-in per entry; ambiguous matches warn and do not guess. See 8. |
| "Manual membership wins over classification" contradicts current `apply_preset`, which overrides manual placement. "Blocked mods never enter preset folders" contradicts preserving an existing membership. | Auto-Sort only auto-slots unassigned loose mods and leaves existing membership alone. Sort into Preset Folders keeps its old behavior and the difference is documented. Blocked mods are never auto-slotted; an existing membership is preserved only as a visual location, with no tier and no edges. See 7. |
| Folder restore on Ryujinx is not mode-aware: `order_preset_blocks` emits canonical flat order, which puts Frameworks at the top on Ryujinx and breaks the mode's priority direction. Standalone restore was claimed to leave mod order unchanged while moving blocks, and tests claimed it marks unapplied even when nothing changed. | Standard order is defined in P and mirrored on Ryujinx screen order. Standalone restore preserves order within blocks, changes cross-block flat order when blocks move, marks unapplied only when state or order actually changed, and warns that a later manifest ordering pass can override it. See 7.1. |
| `folders` plan rows lacked from/to semantics, "already in order" ignored conflicts and warnings, and the locale count did not match the listed keys including `menu.restore_preset_order`. | `folders` rows carry from/to parent and order; folder exceptions/splits are separate; empty plan requires zero moves, folder changes, actions, warnings and rule-gate notes. Locale budget is counted by script across all nine files. See 5, 10. |
| Plan apply skipped folder-state save order, could call `_apply_flat_order` which silently trims, and re-applied manifest rules indirectly through `apply_changes`; undo lifetime ignored later edits. | `SortPlan` carries the post-plan cleaned folder state. Apply writes folder state once, renders the proven-projectable order, and fails loudly instead of trimming. Rule-gate preview matches Apply. Undo is invalidated by any later edit, scan, mode switch or Apply. See 9, 10, 12. |
| Dependency checks skipped version constraints, blocked targets, and conflicts created between two newly enabled dependencies. | Dependency checks mirror `rules_resolver.validate` kinds: missing, disabled, version mismatch, blocked target, conflict with kept-enabled mod. Enables are processed in a deterministic order and skipped on conflict. See 6. |
| Joke/Funny insertion changes existing users' folder count and slots; stale GameBanana categories can bypass the blocked check; root-only Content/Equipment/Technical fallbacks were missing. | Existing installs get an empty Joke/Funny and shifted Music/Bugfixes slots; manual membership keeps existing mods in place until Sort into Preset Folders or drag. Blocked matching is explicit about stored-category staleness, and root-only categories fall back to Gameplay, Weapons and Frameworks with a coverage test over every live root and leaf. See 7.2. |
| Test plan had contradictory folder-restore assertions, missed Ryujinx parity, masterlist drift, conflict components, and folder splits. | Rewritten test plan in 15, including exact `test_mod_presets` updates for 13 folders. |
| v4 assumed manual drag reordering was a solid base. In v8.0.10 dragging a mod or folder to the very top often lands second or nests into the top folder instead. | Added 10.1 with root causes and a typed drop-target fix, plus `tests/test_drag_drop.py` in Phase 1. |
| v4 did not account for backdrop themes painting opaque widget rectangles behind controls, or the single-row Download Center header clipping at normal dialog sizes. | Added 10.2: remove the global `QWidget` background paint, make plain containers transparent under backdrops, and make the Download Center header responsive. Phase 1. |
| v4 did not include the Download Mods label, hardcoded toolbar labels, or the pauloaires pt-BR translation handoff. | Added 10.3 and a Phase 1 locale checkbox: update all nine locale labels, localize `_fit_action_row`, merge pauloaires' pt-BR improvements, and keep `locales.py check --strict` at 100%. |
| v4 had no four-column downloader layout, and `current_files` hid active GameBanana files whose version line was older than another part's upload. | Added 10.4: `cards4` with icon and locale labels, and active-file filtering based on GameBanana archived state instead of global version lines. Phase 1. |

## 1. What Auto-Sort is

One button on the action row right after Refresh, available in Recomp, Eden and Ryujinx modes. It computes a complete sort plan for the current list, shows it for review, and lets the user apply it in memory or apply and write to disk.

The promise:

- New user: drop mods in, click Auto-Sort, accept the plan, click Sort & Apply, launch the game.
- Returning user: add two mods, click Auto-Sort, only what those mods touch, plus any pending folder-layout normalization, moves.
- Every change is explained and reversible before commit. Nothing touches disk until the normal Apply path runs.

Success criteria:

- Deterministic: same snapshot and same dialog choices give the same plan. Shuffling input dict/set iteration order does not change it.
- Idempotent on applied state: immediately running Auto-Sort again after applying a plan produces an empty plan (0 moves, 0 folder changes, 0 actions, 0 warnings). First-run normalization churn is expected and shown in the summary.
- Stable within a container: enabled mods with no relevant edge, priority difference or anchor conflict keep their relative order. Preset folder blocks move as blocks when the standard layout is restored.
- Mode-correct: one engine in priority space P; Recomp/Eden screen order is P, Ryujinx screen order is reverse(P). Scan-time manifest ordering and rule validation use the same direction.
- Respectful: disabled, blocked and pinned rows are anchors in their own container; manual folder membership wins; preset folder layout is restored unless a stronger edge forces a listed exception; folder split only for a hard manifest rule and always listed before apply.
- Explainable: every moved mod lists the rule, folder change or conflict decision that moved it. Folder exceptions and splits list the forcing rule.
- Bounded strings: about 45 locale keys under `sorter.*` plus `menu.restore_preset_order`, checked strictly across all nine locale files.

## 2. Non-goals

- No downloading or installing missing dependencies. Auto-Sort names them; Download and Update handle them.
- No manifest edits and no automatic mod renames beyond what Apply already does. No user folder renames or deletions. Auto-Sort does recreate missing preset folders, restore preset nesting and order, and may upgrade a legacy preset folder name through existing `ensure_preset` rules (7.1).
- No touching cheats, patches, plugin toggles or engine modules.
- No network. The masterlist ships with the app.
- No silent sorting behind the user's back. The plan dialog is always the commit point.
- No automatic cascade of disables when a conflict choice disables a dependency; that leaves a warning instead (6).

## 3. Priority space, directions and anchors

Auto-Sort computes one canonical `priority order P` over sortable enabled mods, lowest override priority first (the mod that loses shared files) to highest (the mod that wins).

| Mode | Screen list order vs P | Who wins a shared file | Applied as |
| --- | --- | --- | --- |
| Recomp | screen list order = P | later mod wins | `mods/load_order.txt`, `# off:` rows |
| Eden | screen list order = P | later mod wins | `NN_` folder prefixes |
| Ryujinx | screen list is reverse(P) | earlier mod wins | `NN_` folder prefixes, `~` when disabled |

Helpers in one place:

- `later_wins = _conflict_later_wins()` (`mode != "ryujinx"`).
- `screen_to_p(ids, later_wins)` is identity when `later_wins`, otherwise `reversed(ids)`.
- `p_to_screen(ids, later_wins)` is the inverse.
- `order_for_mode(screen_ids, ...)` is the only wrapper callers use.

Consequences:

- `A load_after B`: B is earlier in P than A.
- `A load_before B`: A is earlier in P than B.
- `A requires B`: B is earlier in P than A (order edge advisory; presence is a hard check).
- Tier ladder, low to high in P: Frameworks/Libraries, UI, QoL, Gameplay, then Quests, Weapons, Monsters nested under Gameplay, Follower, Textures, Skins, Joke/Funny, Music, Bugfixes, then the tail zone for non-preset entries.
- The standard folder layout is defined in P. On Recomp/Eden it renders top-to-bottom in that order. On Ryujinx every container renders reversed, so the standard layout is mirrored at every level: Bugfixes at the top and Frameworks at the bottom, with Monsters, Weapons, Quests, then direct Gameplay mods inside Gameplay.

Scan parity fix (required in Phase 1):

- Today `_manifest_sorted_ids` calls `rules_resolver.order_with_load_rules` on screen ids and `_rule_violations` passes screen order to `rules_resolver.validate`. Both assume screen order is priority order, which is wrong on Ryujinx.
- Both paths must convert screen ids to P with `screen_to_p`, run the existing resolver/validator, then convert the ordered result back with `p_to_screen`. Disabled rows stay in their screen slots through the round trip.
- Auto-Sort's manifest layer must produce the same fixed point as this updated scan path, so a scan after Apply changes nothing in any mode.

Anchors:

- Disabled rows, blocked-category rows and pinned rows are anchors. They are excluded from the enabled P sort and take no edges.
- An anchor holds its ordinal slot among the direct mods of its container (the root or the folder it is assigned to). Folder rows and child-folder blocks can move around it. When its folder block moves, the anchor moves with the folder. The rendered screen row is not promised to stay at the same absolute index when a folder block moves.
- On Recomp/Eden containers live in screen order directly. On Ryujinx the enabled container is converted from P to screen first, then anchors are placed at their fixed direct-mod screen slots.
- A mod disabled by a conflict choice becomes an anchor at its current screen slot. A mod enabled by a dependency proposal leaves the anchor set and joins the enabled sort.
- Pinned rows are enabled anchors. Soft order edges (strength below 100) touching a pinned mod are dropped with a warning rather than moving the pin. If a strength-100 manifest rule cannot be satisfied with the pin fixed, the pin is ignored for that mod with a warning and the mod joins the enabled sort. Pinned mods still participate in declared-conflict choices and requirement checks.
- Eden and Ryujinx scanners place disabled mods at the bottom after Apply and rescan (Eden parks them in `disabled_mods`, Ryujinx sorts `~` after digits). Anchored positions therefore persist reliably only on Recomp `# off:` lines across scans; in-memory Sort Only keeps them for all modes.

## 4. Evidence and precedence

Ordering constraints are edges `u -> v` in P ("u is earlier in P than v"), each with a strength and reason tag.

| Strength | Source | Edge | Notes |
| --- | --- | --- | --- |
| hard | declared conflicts, manifest plus curated masterlist | none (mutual exclusion) | must end with at most one enabled; see 6 |
| 100 | manifest `load_after` / `load_before` | `B -> A` for `A load_after B` | hard; enforced by scan-time manifest ordering. Never dropped for a soft edge. Pure 100 cycles use the resolver's current-relative-order fallback. |
| 90 | user ordering rules (Phase 2) | as given | soft; loses to 100 and to pins |
| 80 | `requires` order (manifest plus curated masterlist) | dependency -> dependent | order edge is soft; presence/version checks stay hard or warnings as per resolver |
| 70 | masterlist `load_after` / `load_before` / `patch_for` | as given | curated order preference missing from manifests |
| 65 | user conflict winner choice | loser -> chosen winner | overrides heuristic winner, loses to 70+ |
| 60 | shared-file heuristic winner | loser -> winner | see 6 |
| 0 | layout and stability preferences | not an edge | standard block order, pre-tier zone, member rank, current order |

Precedence rules that resolve v4's contradictions:

- Strength 100 manifest rules outrank folder layout. If honoring them reorders preset blocks, the blocks move as units and the plan lists folder exceptions. If honoring them is impossible without splitting a folder block, the plan reports a folder split (7, 13).
- Soft edges (90 down to 60) may reorder child blocks too, but never split a folder. If a soft edge would force a split or conflicts with a stronger edge or a pin, it is dropped with a warning.
- Layout preference 0 yields to every real edge.
- Pins behave as described in section 3: they beat soft edges and lose to 100.

Current behavior to stay compatible with:

- `mod_presets.MEMBER_ORDER` (Forge, KatLib, Purple-lib, 0-mhgu-sdk) is expressed through masterlist `priority` in Phase 2; in Phase 1 it stays as a preferred-order tiebreak inside its preset container.
- `_apply_manifest_load_order` orders only enabled mods and leaves disabled slots in place. With the mode-aware wrapper, Auto-Sort matches it in all three modes.
- `_rules_snapshot()` already gives installed, enabled, rules, aliases and folders. The sorter consumes that snapshot rather than re-reading manifests. Curated masterlist declarations are merged where section 8 says.
- GameBanana category mapping (`CATEGORY_FOLDERS`, plus 7.2): every live MHGU root and leaf category maps to a preset or to blocked. Root-only Content, Equipment and Technical values fall back to Gameplay, Weapons and Frameworks; the category coverage test uses every live root and leaf name.

## 5. Snapshot, solver model and pipeline

`build_plan(snapshot, choices=None) -> SortPlan` is pure Python, no Qt, no disk.

`SortSnapshot` fields:

- `folder_key`, `mode`, `later_wins`
- `screen_ids`: current container row ids including disabled rows, pending unapplied edits included; for Recomp this follows `_recomp_order_ids` / raw precedence rules used by the view
- `enabled`: full `mod_id -> bool` map
- `installed`, `rules`, `aliases`: from `_rules_snapshot`, with curated masterlist declarations merged into effective rules
- `identities`: `mod_id -> _preset_identity()`
- `conflicts`: `recomp.conflict_view(is_enabled)` or `emulator.conflicts`, copied
- `folders`: deep copy of cleaned folder state
- `pins`: set of pinned mod ids for this folder key
- `blocked`: `mod_id -> reason` computed with `category_blocked` before any classification fallback
- `masterlist`: loaded index and validation warnings

Solver model:

- Containers are the root and every folder. Each container has entries: direct mods and child folders. A child folder is one unit in its parent and is ordered internally by its own container. This makes folder contiguity structural instead of a post-check.
- Edges between enabled sortable mods map to constraints between the entries that contain them at their lowest common container. An edge inside one folder constrains its direct mods there; an edge from a mod inside a child folder to an outside mod constrains the whole child unit at the ancestor. This is how blocks move as a whole on an edge.
- Sibling preferences in P: at root, non-preset entries (unclassified loose mods and custom folder blocks) come after preset subtrees in their current relative order; preset subtrees use `FLAT_PRESET_KEYS` order. Inside a preset container, direct mods and custom child blocks precede nested preset children; nested preset children use canonical slots (Quests, Weapons, Monsters). Custom-folder internals preserve current order. Preset container direct mods prefer `(priority, member_rank, current_p_index)`; other entries prefer `(current_p_index)`. Every tie ends with the id. `current_p_index` is the mod's current screen rank mapped into P, so Recomp/Eden preserve screen order and Ryujinx preserves visual order after the reverse.
- Soft cycles at any container drop the weakest edge (lowest strength; ties by source id then target id) and record a warning. A dropped soft edge never changes requirement presence checks.
- Strength-100-only cycles among direct mods are left in the resolver's stable current-relative-order fallback and reported as warnings; Auto-Sort does not pick an arbitrary winner.
- Strength-100-only cycles that exist only because a child folder had to stay contiguous trigger a folder split for that component: fall back to flat ordering for that component and demote the minimum members needed, mirroring `trim_to_flat_order`, and record a `folder_splits` entry. Soft edges never trigger a split.
- Anchors reserve their direct-mod slot in their container and are inserted after the enabled order is solved and converted to screen order. Container child blocks with no enabled sortable mods still render in their preferred layout position (empty preset folders keep slots).

Pipeline:

0. Snapshot as above; resolve blocked identities first.
1. Classify and normalize folders. Deep-copy state, snapshot preset folder rows for the diff, run `ensure_preset`, mark blocked mods, and auto-slot only unassigned loose mods whose identity classifies to a preset and is not blocked. Existing membership, including custom and wrong-preset placement, is preserved. Build the container tree. Diff old and new preset folder state into folder rows (recreated, adopted, re-parented, re-ordered, moved).
2. Resolve declared conflicts and dependencies deterministically.
   - Declared conflict components among initially enabled mods. Recommendation scores are computed once from the initial enabled set; each component gets a default independent set. Choices from the dialog override the default. Any selection that still keeps both ends of a conflict pair is shown inline and blocks Sort & Apply.
   - Requirements from effective rules for mods still enabled after conflict choices. Missing -> warning row; installed but disabled -> propose Enable unless the target is blocked, was force-disabled by a conflict choice, fails the version constraint as an error, or conflicts with an already kept-enabled mod or earlier accepted enable (then blocked row naming the reason). Version warnings are shown but allow enable. Enables are processed in deterministic order: dependent screen order, then dependency id. No cascading disables.
   - Target mismatch warnings from effective rules and masterlist targets.
3. Build edges from all sources in section 4 between enabled sortable mods, excluding anchors until pins are resolved. Pinned mods keep their slot; a 100 edge that cannot fit around a pin drops that pin with a warning and re-solves once.
4. Solve containers recursively in P: apply hard 100 constraints (with resolver fallback for pure cycles), then soft edges by strength, dropping contradictions with warnings. Handle folder splits only for hard-only block cycles and record them.
5. Convert each container to screen order (`p_to_screen`, identity on Recomp/Eden, reverse on Ryujinx) and insert anchors at their fixed direct-mod screen slots.
6. Verify and explain. Assert kept edges satisfied; assert every manifest 100 rule either holds or is in a reported cycle fallback; assert `mod_folders.order_ids(folder_state_after, screen_order) == screen_order` (no projection failure); assert every preset block deviation has a folder exception row and every split has a folder split row. For each moved enabled mod, collect flipped pairs and cite up to two reasons (edge, tier/folder layout, conflict decision, enable/disable, anchor change).
7. Build rule-gate preview by running `rules_resolver.validate` on the planned effective state and planned order mapped to P, matching what Apply will report. Summary counts for moves, folder changes, exceptions/splits, conflict decisions, dependency actions, warnings.

`SortPlan` shape:

```
SortPlan
  mode, later_wins, folder_key
  screen_order          # final screen row order, mod ids, disabled and anchors included
  enabled               # full mod_id -> bool map after the plan
  folder_state          # cleaned mod_folders state after auto-slotting, normalization and any split
  moves                 # [{mod_id, old_index, new_index, reasons:[{kind, ref, params}]}]
                        # indexes are 1-based positions among mod rows, folder rows excluded
  folders               # [{folder_id, name, action: "reordered"|"moved"|"nested"|"recreated"|"adopted",
                        #    from:{parent, order}, to:{parent, order}}]
  folder_exceptions     # [{folder_id, name, kind: "block_order"|"split", reason}]
  conflicts             # [{kind: "exclusive"|"file", component, a, b, mods, files,
                        #    recommended, strong, current_winner, effective_winner}]
  dependencies          # [{mod_id, action: "enable"|"blocked"|"missing"|"version"|"blocked_category",
                        #    ref, name, reason}]
  rule_gate             # [{kind, severity, mod, message}]
  warnings              # [{kind, params}]
```

Dialog choices re-invoke `build_plan` with `choices={"disabled": [...], "keep": {component: [mods]}, "winners": {pair_key: mod}, "enable": {mod: bool}}`. The function is cheap enough (hundreds of mods, conflict map already built at scan) to run synchronously on each change. Defaults for conflict components and dependency proposals do not depend on other choices, so repeated recomputation cannot oscillate.

## 6. Conflicts and dependencies

Two different things share the word conflict; keep them apart.

Declared conflicts (manifest plus curated masterlist, merged into effective rules). Both enabled is a hard error at Apply. Auto-Sort must end with a valid kept set.

- Build the declared-conflict graph over the initially enabled mods and split it into connected components. A valid kept way out of each component is an independent set: at most one end of each conflict edge stays enabled.
- Recommendation score, in order, computed once from the initial enabled set:
  1. More enabled mods depend on it (transitive require closure over initially enabled mods, excluding the rival).
  2. It targets the current family and the rival does not.
  3. Higher masterlist priority.
  4. Weak only: it currently wins their shared files, else it is later in current P.
- If only signal 4 decided, the row shows no "Recommended" badge; the default independent set is still deterministic (higher score, then current winner, then mod id). Components are usually small; default is the highest total score independent set with deterministic tie-break.
- UI per component: list the mods with keep/disable toggles. Any active conflict pair remaining in the selection is marked inline and disables Sort & Apply until resolved. There are no independent per-pair radios.
- Disabling a mod that enabled mods require does not disable them. It adds a warning row and dependency note; Apply's existing REQUIRED_DISABLED warning stays visible.

Shared-file conflicts (live file overlap): only real competing content counts. Recomp's analyzer already separates "same" and "merged" from "conflict"; only "conflict" entries enter the graph. `emulator.conflicts` is used for Eden and Ryujinx.

- One total winner key per mod, higher wins:
  `(patch_depth, tier_rank, masterlist_priority, current_p_index, mod_id)`
  `patch_depth` is the longest `patch_for` chain depth from the masterlist (0 when not a patch); `patch_for` cycles warn and are treated as depth 0. `tier_rank` is the final preset rank of the mod's deepest preset folder ancestor after folder normalization; unclassified and custom-folder-only mods use -1. `current_p_index` preserves the current winner when everything else ties. This key is total, so pair and multi-contender edges are consistent across all paths.
- For each shared path, winner is the highest-key enabled contender; add edges from every other contender to that winner at strength 60 (one edge per pair). Three or more contenders are handled on every path; disjoint contender subsets never contradict because the key is global.
- User choice on a file pair adds strength 65 edge(s) to the chosen winner. If a stronger edge forces the other winner, the plan warns that the choice cannot be honored and shows the effective winner; it does not silently drop the stronger rule.
- "Current winner" is compared against current P (later in P wins). After the solver finishes, effective winners are recomputed from final P. Dialog file rows appear when a plan changes the effective winner from the current one or when the user can choose; rows where the current winner already equals the effective winner are counted only.
- `patch_for` target missing or disabled: no edge, warning row naming the missing or disabled target; the patch still sorts by its own tier and priority. A `patch_for` target that is blocked category behaves the same with the blocked reason.

Rule-gate preview:

- `Sort & Apply` must not surprise the user with a rule gate failure after closing the dialog. Build `plan.rule_gate` with `rules_resolver.validate` using the effective rules and P-mapped planned order. Hard errors that are not in `REQUIREMENT_ERROR_KINDS` disable Sort & Apply (Sort Only stays available if the plan itself is valid). `REQUIREMENT_ERROR_KINDS` show as warnings that Apply will confirm through the normal Run Anyway flow. Warnings also show in the Warnings tab.

## 7. Folders and tiers

- Preset folders are the tier buckets. Membership is authoritative for tier. Manual placement wins over classification: Auto-Sort only auto-slots unassigned loose mods into the preset folder they classify to, and never moves a mod that already belongs to any folder. This differs from Sort into Preset Folders (`apply_preset`), which still reclassifies every mod; the dialog and docs state it.
- Blocked-category mods are never auto-slotted and never proposed as dependencies. If a blocked mod already sits in a folder, its membership is kept only as a visual location: it is an anchor inside that folder, takes no tier, no edges and no auto-classification, and shows the blocked warning.
- Custom folders (no preset in their ancestry) are opaque blocks. They move as a whole on any edge, preserve their relative order and internal order unless internal edges reorder members, and are never dissolved silently. Only a strength-100 manifest rule that makes contiguity impossible forces a folder split; the split is reported before apply (5, 13). Soft edges that would split a custom folder are dropped with a warning.
- A custom folder nested inside a preset folder is a block inside that preset container.
- Unclassified mods are tier -1 and sit with top-level custom folders in the tail zone after preset blocks in P (loaded last; rendered at the bottom on Recomp/Eden, top on Ryujinx).
- Auto-Sort never renames or deletes folders. It recreates missing preset folders, restores canonical nesting and slots through `ensure_preset`, and returns preset blocks to standard order with exceptions allowed only by real edges (4, 7.1).

### 7.1 Standard folder order restoration

Today folder order is only implied by the flat mod order: `mod_folders.flatten` places a folder row by the first flat position of its members. Dragging a preset folder sticks as a new block order, and nothing offers a plain revert except Sort into Preset Folders, which also reclassifies mods and prunes emptied custom folders. Auto-Sort adds the missing folder-only revert.

Standard layout comes from `mod_presets.PRESET_FOLDERS`, `PRESET_PARENTS` and `FLAT_PRESET_KEYS`:

- Top level in P: Frameworks/Libraries, UI, QoL, Gameplay, Follower, Textures, Skins, Joke/Funny, Music, Bugfixes.
- Quests, Weapons and Monsters nested under Gameplay.
- Preset folders are identified by preset key, never by name, so a renamed preset folder keeps its name and returns to its slot.
- Canonical slots let empty preset folders hold standard positions.
- Standard layout is defined in P. On Ryujinx the screen shows the mirrored layout at every level (3).

Auto-Sort folder layer of every plan:

1. `ensure_preset(state)` recreates or adopts preset folders and resets preset, slot and parent canonically.
2. Solver orders containers in P; preset siblings use canonical order unless an edge from section 4 forces a folder exception, which is recorded.
3. Non-preset content (unclassified loose mods and top-level custom folder blocks) keeps its relative order after the last preset block in P.
4. Folder changes are part of the plan and shown under Order with from/to parent and order, for example "Textures moved from index 6 to 7", "Weapons stayed under Gameplay", "Joke/Funny created". Folder names, collapse state, custom folders and mod membership are untouched except reported hard splits.

Standalone command, **Restore Standard Folder Order**, next to Sort into Preset Folders in both folder header and mod row context menus:

- Uses `ensure_preset` and a mode-aware wrapper around `mod_presets.order_preset_blocks(state, flat_ids, rank_fn=None)`. On Recomp/Eden it emits canonical P order; on Ryujinx it emits the mirrored screen order (reversed block order at every level, non-preset content at the top).
- Does not classify, enable, disable or apply rules. It preserves relative order within each block but necessarily changes cross-block flat order when blocks move. It creates missing preset folders if folder state is empty.
- If the resulting folder state and order equal the current state, it reports "Folder order already matches the standard." and does not mark the view unapplied. Otherwise it saves folder state, re-renders, marks unapplied and reports "Folder order restored. Click 'Apply Changes' to save."
- A later manifest ordering pass can reorder or split blocks if a manifest load rule contradicts the restored layout. The status line notes that Auto-Sort solves rules and folder layout together, while standalone restore is layout-only.

### 7.2 Category policy: Joke/Funny and blocked categories

Resolved 2026-12-31:

- **Joke/Funny is the 13th preset folder.** `PRESET_FOLDERS` adds `("joke", "Joke/Funny")` after Skins and before Music, so P ends `Textures, Skins, Joke/Funny, Music, Bugfixes`. It is top-level with no children. `CATEGORY_FOLDERS` gets `"joke/funny": "joke"`. `KNOWN_MODS` moves Big Head Mode (763859) from textures to joke; Dance Gesture Pack (749005) gets a known-mod entry or resolves through the category mapping, and both paths must be tested. Grouping Joke/Funny under Other/Misc was rejected for the app folder tree: Other/Misc maps to QoL, which sits below Textures and Skins, so cosmetic joke mods would lose shared-file conflicts to texture and skin mods. On the GameBanana side, grouping Joke/Funny under Other/Misc would only change the stored super category; category mapping checks the leaf first, so leaf Joke/Funny still resolves to `joke`.
- **MHXX-Recomp is a blocked category.** `mod_presets.BLOCKED_CATEGORIES = {"mhxx-recomp": "MHXX"}`; matching is on the normalized GameBanana category or super category. The blocked check runs before KNOWN_MODS, manifest category, aliases and GameBanana parents, so these mods are never rescued into a preset. `classify` still returns None; `category_blocked(identity)` returns the reason label. `apply_preset`, `_classify_unassigned_presets` and Auto-Sort skip blocked mods. In Auto-Sort they are anchors with no tier and no edges, and get a warning row "Made for MHXX Recomp, not MHGU" when enabled. Enable state stays a user decision.
- Existing installs: the next `ensure_preset` creates the empty Joke/Funny folder at the Joke/Funny slot and Music and Bugfixes shift down one slot. A Big Head Mode already sitting in Textures stays there because membership wins; Sort into Preset Folders or a drag moves it to Joke/Funny. Auto-Sort never moves it.
- Stale records: blocked detection uses the stored `gb_category` / `gb_super_category`. A mod installed before a GameBanana recategorization can be misclassified or miss the blocked warning until Update categories refreshes the record; the warning clears after refresh. A record with missing category can still classify by KNOWN_MODS or manifest category unless its identity matches a blocked rule; the category refresh is the fix.
- Root-only Content, Equipment and Technical super categories fall back to `gameplay`, `weapons` and `frameworks`. Tests cover every active root and leaf name.
- GameBanana side (not app work): the three mods still in MHXX-Recomp (MHXX English Patch, MHXX.R Unrestricted Fusion, MHXX.R Attack Boost) belong on the MHXX game page; once the category is empty, remove it through Admin.

## 8. Masterlist

Bundled file `dreamsort/sorter/masterlist.json`. Loaded like other package data, so `dreamSort.spec` `_datas` must add it (`('dreamsort/sorter/masterlist.json', 'dreamsort/sorter')`) and the loader must resolve `sys._MEIPASS` the way `icons.assets_dir()` does.

```
{
  "schema": 1,
  "updated": "2026-12-31",
  "mods": [
    {
      "id": "author/mod-name",
      "gb_id": "740376",
      "names": ["Purple-lib", "purplelib", "purple lib"],
      "substrings": [],
      "category": "frameworks",
      "priority": -10,
      "load_after": [],
      "load_before": [],
      "requires": [],
      "conflicts": [],
      "patch_for": [],
      "targets": ["game", "recomp"],
      "tweaks": {
        "recomp": {"category": "frameworks", "priority": -5}
      },
      "note": ""
    }
  ]
}
```

- `id` is the canonical manifest id when known. `gb_id` is the GameBanana mod id. `names` are normalized with `mod_presets.normalize` and match exactly. Optional `substrings` are opt-in only; no implicit substring matching from `names`.
- Match order: gb_id, then id, then exact normalized name, then longest unique `substrings` match. If two entries match the same mod by name, or a substring matches more than one entry, the match is treated as ambiguous: warning row and no masterlist guess for that mod.
- `category`: preset key or blocked label. Ignored entirely (including category) when `targets` excludes the current family; classification then falls back to manifest and GameBanana.
- `priority`: integer, default 0. One canonical definition: lower loads earlier in P, higher wins shared files. Ties fall back to current P index, then mod id. Migrated `MEMBER_ORDER` becomes Forge -30, KatLib -20, Purple-lib -10, 0-mhgu-sdk 0; this preserves earlier-first order and makes later members win shared files, matching the existing later-wins rule.
- `load_after` / `load_before`: soft order edges at strength 70 in Auto-Sort only. They are not injected into scan-time `order_with_load_rules`; a scan pass may legitimately ignore a curated soft edge.
- `requires` / `conflicts`: curated declarations for mods whose manifests are missing or incomplete. Merge rule: for a canonical mod, manifest fields are authoritative when present; curated fields fill gaps and add non-duplicate relations. Effective rules used by `rules_resolver.validate`, `_rule_gate`, Auto-Sort dependency resolution and conflict components include the merged curated declarations. Manifest load rules remain strength 100; curated load edges remain strength 70.
- `patch_for`: ids or `gb:` ids of the mod this one patches; implies a strength-70 load order edge from target to patch and a higher `patch_depth` for shared-file winner selection. Missing, disabled or blocked target: no edge, warning row.
- `targets`: optional; if the current family is excluded, the whole entry is ignored for this mode.
- `tweaks`: optional per-mode field overrides keyed by `recomp`, `eden` or `ryujinx`. Allowed fields are `category`, `priority`, `load_after`, `load_before`, `requires`, `conflicts` and `patch_for`. The base entry is resolved first, then the active mode's overrides are applied by `masterlist.lookup(..., mode=...)` / `for_mode`, so Auto-Sort, dependency checks and effective rules use the same mode view. Unknown modes, unknown fields and bad refs fail validation.
- `note`: free text for maintainers, never shown in UI.

Migration: Phase 2 turns every `KNOWN_MODS` row into an entry (id, category, names = page name + aliases, gb_id), and adds curated extras. `mod_presets` keeps its public constants: `KNOWN_MODS` and `MEMBER_ORDER` are generated from the masterlist at import so existing callers and tests keep working. `tests/test_sorter_masterlist.py` fails if the two drift, if ids repeat, if a version or format is wrong, if a referenced id resolves to nothing, or if a match is ambiguous.

## 9. User controls

Phase 2, stored in config.json under `auto_sort`, keyed by the same `mode|path` folder key as `mod_folders`:

```
"auto_sort": {
  "pins": {"recomp|e:/games/mhgu": ["Better Box", "SkipEndQuestTime"]},
  "rules": {
    "*": [{"mod": "Global Rule", "after": "Base"}],
    "recomp|e:/games/mhgu": [{"mod": "Foo", "after": "Bar"}]
  },
  "show_unchanged": false,
  "last": {
    "recomp|e:/games/mhgu": {
      "order": ["Bar", "Foo"],
      "enabled": {"Bar": true, "Foo": true}
    }
  },
  "pending": {"recomp|e:/games/mhgu": true},
  "after_install": false
}
```

- Pins: row context menu "Pin for Auto-Sort" / "Unpin". A pinned mod is an enabled anchor exactly as defined in section 3. Pins are per folder key, so modes do not leak into each other.
- Ordering rules (D4 resolved): `after` / `before` pairs at strength 90. Legacy list rules are treated as wildcard rules; the first learned rule migrates the list into `{"*": [...]}`. Learned rules are stored per folder key under clean mod names and resolve through aliases after Eden/Ryujinx renumbering.
- Learned rules: after a manual reorder contradicts the remembered Auto-Sort P order, the row context menu offers up to two actions, "Always load X after Y" / "Always load X before Y". Accepting one appends a strength-90 user rule (without duplicates), saves config, invalidates undo, and shows "Saved Auto-Sort rule. It will apply on the next sort." Candidates compare current P order against the last baseline P order.
- Baseline, pending state and accent dot: every applied plan, explicit no-op sort and undo records the current clean names and enabled map per folder key in `last`. A successful install/update marks `pending` for the folder key; a later scan also marks pending when current clean names are absent from the baseline. The Auto-Sort button paints an accent dot (`accent` theme token) and switches to the pending tooltip while pending is true. Pending clears when a plan is applied, an empty plan is confirmed, or the current order is remembered. Ryujinx's special `cheats` row is excluded from baseline tracking.
- Auto-Sort after install: off by default in the More menu. When enabled, a successful install/update schedules Auto-Sort to open after the post-install scan finishes, so conflict choices still go through the dialog. It never silently applies a plan.
- Undo: when a plan is applied with Sort Only, keep the previous screen order, enabled map and folder state in memory. Offer "Undo Auto-Sort" in More while it exists. Invalidate undo on any later edit, toggle, drag, scan, mode switch, folder change, or Apply; after Sort & Apply writes to disk, Undo is unavailable because the plan is already committed. Undo also records the restored order as the new baseline.
- Remembering the "show unchanged" checkbox state is optional.

## 10. UI

Button: `Auto-Sort`, text button in the top action row right after Refresh, with a new `auto-sort` SVG added to `dreamsort/assets/icons/` and `icons.SYMBOLS` (Lucide style, currentColor). Tooltip: "Order mods by load rules, dependencies and conflicts". Disabled while scanning, applying, or with no mods.

Dialog: `dreamsort/ui/sort_dialog.py`, title "Auto-Sort", uses the stock theme (window #2b2b2b, card #3c3c3c, border #555555, text #ffebcd, muted #b3a998, accent #ffb74d, focus #ffd54a, success #86b894, error #cf8a8a, selected row #5a5233).

```
+------------------------------------------------------------------+
| Auto-Sort                                                        |
| 12 moves   2 folders   2 conflicts   1 dependency   0 warnings  |
| MHGU Recomp - later mods win                                     |
+------------------------------------------------------------------+
| [ Order ] [ Conflicts (2) ] [ Dependencies (1) ] [ Warnings ]    |
|                                                                  |
| Order                                            [ ] Show unchanged|
|  Folders changed: Textures moved; Joke/Funny created             |
|  Better Box              #4 -> #9   Bugfixes layout              |
|  Purple-lib              #1 -> #3   Loads after KatLib (manifest)|
|  HD Project (Trimmed)    #22 -> #18 Wins 3 shared files (Textures)|
|                                                                  |
+------------------------------------------------------------------+
| Conflicts (2)                                                    |
|  Exclusive component: Rebalanced, Titanbreak                     |
|    [x] keep Rebalanced   [ ] keep Titanbreak    [Recommended]   |
|    Cannot be enabled together   Disabling Rebalanced leaves 0    |
|    enabled dependents                                            |
|  Shared files: HD Project vs HD Project (Trimmed)  3 files       |
|    (o) HD Project (Trimmed) wins   ( ) HD Project wins           |
+------------------------------------------------------------------+
|                    [ Sort Only ]  [ Sort & Apply ]  [ Cancel ]   |
+------------------------------------------------------------------+
```

- Order tab is informational: only moved mods by default, each row icon + name + old -> new index + up to two reason strings. Indexes are 1-based positions among mod rows, folder rows excluded. Show unchanged toggles the full mod list. A folder summary line at the top names every folder change with from/to parent and order, plus every folder exception and split with its forcing rule.
- Conflicts tab is interactive. Exclusive rows use one component panel with keep/disable toggles and inline errors for still-active pairs; file rows use per-pair radios with current and effective winner shown. Changing any choice re-runs `build_plan` and refreshes counts and moves live. Defaults are stable across recomputations.
- Dependencies tab is interactive: checkbox "Enable X" (checked by default) per enable proposal; missing, blocked, version and blocked-category rows are read-only warnings with the reason.
- Warnings tab lists cycle fallbacks, cycle breaks, ignored pins, target mismatches, duplicate ids, folder splits/exceptions, stale or blocked category notes, ambiguous masterlist matches and rule-gate notes.
- Footer: Sort Only applies to the in-memory list and marks unapplied ("Auto-Sort: 12 mods moved, 2 folders changed. Click 'Apply Changes' to save."). Sort & Apply applies then calls the normal `apply_changes()` path, including its confirm dialog and rule gate. Cancel leaves everything untouched. Sort & Apply is the primary/default button when `plan.rule_gate` has no blocking errors; otherwise it is disabled with the reason on the Warnings tab and Sort Only remains available.
- Empty plan: if moves, folder changes, conflict changes, dependency actions and warnings are all zero and rule gate is clean, no dialog opens; status says "Auto-Sort: already in order."
- After applying: `_after_order_change(...)` runs once to renumber, recolor conflicts, sync Raw List; folders stay as blocks.

Locale budget: about 45 short keys under `sorter.*` plus `menu.restore_preset_order`, counted by the locale script. English source text goes into all nine locale files first; the strict check stays at 100%. Italian and Portuguese volunteers can refine later. No long prose sentences; reasons are templates like "{name} comes after {name}".

### 10.1 Drag-and-drop reorder fixes (v8.0.10 defect, Phase 1 prerequisite)

Audit of v8.0.10 found that pulling a mod or folder to the very top can land second or drop into the top folder. Auto-Sort and the folder-restore tests both depend on drag reordering being truthful, so this is fixed first in 8.0.11.

Root causes in the current code:

- Midpoint math disagrees with the drag ghost. `ModListWidget._index_at` inserts before the first row only while the pointer is above that row's midpoint. At 1x, `ModRow` is about 26 px high (first row y=2..28, midpoint 15), while `drag_ghost_pixmap` is 32 px high and sets the hotspot at its center y=16. Aligning the ghost above the first row leaves the pointer around y=16..18, below the midpoint, so `_index_at` returns 1 and the item lands second.
- Folder headers swallow the whole top row. `_folder_at(pos)` matches the entire header rect regardless of y. In the standard tree the first visible item is a folder header at y=2..32, so every pixel except the 2 px top margin resolves to into-folder. A mod dropped there is appended inside that folder (second member when it already has one); a folder dropped there is nested inside the first folder (second folder row). Empty expanded folders are missing from `_visible_entries` because it only records bodies and collapsed headers, so their headers are not valid reorder targets either.
- Drop commits a cached preview index. `dropEvent` reuses `_drop_index` from the last `dragMoveEvent` unless it is None. Moving quickly from a nested folder body to the root stack, or releasing before a fresh move event, can commit a stale index and target container. The final drop position must be re-resolved at drop time.
- Two index contracts collide in the Recomp romfs section. `_mod_drop_index` converts a drop index to a post-removal index before emitting `reorderRequested`, but `_apply_recomp_visible_move` passes that index into `target_for_move`, which subtracts another 1 when the dragged item was earlier. Dragging downward misfires. Keyboard/button moves pass pre-removal indexes (`at + 2`), so one helper is serving two incompatible contracts.
- Dragging an empty or collapsed folder has no coherent anchor. Folder order is still implied by flat mod order plus preset slots. A reorder target expressed only as a mod index cannot represent before/after an empty folder.

Fix design:

- Add a typed `DropTarget(kind, target_type, target_id)` in `ui/dnd.py`: `kind` is `before`, `after` or `into`; `target_type` is `mod` or `folder`. `ModListWidget` computes this from rendered visible rows (mod rows and folder headers, including empty and collapsed folders), and both `dragMoveEvent` (indicator) and `dropEvent` (commit) call the same resolver with the current position. Never commit the cached preview index.
- Hit zones:
  - The list viewport has a sticky top insertion band (full first-row top band, at least `ui_scale.px(18)` at 1x) that always resolves to `before` the first visible row at the root level, and a matching bottom band for `after` the last row. Pulling to the very top must not require hitting the 2 px layout margin.
  - A folder header has three zones: top edge band and bottom edge band are sibling reorder targets (`before`/`after` that folder block, mapped to the folder's parent); the middle band is `into` the folder. Dropping on the top half of the first header in the list resolves to the sticky top target, not into-folder. Dropping a folder into itself or a descendant is rejected.
  - A mod row keeps top half `before` / bottom half `after` (top half inclusive at the midpoint). Its target container is the stack that owns the row: root-level rows move to root level, folder-body rows move inside that folder.
- Drag ghost alignment: make the ghost height match the row height (or offset the hotspot to the grab point on the handle) so the visual ghost does not bias the pointer into the next row. Keep the compact pill look.
- Route every drag commit through one view handler `_apply_drop_target(source_kind, source_id, target, container)`. It maps `before`/`after` mod or folder targets to `mod_folders.move_mod` / `move_folder` using whole folder blocks and `into` to the existing folder-add path. Remove numeric drop-index math from the view (`_mod_drop_index` and the double subtraction in `_apply_recomp_visible_move`). Keyboard and up/down/top/bottom actions keep their own explicit move helpers with a documented pre-removal index.
- Empty-folder targets: preset empty folders keep canonical slot order and are not freely movable; a `before`/`after` target on an empty custom folder resolves to the nearest non-empty sibling's mod anchor, or to the end of the parent if none exists. Custom folders with no mods have no persisted relative order today and stay in creation order; document this instead of pretending drag works for them.
- Drag indicator draws the insertion line at the row/header edge for `before`/`after`, and keeps the folder highlight for `into` so the preview matches the outcome.

Tests for `tests/test_drag_drop.py` (offscreen, geometry driven):

- Flat list of 4 mods: drag the last mod to y=0, y=first row midpoint, and pointer position with the ghost top aligned to the first row; all land at index 0, never index 1.
- Standard folder tree with 3 preset folders: drag the last folder to the top header upper half -> first top-level folder, not nested; drag a mod to the top header upper half -> top-level before the first folder, not inside it; drop in the header middle band -> into folder; drop in bottom band -> after folder block.
- Drop commits the final position even when `_drop_index` still holds a stale value from a previous `dragMoveEvent`.
- Collapsed and empty preset folders render and hit-test correctly; empty custom folder targets follow the documented rule.
- Recomp romfs section: drag a row down one slot and up to top; no double subtraction; `tests/test_recomp` + button move behavior unchanged.
- Same view-level results in Recomp, Eden and Ryujinx with the same synthetic geometry.
- Folder state round trip after each drop: save, re-render, and confirm `flatten(state, flat_ids)` row order matches the drop target (no silent trim).

### 10.2 Theme backdrop rectangles and Download Center toolbar clipping (Phase 1)

Screenshot check on the GameBanana toolbar with a backdrop theme active shows a square dark block behind Mods, Tools, search, category, sort and the blur checkbox, plus controls clipped at the toolbar boundary.

Root causes:

- `theme.py` sets `QWidget { background: $window; }`. That paints an opaque rectangle on every plain `QWidget` container, including `DownloadCenterDialog` contents, `GameBananaPane`/`GitHubPane`, their `.toolbar` and `.body` hosts, left/rail panels and any new dialog container. Rounded `QPushButton`/`QLineEdit`/`QComboBox` corners then sit on a square block instead of the theme backdrop.
- `BACKDROP_QSS` only whitelists main-window object names (`themeRoot`, `themeView`, `themeStack`, `themePage`, `themeTopBar`, `themeBottomBar`, splitter/panel names) and applies transparent backgrounds to `QMainWindow QLabel, QDialog QLabel`. It never makes `DownloadCenterDialog` or its plain child widgets transparent, so the toolbar container draws `$window` over the backdrop. Adding another widget requires editing a whitelist again, so the fix must not rely on names.
- The Download Center header packs the source switch, the whole GameBanana toolbar (kind buttons, search, category, sort, blur checkbox) and the three layout buttons into one `QHBoxLayout`. Measured at 100% scale in the current tree: at the 1080 px dialog minimum, `GameBananaPane.toolbar` gets 630 px while its `minimumSizeHint` is 952 px (en), 1216 px (de), 1240 px (pt-BR); at the default 1320 px dialog the header layout minimum is 1374 px (en), 1638 px (de), 1662 px (pt-BR). Controls overflow their parent and are clipped. `test_toolbar_is_one_row_per_source` only checks English at 1600 px, so it misses this.

Fix design:

- Stop painting every widget by default. Remove `background: $window;` from the global `QWidget` rule; paint the window surface on `QMainWindow`, `QDialog` and `QWidget#themeRoot`/`themePage` roots only. Plain layout containers (panes, toolbars, body/rail hosts, splitter children) stay transparent unless they are an explicit surface (`QFrame#downloadCard`, `QFrame#railCard`, `QFrame#detailsPanel`, rows, inputs, buttons, menus, popups). Under a backdrop, top-level windows already paint the image through `_BackdropFilter`; transparent children then show it consistently. Keep `BACKDROP_QSS` only as a compatibility override if a legacy widget still relies on an opaque name, but do not add new names to it.
- Verify no opacity leaks into controls: buttons, inputs and combo popups keep `$surface`; cards keep `$card`; labels stay transparent. Dialog headers and toolbars show the backdrop between rounded controls with no square backing.
- Make the Download Center header responsive instead of forcing one overflowing row. Split it into two rows when the single-row minimum does not fit the available width: row 1 holds the source switch and the three layout buttons; row 2 holds the active source toolbar (kind buttons, stretching search, category, sort, blur). At wide widths the header can stay on one row if it fits with a 4 px margin. The search field keeps a sensible minimum width, combos keep their text widths, and controls never extend outside the dialog or their toolbar rect. Add a resize/relayout breakpoint driven by `minimumSizeHint()` rather than a hardcoded language width.
- Check the same transparency rule in the main window, all modal dialogs, `DownloadCenterDialog`, and the queue/download panels; any custom `paintEvent` surface must paint its own background intentionally.

Tests:

- Offscreen render with a solid-color backdrop theme: grab `DownloadCenterDialog` and sample pixels between toolbar controls and outside rounded corners; they must match the backdrop, not `$window`. Repeat for the main window to protect `themeRoot`/`themePage`.
- Geometry test at 1080, 1320 and 1600 px widths in en, de and pt-BR at 100/125/150% scale: every visible control is inside the dialog and inside its parent toolbar/header rect with no negative offsets and no overlap. `test_toolbar_is_one_row_per_source` still passes at 1600 px.
- Check both GameBanana and GitHub source panes, since GitHub has its own toolbar row.

### 10.3 Download Mods label, toolbar sizing and locale refresh (Phase 1)

- Change `shell.download` from "Download" to "Download Mods" in all nine locale files: en "Download Mods", de "Mods herunterladen", es "Descargar mods", fr "Télécharger des mods", ja "モッドをダウンロード", ko "모드 다운로드", pt-BR "Baixar mods", zh-Hans "下载模组", zh-Hant "下載模組".
- `ViewShellMixin._fit_action_row` currently resets the four top-bar buttons to hardcoded English labels ("Import Mods", "Download", "Refresh", "More"), which drops the new wording and breaks translations whenever the row returns to wide mode. Use `i18n.t("shell.import")`, `i18n.t("shell.download")`, `i18n.t("shell.refresh")` and `i18n.t("shell.more")`.
- Let the button grow to its text: keep the normal `QPushButton` size hint in wide mode, include the wider label in the cached `_wide_actions` row width, and recompute that cache after a locale, font or UI-scale change. In compact mode the button still collapses to its icon with tooltip; it must not keep a widened minimum. Verify the whole top bar at 100/125/150% scale and at the minimum window width, where the row should switch to icon mode instead of clipping text.
- Merge the handwritten pt-BR translation improvement from GitHub user pauloaires: apply the common string and error refinements while keeping all 687 current keys, keep the newer keys the submitted file did not include, fix the unescaped quotes in `dialog.trimmed.body` and obvious typos, and add the contributor credit in README Credits. `python scripts/locales.py check --strict` must stay at 100% for all nine catalogs.
- Tests: add locale coverage for the new `shell.download` value in every locale; verify `gamebanana_btn.setText` uses the localized string after `_fit_action_row` in wide and compact modes; assert measured button width is at least text advance plus padding in wide mode and returns to icon width in compact mode.

### 10.4 Downloader four-column layout and active-file filter fix (Phase 1)

Fourth layout option:

- Add `cards4` to `LAYOUTS`, `LAYOUT_ICONS` and `_layout_labels` after `cards3`, so its icon button sits to the right of the three-column button. Add `view-columns4.svg` and the `view-columns4` icon symbol, plus `dl.layout.cards4` in all nine catalogs (en "4 columns", de "4 Spalten", es "4 columnas", fr "4 colonnes", ja "4列", ko "4열", pt-BR "4 colunas", zh-Hans "4 列", zh-Hant "4 欄").
- Both card grids need the four-column mapping: `GameBananaPane._card_columns()` and `GitHubPane._layout_release_grid()` must not fall back to 3 for `cards4`. Keep the 12 px spacing used by 3 columns, add `cards4` to the tab order, persist it through `download_view.layout`, and include it in the grid settle tests.

Active-file filter bug:

- Root cause: `current_files` picked the newest upload's major.minor version line and dropped every versioned file on an older line. On the live Titanbreak page (mod 595757), the compat patch is v2.3.0 while the base and endemic DLC files remain v1.4; the global line check hid both v1.4 files and left only the 2.3.0 compat patch. That rule also hid active optional companions with no version tag, such as the 736527 r17 addons and the Titanbreak defence-nerf patch.
- GameBanana already separates active `_aFiles` from `_aArchivedFiles`. `GameBananaClient.parse_profile` and `parse_tool_profile` now carry the per-file `_bIsArchived` value as `archived`, and `current_files` returns every usable active file ordered by `_page_version_first` (page version matches first, then newest file id) and excludes archived entries. Remove the global version-line filter; archived files belong in GameBanana's archived section, not the active file picker.
- Demo fixtures that represent old versions (Jaggi 1.3.0, Rathalos 1.0.0, BootlegTextures 2.9.0 full) mark those files `archived: true` so demo behavior matches live page shape. Update tests: active older-version parts stay visible for Titanbreak (1.4 base, 1.4 endemic, 2.3.0 compat, versionless nerf), archived v1.4.1 compat stays hidden, 736527 keeps its active companions after the main r17 file, and parsing maps `_bIsArchived` correctly.

## 11. Per-mode behaviour

| | Recomp | Eden | Ryujinx |
| --- | --- | --- | --- |
| P = screen order | yes | yes | no, screen is reverse(P) |
| Manifest order helper | screen order | screen order | P round trip in `_manifest_sorted_ids` and `validate` |
| Disabled rows in Auto-Sort | `# off:` lines, anchored direct-mod slot | parked folders, anchored direct-mod slot | `~` folders, anchored direct-mod slot |
| Disabled rows after Apply + rescan | `# off:` positions preserved | moved to bottom of list by analyzer | `~` sorted after digits, bottom of list |
| Conflict source | `recomp.conflict_view(is_enabled)`; merged/same arcs excluded | `emulator.conflicts` | `emulator.conflicts` |
| Apply | `mods/load_order.txt` only | `NN_` renumber, disabled parked | `NN_` renumber, `~` disabled |
| Plugin-only mods | normal nodes; stay in load order, stability preserved | n/a | n/a |
| Engine modules / cheats / patches | untouched | n/a | cheats folder untouched |

- Folder restoration applies in every mode using P-space standard layout; on Ryujinx the folder tree renders mirrored at every level.
- `_apply_manifest_load_order` runs on scan, profile apply and single toggles. Auto-Sort's output satisfies the mode-aware manifest ordering, so a scan after Apply changes nothing, including on Ryujinx.
- Mass enable/disable must use `_set_mod_enabled(mod_id, value, emit=False)` so the intermediate toggle does not trigger one reorder per mod; the sort runs once at the end.
- Recomp raw list precedence is respected: snapshot screen order comes from the active raw widget order when `view_mode == "raw"`, and `_after_order_change` syncs the raw widget afterward.

## 12. Code layout and integration

New:

- `dreamsort/sorter/model.py`: SortSnapshot, SortPlan, Move, FolderChange, ConflictRow, DependencyRow, SortWarning, strength constants.
- `dreamsort/sorter/engine.py`: build_plan, container solver, cycle break, stable topo, render, explain, verification. Pure.
- `dreamsort/sorter/masterlist.py`: bundled load, index, lookup, validation helpers, effective-rules merge.
- `dreamsort/sorter/masterlist.json`: Phase 2.
- `dreamsort/ui/sort_dialog.py`: the dialog.
- `dreamsort/ui/view/sorting.py`: `ViewSortMixin`: `_collect_sort_snapshot()`, `open_auto_sort()`, `_apply_sort_plan(plan)`.
- `dreamsort/assets/icons/auto-sort.svg`.

Modified:

- `ui/view/shell.py`: button after `refresh_btn`; busy-state wiring alongside Refresh.
- `ui/icons.py`: `SYMBOLS["auto-sort"]`.
- `ui/view/__init__.py`: add `ViewSortMixin` to `DreamSortView`.
- `ui/view/list_emulator.py`: mode-aware `_manifest_sorted_ids` that round-trips through P; `_rule_violations` in `rules.py` passes P-mapped order to `validate`; both use the shared helper.
- `ui/mod_list.py`, `ui/dnd.py`, `ui/reorder.py`: typed `DropTarget` resolver, row/header hit zones, sticky top/bottom bands, fresh drop-time resolution, empty/collapsed folder targets; remove `_mod_drop_index` and the double-adjustment drag path.
- `ui/mod_row.py`, `ui/mod_folder.py`: drag ghost hotspot/height alignment with the row; indicator edge preview for before/after.
- `ui/view/list_emulator.py`, `ui/view/list_recomp.py`, `ui/view/toggling.py`: route drop targets through one `_apply_drop_target` handler; keep button moves on explicit pre-removal move helpers.
- `ui/theme.py`, `ui/download_center.py`: remove the global `QWidget` background paint, make plain containers transparent under backdrop themes, and wrap/split the Download Center header when its single-row minimum does not fit.
- `ui/view/shell.py`: use localized top-bar labels in `_fit_action_row`, include the wider Download Mods label in the wide-row measurement, and let the button follow its size hint.
- `locales/*.json`: `shell.download` -> Download Mods in all nine catalogs; pt-BR receives the merged pauloaires improvements; `README.md` credits the contributor.
- `tests/test_drag_drop.py`: new offscreen geometry tests listed in 10.1.
- `tests/test_toolbar_buttons.py`, `tests/test_download_center_cards.py`, `tests/test_custom_themes.py`: add backdrop transparency, header geometry at minimum size and long locales, and localized wide/compact button sizing checks.
- `ui/view/rules.py`: build effective rules with curated masterlist requires/conflicts for validation and Auto-Sort; keep manifest rules as the load-order source.
- `ui/view/list_emulator.py`, `ui/view/selection.py`: add **Restore Standard Folder Order** to folder and row context menus and its handler; reuse `mod_presets.order_preset_blocks` wrapped with mode-aware screen order; handler marks unapplied only on real change.
- `ui/view/selection.py` row context menu: pin/unpin items (Phase 2).
- `dreamsort/mod_presets.py`: add `("joke", "Joke/Funny")` to `PRESET_FOLDERS` after skins; `CATEGORY_FOLDERS["joke/funny"] = "joke"`; `KNOWN_MODS` Big Head Mode (763859) -> joke and add Dance Gesture Pack (749005); `BLOCKED_CATEGORIES = {"mhxx-recomp": "MHXX"}` with `category_blocked(identity)` checked first in `classify`; optional mode-aware standard-order helper.
- `tests/test_mod_presets.py`: exact expected folder labels and slots gain Joke/Funny; folder count 12 becomes 13; assertions for the new preset, moved known mod, blocked category and category coverage updated.
- `dreamsort/sorter/masterlist.json` + `dreamSort.spec` `_datas` (Phase 2).
- `locales/*.json` nine files.
- `FEATURES.md`, `TUTORIAL.md` one line each when shipped.
- `tests/test_toolbar_buttons.py` includes the new button in the alignment loop.

`_apply_sort_plan(plan)`:

1. Capture undo snapshot (screen order, enabled map, folder state copy) and invalidate on the events listed in 9.
2. Diff enabled map against current; call `_set_mod_enabled(..., emit=False)` for changes.
3. Install the plan's cleaned `folder_state` into the view's folder store for the captured key and save it once. If no folders exist, use `root.reorder_to(plan.screen_order)`; otherwise call `_apply_flat_order(root, plan.screen_order)`. If `_apply_flat_order` returns False, revert folder state and order, show an error, and do not trim silently.
4. `_after_order_change(status)` once, mark unapplied, keep undo snapshot. Sort & Apply then calls `apply_changes()` through the normal path.

## 13. Edge cases and failure modes

- Manifest load-rule cycle: the resolver leaves cyclic mods in their current relative order and reports ORDER_VIOLATION warnings. Auto-Sort does not invent a drop; plan shows a warning, Sort & Apply still follows the same rule gate (warnings only). Scan parity holds because both use the same resolver fallback.
- Requires cycle: existing validator reports CYCLE as a hard error. Auto-Sort surfaces it in `rule_gate`, warns and leaves enabled set alone; Sort & Apply is disabled; Apply still blocks if reached another way.
- Duplicate canonical ids: `order_with_load_rules` bails on duplicates. Auto-Sort detects duplicates, anchors those mods at their current direct-mod slots with a warning and skips edges touching them; scan leaves them alone too.
- Missing aliases: a `requires` or load ref that resolves to nothing is ignored for edges with a warning, same as the resolver.
- Enabling a dependency that conflicts with something kept enabled, or with an earlier accepted enable: do not enable; show a blocked row naming the rival. No cascade disables.
- Version mismatch on a dependency: evaluate `satisfies` like the resolver; warning-level mismatch allows enable with a warning row, error-level mismatch marks the dependency blocked and explains.
- Blocked category mod: anchored in Auto-Sort with warning; skipped by preset slotting, dependency enable proposals and conflict edges even if its manifest carries a category or its alias matches. Existing membership preserved visually only. If an enabled mod requires a blocked mod, warn and do not enable.
- Stale category strings: blocked check uses stored `gb_category`; refresh clears after Update categories. Record this limitation in the warning text when category data is missing.
- Preset folder dragged to another position or into the wrong parent: preset key still drives the container; the plan returns the block toward its standard slot unless an edge forces an exception. `ensure_preset` restores canonical parent. The restore or exception is listed.
- Preset folder renamed: matched by preset key; name and collapse state kept.
- Preset folder deleted: `ensure_preset` recreates it and lists it as recreated; membership stays wherever the delete left it (delete moves members to the parent). Top-level mods left unassigned may be auto-slotted by classification; members left in a parent preset stay direct members of that parent.
- Custom folder vs soft edge: block stays whole; the soft edge is dropped with warning if it would split the folder.
- Custom folder vs hard 100 edge: folder split entry names the folder, the demoted mods and the rule; the dialog shows it before apply. Nothing is demoted silently.
- Preset block vs hard cross-block edge: blocks reorder as units and a folder exception row names the rule; standard layout deviation is explicit.
- Standalone Restore Standard Folder Order: keeps relative order within blocks and enabled state, normalizes preset folders and block layout, marks unapplied only if something changed; later manifest ordering pass may reorder/split if a load rule contradicts layout.
- Pinned mod vs manifest rule: 100 wins and warning says the pin was ignored; soft rules lose to the pin with a warning.
- Unapplied edits: snapshot is the screen state, not disk.
- User switches mode or folder while dialog is open: close dialog on mode/path change; if folder key changed before accept, discard the plan.
- Raw list active: snapshot follows raw order precedence; after apply, raw widget is synced and Recomp disabled lines keep existing raw positions.
- No mods, scanning, applying: button disabled or status only.
- Build failure: catch, log via `app_logging`, show standard error dialog; list untouched.

## 14. Phases

Release train for v5: v8.0.11 ships Phase 1 plus the 10.1 drag repair, v8.0.12 ships Phase 2, v8.0.13 ships Phase 3. Keep each release self-contained and shippable on its own.

Phase 1 (v8.0.11) - Sort with what is on disk (all three modes):

- Drag-and-drop repair from 10.1 first: typed drop targets, top/bottom hit bands, ghost hotspot alignment, drop-time recompute; `tests/test_drag_drop.py` green before sorter work builds on drag behavior.
- Theme backdrop cleanup and Download Center header responsiveness from 10.2, so the sorter UI and existing dialogs render correctly over theme images at the 1080 px minimum and in long locales.
- Download Mods label and locale refresh from 10.3, including the pauloaires pt-BR merge, README credit and 100% strict locale coverage.
- Downloader follow-ups from 10.4: fourth card-column button and active-file filter fix with archived-flag parsing and regression tests.
- Engine, snapshot builder, dialog, top-bar button, icons, locales.
- Shared mode-aware P/screen order helper wired into `_manifest_sorted_ids` and `_rule_violations`; scan parity tests for all modes.
- Sources: container/tier layout, preset membership, manifest load_after/before, requires enable suggestions and order edges, declared conflicts with component choices, shared-file winners, target mismatch, duplicate/cycle warnings, rule-gate preview.
- Folder layer: `ensure_preset` normalization and standard block order in every plan, folder exceptions/splits, folder rows in the Order tab, standalone mode-aware Restore Standard Folder Order in both context menus.
- Category policy (7.2): Joke/Funny preset folder, `category_blocked()` handling and blocked anchors, category coverage test.
- Actions: Sort Only, Sort & Apply, live radio/checkbox recompute.
- Exit: engine tests green; dialog and toolbar tests green; strict locale check 100% across nine files; idempotence test (apply then second run yields empty plan); drag a preset folder then Auto-Sort restores canonical P layout (mirrored on Ryujinx); standalone restore does not mark unapplied when already standard; manual pass on a real Recomp list and one Eden/Ryujinx list with scan-after-Apply parity.

Phase 2 (v8.0.12) - Masterlist and user control:

- `masterlist.json` migrated from `KNOWN_MODS` and `MEMBER_ORDER`; validation tests; spec data entry; effective-rules merge into validation and rule gate.
- Curated extras: known conflict pairs and priorities (for example HD Project vs trimmed HD flavors), patch_for edges, missing load edges.
- Pins in the row context menu, config persistence, Undo Auto-Sort in More with invalidation rules.
- Exit: masterlist/mod_presets drift test green; pin tests prove direct-mod slot anchoring and pin-vs-100 behavior; undo restores order, enabled map and folder state.

Phase 3 (v8.0.13) - Convenience and learning:

- Learned rules: compare current P order against the last Auto-Sort baseline; row context menu offers "Always load X after/before Y" at strength 90. Stored per folder key with wildcard migration, duplicate suppression, alias resolution after renumbering, and status confirmation.
- Baseline and accent prompt: persist last sorted clean order/enabled map and pending flags per mode/folder key; accent dot on Auto-Sort with pending tooltip when an install/update or new mod appears after the baseline. Never auto-applies.
- Optional "Auto-Sort after install" in More, off by default: after a successful install/update and post-install scan, opens Auto-Sort for review; conflict choices still go through the dialog.
- Masterlist refresh through app releases; per-mode masterlist tweaks implemented (`tweaks` keyed by `recomp`/`eden`/`ryujinx`) and covered by validation, lookup and plan tests.
- Phase 3 tests in `tests/test_sort_view.py`, `tests/test_sorter_masterlist.py`; locale keys for accent tooltip, learned actions, after-install toggle and statuses added across all nine catalogs.

## 15. Test plan

- `tests/test_sorter_engine.py` (pure, fast):
  - tier ladder in P and mirrored render on Ryujinx; screen/P round trips preserve disabled slots;
  - container solver: preset block order, nested preset order, tail zone, custom block moved whole on edge, soft edge splitting a block dropped with warning, hard 100 block cycle reported as folder split, pure 100 mod cycle uses current-relative-order fallback;
  - anchors: disabled and pinned fixed direct-mod slot, folder move carries anchors, newly disabled loser becomes anchor, newly enabled dependency joins sort; pin vs 90 and vs 100;
  - dependencies: enable proposal, conflict-blocked, version warning/error, blocked category, force-disabled suppression, deterministic order;
  - declared conflicts: component independent set, scores stable across choices, invalid selection flagged, weak-signal no badge, no disable cascade;
  - shared-file winners: total key with patch_depth, tie breaks, multi-contender paths, user choice strength 65, effective winner recompute after stronger edge;
  - cycles: soft weakest-edge break and warning, manifest cycle fallback, duplicate ids anchored;
  - folders: recreated/adopted/re-parented/reordered rows with from/to, folder exceptions, hooks never call trim silently;
  - idempotence: plan applied then re-run returns empty plan; determinism under shuffled dict/set inputs; rule-gate preview matches `rules_resolver.validate`.
- `tests/test_folder_restore.py`:
  - drag a preset folder then Auto-Sort restores canonical P order on Recomp/Eden and mirrored order on Ryujinx;
  - renamed and recreated preset folders behave; empty preset folders hold slots;
  - custom folders and their members survive; custom folder nested in preset stays nested;
  - standalone restore: no-op (no order change, no folder change) reports already standard and does not mark unapplied; when blocks move it preserves within-block relative order, changes cross-block flat order, and marks unapplied;
  - standalone restore on Ryujinx emits mirrored screen order; on empty folder state creates preset folders.
- `tests/test_mod_presets.py`:
  - `PRESET_FOLDERS` order has Joke/Funny between Skins and Music; exact folder label lists and empty-slot expectations updated for 13 folders; `PRESET_FOLDERS` count 13;
  - existing tests with 12 folders updated: framework/slot assertions, nested Weapons slot stays 5, Music/Bugfixes slots shift to 11/12;
  - Big Head Mode and Dance Gesture Pack classify as joke; MHXX-Recomp blocked before manifest category, aliases and KNOWN_MODS; `category_blocked` returns reason;
  - coverage check over a checked-in live category list (24 active root/leaf pairs); root-only Content/Equipment/Technical stay unclassified.
- `tests/test_sorter_masterlist.py`: schema, duplicate ids, unknown refs, exact vs opt-in substring match, ambiguous match warning and no guess, priority tie-break, target exclusion, patch_for missing/disabled target, KNOWN_MODS/MEMBER_ORDER parity, effective-rules merge precedence, spec data loading under frozen path.
- `tests/test_sort_dialog.py` (offscreen): summary counts, radio/toggle change recomputes order, component invalid selection disables Sort & Apply, dependency checkbox flows into enabled map, Sort Only vs Sort & Apply emit the right calls, empty plan closes with status only, rule gate blocking disables Sort & Apply, folder exception/split rows shown.
- `tests/test_drag_drop.py`: offscreen geometry tests from 10.1: flat top drop at margin/midpoint/ghost-aligned pointer; folder header top band reorders before folder, middle band enters folder, bottom band goes after; stale preview index ignored at drop; collapsed/empty preset targets; Recomp romfs downward drag; three-mode parity.
- `updates.py`, `client.py`, `demo.py`, `tests/test_gamebanana_catalog.py`: active-file filtering uses GameBanana archived state instead of global version lines; `_bIsArchived` parsing and Titanbreak/736527 regressions covered.
- `ui/download_center.py`, `ui/icons.py`, `assets/icons/view-columns4.svg`, `locales/*.json`, `tests/test_download_center_cards.py`: fourth card layout with icon, labels, grid sizing and tab order.
- Theme and toolbar layout from 10.2: solid-color backdrop pixel sampling in `DownloadCenterDialog` and main window; header children stay inside their parent and the dialog at 1080, 1320 and 1600 px in en, de and pt-BR at 100/125/150% scale; GameBanana and GitHub panes both checked.
- Toolbar wording from 10.3: localized `shell.download` in all nine catalogs, `_fit_action_row` keeps localized text and button size hint in wide mode, compact icon mode shrinks back, and the top bar switches to icons before clipping.
- Downloader layout and files from 10.4: `cards4` button right of `cards3`, exact 4-column grid settling for both GameBanana and GitHub, and active Titanbreak 1.4/1.4.1/2.3.0 files visible while archived uploads stay hidden.
- `tests/test_sort_view.py`: snapshot from stubbed view; `_apply_sort_plan` order, enabled flags and folder state saved once; `_apply_flat_order` failure reverts instead of trimming; disabled rows keep direct-mod slots; raw widget sync; mode/path change discards dialog; undo invalidation.
- `tests/test_toolbar_buttons.py`: add `auto_sort_btn` to alignment asserts.
- Regression: full offscreen suite (289+ tests), `python scripts/locales.py check --strict` 100% across 9 locales.
- Manual: build fixture list of 30+ real MHGU mod names with fake manifests covering load_after, requires, conflicts and overlaps; run all three modes; verify Apply output (`load_order.txt` line order and `# off:` intact, Eden/Ryujinx prefix numbering and `~` disabled), re-scan stability, and Ryujinx no ORDER_VIOLATION warnings after Auto-Sort.

## 16. Decisions

Resolved in v5 for internal consistency (reversible if the user prefers another product behavior):

- D1, Ryujinx tier direction. Standard layout and tier ladder are defined in P; Ryujinx renders the mirrored layout because earlier wins and screen is reverse(P). The alternative (Frameworks always at top on screen) would make tiers no longer imply shared-file winners on Ryujinx, so v5 rejects it.
- D2, Custom folders. Opaque blocks moved whole recursively; soft edges that would split them are dropped with warning; only a hard strength-100 manifest rule may force a listed folder split.
- D3, Weak hard-conflict ties. Default selection is deterministic from the full score plus current winner then id, with no Recommended badge; component UI lets the user choose.
- D4, User ordering rules vs manifest load rules. Manifest 100 wins; user rule dropped with a warning and contradiction row; a future `load_overrides` list could let user rules win if desired.
- D5, Joke/Funny. Becomes the 13th preset folder `joke` after Skins and before Music; Big Head Mode moves to joke in KNOWN_MODS; Dance Gesture Pack resolves as joke; grouping under Other/Misc was considered as a GameBanana taxonomy option only.
- D6, MHXX-Recomp. Blocked category (`BLOCKED_CATEGORIES`), checked before all classification sources. Blocked mods are Auto-Sort anchors with a warning, never auto-slotted and never auto-enabled. GameBanana cleanup: resubmit the three mods to the MHXX page, then delete the empty category through Admin.
- D7, Folder layout vs load rules. Hard manifest rules outrank standard folder layout; block reorders are listed folder exceptions, and unavoidable hard splits are listed folder splits. Layout preference 0 never causes a rule to be dropped.
- D8, Manual membership. Auto-Sort respects existing folder membership, including manual wrong-preset placement; only unassigned loose mods are auto-slotted. Sort into Preset Folders keeps its reclassifying behavior.

No blocking open decisions remain for Phase 1.

## 17. What is reused vs new

| Reused | New |
| --- | --- |
| `_rules_snapshot`, `_load_mod_rules`, `_rule_violations` | sorter engine and plan model; mode-aware P/screen order helper |
| `mod_presets` classification and tier tables | masterlist format, loader, effective-rules merge; `category_blocked()` and blocked-anchor warnings |
| `mod_folders` clean/flatten/project helpers | container/unit solver, folder changes and exceptions/splits, anchor-slot handling |
| `mod_presets.order_preset_blocks` and `ensure_preset` | mode-aware standard order wrapper, folder diff rows, standalone restore command |
| `recomp.conflict_view` / `emulator.conflicts` | conflict components, total winner key, effective winner recompute |
| `rules_resolver.order_with_load_rules` behavior | mode-aware wrapper, requires edges, pins, tier/layout preferences |
| `_apply_flat_order`, `_after_order_change`, `_set_mod_enabled` | sort dialog, snapshot builder, `_apply_sort_plan` with folder-state install and rollback |
| Existing theme, icon pipeline, locale pipeline | about 45 `sorter.*` keys plus `menu.restore_preset_order`, `auto-sort.svg` |
