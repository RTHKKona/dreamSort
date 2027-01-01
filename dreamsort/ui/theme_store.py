# theme schema, discovery and json loading

import json
import os
import re
import sys
from dataclasses import dataclass, field

DEFAULT_FONT_SIZE = 9.0
DEFAULT_MONO_FAMILY = "Consolas"
DEFAULT_OVERLAY = 0.55
MIN_FONT_SIZE = 5.0
MAX_FONT_SIZE = 24.0
DEFAULT_THEME_NAME = "dreamSort Dark Theme"
DEFAULT_THEME_FILENAME = "dreamSort_darkTheme.json"
DEFAULT_THEME_RESOURCE = os.path.join(
    "dreamsort", "themes", "dreamSort_darkTheme.json")
BACKGROUND_MODES = ("cover", "contain", "stretch", "tile", "center")

DEFAULT_TOKENS = {
    "window": "#2b2b2b",
    "card": "#3c3c3c",
    "cardBorder": "#555555",
    "rowBg": "#363636",
    "rowHover": "#3c3c3c",
    "surface": "#363636",
    "surfaceHover": "#424242",
    "surfacePressed": "#2f2f2f",
    "chipBg": "#363636",
    "border": "#5f5f5f",
    "borderHover": "#8a8a8a",
    "controlBorder": "1px",
    "text": "#ffebcd",
    "valueText": "#ffebcd",
    "keyText": "#e6ddcf",
    "sectionText": "#d2c9bb",
    "textMuted": "#b3a998",
    "textDisabled": "#a99f8d",
    "rowRule": "#4a4a4a",
    "sectionRule": "#7a7a7a",
    "divider": "#505050",
    "focus": "#ffd54a",
    "inputFocus": "#9a9a9a",
    "primary": "#ffebcd",
    "primaryHover": "#e3cdb0",
    "primaryPressed": "#cfb99c",
    "primaryText": "#1a1a1a",
    "accent": "#ffb74d",
    "selectedRow": "#5a5233",
    "selectedBorder": "#d1b66b",
    "selectedBar": "#d1b66b",
    "menuBg": "#363636",
    "menuHover": "#5c5c5c",
    "tooltipBg": "#1f1f1f",
    "tooltipText": "#ffebcd",
    "tooltipBorder": "#6e6e6e",
    "splitter": "#454545",
    "splitterHover": "#5a5a5a",
    "scrollHandle": "#454545",
    "scrollHover": "#5a5a5a",
    "headerBg": "#4c4c4c",
    "treeBg": "#3c3c3c",
    "treeSelect": "#636363",
    "sectionRowBg": "#3c3c3c",
    "sectionRowBorder": "#454545",
    "link": "#c6dcf1",
    "noConflict": "#7fb0d9",
    "engineModule": "#4fd0c8",
    "success": "#86b894",
    "error": "#cf8a8a",
    "cheat": "#d4a26a",
    "cheatBorder": "#a8814f",
    "disabled": "#6e6e6e",
    "rowChildHover": "#323232",
    "sectionRowHover": "#454545",
    "checkboxDisabledBorder": "#3a3a3a",
    "overlay": "#000000",
    "chip": "#b0a898",
    "chipText": "#1a1a1a",
    "chipRomfs": "#86b9d8",
    "chipRomfsText": "#14222b",
    "chipExefs": "#d9b27a",
    "chipExefsText": "#241a0c",
    "chipForge": "#b9a0c4",
    "chipForgeText": "#1f1626",
    "chipModule": "#74c8c2",
    "chipModuleText": "#0e2422",
    "chipArc": "#8fbf96",
    "chipArcText": "#102014",
    "chipMuted": "#9a9488",
    "chipMutedText": "#1a1a1a",
    "chipUpdate": "#d9c27a",
    "chipUpdateText": "#201a0a",
    "chipChoice": "#b5c79a",
    "chipChoiceText": "#1a2010",
    "chipNoneText": "#141a21",
}

