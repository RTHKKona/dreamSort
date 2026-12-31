# view rules mixin: manifest rules, overrides and gates

import os
import re
from ...gamebanana.links import read_record
from ...rules.model import ModRules, clean_folder
from ...rules import (
    forge as rules_forge, manifest as rules_manifest, resolver as rules_resolver,
    store as rules_store
)
from .common import dep_key
from ... import i18n
from .. import dialogs


class ViewRulesMixin:
    # rules: manifests, overrides and validation
    def _load_manifest_raw(self, mod_id):
        if mod_id in self._manifest_cache:
            return self._manifest_cache[mod_id]
        folder = self._mod_folder(mod_id)
        data = None
        if folder:
            data, _warnings = rules_manifest.read_manifest(folder)
        self._manifest_cache[mod_id] = data
        return data

    def _load_mod_rules(self, mod_id):
        if mod_id in self._rules_cache:
            return self._rules_cache[mod_id]
        raw = self._load_manifest_raw(mod_id)
        rules = (rules_store.rules_from_manifest(raw, self.mode)
                 if raw else None)
        folder = self._mod_folder(mod_id)
        if rules is None and folder:
            # Forge ships no manifest; recognize its on-disk layout instead
            rules = rules_forge.rules_for_folder(folder)
        record = read_record(folder) if folder else None
        if (self.mode != "recomp" and record and record.get("trimmed")):
            # trimmed arcs only load through the plugin on Switch and emulators
            rules = rules_store.with_partial_arc(
                rules or rules_store.ModRules(mod_id=mod_id))
        self._rules_cache[mod_id] = rules
        return rules

    def _rules_snapshot(self):
        # identities, not folder names: a manifest id usually differs from
        # the folder it sits in, and a dependency can be a forge plugin
        installed, enabled = set(), set()
        rules = {}
        aliases = {}
        folders = {}
        identities = {}
        for mod_id in self._order_ids():
            on = self._is_mod_enabled(mod_id)
            mod_rules = self._load_mod_rules(mod_id)
            canonical = mod_rules.mod_id if mod_rules is not None else mod_id
            if mod_rules is not None:
                rules[canonical] = mod_rules
            folder = self._mod_folder(mod_id)
            folders.setdefault(canonical, folder)
            folders.setdefault(mod_id, folder)
            for identity in (mod_id, canonical, clean_folder(mod_id),
                             clean_folder(canonical)):
                if not identity:
                    continue
                installed.add(identity)
                if on:
                    enabled.add(identity)
                aliases.setdefault(identity, canonical)
            aliases[canonical] = canonical
            record = read_record(folder) if folder else None
            if record and record.get("gb_mod_id"):
                aliases[str(record["gb_mod_id"])] = canonical
            maker = getattr(self, "_preset_identity", None)
            if callable(maker):
                try:
                    identities[mod_id] = maker(mod_id)
                except Exception:
                    identities[mod_id] = {}
            else:
                raw = self._load_manifest_raw(mod_id)
                names = [mod_id, canonical]
                if folder:
                    names.append(os.path.basename(folder.rstrip("\\/")))
                if isinstance(raw, dict):
                    names.extend([raw.get("id"), raw.get("name")])
                if record:
                    names.append(record.get("name"))
                identities[mod_id] = {
                    "category": (raw or {}).get("category", "")
                    if isinstance(raw, dict) else "",
                    "gb_mod_id": str((record or {}).get("gb_mod_id") or ""),
                    "gb_category": str((record or {}).get("gb_category") or ""),
                    "gb_super_category": str(
                        (record or {}).get("gb_super_category") or ""),
                    "names": [str(name) for name in names if name],
                }
        for entry in self._forge_plugin_identities():
            identity, path, on, plugin_raw = entry
            rules.setdefault(identity, ModRules(
                mod_id=identity,
                version=str(plugin_raw.get("version") or "").strip() or None,
                name=str(plugin_raw.get("name") or "").strip()
                or os.path.basename(path)))
            folders.setdefault(identity, path)
            installed.add(identity)
            if on:
                enabled.add(identity)
            aliases.setdefault(identity, identity)
            aliases.setdefault(clean_folder(identity), identity)
            identities.setdefault(identity, {
                "category": str(plugin_raw.get("category") or ""),
                "gb_mod_id": "",
                "names": [name for name in (
                    identity, os.path.basename(path),
                    plugin_raw.get("id"), plugin_raw.get("name")) if name],
            })
        rules = rules_store.merge_overrides(rules, self.rules_overrides,
                                            self.mode)
        if self.mode == "recomp":
            # unknown builtin version turns versioned requirements into warnings
            for identity in rules_store.BUILTIN_PROVIDES["recomp"]:
                rules.setdefault(identity, ModRules(mod_id=identity))
                installed.add(identity)
                enabled.add(identity)
                aliases.setdefault(identity, identity)
        from ...sorter import masterlist as masterlist_mod
        target = rules_store.target_for_mode(self.mode)
        rules, aliases, _matches, _warnings = (
            masterlist_mod.merge_effective_rules(
                rules, aliases, identities, target, masterlist_mod.load(),
                mode=self.mode))
        # resolve leftover refs by their name tail: manifests may name the
        # dependency by its page id while the folder or plugin differs
        for rule in list(rules.values()):
            for ref in list(rule.requires or ()) + list(rule.conflicts or ()):
                if ref in aliases:
                    continue
                if self.mode == "recomp" and rules_store.is_builtin(
                        ref, self.mode):
                    aliases[ref] = ref.rsplit("/", 1)[-1]
                    continue
                match = self._match_identity(ref, folders)
                if match:
                    aliases[ref] = match
        aliases = rules_store.link_partial_arc_ids(aliases)
        return installed, enabled, rules, aliases, folders

    def _forge_plugin_identities(self):
        # a forge plugin can satisfy a dependency that ships as a .nro
        if self.mode != "recomp":
            return []
        out = []
        for entry in getattr(self.recomp, "plugins", ()):
            name = os.path.basename(str(entry.get("filename") or ""))
            key = dep_key(name)
            if not key:
                continue
            identity = "forge/" + re.sub(r"[^a-z0-9._-]+", "-", key)
            on = bool(entry.get("enabled")) and not entry.get("ignored_by_recomp")
            out.append((identity, entry.get("path") or name, on,
                        entry.get("manifest") or {}))
        return out

    def _match_identity(self, ref, folders):
        # unique match on the normalised name, otherwise stay undecided
        key = dep_key(ref)
        if not key:
            return None
        hits = [identity for identity in folders if dep_key(identity) == key]
        targets = {folders[identity] for identity in hits}
        if len(targets) != 1:
            # a plugin file nested inside its folder mod is the same target
            loose = set()
            for path in targets:
                here = os.path.normcase(os.path.abspath(path))
                if any(here.startswith(os.path.normcase(os.path.abspath(t))
                                       + os.sep)
                       for t in targets if t != path):
                    loose.add(path)
            if len(targets - loose) != 1:
                return None
            # the mod owns the release, its plugin file does not
            hits = [identity for identity in hits
                    if folders[identity] not in loose]
        preferred = [identity for identity in hits if "/" in identity]
        return sorted(preferred or hits)[0]

    def _rule_violations(self):
        installed, enabled, rules, aliases, _folders = self._rules_snapshot()
        # one node per mod, or every folder alias reports the same error
        installed = {aliases.get(identity, identity) for identity in installed}
        enabled = {aliases.get(identity, identity) for identity in enabled}
        order = self._order_ids()
        if self.mode == "recomp" and hasattr(self, "_recomp_load_order_ids"):
            order = self._recomp_load_order_ids()
        if (hasattr(self, "_conflict_later_wins")
                and not self._conflict_later_wins()):
            order = list(reversed(order))
        return rules_resolver.validate(installed, enabled, rules, aliases,
                                       order,
                                       target=rules_store.target_for_mode(
                                           self.mode))

    def _rule_gate(self):
        # None blocks apply; empty string means clean; otherwise notes text
        violations = self._rule_violations()
        errors = [v for v in violations if v.severity == "error"]
        warnings = [v for v in violations if v.severity == "warning"]
        if errors:
            hard = [v for v in errors
                    if v.kind not in rules_resolver.REQUIREMENT_ERROR_KINDS]
            if hard:
                dialogs.error(
                    self, i18n.t("error.title.rule_conflicts"),
                    i18n.t("error.msg.rule_conflicts", items="\n".join(
                        "  \u2022 %s: %s" % (v.mod, v.message)
                        for v in errors)))
                return None
            # only unmet requirements: let the user run it and see
            if not dialogs.RuleGateDialog.ask(
                    self, rules_resolver.requirement_errors(violations)):
                return None
            notes = "Requirements ignored by request:\n" + "\n".join(
                "  \u2022 %s: %s" % (v.mod, v.message) for v in errors)
            if warnings:
                notes += "\n" + "\n".join(
                    "  \u2022 %s" % v.message for v in warnings[:10])
            return notes
        if not warnings:
            return ""
        return "Rule warnings:\n" + "\n".join(
            "  \u2022 %s" % v.message for v in warnings[:10])
