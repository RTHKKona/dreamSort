# analyze the recomp's log.txt and explain what to fix
#
# log.txt sits next to mhgurecomp.exe. Rules match stable failure phrases
# from the recomp runtime, one tagged log section at a time.

from __future__ import annotations

from collections import OrderedDict
import os
import re

from .. import i18n
from ..errors import Severity

LOG_NAME = "log.txt"
MAX_BYTES = 2 * 1024 * 1024      # cap how much of a large log is read
TAIL_LINES = 2000
MAX_FINDINGS = 25
MAX_GENERIC = 3

_TIMESTAMP = re.compile(r"^\s*(?:\[\d{2}:\d{2}:\d{2}(?:\.\d+)?\]\s*)?")
_HEADER = re.compile(r"^MHGU Recomp\b")
_TAG = re.compile(r"^\[([^\]]+)\]\s*(.*)$")
# some plugin runtimes tag their startup ready banner as ERROR
_FORGE_READY_OK = re.compile(
    r"^\[forge\]\s*\[ERROR\]\s+\[[^\]]+\]\s+ready:\s+signatures OK\s*$",
    re.I)


class Rule:
    __slots__ = ("id", "severity", "pattern", "notify", "include", "entity",
                 "extract")

    def __init__(self, rule_id, severity, pattern, notify=True, include=True,
                 entity=(), extract=None):
        self.id = rule_id
        self.severity = severity
        self.pattern = re.compile(pattern, re.I)
        self.notify = notify
        self.include = include
        self.entity = entity
        self.extract = extract


def _clean_plugin(match):
    params = dict(match.groupdict())
    for name in ("plugin", "name"):
        if params.get(name):
            value = params[name].strip().strip("'\"")
            if value.lower().startswith("plugin "):
                value = value[7:].strip()
            params[name] = value
    return params


def _forge_load_failed(match):
    params = _clean_plugin(match)
    if not params.get("plugin"):
        params["plugin"] = "A plugin"
    return params


def _clean_entry(match):
    params = dict(match.groupdict())
    value = params.pop("quoted", None) or params.get("entry") or ""
    params["entry"] = value.strip("'\"")
    return params


def _cheat_file(match):
    return {"file": (match.groupdict().get("file") or "").strip()}


def _exit_code(match):
    params = dict(match.groupdict())
    params["code"] = params.get("code") or "?"
    return params


_MOD_RULES = (
    Rule("mods.folder_missing", Severity.ERROR,
         r"^\[mods\]\s+(?P<name>.+?):\s+no such folder in\s+(?P<where>.+)$",
         entity=("name",)),
    Rule("mods.exefs_conflict", Severity.WARNING,
         r"^\[mods\]\s+(?P<first>.+?)\s+and\s+(?P<second>.+?)\s+both have "
         r"exefs/(?P<file>.+?):\s+(?P<used>.+?)'s is used",
         entity=("first", "second", "file")),
    Rule("mods.code_conflict", Severity.WARNING,
         r"^\[mods\]\s+(?P<later>.+?)\s+changes\s+(?P<count>\d+)\s+"
         r"place\(s\) of\s+(?P<module>\S+)\s+that\s+(?P<earlier>.+?)\s+"
         r"changes too",
         entity=("later", "earlier", "module")),
    Rule("mods.bad_jump", Severity.CRITICAL,
         r"^\[mods\]\s+(?P<mod>.+?):\s+(?P<file>.+?):\s+(?P<count>\d+)\s+"
         r"jump\(s\) lead where no module's code is",
         entity=("mod", "file")),
    Rule("mods.patch_ineffective", Severity.ERROR,
         r"^\[mods\]\s+(?P<mod>.+?):\s+(?P<detail>.*(?:can't run in the "
         r"interpreter|has no effect|can't be encoded|cannot be encoded|"
         r"failed to patch).*)$",
         entity=("mod",)),
)