HIGH_CONTRAST_TOKENS = {
    "window": "#000000",
    "card": "#121212",
    "cardBorder": "#bdbdbd",
    "rowBg": "#121212",
    "rowHover": "#2a2a2a",
    "surface": "#121212",
    "surfaceHover": "#2e2e2e",
    "surfacePressed": "#000000",
    "chipBg": "#2a2a2a",
    "border": "#bdbdbd",
    "borderHover": "#ffffff",
    "controlBorder": "2px",
    "text": "#ffffff",
    "valueText": "#ededed",
    "keyText": "#ffffff",
    "sectionText": "#ffffff",
    "textMuted": "#c8c8c8",
    "textDisabled": "#c8c8c8",
    "rowRule": "#9a9a9a",
    "sectionRule": "#ffffff",
    "divider": "#9a9a9a",
    "focus": "#ffd54a",
    "inputFocus": "#ffd54a",
    "primary": "#ffd08a",
    "primaryHover": "#ffdfae",
    "primaryPressed": "#f0b86a",
    "primaryText": "#000000",
    "accent": "#ffd54a",
    "selectedRow": "#2a2a2a",
    "selectedBorder": "#ffffff",
    "selectedBar": "#ffd08a",
    "menuBg": "#121212",
    "menuHover": "#3a3a3a",
    "tooltipBg": "#000000",
    "tooltipText": "#ffffff",
    "tooltipBorder": "#bdbdbd",
    "splitter": "#9a9a9a",
    "splitterHover": "#ffffff",
    "scrollHandle": "#bdbdbd",
    "scrollHover": "#ffffff",
    "headerBg": "#2a2a2a",
    "treeBg": "#121212",
    "treeSelect": "#3a3a3a",
    "sectionRowBg": "#2a2a2a",
    "sectionRowBorder": "#bdbdbd",
    "link": "#ffffff",
}

COLOR_TOKENS = frozenset(k for k in DEFAULT_TOKENS if k != "controlBorder")
_HEX = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
HELP_FILENAME = "README.txt"
_HELP_MARKER = "# dreamSort themes - quick guide"
_HELP_COLOR_GROUPS = (
    ("Base surfaces", (
        ("window", "main window background and backdrop veil/overlay colour"),
        ("card", "cards and details sheet background"),
        ("cardBorder", "card and details sheet border"),
        ("rowBg", "mod row background"),
        ("rowHover", "mod row hover background"),
        ("rowChildHover", "child/compact row hover background"),
        ("surface", "inputs and normal button background"),
        ("surfaceHover", "button/input hover background"),
        ("surfacePressed", "button/input pressed background"),
        ("chipBg", "generic chip background"),
        ("border", "control border"),
        ("borderHover", "hovered control border"),
        ("sectionRowBg", "section/folder header row background"),
        ("sectionRowBorder", "section/folder header row border"),
        ("sectionRowHover", "hovered section/folder header row"),
        ("treeBg", "conflict tree background"),
        ("treeSelect", "conflict tree selected item"),
        ("headerBg", "tree column header background"),
        ("menuBg", "menu background"),
        ("menuHover", "hovered menu item background"),
        ("tooltipBg", "tooltip background"),
        ("tooltipText", "tooltip text"),
        ("tooltipBorder", "tooltip border"),
        ("overlay", "dark veil behind modal overlays (alpha applied)"),
    )),
    ("Text", (
        ("text", "main UI text"),
        ("valueText", "detail values"),
        ("keyText", "detail keys/labels"),
        ("sectionText", "detail section headings"),
        ("textMuted", "secondary/hint/legend text"),
        ("textDisabled", "disabled text"),
    )),
    ("Rules and accents", (
        ("rowRule", "row separator rule"),
        ("sectionRule", "section separator rule"),
        ("divider", "menu and panel divider"),
        ("splitter", "splitter handle"),
        ("splitterHover", "hovered splitter handle"),
        ("scrollHandle", "scrollbar handle"),
        ("scrollHover", "hovered scrollbar handle"),
        ("focus", "keyboard focus ring"),
        ("inputFocus", "focused input border"),
        ("accent", "accent outline"),
        ("link", "clickable link text"),
    )),
    ("Primary actions", (
        ("primary", "primary button background"),
        ("primaryHover", "primary button hover"),
        ("primaryPressed", "primary button pressed"),
        ("primaryText", "text on primary buttons and selection bar"),
    )),
    ("Selection and status", (
        ("selectedRow", "selected row background"),
        ("selectedBorder", "selected row border"),
        ("selectedBar", "selection bar and drag highlight"),
        ("success", "success/resolved conflict"),
        ("error", "error/losing conflict"),
        ("noConflict", "loaded mod row border/status"),
        ("engineModule", "engine module accent"),
        ("disabled", "disabled row border/status"),
    )),
    ("Cheats and checkboxes", (
        ("cheat", "cheat and section header accent text"),
        ("cheatBorder", "cheat row border"),
        ("checkboxDisabledBorder", "disabled checkbox border"),
    )),
    ("Tags and chips", (
        ("chip", "default tag background"),
        ("chipText", "default tag text"),
        ("chipRomfs", "romFS tag background"),
        ("chipRomfsText", "romFS tag text"),
        ("chipExefs", "exeFS tag background"),
        ("chipExefsText", "exeFS tag text"),
        ("chipForge", "Forge tag background"),
        ("chipForgeText", "Forge tag text"),
        ("chipModule", "module tag background"),
        ("chipModuleText", "module tag text"),
        ("chipArc", "arc tag background"),
        ("chipArcText", "arc tag text"),
        ("chipMuted", "muted tag background"),
        ("chipMutedText", "muted tag text"),
        ("chipUpdate", "update tag background"),
        ("chipUpdateText", "update tag text"),
        ("chipChoice", "choice tag background"),
        ("chipChoiceText", "choice tag text"),
        ("chipNoneText", "no-conflict tag text"),
    )),
)


