# Translating dreamSort

UI strings live in plain JSON under `dreamsort/locales/`. You do not need Python to improve an existing translation.

## Files

| File | Language |
| --- | --- |
| `en.json` | English (source) |
| `zh-Hans.json` | 简体中文 |
| `zh-Hant.json` | 繁體中文 |
| `es.json` | Español |
| `fr.json` | Français |
| `de.json` | Deutsch |
| `ko.json` | 한국어 |

Each file has this shape:

```json
{
  "meta": {"locale": "es", "name": "Español", "version": 1},
  "strings": {
    "app.window_title": "dreamSort — Gestor de mods {version}"
  }
}
```

- Translate the values in `strings`. Keys and `meta.locale` stay unchanged.
- Keep `{placeholders}` exactly as written (for example `{count}`, `{plugin}`, `{version}`). They may be moved to fit grammar but must not be renamed or removed.
- Some entries are plurals, for example:

```json
"overlay.title": {"one": "{count} problema encontrado", "other": "{count} problemas encontrados"}
```

`en`, `es`, `fr` and `de` use `one` and `other`. `zh-Hans`, `zh-Hant` and `ko` use only `other`.
- Do not add HTML tags or printf markers such as `%s`. Plain text only.
- Keep product names, file names and technical terms (`dreamSort`, `MHGU Recomp`, `Forge`, `Vulkan`, `log.txt`, `enabled.txt`) as-is where that is what players see on screen.

## Check your work

From the repository root:

```bash
python scripts/locales.py check --strict
```

To see what is still untranslated in one language:

```bash
python scripts/locales.py missing es
```

After English keys are added or changed, pull the new skeleton into a language file:

```bash
python scripts/locales.py sync es
```

`sync` keeps existing translations, adds new keys as empty strings and drops stale keys. To clear one key so it can be translated again:

```bash
python scripts/locales.py reset app.window_title --locale es
```

A language is enabled when its file has full coverage and passes `--strict`. Untranslated entries fall back to English at runtime.

## Testing the app in another language

```bash
python dreamSort.py --lang=fr
```

`--lang` applies only to that run. The saved preference lives in `config.json` under `"language"` (`"auto"` follows the OS, or use one of the locale codes above) and is also available in **View → Language**; changes take effect after a restart. Missing Qt standard-button translations fall back to Qt's default behavior, while dreamSort's own strings use the JSON catalog.

## Adding a new language

1. Add a `LocaleInfo(code, endonym, qt_locale)` entry to `SUPPORTED_LOCALES` in `dreamsort/i18n/locales.py` and list any Qt plural rules in `dreamsort/i18n/plurals.py` if they differ from the simple one/other split.
2. Create `dreamsort/locales/<code>.json` from `en.json`.
3. Run `python scripts/locales.py check --strict` and open a pull request.

For a new locale, also add its Qt `qtbase_<qt_locale>.qm` code to `scripts/stage_qt_translations.py` if Qt ships one.