_FORGE_RULES = (
    Rule("forge.builtin_plugin", Severity.INFO,
         r"^\[forge\]\s+[Pp]lugin\s+(?P<plugin>.+?)(?:\s+\([^)]*\))?\s+"
         r"not started:\s+built into the port",
         notify=False, entity=("plugin",), extract=_forge_load_failed),
    Rule("forge.version_mismatch", Severity.ERROR,
         r"^\[forge\]\s*(?:\[[A-Z]+\]\s*)?[Pp]lugin\s+(?P<plugin>.+?)\s+"
         r"(?:requires Forge version|needs Forge version)\s+(?P<required>\S+?),?"
         r"\s+but loader is version\s+(?P<current>\S+)",
         entity=("plugin",), extract=_forge_load_failed),
    Rule("forge.load_failed", Severity.ERROR,
         r"^\[forge\]\s*(?:\[[A-Z]+\]\s*)?Failed to load plugin\s+"
         r"(?P<plugin>.+?)(?::.*)?$",
         entity=("plugin",), extract=_forge_load_failed),
    Rule("forge.load_failed", Severity.ERROR,
         r"^\[forge\]\s*(?:\[[A-Z]+\]\s*)?Failed to read plugin file\s+"
         r"(?P<plugin>.+?)(?::.*)?$",
         entity=("plugin",), extract=_forge_load_failed),
    Rule("forge.load_failed", Severity.ERROR,
         r"^\[forge\]\s*(?:\[[A-Z]+\]\s*)?(?:\[[A-Z]+\]\s*)?"
         r"[Pp]lugin\s+(?P<plugin>.+?):\s*(?:.*(?:not a plugin this port can "
         r"load|could not be loaded|can't be loaded|cannot be loaded|"
         r"failed to load).*)$",
         entity=("plugin",), extract=_forge_load_failed),
    Rule("forge.load_failed", Severity.ERROR,
         r"^\[forge\]\s*(?:\[[A-Z]+\]\s*)?"
         r"(?P<plugin>.+?):\s*(?:.*(?:not a plugin this port can load|"
         r"failed to load).*)$",
         entity=("plugin",), extract=_forge_load_failed),
    Rule("forge.too_many", Severity.ERROR,
         r"^\[forge\].*(?:too many plugins|skipped,\s*at most \d+ plugins|"
         r"skipped,\s*no room left).*$"),
    Rule("forge.hook_failed", Severity.ERROR,
         r"^\[forge\]\s*(?:\[[A-Z]+\]\s*)?(?:Failed to hook|Hook failed|"
         r"Could not hook)\b.*$"),
    Rule("forge.memory_warning", Severity.WARNING,
         r"^\[forge\]\s*\[WARN\]\s*(?P<plugin>.+?):.*"
         r"(?:bad memory|memory warning|invalid memory|out[- ]of[- ]bounds).*$",
         entity=("plugin",), extract=_forge_load_failed),
    Rule("forge.other_error", Severity.ERROR,
         r"^\[forge\]\s*\[ERROR\]\s*(?P<detail>.+)$"),
)

_ENGINE_RULES = (
    Rule("engine_modules.enabled_invalid", Severity.WARNING,
         r"^\[engine modules\]\s+enabled\.txt:\s*(?:(?P<quoted>\"[^\"]+\"|"
         r"'[^']+')|(?P<entry>[^\"'\s]+))\s+is not a folder name.*$",
         entity=("entry",), extract=_clean_entry),
    Rule("engine_modules.too_many", Severity.ERROR,
         r"^\[engine modules\].*(?:too many modules|at most \d+ modules).*$"),
    Rule("engine_modules.load_failed", Severity.ERROR,
         r"^\[engine modules\]\s+(?P<module>[^:]+?):\s+(?P<detail>.*"
         r"(?:no such folder|is missing|not found|can't load|cannot load|"
         r"could not load|failed to load|built for engine module API|"
         r"not an engine module|declined to start|not loaded|invalid).*)$",
         entity=("module",)),
)

_CHEAT_RULES = (
    Rule("cheats.invalid", Severity.WARNING,
         r"^\[cheats\]\s+(?P<file>[^:]+?):\s*(?P<detail>.*(?:left out|"
         r"a name without|without its|invalid|not valid|malformed|"
         r"error|can't|cannot|ignored|skipped).*)$",
         entity=("file",), extract=_cheat_file),
)