def help_text():
    # plain-text guide created beside themes
    lines = [
        _HELP_MARKER,
        "",
        "Where themes go:",
        "  Put this themes folder next to dreamSort.exe / dreamSort.",
        "  When running from source, keep this folder at the repository root.",
        "  A theme is either one JSON file or a folder with theme.json plus its assets:",
        "    themes/MyTheme.json",
        "    themes/My Theme/theme.json  +  background.png",
        "",
        "How to use a theme:",
        "  View -> Theme lists every valid theme. Pick one to apply it immediately;",
        "  Reload Themes rereads files after editing without restarting.",
        "  The stock theme ships as dreamSort_darkTheme.json beside this guide.",
        "  High Contrast temporarily ignores custom colours and the background image.",
        "",
        "What is editable in theme.json:",
        "  name        Display name shown under View -> Theme.",
        "  colors      Any colour key listed below as #rgb or #rrggbb. Omit a key to",
        "              keep the stock dreamSort colour. Unknown keys are ignored.",
        "  font        family, monoFamily, size (5-24, default 9), bold (true/false).",
        "              Families must be installed on the system.",
        "  background  image (relative path inside themes folder; must stay inside),",
        "              mode (cover, contain, stretch, tile, center),",
        "              opacity (0-1, default 1), overlay (0-1, default 0.55; higher",
        "              puts more window-colour veil over the image for readability).",
        "              background may also be a plain image path string.",
        "",
        "  Layout and fonts other than family/size/bold are not theme options.",
        "  Icons are customized separately from themes: View > Custom Icons.",
        "",
        "Example theme.json:",
        "{",
        '  "name": "Night Sky",',
        '  "colors": {',
        '    "window": "#141824",',
        '    "card": "#1e2433",',
        '    "text": "#e8edf7",',
        '    "textMuted": "#9aa8bf",',
        '    "primary": "#9ecbff",',
        '    "primaryText": "#101622",',
        '    "selectedRow": "#2c3d57",',
        '    "selectedBorder": "#9ecbff",',
        '    "selectedBar": "#9ecbff"',
        "  },",
        '  "font": {',
        '    "family": "Segoe UI",',
        '    "monoFamily": "Cascadia Mono",',
        '    "size": 9.5,',
        '    "bold": false',
        "  },",
        '  "background": {',
        '    "image": "background.png",',
        '    "mode": "cover",',
        '    "opacity": 0.85,',
        '    "overlay": 0.55',
        "  }",
        "}",
        "",
        "Colour keys and their defaults:",
    ]
    seen = set()
    help_groups = list(_HELP_COLOR_GROUPS)
    grouped = {key for _title, rows in help_groups for key, _desc in rows}
    missing = sorted(k for k in COLOR_TOKENS if k not in grouped)
    if missing:
        help_groups.append(("Other", tuple((key, "") for key in missing)))
    for title, rows in help_groups:
        lines.append("")
        lines.append(title + ":")
        for key, description in rows:
            if key in seen or key not in DEFAULT_TOKENS:
                continue
            seen.add(key)
            value = DEFAULT_TOKENS[key]
            lines.append("  %-22s %s  %s" % (key, value, description))
    lines.append("")
    return "\n".join(lines)


