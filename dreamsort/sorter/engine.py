# auto-sort engine, pure python

import copy
import heapq

from .. import mod_folders, mod_presets
from ..rules import resolver as rules_resolver
from ..rules import store as rules_store
from ..rules.versions import satisfies
from . import masterlist as masterlist_mod
from .model import (
    STRENGTH_MANIFEST, STRENGTH_REQUIRES, STRENGTH_USER_RULE,
    STRENGTH_MASTERLIST, STRENGTH_USER_WINNER, STRENGTH_SHARED_FILE,
    SortPlan, SortSnapshot,
)

_SLOT = {key: slot for slot, (key, _name) in enumerate(mod_presets.PRESET_FOLDERS)}
_PRESET_KEYS = set(mod_presets.PRESET_NAMES)
_BLOCKED_LABELS = {label.casefold()
                   for label in mod_presets.BLOCKED_CATEGORIES.values()}
_BLOCKED_LABELS.add("blocked")


def _resolve(ref, aliases):
    return (aliases or {}).get(ref, ref)


def _mod_positions(screen_ids, later_wins):
    count = len(screen_ids)
    if later_wins:
        return {mod_id: index for index, mod_id in enumerate(screen_ids)}
    return {mod_id: count - 1 - index
            for index, mod_id in enumerate(screen_ids)}


def _preset_folder_key(state, folder_id):
    # deepest preset folder on the ancestor chain
    folder = mod_folders.find_folder(state, folder_id)
    seen = set()
    while folder is not None and folder["id"] not in seen:
        seen.add(folder["id"])
        key = folder.get("preset")
        if key in _PRESET_KEYS:
            return key
        folder = mod_folders.find_folder(state, folder.get("parent"))
    return None


def _tier_rank(state, mod_id):
    folder_id = state["assign"].get(mod_id)
    key = _preset_folder_key(state, folder_id) if folder_id else None
    if key in _SLOT:
        return _SLOT[key]
    return -1


def _conflicts_from_snapshot(conflicts):
    # file path -> set of contender mod ids
    groups = {}
    for holder, files in (conflicts or {}).items():
        if not isinstance(files, dict):
            continue
        for path, cell in files.items():
            if isinstance(cell, dict):
                rivals = cell.get("rivals") or ()
            else:
                rivals = cell or ()
            members = {holder} | set(rivals)
            members.discard("")
            if len(members) >= 2:
                groups.setdefault(path, set()).update(members)
    return groups


def _declared_pairs(mods, enabled, rules, aliases, canon, mod_for_canon):
    # (a, b) conflict pairs among enabled mods
    pairs = set()
    for mod_id in mods:
        if not enabled.get(mod_id):
            continue
        rule = rules.get(canon[mod_id])
        if rule is None:
            continue
        for ref, constraint in (rule.conflicts or {}).items():
            target = _resolve(ref, aliases)
            other = mod_for_canon.get(target)
            if other is None or other == mod_id or not enabled.get(other):
                continue
            other_rule = rules.get(canon[other])
            version = other_rule.version if other_rule else None
            match, _warn = satisfies(version, constraint)
            if match:
                pairs.add(tuple(sorted((mod_id, other))))
    return pairs


def _components(nodes, pairs):
    adjacency = {node: set() for node in nodes}
    for a, b in pairs:
        if a in adjacency and b in adjacency:
            adjacency[a].add(b)
            adjacency[b].add(a)
    seen = set()
    out = []
    for node in sorted(nodes):
        if node in seen or not adjacency[node]:
            continue
        stack = [node]
        comp = []
        seen.add(node)
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for other in adjacency[cur]:
                if other not in seen:
                    seen.add(other)
                    stack.append(other)
        out.append(sorted(comp))
    return out, adjacency


def _independent_set(component, adjacency, scores):
    # exact best independent set for small components, greedy fallback
    comp = sorted(component)
    if len(comp) <= 18:
        best = [None]

        def walk(index, chosen):
            if index == len(comp):
                total = [0, 0, 0, 0]
                for mod_id in chosen:
                    score = scores[mod_id]
                    for pos in range(4):
                        total[pos] += score[pos]
                key = (tuple(total), len(chosen),
                       tuple(sorted(chosen)))
                if best[0] is None or key > best[0][0]:
                    best[0] = (key, list(chosen))
                return
            node = comp[index]
            walk(index + 1, chosen)
            if all(other not in chosen for other in adjacency[node]):
                walk(index + 1, chosen + [node])

        walk(0, [])
        return best[0][1], best[0][0]
    chosen = []
    order = sorted(comp, key=lambda m: (tuple(-x for x in scores[m]), m))
    for node in order:
        if all(other not in chosen for other in adjacency[node]):
            chosen.append(node)
    total = [0, 0, 0, 0]
    for mod_id in chosen:
        for pos in range(4):
            total[pos] += scores[mod_id][pos]
    return chosen, (tuple(total), len(chosen), tuple(sorted(chosen)))


def _topo_order(entries, edges, base_key):
    # stable Kahn topo; cycles fall back to the baseline order
    adjacency = {entry: set() for entry in entries}
    indegree = {entry: 0 for entry in entries}
    for source, target in edges:
        if source not in adjacency or target not in adjacency:
            continue
        if source == target or target in adjacency[source]:
            continue
        adjacency[source].add(target)
        indegree[target] += 1
    ready = [(base_key[entry], entry) for entry in entries if indegree[entry] == 0]
    heapq.heapify(ready)
    out = []
    while ready:
        _key, entry = heapq.heappop(ready)
        out.append(entry)
        for target in adjacency[entry]:
            indegree[target] -= 1
            if indegree[target] == 0:
                heapq.heappush(ready, (base_key[target], target))
    if len(out) < len(entries):
        placed = set(out)
        out.extend(sorted((entry for entry in entries if entry not in placed),
                          key=lambda entry: base_key[entry]))
    return out


def _has_path(adjacency, start, target):
    seen = {start}
    stack = [start]
    while stack:
        current = stack.pop()
        if current == target:
            return True
        for nxt in adjacency.get(current, ()):
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return False


