# auto-sort model, plain data

from dataclasses import dataclass, field

STRENGTH_MANIFEST = 100
STRENGTH_USER_RULE = 90
STRENGTH_REQUIRES = 80
STRENGTH_MASTERLIST = 70
STRENGTH_USER_WINNER = 65
STRENGTH_SHARED_FILE = 60


@dataclass
class SortSnapshot:
    folder_key: str = ""
    mode: str = "recomp"
    later_wins: bool = True
    screen_ids: list = field(default_factory=list)
    enabled: dict = field(default_factory=dict)
    installed: set = field(default_factory=set)
    rules: dict = field(default_factory=dict)
    aliases: dict = field(default_factory=dict)
    identities: dict = field(default_factory=dict)
    conflicts: dict = field(default_factory=dict)
    folders: dict = field(default_factory=dict)
    pins: set = field(default_factory=set)
    blocked: dict = field(default_factory=dict)
    target: str = ""
    masterlist: object = None
    user_rules: list = field(default_factory=list)


@dataclass
class SortPlan:
    mode: str = "recomp"
    later_wins: bool = True
    folder_key: str = ""
    screen_order: list = field(default_factory=list)
    enabled: dict = field(default_factory=dict)
    folder_state: dict = field(default_factory=dict)
    moves: list = field(default_factory=list)
    folders: list = field(default_factory=list)
    folder_exceptions: list = field(default_factory=list)
    conflicts: list = field(default_factory=list)
    dependencies: list = field(default_factory=list)
    rule_gate: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    selection_errors: list = field(default_factory=list)

    @property
    def blocking_errors(self):
        # hard errors that prevent Sort & Apply
        out = list(self.selection_errors)
        for row in self.rule_gate:
            if row.get("severity") != "error":
                continue
            if row.get("kind") in ("MISSING_REQUIRED", "VERSION_MISMATCH"):
                continue
            out.append("%s: %s" % (row.get("mod", ""), row.get("message", "")))
        return out

    @property
    def folder_changes(self):
        return list(self.folders)

    def is_empty(self):
        # already in order with nothing to choose or warn about
        return not (self.moves or self.folders or self.folder_exceptions
                    or self.conflicts or self.dependencies or self.warnings
                    or self.rule_gate or self.selection_errors)