def _write_help(root):
    path = os.path.join(root, HELP_FILENAME)
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8-sig") as handle:
                first = handle.readline()
            if not first.startswith(_HELP_MARKER):
                return
        with open(path, "w", encoding="utf-8", newline="\r\n") as handle:
            handle.write(help_text())
    except OSError as exc:
        _log_warning("Could not write themes guide %s: %s", path, exc)


class ThemeError(ValueError):
    pass


@dataclass
class ThemeEntry:
    id: str
    name: str
    path: str


@dataclass
class ThemeSpec:
    id: str = ""
    name: str = "Default"
    colors: dict = field(default_factory=dict)
    font_family: str = ""
    mono_family: str = ""
    font_size: float = DEFAULT_FONT_SIZE
    font_bold: bool = False
    background_image: str = ""
    background_mode: str = "cover"
    background_opacity: float = 1.0
    background_overlay: float = DEFAULT_OVERLAY


def _bundled_theme_path():
    # default dark theme shipped inside the package/bundle
    base = getattr(sys, "_MEIPASS", "")
    if base:
        candidate = os.path.join(base, DEFAULT_THEME_RESOURCE)
        if os.path.isfile(candidate):
            return candidate
    package_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(package_root, "themes", "dreamSort_darkTheme.json")


def default_spec():
    path = _bundled_theme_path()
    if os.path.isfile(path):
        try:
            spec = _load_file(path, "")
            spec.id = ""
            return spec
        except ThemeError as exc:
            _log_warning("Could not read bundled default theme: %s", exc)
    return ThemeSpec(
        name=DEFAULT_THEME_NAME,
        colors={key: value for key, value in DEFAULT_TOKENS.items()
                if key in COLOR_TOKENS},
    )


def is_default_theme_id(theme_id):
    value = str(theme_id or "").strip()
    if not value:
        return True
    try:
        return _normalise_id(value).casefold() == DEFAULT_THEME_FILENAME.casefold()
    except ThemeError:
        return False


def _log_warning(message, *args):
    try:
        from .. import app_logging
        app_logging.warning(message, *args)
    except Exception:
        pass


def themes_dir(create=False):
    override = os.environ.get("DREAMSORT_THEMES_DIR", "").strip()
    if override:
        root = os.path.abspath(override)
    else:
        from ..storage import config_path
        root = os.path.join(os.path.dirname(config_path()), "themes")
    if create:
        try:
            os.makedirs(root, exist_ok=True)
            _write_help(root)
        except OSError as exc:
            _log_warning("Could not create themes folder %s: %s", root, exc)
    return root


def _provision_default_theme(root):
    target = os.path.join(root, DEFAULT_THEME_FILENAME)
    if os.path.exists(target):
        return
    source = _bundled_theme_path()
    if not os.path.isfile(source):
        return
    try:
        with open(source, "rb") as handle:
            payload = handle.read()
        with open(target, "wb") as handle:
            handle.write(payload)
    except OSError as exc:
        _log_warning("Could not write default theme %s: %s", target, exc)


