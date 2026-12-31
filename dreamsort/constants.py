# colors

VERSION = "v8.0.10"

# old constant names resolve against the active theme tokens
_COLOR_TOKENS = {
    "BG": "window",
    "TEXT": "text",
    "BORDER": "sectionRowBorder",
    "TEXT_MUTED": "textMuted",
    "PRIMARY": "primary",
    "PRIMARY_TEXT": "primaryText",
    "WIDGET_BG": "card",
    "CONFLICT": "error",
    "RESOLVED_CONFLICT": "success",
    "NO_CONFLICT_FILL": "noConflict",
    "NO_CONFLICT_TEXT": "link",
    "CHEAT_MOD": "cheat",
    "DISABLED": "disabled",
    "DRAG_HIGHLIGHT": "selectedBar",
    "ENGINE_MODULE": "engineModule",
}


class _ColorsMeta(type):
    def __getattr__(cls, name):
        token_name = _COLOR_TOKENS.get(name)
        if token_name is None:
            raise AttributeError(name)
        from .ui import theme
        return theme.token(token_name)


class Colors(metaclass=_ColorsMeta):
    pass
