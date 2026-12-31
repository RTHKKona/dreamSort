# dreamSort — Themes

dreamSort reads custom themes from a `themes/` folder next to the executable:

- Windows / Linux: `themes/` beside `dreamSort.exe` / `dreamSort`
- Source checkout: `themes/` at the repository root

The folder is created on the first frozen launch with a plain-text `README.txt` guide listing every editable key and its default, plus the shipped `dreamSort_darkTheme.json`. **View → Theme → Open Themes Folder** opens it; **Reload Themes** re-reads files without restarting. The default theme file is created only when missing, so local edits are kept.

## File layout

A theme is either one JSON file or a folder holding `theme.json` and its assets:

```text
themes/
  MyTheme.json
  Night Sky/
    theme.json
    background.png
```

Asset paths in `background.image` are resolved relative to the theme file and must stay inside the themes folder. Invalid theme files are skipped with a warning in `dreamsort.log`.

## Example

```json
{
  "name": "Night Sky",
  "colors": {
    "window": "#141824",
    "card": "#1e2433",
    "cardBorder": "#3a4560",
    "rowBg": "#1c2230",
    "rowHover": "#252d40",
    "surface": "#1c2230",
    "surfaceHover": "#2b354b",
    "border": "#44506b",
    "text": "#e8edf7",
    "textMuted": "#9aa8bf",
    "primary": "#9ecbff",
    "primaryText": "#101622",
    "selectedRow": "#2c3d57",
    "selectedBorder": "#9ecbff",
    "selectedBar": "#9ecbff",
    "success": "#7fd39b",
    "error": "#e88f8f",
    "link": "#a8d3ff",
    "focus": "#ffd54a"
  },
  "font": {
    "family": "Segoe UI",
    "monoFamily": "Cascadia Mono",
    "size": 9.5,
    "bold": false
  },
  "background": {
    "image": "background.png",
    "mode": "cover",
    "opacity": 0.85,
    "overlay": 0.55
  }
}
```

Only include the keys you want to override; everything else uses the stock dreamSort dark theme.

## `colors`

Colour values must be `#rgb` or `#rrggbb`. Unknown keys are ignored with a log warning.

| Group | Tokens |
| --- | --- |
| Base surfaces | `window`, `card`, `cardBorder`, `rowBg`, `rowHover`, `rowChildHover`, `surface`, `surfaceHover`, `surfacePressed`, `chipBg`, `border`, `borderHover`, `sectionRowBg`, `sectionRowBorder`, `sectionRowHover`, `treeBg`, `treeSelect`, `headerBg`, `menuBg`, `menuHover`, `tooltipBg`, `tooltipText`, `tooltipBorder`, `overlay` |
| Text | `text`, `valueText`, `keyText`, `sectionText`, `textMuted`, `textDisabled`, `primaryText` |
| Rules & accents | `rowRule`, `sectionRule`, `divider`, `splitter`, `splitterHover`, `scrollHandle`, `scrollHover`, `focus`, `inputFocus`, `accent`, `link` |
| Primary actions | `primary`, `primaryHover`, `primaryPressed`, `primaryText` |
| Selection & conflict | `selectedRow`, `selectedBorder`, `selectedBar`, `success`, `error`, `noConflict`, `engineModule`, `disabled` |
| Cheats | `cheat`, `cheatBorder` |
| Checkboxes | `checkboxDisabledBorder` |
| Tags | `chip`, `chipText`, `chipRomfs`, `chipRomfsText`, `chipExefs`, `chipExefsText`, `chipForge`, `chipForgeText`, `chipModule`, `chipModuleText`, `chipArc`, `chipArcText`, `chipMuted`, `chipMutedText`, `chipUpdate`, `chipUpdateText`, `chipChoice`, `chipChoiceText`, `chipNoneText` |

## `font`

| Key | Meaning |
| --- | --- |
| `family` | UI font family; must be installed on the system |
| `monoFamily` | Monospace family for editors, IDs and logs (default `Consolas`) |
| `size` | Base font size in points, 5–24 (default `9`); other font sizes scale proportionally |
| `bold` | Make the UI font bold (default `false`) |

## `background`

| Key | Meaning |
| --- | --- |
| `image` | Path to an image inside the themes folder (`background` may also be a plain path string); `.gif` backgrounds animate |
| `mode` | `cover` (default), `contain`, `stretch`, `tile` or `center` |
| `opacity` | Image opacity, 0–1 (default `1`); applies to every GIF frame too |
| `overlay` | Window-colour veil over the image, 0–1 (default `0.55`); raise it for text readability |

With a background image active, the main window, top/bottom bars and list/details panel frames become transparent so the image shows behind rows and cards; rows and cards keep their own theme colours. **High Contrast** temporarily disables the backdrop (including GIF playback) and overrides colours for readability.