def ensure_dir():
    root = themes_dir(create=True)
    _provision_default_theme(root)
    return root


def _normalise_id(theme_id):
    value = str(theme_id or "").strip().replace("\\", "/")
    if value.startswith("./"):
        value = value[2:]
    if not value or os.path.isabs(value):
        raise ThemeError("Invalid theme path.")
    parts = value.split("/")
    if any(part in ("", ".", "..") for part in parts) or len(parts) > 2:
        raise ThemeError("Invalid theme path.")
    if len(parts) == 1:
        if not parts[0].lower().endswith(".json"):
            raise ThemeError("Invalid theme file.")
    elif parts[1].lower() != "theme.json":
        raise ThemeError("Invalid theme file.")
    return "/".join(parts)


def _resolve_path(rel_id):
    root = os.path.realpath(themes_dir())
    candidate = os.path.realpath(os.path.join(root, *rel_id.split("/")))
    try:
        inside = os.path.commonpath([root, candidate]) == root
    except ValueError:
        inside = False
    if not inside:
        raise ThemeError("Invalid theme path.")
    return candidate


def _default_name(rel_id):
    parts = rel_id.split("/")
    if len(parts) == 2:
        return parts[0]
    return os.path.splitext(parts[0])[0]


def _colour(value, key):
    if not isinstance(value, str) or not _HEX.match(value.strip()):
        raise ThemeError("Invalid colour for %s." % key)
    text = value.strip().lower()
    if len(text) == 4:
        text = "#" + "".join(char * 2 for char in text[1:])
    return text


def _parse_colors(raw):
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ThemeError("'colors' must be an object.")
    colors = {}
    for key, value in raw.items():
        if key not in COLOR_TOKENS:
            _log_warning("Unknown theme colour key ignored: %s", key)
            continue
        colors[key] = _colour(value, key)
    return colors


def _font_text(raw, *keys):
    for key in keys:
        value = raw.get(key)
        if value is None:
            continue
        if not isinstance(value, str):
            raise ThemeError("'font.%s' must be text." % key)
        text = value.strip()
        if text:
            return text[:80]
    return ""


def _fraction(value, label, default):
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ThemeError("'%s' must be a number." % label)
    number = float(value)
    if not 0.0 <= number <= 1.0:
        raise ThemeError("'%s' must be between 0 and 1." % label)
    return number


def _parse_font(raw):
    if raw is None:
        return ("", "", DEFAULT_FONT_SIZE, False)
    if not isinstance(raw, dict):
        raise ThemeError("'font' must be an object.")
    family = _font_text(raw, "family", "uiFamily", "ui_family")
    mono = _font_text(raw, "monoFamily", "mono_family")
    size = raw.get("size", DEFAULT_FONT_SIZE)
    if isinstance(size, bool) or not isinstance(size, (int, float)):
        raise ThemeError("'font.size' must be a number.")
    size = float(size)
    if not MIN_FONT_SIZE <= size <= MAX_FONT_SIZE:
        raise ThemeError("'font.size' must be between %s and %s." % (
            int(MIN_FONT_SIZE), int(MAX_FONT_SIZE)))
    bold = raw.get("bold", False)
    if not isinstance(bold, bool):
        raise ThemeError("'font.bold' must be true or false.")
    return (family, mono, size, bold)


