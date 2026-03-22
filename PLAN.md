## Architecture Decision — Migrate l10nGUI from Flask+Vanilla JS to NiceGUI

### Context
The current app is a single monolithic HTML file (1,097 lines of inline CSS+JS+Jinja2) served by a Flask backend (252 lines). Every layout change (sticky headers, toolbar height, etc.) requires manual pixel math across CSS and JS. The user wants a Python-only approach that eliminates this fragility.

### Current State

```
l10n_editor.py (Flask, 252 lines)
├── State: .l10n_state.json (persisted ARB directory)
├── GET /               → Jinja2 render full page
├── GET /api/strings    → JSON: all keys + values per locale
├── GET /api/browse     → JSON: directory listing
├── POST /api/set-directory → set ARB dir
└── PATCH /api/strings/<key> → update one translation value

templates/index.html (1,097 lines — CSS + HTML + JS)
├── Header: title, stats (X keys, locale status), Browse button
├── Toolbar: search input, "Missing only" checkbox, match count
├── Table: sticky thead, editable textareas, auto-resize, debounced save
├── File browser modal: back/forward/up, breadcrumbs, path input, file list
├── Toast notifications
└── Log panel (debug)
```

**Features to preserve:**
1. Browse filesystem → select ARB directory
2. Table of all keys × locales with inline editing
3. Auto-save on edit (debounced)
4. Filter by key/value text
5. Filter "missing only"
6. Stats: total keys, missing count per locale
7. RTL support for Arabic
8. Empty/missing cell highlighting
9. Save feedback (saving → saved → error states)
10. Persist selected directory across restarts

### Proposed Design

**Single file: `app.py`** — replaces both `l10n_editor.py` and `templates/index.html`

```
app.py (NiceGUI, ~250-300 lines estimated)
├── Data layer (reuse): discover_arb_files(), load_arb(), save_arb(), etc.
├── UI layer (new):
│   ├── Header row: ui.header → title + stats + Browse button
│   ├── Toolbar row: ui.input (search) + ui.checkbox (missing only)
│   ├── AG Grid table: column defs from locales, row data from ARB files
│   │   └── on cell_value_changed → save to ARB file
│   └── Browse dialog: ui.dialog → ui.list for directory entries
└── State: same .l10n_state.json pattern
```

```
User interaction flow:
┌─────────────────────────────────────────────────┐
│  Browser                                        │
│  ┌───────────────────────────────────────────┐  │
│  │ NiceGUI (auto-generated Vue/Quasar)       │  │
│  │                                           │  │
│  │ ┌─ Header ─────────────────────────────┐  │  │
│  │ │ l10n GUI Editor  [2 keys] [Browse]   │  │  │
│  │ └─────────────────────────────────────────┘  │
│  │ ┌─ Toolbar ────────────────────────────┐  │  │
│  │ │ [Search...] ☐ Missing only  (2/100)  │  │  │
│  │ └─────────────────────────────────────────┘  │
│  │ ┌─ AG Grid ────────────────────────────┐  │  │
│  │ │ Key        │ en          │ ar         │  │  │
│  │ │────────────┼─────────────┼────────────│  │  │
│  │ │ greeting   │ Hello       │ مرحبا      │  │  │
│  │ │ farewell   │ Goodbye     │ [empty]    │  │  │
│  │ └─────────────────────────────────────────┘  │
│  └───────────────────────────────────────────┘  │
│         ▲ WebSocket (auto-managed by NiceGUI)   │
│         ▼                                       │
│  ┌───────────────────────────────────────────┐  │
│  │ Python backend (same process)             │  │
│  │ - ARB file I/O                            │  │
│  │ - State persistence                       │  │
│  └───────────────────────────────────────────┘  │
└─────────────────────────────────────────────────┘
```

### Options Considered

