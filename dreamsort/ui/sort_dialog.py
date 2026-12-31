# Auto-Sort dialog: review plan, resolve conflicts and dependencies

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QDialog, QHBoxLayout, QLabel, QListWidget,
    QPushButton, QRadioButton, QScrollArea, QTableWidget, QTableWidgetItem,
    QTabWidget, QVBoxLayout, QWidget
)

from .. import i18n
from ..sorter import build_plan


class AutoSortDialog(QDialog):
    def __init__(self, parent, snapshot, initial_plan=None):
        super().__init__(parent)
        self.snapshot = snapshot
        self.choices = {"disabled": [], "keep": {}, "enable": {},
                        "winners": {}}
        self.plan = initial_plan or build_plan(snapshot, self.choices)
        self.result_mode = None
        self._component_active = {}
        self._radio_groups = []
        self.setWindowTitle(i18n.t("sorter.title"))
        self.resize(760, 580)
        self._build()
        self._refresh()

    def _build(self):
        root = QVBoxLayout(self)
        self.mode_label = QLabel(self)
        self.mode_label.setWordWrap(True)
        root.addWidget(self.mode_label)
        self.summary_label = QLabel(self)
        self.summary_label.setObjectName("sorterSummary")
        root.addWidget(self.summary_label)

        self.tabs = QTabWidget(self)
        root.addWidget(self.tabs, 1)
        self._build_order_tab()
        self._build_conflicts_tab()
        self._build_deps_tab()
        self._build_warnings_tab()

        self.error_label = QLabel(self)
        self.error_label.setWordWrap(True)
        self.error_label.setObjectName("sorterErrors")
        self.error_label.hide()
        root.addWidget(self.error_label)

        footer = QHBoxLayout()
        self.footer_hint = QLabel(self)
        self.footer_hint.setWordWrap(True)
        footer.addWidget(self.footer_hint, 1)
        self.sort_only_btn = QPushButton(i18n.t("sorter.sort_only"), self)
        self.sort_only_btn.clicked.connect(self._go_sort_only)
        footer.addWidget(self.sort_only_btn)
        self.sort_apply_btn = QPushButton(i18n.t("sorter.sort_apply"), self)
        self.sort_apply_btn.setObjectName("primaryBtn")
        self.sort_apply_btn.clicked.connect(self._go_sort_apply)
        footer.addWidget(self.sort_apply_btn)
        cancel = QPushButton(i18n.t("sorter.cancel"), self)
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        root.addLayout(footer)

    def _build_order_tab(self):
        page = QWidget(self)
        layout = QVBoxLayout(page)
        self.folder_label = QLabel(page)
        self.folder_label.setWordWrap(True)
        layout.addWidget(self.folder_label)
        self.show_unchanged = QCheckBox(i18n.t("sorter.show_unchanged"), page)
        self.show_unchanged.toggled.connect(self._refresh_order)
        layout.addWidget(self.show_unchanged)
        self.order_table = QTableWidget(0, 4, page)
        self.order_table.setHorizontalHeaderLabels([
            i18n.t("sorter.col.mod"), i18n.t("sorter.col.from"),
            i18n.t("sorter.col.to"), i18n.t("sorter.col.reason"),
        ])
        self.order_table.verticalHeader().hide()
        self.order_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.order_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.order_table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.order_table, 1)
        self.tabs.addTab(page, i18n.t("sorter.tab.order"))

    def _build_conflicts_tab(self):
        page = QWidget(self)
        layout = QVBoxLayout(page)
        self.conflict_hint = QLabel(i18n.t("sorter.conflicts.hint"), page)
        self.conflict_hint.setWordWrap(True)
        layout.addWidget(self.conflict_hint)
        scroll = QScrollArea(page)
        scroll.setWidgetResizable(True)
        self.conflict_host = QWidget(scroll)
        self.conflict_layout = QVBoxLayout(self.conflict_host)
        self.conflict_layout.setAlignment(Qt.AlignTop)
        scroll.setWidget(self.conflict_host)
        layout.addWidget(scroll, 1)
        self.tabs.addTab(page, i18n.t("sorter.tab.conflicts"))

    def _build_deps_tab(self):
        page = QWidget(self)
        layout = QVBoxLayout(page)
        scroll = QScrollArea(page)
        scroll.setWidgetResizable(True)
        self.deps_host = QWidget(scroll)
        self.deps_layout = QVBoxLayout(self.deps_host)
        self.deps_layout.setAlignment(Qt.AlignTop)
        scroll.setWidget(self.deps_host)
        layout.addWidget(scroll, 1)
        self.tabs.addTab(page, i18n.t("sorter.tab.dependencies"))

    def _build_warnings_tab(self):
        page = QWidget(self)
        layout = QVBoxLayout(page)
        self.warning_list = QListWidget(page)
        layout.addWidget(self.warning_list, 1)
        self.tabs.addTab(page, i18n.t("sorter.tab.warnings"))

    def _clear_layout(self, layout):
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _recompute(self):
        self.plan = build_plan(self.snapshot, self.choices)
        self._refresh()

    def _refresh(self):
        plan = self.plan
        mode_name = i18n.t("dialog.mode." + self.snapshot.mode)
        if self.snapshot.later_wins:
            rule = i18n.t("sorter.mode.later")
        else:
            rule = i18n.t("sorter.mode.earlier")
        self.mode_label.setText("%s - %s" % (mode_name, rule))
        self.summary_label.setText(i18n.t(
            "sorter.summary",
            moves=len(plan.moves), folders=len(plan.folders),
            conflicts=len(plan.conflicts),
            deps=len(plan.dependencies), warnings=len(plan.warnings)))
        self._refresh_order()
        self._refresh_conflicts()
        self._refresh_deps()
        self._refresh_warnings()
        blocking = list(plan.blocking_errors)
        self.sort_apply_btn.setEnabled(not blocking)
        self.error_label.setVisible(bool(blocking))
        self.error_label.setText("\n".join(
            str(item.get("message") or item) if isinstance(item, dict)
            else str(item) for item in blocking))
        self.footer_hint.setText(i18n.t(
            "sorter.footer", moves=len(plan.moves),
            warnings=len(plan.warnings)))

    def _reason_text(self, reason):
        kind = reason.get("kind")
        if kind == "edge":
            side = "before" if reason.get("side") == "before" else "after"
            return i18n.t("sorter.reason." + side, other=reason.get("other"))
        if kind in ("layout", "disabled", "blocked"):
            return i18n.t("sorter.reason." + kind)
        return ""

    def _refresh_order(self):
        plan = self.plan
        rows = []
        old_pos = {mod_id: index for index, mod_id
                   in enumerate(self.snapshot.screen_ids)}
        reasons = {row["mod_id"]: row for row in plan.moves}
        for index, mod_id in enumerate(plan.screen_order):
            move = reasons.get(mod_id)
            if move is None and not self.show_unchanged.isChecked():
                continue
            reason = ""
            if move:
                reason = "; ".join(self._reason_text(item)
                                   for item in move.get("reasons", []))
            rows.append((mod_id, old_pos.get(mod_id, 0) + 1,
                         index + 1, reason))
        self.order_table.setRowCount(len(rows))
        for row_index, (mod_id, old, new, reason) in enumerate(rows):
            for col, value in enumerate((mod_id, str(old), str(new), reason)):
                self.order_table.setItem(
                    row_index, col, QTableWidgetItem(value))
        self.order_table.resizeColumnsToContents()
        parts = []
        for folder in plan.folders:
            parts.append("%s: %s" % (folder["name"], folder["action"]))
        for item in plan.folder_exceptions:
            parts.append("%s: %s" % (item["name"], item["kind"]))
        if parts:
            self.folder_label.setText(
                i18n.t("sorter.folder_changes") + " " + "; ".join(parts))
        else:
            self.folder_label.setText(i18n.t("sorter.folder_none"))

    def _refresh_conflicts(self):
        self._clear_layout(self.conflict_layout)
        rows = self.plan.conflicts
        if not rows:
            self.conflict_layout.addWidget(QLabel(
                i18n.t("sorter.conflicts.none"), self.conflict_host))
            return
        for row in rows:
            title = QLabel(self.conflict_host)
            title.setWordWrap(True)
            if row["kind"] == "exclusive":
                title.setText(i18n.t("sorter.conflicts.exclusive",
                                     mods=", ".join(row["mods"])))
                self.conflict_layout.addWidget(title)
                component = row["component"]
                active = set(row.get("active") or row.get("chosen") or [])
                self._component_active[component] = set(active)
                for mod_id in row["mods"]:
                    check = QCheckBox(mod_id, self.conflict_host)
                    check.setChecked(mod_id in active)
                    check.toggled.connect(
                        lambda checked, comp=component, mod=mod_id:
                        self._toggle_keep(comp, mod, checked))
                    self.conflict_layout.addWidget(check)
            else:
                title.setText(i18n.t(
                    "sorter.conflicts.file",
                    mods=", ".join(row["mods"]), count=row.get("count", 0)))
                self.conflict_layout.addWidget(title)
                key = "|".join(row["mods"])
                chosen = row.get("chosen") or row.get("effective_winner")
                group = QButtonGroup(self.conflict_host)
                self._radio_groups.append(group)
                for mod_id in row["mods"]:
                    radio = QRadioButton(mod_id, self.conflict_host)
                    radio.setChecked(mod_id == chosen)
                    group.addButton(radio)
                    radio.toggled.connect(
                        lambda checked, k=key, mod=mod_id:
                        self._choose_winner(k, mod, checked))
                    self.conflict_layout.addWidget(radio)
            self.conflict_layout.addWidget(self._separator())

    def _separator(self):
        line = QLabel(self.conflict_host)
        line.setFrameShape(QLabel.HLine)
        return line

    def _toggle_keep(self, component, mod_id, checked):
        current = set(self.choices["keep"].get(component)
                      or self._component_active.get(component) or ())
        if checked:
            current.add(mod_id)
        else:
            current.discard(mod_id)
        self.choices["keep"][component] = sorted(current)
        self._recompute()

    def _choose_winner(self, key, mod_id, checked):
        if not checked:
            return
        self.choices["winners"][key] = mod_id
        self._recompute()

    def _refresh_deps(self):
        self._clear_layout(self.deps_layout)
        rows = self.plan.dependencies
        if not rows:
            self.deps_layout.addWidget(QLabel(
                i18n.t("sorter.deps.none"), self.deps_host))
            return
        for row in rows:
            if row.get("action") == "enable" and row.get("target"):
                target = row["target"]
                check = QCheckBox(i18n.t(
                    "sorter.deps.enable", name=row.get("name") or target,
                    dependent=row.get("mod_id", "")), self.deps_host)
                check.setChecked(bool(self.choices["enable"].get(target, True)))
                check.toggled.connect(
                    lambda checked, t=target:
                    self._toggle_enable(t, checked))
                self.deps_layout.addWidget(check)
            else:
                text = "%s: %s %s - %s" % (
                    row.get("mod_id", ""), row.get("action", ""),
                    row.get("name", row.get("ref", "")),
                    row.get("reason", ""))
                label = QLabel(text, self.deps_host)
                label.setWordWrap(True)
                self.deps_layout.addWidget(label)

    def _toggle_enable(self, target, checked):
        self.choices["enable"][target] = bool(checked)
        self._recompute()

    def _refresh_warnings(self):
        self.warning_list.clear()
        for warning in self.plan.warnings:
            self.warning_list.addItem(self._warning_text(warning))
        for violation in self.plan.rule_gate:
            self.warning_list.addItem(violation.get("message")
                                      or violation.get("kind", ""))
        for row in self.plan.dependencies:
            if row.get("severity") in ("warning", "error"):
                self.warning_list.addItem("%s: %s %s" % (
                    row.get("mod_id", ""), row.get("action", ""),
                    row.get("reason", "")))

    def _warning_text(self, warning):
        kind = warning.get("kind", "")
        mod = warning.get("mod") or warning.get("folder_id") or ""
        detail = ""
        for key in ("reason", "kind_detail", "other", "kind2", "message"):
            if warning.get(key):
                detail = str(warning[key])
                break
        if detail:
            return ("%s %s: %s" % (kind, mod, detail)).strip()
        return ("%s %s" % (kind, mod)).strip()

    def _go_sort_only(self):
        self.result_mode = "only"
        self.accept()

    def _go_sort_apply(self):
        if self.plan.blocking_errors:
            return
        self.result_mode = "apply"
        self.accept()
