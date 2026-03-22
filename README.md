# l10n GUI Editor

A local-first ARB localization file editor. No cloud uploads, no build step — just a Python server and a browser.

![l10n GUI Editor](assets/screenshot.png)

## Quick Start

```bash
pip install -r requirements.txt
python l10n_editor.py
# Open http://localhost:5555 and use Browse to select your l10n directory
```

You can also pass the directory directly:
```bash
python l10n_editor.py /path/to/lib/l10n
```

## Docker

```bash
docker build -t l10ngui .
docker run -p 5555:5555 l10ngui
```

## Features

- Auto-discovers all `app_*.arb` files in a directory
- Editable table with one column per language
- RTL support for Arabic columns
- Search/filter by key or value
- Debounced auto-save on edit
- Shows total keys and missing translation counts
- Preserves key order and `@key` metadata in ARB files