_GLOBAL_RULES = (
    Rule("mods.bad_jump", Severity.CRITICAL,
         r"jump\(s\) lead where no module's code is"),
    Rule("game.files_missing", Severity.ERROR,
         r"(?:game files?|data files?|the game).*(?:not found|missing|"
         r"incomplete|wrong|not version|version 1\.4\.0|capital letters?)"
         r"|AppShaderPackage\.mfx.*(?:missing|not found)"
         r"|incomplete:\s*\d+\s*files?"
         r"|romfs[^\n]*(?:is not a directory|does not exist|not found)"),
    Rule("crash.fatal", Severity.CRITICAL,
         r"(?:^|[:>])\s*(?:FATAL|Unhandled exception|Segmentation fault|"
         r"Assertion failed|svcBreak)\b|\b(?:has crashed|crashed in|"
         r"crash at)\b"),
    Rule("gpu.error", Severity.ERROR,
         r"(?:device lost|device removed|GPU hang|out of video memory|"
         r"Vulkan[^\n]*(?:failed|error|not supported|unavailable|missing)|"
         r"(?:failed|error)[^\n]*Vulkan|failed to (?:create|initialize|"
         r"enumerate)[^\n]*(?:Vulkan|swapchain))"),
    Rule("memory.out", Severity.ERROR,
         r"(?:out of memory|bad_alloc|allocation failed|"
         r"insufficient memory)"),
    Rule("save.error", Severity.ERROR,
         r"(?:save (?:data )?(?:corrupt|failed|error)|"
         r"corrupt(?:ed|ion)?\s+save)"),
    Rule("access.denied", Severity.ERROR,
         r"(?:access (?:denied|violation)|permission denied)"),
    Rule("file.missing", Severity.ERROR,
         r"(?:no such file|file not found|cannot find|can't find|"
         r"could not find)"),
    Rule("exit.crashed", Severity.CRITICAL,
         r"^\[exit\]\s+code\s+(?P<code>\d+)\b",
         notify=False, include=False, entity=("code",), extract=_exit_code),
    Rule("generic.error", Severity.WARNING,
         r"\b(?:error|exception|fail(?:ed|ure)?)\b",
         notify=False, include=False),
)

_TAG_RULES = {
    "mods": _MOD_RULES,
    "forge": _FORGE_RULES,
    "engine modules": _ENGINE_RULES,
    "cheats": _CHEAT_RULES,
}


def _finding_key(finding):
    params = finding.get("params") or {}
    identity = tuple(str(params.get(name, "")) for name in finding.get("_entity", ()))
    return finding.get("id"), identity


def _raw_finding(rule, match, line_number, raw):
    if rule.extract is not None:
        params = rule.extract(match)
    else:
        params = {key: value for key, value in match.groupdict().items()
                  if value is not None}
    finding = {
        "id": rule.id,
        "severity": rule.severity,
        "params": params,
        "line": raw.strip()[:400],
        "line_number": line_number,
        "count": 1,
        "notify": bool(rule.notify),
        "include": bool(rule.include),
    }
    finding["_entity"] = rule.entity
    return finding


def match_line(raw_line, line_number=0):
    # one structured finding for a line, or None
    line = str(raw_line or "").rstrip("\r\n")
    stripped = _TIMESTAMP.sub("", line, count=1).strip()
    if not stripped or _HEADER.match(stripped):
        return None
    tag_match = _TAG.match(stripped)
    if tag_match:
        tag = tag_match.group(1).strip().lower()
        if tag == "forge" and _FORGE_READY_OK.match(stripped):
            return None
        rules = _TAG_RULES.get(tag)
        if rules is not None:
            for rule in rules:
                match = rule.pattern.search(stripped)
                if match:
                    return _raw_finding(rule, match, line_number, line)
            if tag == "forge" and re.search(r"\[ERROR\]", stripped, re.I):
                generic = next(r for r in _FORGE_RULES
                               if r.id == "forge.other_error")
                match = generic.pattern.search(stripped)
                if match:
                    return _raw_finding(generic, match, line_number, line)
            return None
        if tag in ("exit", "boot", "romfs", "exefs", "core", "ui", "input",
                   "audio", "video"):
            pass
    for rule in _GLOBAL_RULES:
        match = rule.pattern.search(stripped)
        if match:
            return _raw_finding(rule, match, line_number, line)
    return None