| Option | Pros | Cons | Effort |
|--------|------|------|--------|
| A: NiceGUI + AG Grid | All Python, AG Grid handles table UX (sticky, sort, filter, edit) for free, ~300 lines total, hot reload | New dependency, AG Grid learning curve | ~2-3 hours |
| B: Streamlit | Simplest API, popular, `st.data_editor` exists | Re-runs entire script on every interaction (bad for live editor), limited cell-level save feedback, no file browser dialog | ~3-4 hours |
| C: Flet (Flutter-based) | You already know Flutter, DataTable widget | Less mature table (no AG Grid), more verbose for complex tables, no built-in file browser | ~4-5 hours |
| D: Fix current Flask+JS | No new dependencies, keep existing code | Still a 1,100-line monolith, every change is fragile, JS maintenance burden remains | ~30 min per fix |

### Recommendation

**Option A: NiceGUI + AG Grid**

- AG Grid gives us sticky headers, sorting, filtering, inline editing, cell styling — all the stuff that was 500+ lines of JS — for free
- The entire app becomes ~250-300 lines of Python
- No HTML, no CSS (except minor AG Grid cell styling), no JS
- NiceGUI handles WebSocket communication, reactivity, and layout automatically
- File browser dialog is straightforward with `ui.dialog`

### What Gets Simpler

| Current (Flask+JS) | NiceGUI |
|---------------------|---------|
| 509 lines of CSS | 0 (AG Grid + NiceGUI defaults) |
| 470 lines of JS | 0 (Python callbacks) |
| Manual sticky header pixel math | AG Grid handles it |
| Custom debounced save logic | `on('cellValueChanged', save_value)` |
| Custom textarea auto-resize | AG Grid auto-sizes |
| Custom filter JS | AG Grid built-in filter or simple Python |
| Custom toast notifications | `ui.notify()` |
| Custom modal with navigation | `ui.dialog()` with Python logic |
| Jinja2 template rendering | Not needed — NiceGUI is reactive |

### Failure Modes & Mitigations

| Failure | Impact | Mitigation |
|---------|--------|------------|
| NiceGUI WebSocket drops | UI freezes | NiceGUI auto-reconnects; user refreshes worst case |
| AG Grid doesn't support RTL per-cell | Arabic column renders LTR | Use AG Grid `cellStyle` to set `direction: rtl` for Arabic columns |
| Large ARB files (1000+ keys) | Slow initial load | AG Grid virtualizes rows by default — only renders visible rows |
| File save fails (permissions) | Data loss | Same as current — show error notification, value stays in grid |
| Port conflict (5555) | App won't start | Configurable port, same as current |

### Implementation Chunks

1. **Scaffold NiceGUI app with data layer** (~30 min)
   - Copy data functions from `l10n_editor.py` (discover, load, save, state)
   - Set up `ui.run()` entry point
   - Verify it starts and serves a blank page

2. **Build AG Grid table** (~45 min)
   - Dynamic column definitions from discovered locales
   - Row data from ARB files
   - Inline editing enabled on value columns
   - `cellValueChanged` handler → save to ARB file
   - Pin "Key" column left
   - RTL cell style for Arabic
   - Highlight empty cells (yellow background)

3. **Add header and toolbar** (~30 min)
   - `ui.header` with title + stats labels
   - Search input → AG Grid quick filter or manual row filtering
   - "Missing only" checkbox → filter rows with empty values
   - Match count label

4. **Build file browser dialog** (~45 min)
   - `ui.dialog` with directory listing
   - Back/forward/up navigation (Python-side history stack)
   - Breadcrumb display
   - Path input
   - "Select" button → reload grid data

5. **Polish and parity check** (~30 min)
   - Save feedback (cell flash green/red)
   - Toast/notification on errors
   - Persist directory state
   - Test with actual ARB files from tafaddalo project

### Open Questions

1. **Keep Flask endpoints?** The current `/api/strings` endpoint could be useful for other tools. NiceGUI can mount Flask/FastAPI routes alongside its UI if needed. Recommend: skip for now, add later if needed.
2. **Keep `l10n_editor.py`?** Recommend renaming to `app.py` and replacing contents. Keep old file as `l10n_editor_old.py` for reference until migration is validated.
3. **NiceGUI version?** Use latest stable (2.x). Add to `requirements.txt`.
4. **Port?** Keep 5555 or switch to NiceGUI default 8080? Recommend: keep 5555 for consistency.