def _parse_background(raw, theme_file):
    if raw is None or raw == "":
        return ("", "cover", 1.0, DEFAULT_OVERLAY)
    if isinstance(raw, str):
        raw = {"image": raw}
    if not isinstance(raw, dict):
        raise ThemeError("'background' must be an object or image path.")
    image = raw.get("image", "")
    if image is None:
        image = ""
    if not isinstance(image, str):
        raise ThemeError("'background.image' must be text.")
    image = image.strip()
    mode = raw.get("mode", "cover")
    if not isinstance(mode, str) or mode.strip().lower() not in BACKGROUND_MODES:
        raise ThemeError("'background.mode' must be one of: %s"
                         % ", ".join(BACKGROUND_MODES))
    mode = mode.strip().lower()
    opacity = _fraction(raw.get("opacity"), "background.opacity", 1.0)
    overlay = _fraction(raw.get("overlay"), "background.overlay",
                        DEFAULT_OVERLAY)
    if not image:
        return ("", mode, opacity, overlay)
    if os.path.isabs(image):
        raise ThemeError("'background.image' must be relative to the theme.")
    root = os.path.realpath(themes_dir())
    base = os.path.dirname(os.path.realpath(theme_file))
    candidate = os.path.realpath(os.path.join(base, image.replace("\\", "/")))
    try:
        inside = os.path.commonpath([root, candidate]) == root
    except ValueError:
        inside = False
    if not inside:
        raise ThemeError("'background.image' must stay inside the themes folder.")
    if not os.path.isfile(candidate):
        _log_warning("Theme background image not found: %s", candidate)
        return ("", mode, opacity, overlay)
    return (candidate, mode, opacity, overlay)


def _load_file(path, rel_id):
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        raise ThemeError("Could not read theme file: %s" % exc)
    if not isinstance(data, dict):
        raise ThemeError("Theme file must hold a JSON object.")
    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        name = _default_name(rel_id)
    name = name.strip()[:80]
    colors = _parse_colors(data.get("colors"))
    family, mono, size, bold = _parse_font(data.get("font"))
    image, mode, opacity, overlay = _parse_background(
        data.get("background"), path)
    return ThemeSpec(
        id=rel_id,
        name=name,
        colors=colors,
        font_family=family,
        mono_family=mono,
        font_size=size,
        font_bold=bold,
        background_image=image,
        background_mode=mode,
        background_opacity=opacity,
        background_overlay=overlay,
    )


def discover():
    root = themes_dir()
    entries = []
    names = []
    if os.path.isdir(root):
        try:
            names = sorted(os.listdir(root), key=str.casefold)
        except OSError as exc:
            _log_warning("Could not read themes folder %s: %s", root, exc)
    for name in names:
        path = os.path.join(root, name)
        if os.path.isfile(path) and name.lower().endswith(".json"):
            rel_id = _normalise_id(name)
        elif os.path.isdir(path):
            candidate = os.path.join(path, "theme.json")
            if not os.path.isfile(candidate):
                continue
            rel_id = _normalise_id("%s/theme.json" % name)
            path = candidate
        else:
            continue
        try:
            spec = _load_file(path, rel_id)
        except ThemeError as exc:
            _log_warning("Skipping theme %s: %s", rel_id, exc)
            continue
        entries.append(ThemeEntry(id=rel_id, name=spec.name, path=path))
    if not any(entry.id.casefold() == DEFAULT_THEME_FILENAME.casefold()
               for entry in entries):
        bundled = _bundled_theme_path()
        if os.path.isfile(bundled):
            try:
                spec = _load_file(bundled, DEFAULT_THEME_FILENAME)
            except ThemeError as exc:
                _log_warning("Skipping bundled default theme: %s", exc)
            else:
                entries.insert(0, ThemeEntry(
                    id=DEFAULT_THEME_FILENAME, name=spec.name, path=bundled))
    entries.sort(key=lambda entry: (
        entry.id.casefold() != DEFAULT_THEME_FILENAME.casefold(),
        entry.name.casefold(), entry.id.casefold()))
    return entries


def load_theme(theme_id):
    if not theme_id:
        return default_spec()
    rel_id = _normalise_id(theme_id)
    path = _resolve_path(rel_id)
    if not os.path.isfile(path):
        if rel_id.casefold() == DEFAULT_THEME_FILENAME.casefold():
            bundled = _bundled_theme_path()
            if os.path.isfile(bundled):
                return _load_file(bundled, DEFAULT_THEME_FILENAME)
        raise ThemeError("Theme not found: %s" % theme_id)
    return _load_file(path, rel_id)