class FindingCollector:
    # deduplicate findings as lines stream in
    def __init__(self, max_findings=MAX_FINDINGS):
        self.max_findings = max_findings
        self.order = []
        self.findings = OrderedDict()
        self.generic_count = 0

    def feed_line(self, line, line_number):
        finding = match_line(line, line_number)
        if finding is None:
            return None
        rule_id = finding["id"]
        if rule_id == "generic.error":
            self.generic_count += 1
            if self.generic_count > MAX_GENERIC:
                return None
        key = _finding_key(finding)
        existing = self.findings.get(key)
        if existing is not None:
            existing["count"] += 1
            if finding["line"] and finding["line"] != existing["line"]:
                existing.setdefault("extra_lines", [])
                if len(existing["extra_lines"]) < 2 and \
                        finding["line"] not in existing["extra_lines"]:
                    existing["extra_lines"].append(finding["line"])
            return None
        if len(self.findings) >= self.max_findings:
            return None
        finding = dict(finding)
        finding.pop("_entity", None)
        self.order.append(key)
        self.findings[key] = finding
        return finding

    def feed_lines(self, lines, start=1):
        added = []
        for offset, line in enumerate(lines):
            finding = self.feed_line(line, start + offset)
            if finding is not None:
                added.append(finding)
        return added

    def result(self):
        return [self.findings[key] for key in self.order]


def expected_log_path(root):
    return os.path.join(root, LOG_NAME) if root else ""


def find_log(root):
    path = expected_log_path(root)
    return path if path and os.path.isfile(path) else ""


def read_tail_lines(path, tail_lines=TAIL_LINES, max_bytes=MAX_BYTES):
    # read the real tail, not the first chunk of a large log
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            start = max(0, size - max_bytes)
            handle.seek(start)
            raw = handle.read()
    except OSError:
        return []
    if start > 0:
        newline = raw.find(b"\n")
        raw = raw[newline + 1:] if newline >= 0 else b""
    text = raw.decode("utf-8", "replace")
    return text.splitlines()[-tail_lines:]


def latest_session_lines(lines):
    # only the newest run; log.txt can keep earlier sessions
    last = -1
    for index, line in enumerate(lines):
        stripped = _TIMESTAMP.sub("", str(line), count=1).strip()
        if _HEADER.match(stripped):
            last = index
    return lines[last:] if last >= 0 else list(lines)


def collect_findings(lines, max_findings=MAX_FINDINGS):
    collector = FindingCollector(max_findings=max_findings)
    collector.feed_lines(lines)
    return collector.result()


def localize_finding(finding):
    # stable rule id -> current language title and actionable advice
    params = dict(finding.get("params") or {})
    rule_id = finding.get("id") or "generic.error"
    title = i18n.t("recomp.issue.%s.title" % rule_id, **params)
    suggestion = i18n.t("recomp.issue.%s.suggestion" % rule_id, **params)
    if title == "recomp.issue.%s.title" % rule_id:
        title = i18n.t("recomp.issue.generic.error.title")
    if suggestion == "recomp.issue.%s.suggestion" % rule_id:
        suggestion = i18n.t("recomp.issue.generic.error.suggestion")
    out = dict(finding)
    out["title"] = title
    out["suggestion"] = suggestion
    out["severity_label"] = severity_label(finding.get("severity"))
    return out


def severity_label(severity):
    key = str(severity or "warning").lower()
    if key not in (Severity.CRITICAL, Severity.ERROR, Severity.WARNING,
                   Severity.INFO):
        key = Severity.WARNING
    return i18n.t("recomp.severity.%s" % key)


def summarize(findings):
    if not findings:
        return i18n.t("recomp.report.clean")
    critical = sum(1 for finding in findings
                   if finding.get("severity") == Severity.CRITICAL)
    if critical:
        return i18n.t("recomp.report.issues_critical",
                      count=len(findings), critical=critical)
    return i18n.t("recomp.report.issues", count=len(findings))


def analyze(root):
    # structured findings for a recomp root, or a not-found report
    path = find_log(root)
    if not path:
        return {
            "found": False,
            "path": expected_log_path(root),
            "findings": [],
            "summary": i18n.t("recomp.report.no_log"),
        }
    raw_findings = collect_findings(
        latest_session_lines(read_tail_lines(path)))
    findings = [localize_finding(finding) for finding in raw_findings]
    return {
        "found": True,
        "path": path,
        "findings": findings,
        "summary": summarize(raw_findings),
    }