def _tarjan(entries, adjacency):
    index = [0]
    indices = {}
    low = {}
    stack = []
    on_stack = set()
    components = []

    def visit(node):
        indices[node] = low[node] = index[0]
        index[0] += 1
        stack.append(node)
        on_stack.add(node)
        for nxt in sorted(adjacency.get(node, ()), key=repr):
            if nxt not in indices:
                visit(nxt)
                low[node] = min(low[node], low[nxt])
            elif nxt in on_stack:
                low[node] = min(low[node], indices[nxt])
        if low[node] == indices[node]:
            comp = []
            while stack:
                item = stack.pop()
                on_stack.discard(item)
                comp.append(item)
                if item == node:
                    break
            components.append(comp)

    for entry in entries:
        if entry not in indices:
            visit(entry)
    return components


class _Builder:
    def __init__(self, snapshot, choices):
        self.snapshot = snapshot
        self.choices = dict(choices or {})
        self.plan = SortPlan(
            mode=snapshot.mode, later_wins=bool(snapshot.later_wins),
            folder_key=snapshot.folder_key)
        self.later_wins = bool(snapshot.later_wins)
        self.aliases = dict(snapshot.aliases or {})
        self.rules = dict(snapshot.rules or {})
        self.mods = list(dict.fromkeys(snapshot.screen_ids or []))
        self.canon = {mod_id: self.aliases.get(mod_id, mod_id)
                      for mod_id in self.mods}
        for mod_id in self.mods:
            self.aliases.setdefault(mod_id, self.canon[mod_id])
            self.aliases.setdefault(self.canon[mod_id], self.canon[mod_id])
        self.mod_for_canon = {}
        self.duplicates = set()
        for mod_id in self.mods:
            key = self.canon[mod_id]
            if key in self.mod_for_canon:
                other = self.mod_for_canon[key]
                self.duplicates.add(other)
                self.duplicates.add(mod_id)
            else:
                self.mod_for_canon[key] = mod_id
        self.target = snapshot.target or rules_store.target_for_mode(
            snapshot.mode)
        self.identities = snapshot.identities or {}
        self.ml = masterlist_mod.coerce(snapshot.masterlist)
        self.master_matches = {}
        self.master_excluded = set()
        self.master_entry_by_mod = {}
        self.priority = {mod_id: 0 for mod_id in self.mods}
        self.patch_depth = {mod_id: 0 for mod_id in self.mods}
        if self.ml is not None:
            merged_rules, merged_aliases, matches, excluded, warnings = (
                masterlist_mod.apply(self.rules, self.aliases,
                                     self.identities, self.target, self.ml,
                                     mode=self.snapshot.mode))
            self.rules = merged_rules
            self.aliases = merged_aliases
            self.master_matches = matches
            self.master_excluded = set(excluded)
            self.plan.warnings.extend(warnings)
            for mod_id in self.mods:
                entry = matches.get(self.canon[mod_id])
                if entry is not None:
                    self.master_entry_by_mod[mod_id] = entry
                    self.priority[mod_id] = entry.priority
            self._compute_patch_depths()
        self.state = mod_folders.clean_state(
            copy.deepcopy(snapshot.folders or {}))
        self.old_state = copy.deepcopy(self.state)
        self.old_state = mod_folders.clean_state(self.old_state)
        self.old_ids = {folder["id"] for folder in self.old_state["folders"]}
        self.old_preset_by_id = {
            folder["id"]: folder.get("preset")
            for folder in self.old_state["folders"]}
        self.enabled = {mod_id: bool(snapshot.enabled.get(mod_id, True))
                        for mod_id in self.mods}
        self.blocked = {}
        for mod_id in self.mods:
            reason = (snapshot.blocked or {}).get(mod_id)
            entry = self.master_entry_by_mod.get(mod_id)
            if not reason and entry is not None and (
                    entry.category.casefold() in _BLOCKED_LABELS
                    or mod_presets.normalize(entry.category)
                    in mod_presets.BLOCKED_CATEGORIES):
                reason = (mod_presets.BLOCKED_CATEGORIES.get(
                    mod_presets.normalize(entry.category))
                    or entry.category)
            if not reason:
                reason = mod_presets.category_blocked(
                    self.identities.get(mod_id))
            if reason:
                self.blocked[mod_id] = reason
        self.screen_index = {mod_id: index for index, mod_id
                             in enumerate(self.snapshot.screen_ids)}
        self.p_index = _mod_positions(self.mods, bool(snapshot.later_wins))
        self.tier = {mod_id: _tier_rank(self.state, mod_id)
                     for mod_id in self.mods}
        self.folder_ids = {}
        self.edge_list = []
        self.accepted_edges = []
        self.solver_warnings = []
        self.folder_exceptions = []
        self.soft_pin_warnings = []

    def _compute_patch_depths(self):
        edges = {}
        for entry in self.ml.entries:
            targets = []
            for ref in entry.patch_for:
                target = self.ml.get(ref)
                if target is not None:
                    targets.append(target.id)
            edges[entry.id] = targets
        color = {}
        path = []
        cycle = set()

        def visit(node):
            color[node] = 1
            path.append(node)
            for nxt in edges.get(node, ()):
                state = color.get(nxt, 0)
                if state == 0:
                    visit(nxt)
                elif state == 1 and nxt in path:
                    cycle.update(path[path.index(nxt):])
            path.pop()
            color[node] = 2

        for entry in self.ml.entries:
            if color.get(entry.id, 0) == 0:
                visit(entry.id)
        self.patch_cycle = set(cycle)
        for node in sorted(cycle):
            self.plan.warnings.append({
                "kind": "patch_for_cycle", "mod": node})
        memo = {}

        def depth(node, visiting=()):
            if node in cycle:
                return 0
            if node in memo:
                return memo[node]
            if node in visiting:
                return 0
            options = edges.get(node) or []
            if not options:
                memo[node] = 0
                return 0
            value = 1
            for target in options:
                value = max(value, 1 + depth(target, visiting + (node,)))
            memo[node] = value
            return value

        for mod_id in self.mods:
            entry = self.master_entry_by_mod.get(mod_id)
            if entry is not None:
                self.patch_depth[mod_id] = depth(entry.id)

    # folders and classification

    def prepare_folders(self):
        self.folder_ids = mod_presets.ensure_preset(self.state)
        for folder in self.state["folders"]:
            folder.pop("anchor", None)
        for mod_id in self.mods:
            if mod_id in self.blocked:
                continue
            current = self.state["assign"].get(mod_id)
            if mod_folders.find_folder(self.state, current) is not None:
                continue
            canonical = self.canon[mod_id]
            if self.ml is not None and canonical in self.master_matches:
                entry = self.master_matches[canonical]
                key = (mod_presets.normalize_category(entry.category)
                       or (entry.category if entry.category in self.folder_ids
                           else None))
            elif self.ml is not None and canonical in self.master_excluded:
                key = mod_presets.classify_fallback(
                    self.identities.get(mod_id) or {})
            else:
                key = mod_presets.classify(self.identities.get(mod_id) or {})
            if key in self.folder_ids:
                self.state["assign"][mod_id] = self.folder_ids[key]
        self.tier = {mod_id: _tier_rank(self.state, mod_id)
                     for mod_id in self.mods}

    # conflicts, requirements

    def _enabled_true(self):
        return {mod_id for mod_id in self.mods if self.enabled.get(mod_id)
                and mod_id not in self.blocked}

    def _dependency_counts(self, enabled_true):
        closure = {}
        for mod_id in enabled_true:
            seen = set()
            stack = [mod_id]
            while stack:
                cur = stack.pop()
                rule = self.rules.get(self.canon.get(cur, cur))
                if rule is None:
                    continue
                for ref in (rule.requires or {}):
                    target = _resolve(ref, self.aliases)
                    other = self.mod_for_canon.get(target)
                    if other is None or other == mod_id or other in seen:
                        continue
                    seen.add(other)
                    stack.append(other)
            closure[mod_id] = seen
        counts = {mod_id: 0 for mod_id in enabled_true}
        for dependent, deps in closure.items():
            for target in deps:
                if target in counts:
                    counts[target] += 1
        return counts

    def resolve_declared_conflicts(self):
        enabled_true = self._enabled_true()
        pairs = _declared_pairs(self.mods, self.enabled, self.rules,
                                self.aliases, self.canon, self.mod_for_canon)
        pairs = {(a, b) for a, b in pairs
                 if a in enabled_true and b in enabled_true}
        components, adjacency = _components(sorted(enabled_true), pairs)
        self.conflict_pairs = pairs
        self.conflict_adjacency = adjacency
        counts = self._dependency_counts(enabled_true)
        scores = {}
        weak_needed = {}
        for mod_id in enabled_true:
            rule = self.rules.get(self.canon[mod_id])
            targets = tuple(getattr(rule, "targets", ()) or ())
            target_ok = 0
            if not targets or (self.target and self.target in targets):
                target_ok = 1
            priority = self.priority.get(mod_id, 0)
            pos = self.p_index.get(mod_id, self.screen_index.get(mod_id, 0))
            scores[mod_id] = (counts.get(mod_id, 0), target_ok, priority, pos)
            weak_needed[mod_id] = pos
        force_disabled = {mod_id for mod_id in self.choices.get("disabled", ())
                          if mod_id in self.enabled}
        self.conflict_disabled = set()
        keep_choices = self.choices.get("keep") or {}
        self.components_info = []
        for comp in components:
            comp_key = "|".join(comp)
            recommended, best_key = _independent_set(comp, adjacency, scores)
            if comp_key in keep_choices:
                chosen = [mod_id for mod_id in keep_choices[comp_key]
                          if mod_id in comp]
            else:
                chosen = [mod_id for mod_id in recommended
                          if mod_id not in force_disabled]
            chosen = [mod_id for mod_id in chosen
                      if mod_id not in force_disabled]
            strong = False
            if len(comp) > 1:
                signals = {mod_id: scores[mod_id][:3] for mod_id in comp}
                if len(set(signals.values())) > 1:
                    strong = True
            selected_set = set(chosen)
            for mod_id in comp:
                if mod_id in selected_set and mod_id not in force_disabled:
                    self.enabled[mod_id] = True
                else:
                    self.enabled[mod_id] = False
                    if mod_id in enabled_true:
                        self.conflict_disabled.add(mod_id)
            self.components_info.append({
                "component": comp_key,
                "mods": list(comp),
                "recommended": list(recommended),
                "chosen": list(chosen),
                "strong": strong,
                "key": best_key,
            })
        for mod_id in force_disabled:
            self.enabled[mod_id] = False
            if mod_id in enabled_true:
                self.conflict_disabled.add(mod_id)
        self.force_disabled = force_disabled
        # any selection leaving both ends active is reported and blocks apply
        for a, b in sorted(pairs):
            if self.enabled.get(a) and self.enabled.get(b):
                self.plan.selection_errors.append(
                    "%s and %s cannot be enabled together" % (a, b))

    def _target_mod(self, canonical):
        target = self.mod_for_canon.get(canonical)
        if target is None or target in self.duplicates:
            return None
        return target

    def resolve_dependencies(self):
        installed = {_resolve(identity, self.aliases)
                     for identity in (self.snapshot.installed or ())}
        for mod_id in self.mods:
            installed.add(self.canon[mod_id])
            installed.add(mod_id)
        self.installed_canonical = installed
        enable_choices = self.choices.get("enable") or {}
        screen_order = [mod_id for mod_id in self.mods
                        if self.enabled.get(mod_id)]
        rows = []
        for mod_id in screen_order:
            if mod_id in self.blocked or mod_id in self.duplicates:
                continue
            rule = self.rules.get(self.canon[mod_id])
            if rule is None:
                continue
            for ref, constraint in (rule.requires or {}).items():
                target_c = _resolve(ref, self.aliases)
                target_mod = self._target_mod(target_c)
                display = target_mod or target_c
                if target_c not in installed and target_mod is None:
                    rows.append({
                        "mod_id": mod_id, "action": "missing",
                        "ref": target_c, "name": display,
                        "reason": "not installed", "severity": "warning",
                    })
                    continue
                target_rule = self.rules.get(target_c)
                version = target_rule.version if target_rule else None
                ok, warn = satisfies(version, constraint)
                if not ok:
                    rows.append({
                        "mod_id": mod_id, "action": "version",
                        "ref": target_c, "name": display,
                        "reason": "%s %s" % (constraint, version or ""),
                        "severity": "warning" if warn else "error",
                        "blocked": not warn,
                    })
                    if not warn:
                        continue
                if target_mod is None:
                    continue
                if target_mod in self.blocked:
                    rows.append({
                        "mod_id": mod_id, "action": "blocked_category",
                        "ref": target_c, "name": display,
                        "reason": self.blocked[target_mod],
                        "severity": "warning",
                    })
                    continue
                if self.enabled.get(target_mod):
                    continue
                if target_mod in self.conflict_disabled or target_mod in self.force_disabled:
                    rows.append({
                        "mod_id": mod_id, "action": "blocked",
                        "ref": target_c, "name": display,
                        "reason": "disabled by conflict choice",
                        "severity": "warning",
                    })
                    continue
                rival = next((other for other in sorted(self.enabled)
                              if self.enabled.get(other)
                              and tuple(sorted((target_mod, other)))
                              in self.conflict_pairs), None)
                if rival is not None:
                    rows.append({
                        "mod_id": mod_id, "action": "blocked",
                        "ref": target_c, "name": display,
                        "reason": "conflicts with %s" % rival,
                        "severity": "warning",
                    })
                    continue
                accepted = enable_choices.get(target_mod, True)
                if accepted:
                    self.enabled[target_mod] = True
                rows.append({
                    "mod_id": mod_id, "action": "enable",
                    "target": target_mod,
                    "ref": target_c, "name": display,
                    "reason": "required by %s" % mod_id,
                    "severity": "info", "accepted": bool(accepted),
                })
        self.plan.dependencies = rows

    # edges and solving

    def current_edges(self):
        # all order edges at mod level, before anchors/pins are applied
        edges = {}

        def add(source, target, strength):
            if source is None or target is None or source == target:
                return
            if strength < 0:
                return
            key = (source, target)
            if strength > edges.get(key, -1):
                edges[key] = strength

        enabled = {mod_id for mod_id in self.mods if self.enabled.get(mod_id)
                   and mod_id not in self.blocked
                   and mod_id not in self.duplicates}
        self.enabled_sortable_candidates = enabled
        # manifest load rules (strength 100)
        for mod_id in enabled:
            rule = self.rules.get(self.canon[mod_id])
            if rule is None:
                continue
            for ref in (rule.load_after or ()):
                target_c = _resolve(ref, self.aliases)
                other = self._target_mod(target_c)
                if other is None:
                    if target_c not in self.installed_canonical:
                        self.plan.warnings.append({
                            "kind": "missing_ref", "mod": mod_id, "ref": ref})
                    continue
                if other in enabled:
                    add(other, mod_id, STRENGTH_MANIFEST)
            for ref in (rule.load_before or ()):
                target_c = _resolve(ref, self.aliases)
                other = self._target_mod(target_c)
                if other is None:
                    if target_c not in self.installed_canonical:
                        self.plan.warnings.append({
                            "kind": "missing_ref", "mod": mod_id, "ref": ref})
                    continue
                if other in enabled:
                    add(mod_id, other, STRENGTH_MANIFEST)
            for ref in (rule.requires or ()):
                target_c = _resolve(ref, self.aliases)
                other = self._target_mod(target_c)
                if other is not None and other in enabled:
                    add(other, mod_id, STRENGTH_REQUIRES)
        # curated masterlist load and patch edges (strength 70)
        installed = self.installed_canonical
        for mod_id in sorted(enabled):
            entry = self.master_entry_by_mod.get(mod_id)
            if entry is None:
                continue
            for ref in entry.load_after:
                target_c = _resolve(ref, self.aliases)
                other = self._target_mod(target_c)
                if other is None:
                    if target_c not in installed:
                        self.plan.warnings.append({
                            "kind": "missing_ref", "mod": mod_id, "ref": ref})
                    continue
                if other in enabled:
                    add(other, mod_id, STRENGTH_MASTERLIST)
            for ref in entry.load_before:
                target_c = _resolve(ref, self.aliases)
                other = self._target_mod(target_c)
                if other is None:
                    if target_c not in installed:
                        self.plan.warnings.append({
                            "kind": "missing_ref", "mod": mod_id, "ref": ref})
                    continue
                if other in enabled:
                    add(mod_id, other, STRENGTH_MASTERLIST)
            for ref in entry.patch_for:
                target_c = _resolve(ref, self.aliases)
                other = self._target_mod(target_c)
                target_entry = self.ml.get(ref)
                if entry.id in self.patch_cycle or (
                        target_entry is not None
                        and target_entry.id in self.patch_cycle):
                    continue
                if other is None:
                    if target_c not in installed:
                        self.plan.warnings.append({
                            "kind": "patch_for_missing", "mod": mod_id,
                            "ref": ref})
                    continue
                if other in self.blocked:
                    self.plan.warnings.append({
                        "kind": "patch_for_blocked", "mod": mod_id,
                        "ref": ref, "target": other,
                        "reason": self.blocked.get(other)})
                    continue
                if not self.enabled.get(other):
                    self.plan.warnings.append({
                        "kind": "patch_for_disabled", "mod": mod_id,
                        "ref": ref, "target": other})
                    continue
                if other in enabled:
                    add(other, mod_id, STRENGTH_MASTERLIST)
        # user ordering rules (strength 90, lose to manifest and pins)
        for row in getattr(self.snapshot, "user_rules", None) or ():
            if not isinstance(row, dict):
                continue
            raw_mod = row.get("mod")
            if not raw_mod:
                continue
            if raw_mod in self.mods:
                mod_id = raw_mod
            else:
                mod_id = self._target_mod(
                    _resolve(str(raw_mod), self.aliases))
                if mod_id is None:
                    continue
            for field_name, reverse in (("after", False), ("before", True)):
                ref = row.get(field_name)
                if not ref:
                    continue
                target_c = _resolve(str(ref), self.aliases)
                other = self._target_mod(target_c)
                if other is None:
                    if target_c not in installed:
                        self.plan.warnings.append({
                            "kind": "user_rule_missing", "mod": mod_id,
                            "ref": ref})
                    continue
                if other not in enabled:
                    continue
                if mod_id not in enabled:
                    continue
                if reverse:
                    add(mod_id, other, STRENGTH_USER_RULE)
                else:
                    add(other, mod_id, STRENGTH_USER_RULE)
        # shared file heuristic winners (strength 60 / 65)
        file_groups = _conflicts_from_snapshot(self.snapshot.conflicts)
        grouped = {}
        for path, members in file_groups.items():
            contenders = sorted(m for m in members if m in enabled)
            if len(contenders) < 2:
                continue
            winner = max(contenders, key=lambda mod_id: (
                self.patch_depth.get(mod_id, 0),
                self.tier.get(mod_id, -1),
                self.priority.get(mod_id, 0),
                self.p_index.get(mod_id, 0), mod_id))
            current_winner = max(contenders, key=lambda mod_id: (
                self.p_index.get(mod_id, 0), mod_id))
            grouped.setdefault(tuple(contenders), {
                "files": [], "winner": winner,
                "current_winner": current_winner})
            grouped[tuple(contenders)]["files"].append(path)
        winners_choice = self.choices.get("winners") or {}
        self.file_groups = {}
        for contenders, info in sorted(grouped.items()):
            group_key = "|".join(contenders)
            chosen = None
            if group_key in winners_choice:
                chosen = winners_choice.get(group_key)
            if chosen is None:
                for path in info["files"]:
                    if path in winners_choice:
                        chosen = winners_choice.get(path)
                        break
            if chosen not in contenders:
                chosen = None
            winner = chosen or info["winner"]
            strength = STRENGTH_USER_WINNER if chosen else STRENGTH_SHARED_FILE
            for other in contenders:
                if other != winner:
                    add(other, winner, strength)
            info["chosen"] = chosen
            info["winner"] = winner
            self.file_groups[contenders] = info
        self.edge_list = [(source, target, strength)
                          for (source, target), strength in edges.items()]
        return self.edge_list

    def _group_edges(self, pinned, sortable_set):
        # map mod-level edges to container unit edges, dropping pinned soft edges
        by_container = {}
        self.hard_pin_edges = []
        self.soft_pin_dropped = []
        for source, target, strength in self.edge_list:
            if strength <= 0:
                continue
            if source in pinned or target in pinned:
                if strength >= STRENGTH_MANIFEST:
                    self.hard_pin_edges.append((source, target, strength))
                else:
                    self.soft_pin_dropped.append((source, target, strength))
                continue
            if source not in sortable_set or target not in sortable_set:
                continue
            cid = self._lca(source, target)
            unit_source = self._unit_at(cid, source)
            unit_target = self._unit_at(cid, target)
            if unit_source is None or unit_target is None:
                continue
            if unit_source == unit_target:
                continue
            by_container.setdefault(cid, []).append(
                (unit_source, unit_target, strength, source, target))
        return by_container

    def _lca(self, first, second):
        def chain(mod_id):
            out = []
            folder_id = self.state["assign"].get(mod_id)
            seen = set()
            while folder_id and folder_id not in seen:
                seen.add(folder_id)
                if mod_folders.find_folder(self.state, folder_id) is None:
                    folder_id = None
                    break
                out.append(folder_id)
                folder_id = mod_folders.find_folder(
                    self.state, folder_id).get("parent")
            out.append(None)
            return out

        first_chain = chain(first)
        second_chain = set(chain(second))
        for folder_id in first_chain:
            if folder_id in second_chain:
                return folder_id
        return None

    def _unit_at(self, container_id, mod_id):
        folder_id = self.state["assign"].get(mod_id)
        if folder_id == container_id:
            return ("mod", mod_id)
        seen = set()
        cursor = folder_id
        while cursor and cursor not in seen:
            seen.add(cursor)
            folder = mod_folders.find_folder(self.state, cursor)
            if folder is None:
                break
            if folder.get("parent") == container_id:
                return ("folder", folder["id"])
            cursor = folder.get("parent")
        if container_id is None:
            return ("mod", mod_id)
        return None

    def _children(self):
        children = {None: []}
        for folder in self.state["folders"]:
            children.setdefault(folder["parent"], []).append(folder["id"])
            children.setdefault(folder["id"], [])
        return children

    def _container_mods(self):
        direct = {None: []}
        for folder in self.state["folders"]:
            direct.setdefault(folder["id"], [])
        for mod_id in self.mods:
            folder_id = self.state["assign"].get(mod_id)
            if folder_id not in direct:
                folder_id = None
            direct.setdefault(folder_id, []).append(mod_id)
        return direct

    def _entry_current_index(self, entry, subtree_mods):
        if entry[0] == "mod":
            return self.p_index.get(entry[1], 10**6)
        members = subtree_mods.get(entry[1], [])
        if not members:
            return 10**6 + self.folder_order.get(entry[1], 0)
        return min(self.p_index.get(mod_id, 10**6) for mod_id in members)

    def _baseline_key(self, container_id, entry, subtree_mods):
        folder = mod_folders.find_folder(self.state, container_id)
        parent_preset = folder.get("preset") if folder is not None else None
        current = self._entry_current_index(entry, subtree_mods)
        idx = self.folder_order.get(entry[1], 0) if entry[0] == "folder" else 0
        if entry[0] == "mod":
            mod_id = entry[1]
            if parent_preset in _PRESET_KEYS:
                rank = mod_presets.member_rank(
                    parent_preset, self.identities.get(mod_id) or {})
                return (0, 0, 0 if rank is not None else 1,
                        self.priority.get(mod_id, 0), rank or 0,
                        current, idx, mod_id)
            if container_id is None:
                return (2, 0, 0, 0, 0, current, idx, mod_id)
            return (0, 0, 0, 0, 0, current, idx, mod_id)
        child = mod_folders.find_folder(self.state, entry[1])
        child_preset = child.get("preset") if child is not None else None
        if container_id is None:
            if child_preset in _PRESET_KEYS:
                return (1, _SLOT.get(child_preset, 99), 0, 0, 0, 0, idx,
                        child["id"])
            return (2, 0, 0, 0, 0, current, idx, child["id"])
        if parent_preset in _PRESET_KEYS:
            if child_preset in _PRESET_KEYS:
                return (1, _SLOT.get(child_preset, 99), 0, 0, 0, 0, idx,
                        child["id"])
            return (0, 0, 1, 0, 0, current, idx, child["id"])
        return (0, 0, 0, 0, 0, current, idx, child["id"])

    def solve_containers(self, pinned, sortable_set, grouped_edges):
        children = self._children()
        direct = self._container_mods()
        subtree_mods = {}

        def collect(cid):
            members = list(direct.get(cid, ()))
            for child_id in children.get(cid, ()):
                members.extend(collect(child_id))
                members.extend(direct.get(child_id, ()))
            # rebuild cleanly below
            return members

        # subtree mod ids per folder in state order
        for folder in self.state["folders"]:
            subtree_mods[folder["id"]] = mod_folders.subtree_mod_ids(
                self.state, self.mods, folder["id"])

        entries_by_container = {}
        base_keys = {}

        def build(cid):
            entries = []
            for mod_id in direct.get(cid, ()):
                if mod_id in sortable_set:
                    entries.append(("mod", mod_id))
            for child_id in children.get(cid, ()):
                entries.append(("folder", child_id))
            entries_by_container[cid] = entries
            for entry in entries:
                base_keys[entry] = self._baseline_key(cid, entry, subtree_mods)
            for child_id in children.get(cid, ()):
                build(child_id)

        build(None)
        solved = {}
        all_warnings = []

        def solve_one(cid):
            entries = entries_by_container.get(cid, [])
            entry_set = set(entries)
            local = grouped_edges.get(cid, ())
            hard_map = {}
            for unit_source, unit_target, strength, _source, _target in local:
                if unit_source not in entry_set or unit_target not in entry_set:
                    continue
                if strength >= STRENGTH_MANIFEST:
                    key = (unit_source, unit_target)
                    if key not in hard_map or strength > hard_map[key]:
                        hard_map[key] = strength
            hard_edges = list(hard_map)
            hard_adj = {entry: set() for entry in entries}
            for source, target in hard_edges:
                hard_adj[source].add(target)
            cyclic_units = set()
            for comp in _tarjan(entries, hard_adj):
                if len(comp) > 1:
                    cyclic_units.update(comp)
                    all_warnings.append({
                        "kind": "manifest_cycle", "container": cid,
                        "mods": [item[1] for item in comp],
                    })
                    if any(item[0] == "folder" for item in comp):
                        for item in comp:
                            if item[0] == "folder":
                                self.folder_exceptions.append({
                                    "folder_id": item[1],
                                    "name": (mod_folders.find_folder(
                                        self.state, item[1]) or {}).get(
                                            "name", item[1]),
                                    "kind": "split",
                                    "reason": "manifest_cycle",
                                })
            accepted = set()
            for source, target in hard_edges:
                if source in cyclic_units and target in cyclic_units:
                    continue
                accepted.add((source, target))
            soft = []
            for unit_source, unit_target, strength, source_mod, target_mod in local:
                if strength >= STRENGTH_MANIFEST:
                    continue
                if unit_source in entry_set and unit_target in entry_set:
                    soft.append((strength, unit_source, unit_target,
                                 source_mod, target_mod))
            soft.sort(key=lambda row: (-row[0], repr(row[3]), repr(row[4]),
                                       repr(row[1]), repr(row[2])))
            adjacency = {entry: set() for entry in entries}
            for source, target in accepted:
                adjacency[source].add(target)
            for strength, unit_source, unit_target, source_mod, target_mod in soft:
                if unit_source == unit_target:
                    continue
                if (unit_source, unit_target) in accepted:
                    continue
                if unit_target in adjacency[unit_source] or _has_path(
                        adjacency, unit_target, unit_source):
                    all_warnings.append({
                        "kind": "soft_edge_dropped",
                        "source": source_mod, "target": target_mod,
                        "strength": strength,
                    })
                    continue
                accepted.add((unit_source, unit_target))
                adjacency[unit_source].add(unit_target)
            order = _topo_order(entries, accepted, base_keys)
            solved[cid] = order
            for child_id in children.get(cid, ()):
                solve_one(child_id)

        solve_one(None)
        self.edge_warnings = all_warnings
        return solved

    def _anchors_for(self, pinned):
        anchors = {mod_id for mod_id in self.mods
                   if not self.enabled.get(mod_id)}
        anchors |= set(self.blocked)
        anchors |= set(self.duplicates)
        anchors |= {mod_id for mod_id in pinned
                    if self.enabled.get(mod_id)}
        return anchors

    def render_screen(self, solved, anchors):
        children = self._children()
        direct = self._container_mods()
        original_direct = {}
        for mod_id in self.snapshot.screen_ids:
            folder_id = self.state["assign"].get(mod_id)
            if folder_id not in original_direct and folder_id not in direct:
                folder_id = None
            original_direct.setdefault(folder_id, []).append(mod_id)
        # slots of anchors among the direct mods of their container
        anchor_slots = {}
        for cid, original in original_direct.items():
            slots = []
            for index, mod_id in enumerate(original):
                if mod_id in anchors:
                    slots.append((index, mod_id))
            if slots:
                anchor_slots[cid] = slots

        final_entries = {}

        def build_container(cid):
            p_order = solved.get(cid, [])
            seq = list(p_order) if self.later_wins else list(reversed(p_order))
            rem_mods = [entry[1] for entry in seq if entry[0] == "mod"]
            gaps = [[] for _ in range(len(rem_mods) + 1)]
            seen_mods = 0
            for entry in seq:
                if entry[0] == "mod":
                    seen_mods += 1
                else:
                    gaps[seen_mods].append(entry)
            slots = anchor_slots.get(cid, [])
            slot_map = {}
            for index, mod_id in slots:
                slot_map.setdefault(index, []).append(mod_id)
            anchor_total = sum(len(items) for items in slot_map.values())
            total = len(rem_mods) + anchor_total
            final_direct = []
            remaining = list(rem_mods)
            for index in range(total):
                if index in slot_map:
                    final_direct.extend(slot_map[index])
                elif remaining:
                    final_direct.append(remaining.pop(0))
            if remaining:
                final_direct.extend(remaining)
            for index in sorted(slot_map):
                if index >= total:
                    final_direct.extend(slot_map[index])
            rem_set = set(rem_mods)
            out = []
            if gaps and gaps[0]:
                out.extend(gaps[0])
            seen_rem = 0
            for mod_id in final_direct:
                out.append(("mod", mod_id))
                if mod_id in rem_set:
                    seen_rem += 1
                    if seen_rem < len(gaps) and gaps[seen_rem]:
                        out.extend(gaps[seen_rem])
            final_entries[cid] = out
            for entry in out:
                if entry[0] == "folder":
                    build_container(entry[1])

        build_container(None)
        self.final_entries = final_entries
        screen = []

        def emit(cid):
            for entry in final_entries.get(cid, ()):
                if entry[0] == "mod":
                    screen.append(entry[1])
                else:
                    emit(entry[1])

        emit(None)
        # any unsorted mods not in the tree (should not happen) keep their slot
        placed = set(screen)
        for mod_id in self.mods:
            if mod_id not in placed:
                screen.append(mod_id)
        return screen

    def _pin_violations(self, screen_order, pinned):
        p_order = screen_order if self.later_wins else list(reversed(screen_order))
        pos = {mod_id: index for index, mod_id in enumerate(p_order)}
        bad = set()
        for source, target, _strength in self.hard_pin_edges:
            if source not in pos or target not in pos:
                continue
            if pos[source] >= pos[target]:
                for mod_id in (source, target):
                    if mod_id in pinned:
                        bad.add(mod_id)
        return bad

    def run(self):
        self.prepare_folders()
        self.resolve_declared_conflicts()
        self.resolve_dependencies()
        self.current_edges()
        folder_order = {}
        for index, folder in enumerate(self.state["folders"]):
            folder_order[folder["id"]] = index
        self.folder_order = folder_order
        pins = {mod_id for mod_id in (self.snapshot.pins or ())
                if self.enabled.get(mod_id) and mod_id not in self.blocked
                and mod_id not in self.duplicates}
        screen_order = []
        solved = {}
        anchors = set()
        for _attempt in range(4):
            anchors = self._anchors_for(pins)
            sortable = {mod_id for mod_id in self.mods
                        if self.enabled.get(mod_id)
                        and mod_id not in anchors}
            grouped = self._group_edges(pins, sortable)
            solved = self.solve_containers(pins, sortable, grouped)
            screen_order = self.render_screen(solved, anchors)
            bad_pins = self._pin_violations(screen_order, pins)
            if not bad_pins:
                break
            for mod_id in sorted(bad_pins):
                self.plan.warnings.append({
                    "kind": "pin_ignored", "mod": mod_id,
                    "strength": STRENGTH_MANIFEST,
                })
            pins -= bad_pins
        self.pins = pins
        self.anchors = anchors
        self.screen_order = screen_order
        # pinned soft edges are reported once at the final pin set
        for source, target, strength in self.soft_pin_dropped:
            pinned_mod = source if source in pins else target
            if pinned_mod not in pins:
                continue
            other_mod = target if pinned_mod == source else source
            self.plan.warnings.append({
                "kind": "pin_soft_edge", "mod": pinned_mod,
                "other": other_mod, "strength": strength,
            })
        # solver warnings after pin resolution
        self.plan.warnings.extend(self.edge_warnings)
        self.finish(screen_order)
        return self.plan

    def finish(self, screen_order):
        plan = self.plan
        plan.screen_order = list(screen_order)
        plan.enabled = dict(self.enabled)
        plan.folder_state = copy.deepcopy(self.state)
        # projection should now be exact
        projected = mod_folders.order_ids(self.state, screen_order)
        if projected != screen_order:
            plan.warnings.append({"kind": "projection_mismatch",
                                  "projected": projected,
                                  "wanted": screen_order})
        # blocked warnings
        for mod_id in sorted(self.blocked):
            plan.warnings.append({
                "kind": "blocked_category", "mod": mod_id,
                "reason": self.blocked[mod_id],
            })
        # duplicate canonical ids
        if self.duplicates:
            plan.warnings.append({
                "kind": "duplicate_ids",
                "mods": sorted(self.duplicates),
            })
        # conflict rows
        self._conflict_rows(screen_order)
        # folder changes and exceptions
        self._folder_rows(screen_order)
        self._moves(screen_order)
        self._rule_gate(screen_order)

    def _conflict_rows(self, screen_order):
        plan = self.plan
        for info in self.components_info:
            plan.conflicts.append({
                "kind": "exclusive",
                "component": info["component"],
                "mods": info["mods"],
                "recommended": info["recommended"],
                "chosen": info["chosen"],
                "strong": info["strong"],
                "active": [mod_id for mod_id in info["mods"]
                           if self.enabled.get(mod_id)],
            })
        p_order = screen_order if self.later_wins else list(reversed(screen_order))
        pos = {mod_id: index for index, mod_id in enumerate(p_order)}
        for contenders, info in sorted(self.file_groups.items()):
            effective = max(contenders, key=lambda mod_id: (
                pos.get(mod_id, -1), mod_id))
            chosen = info.get("chosen")
            if chosen and effective != chosen:
                plan.warnings.append({
                    "kind": "choice_not_honored", "chosen": chosen,
                    "winner": effective,
                })
            if effective == info["current_winner"] and not chosen:
                continue
            plan.conflicts.append({
                "kind": "file",
                "mods": list(contenders),
                "files": sorted(info["files"]),
                "count": len(info["files"]),
                "current_winner": info["current_winner"],
                "effective_winner": effective,
                "chosen": chosen,
            })

    def _folder_rows(self, screen_order):
        plan = self.plan
        old_rows = mod_folders.flatten(self.old_state,
                                       self.snapshot.screen_ids)
        new_rows = mod_folders.flatten(self.state, screen_order)
        old_order = {}
        old_parent = {}
        for index, row in enumerate(old_rows):
            if row["kind"] == "folder":
                folder = row["folder"]
                old_order[folder["id"]] = index + 1
                old_parent[folder["id"]] = folder["parent"]
        new_order = {}
        new_parent = {}
        for index, row in enumerate(new_rows):
            if row["kind"] == "folder":
                folder = row["folder"]
                new_order[folder["id"]] = index + 1
                new_parent[folder["id"]] = folder["parent"]
        for folder in self.state["folders"]:
            folder_id = folder["id"]
            before_preset = self.old_preset_by_id.get(folder_id)
            after_preset = folder.get("preset")
            action = None
            if folder_id not in self.old_ids:
                action = "recreated" if after_preset else "created"
            elif not before_preset and after_preset:
                action = "adopted"
            elif old_parent.get(folder_id) != new_parent.get(folder_id):
                action = "nested" if new_parent.get(folder_id) else "moved"
            elif old_order.get(folder_id) != new_order.get(folder_id):
                action = "reordered"
            if action is None:
                continue
            if action == "created" and not after_preset:
                # custom folders are untouched by normalization
                continue
            from_order = old_order.get(folder_id)
            to_order = new_order.get(folder_id)
            if action not in ("recreated", "created", "adopted") \
                    and from_order == to_order:
                continue
            plan.folders.append({
                "folder_id": folder_id,
                "name": folder["name"],
                "action": action,
                "from": {"parent": old_parent.get(folder_id),
                         "order": from_order},
                "to": {"parent": new_parent.get(folder_id),
                       "order": to_order},
            })
        # preset sibling order deviations
        self._folder_exceptions(screen_order, new_rows)

    def _folder_exceptions(self, screen_order, new_rows):
        # compare preset folders at each parent with canonical slot order
        children = {}
        for folder in self.state["folders"]:
            if folder.get("preset") in _PRESET_KEYS:
                children.setdefault(folder["parent"], []).append(folder)
        seen_order = []
        for row in new_rows:
            if row["kind"] == "folder":
                folder = row["folder"]
                if folder.get("preset") in _PRESET_KEYS:
                    seen_order.append(folder)
        for parent, folders in children.items():
            entries = self.final_entries.get(parent, ())
            actual = [entry[1] for entry in entries
                      if entry[0] == "folder"
                      and (mod_folders.find_folder(self.state, entry[1])
                           or {}).get("preset") in _PRESET_KEYS]
            if not self.later_wins:
                actual = list(reversed(actual))
            expected = [folder["id"] for folder in sorted(
                folders, key=lambda f: _SLOT.get(f.get("preset"), 99))]
            if actual == expected:
                continue
            for position, folder_id in enumerate(expected):
                if folder_id in actual and actual.index(folder_id) == position:
                    continue
                existing = next((row for row in self.folder_exceptions
                                 if row["folder_id"] == folder_id
                                 and row["kind"] == "block_order"), None)
                if existing:
                    continue
                folder = mod_folders.find_folder(self.state, folder_id)
                self.folder_exceptions.append({
                    "folder_id": folder_id,
                    "name": folder["name"] if folder else folder_id,
                    "kind": "block_order",
                    "reason": "order_rule",
                })
        # merge split rows collected while solving
        existing_keys = {(row["folder_id"], row["kind"])
                         for row in self.plan.folder_exceptions}
        for row in self.folder_exceptions:
            key = (row["folder_id"], row["kind"])
            if key in existing_keys:
                continue
            self.plan.folder_exceptions.append(row)
            existing_keys.add(key)

    def _moves(self, screen_order):
        plan = self.plan
        old_pos = {mod_id: index for index, mod_id
                   in enumerate(self.snapshot.screen_ids)}
        by_mod = {}
        for source, target, strength in self.edge_list:
            by_mod.setdefault(source, []).append(
                (strength, "before", target))
            by_mod.setdefault(target, []).append(
                (strength, "after", source))
        for index, mod_id in enumerate(screen_order):
            old_index = old_pos.get(mod_id)
            if old_index is None or old_index == index:
                continue
            reasons = []
            for strength, side, other in sorted(
                    by_mod.get(mod_id, ()),
                    key=lambda row: (-row[0], row[2])):
                if len(reasons) >= 2:
                    break
                reasons.append({
                    "kind": "edge", "strength": strength,
                    "side": side, "other": other,
                })
            if not reasons:
                if not self.enabled.get(mod_id):
                    reasons.append({"kind": "disabled"})
                elif mod_id in self.blocked:
                    reasons.append({"kind": "blocked"})
                else:
                    reasons.append({"kind": "layout"})
            plan.moves.append({
                "mod_id": mod_id,
                "old_index": old_index + 1,
                "new_index": index + 1,
                "reasons": reasons[:2],
            })

    def _rule_gate(self, screen_order):
        plan = self.plan
        installed = set(self.installed_canonical)
        enabled = {self.canon[mod_id] for mod_id in self.mods
                   if self.enabled.get(mod_id)}
        order = [self.canon[mod_id] for mod_id in screen_order]
        if not self.later_wins:
            order = list(reversed(order))
        violations = rules_resolver.validate(
            installed, enabled, self.rules, self.aliases, order,
            target=self.target)
        plan.rule_gate = [{
            "kind": v.kind, "severity": v.severity,
            "mod": v.mod, "message": v.message,
        } for v in violations]


def build_plan(snapshot, choices=None):
    # pure deterministic planner
    if not isinstance(snapshot, SortSnapshot):
        raise TypeError("snapshot must be a SortSnapshot")
    return _Builder(snapshot, choices).run()
