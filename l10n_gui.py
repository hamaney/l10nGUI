"""l10n GUI — ARB file editor built with NiceGUI."""

import asyncio
import json
import logging
from pathlib import Path

from nicegui import ui

logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("l10n")

# ---------------------------------------------------------------------------
# Data layer (carried over from l10n_editor.py)
# ---------------------------------------------------------------------------
_STATE_FILE = Path(__file__).parent / ".l10n_state.json"
_ARB_DIR: Path | None = None


def _save_state(arb_dir: Path) -> None:
    _STATE_FILE.write_text(json.dumps({"arb_dir": str(arb_dir)}), encoding="utf-8")


def _load_state() -> Path | None:
    try:
        data = json.loads(_STATE_FILE.read_text(encoding="utf-8"))
        p = Path(data["arb_dir"])
        return p if p.is_dir() else None
    except (OSError, json.JSONDecodeError, KeyError):
        return None


def _get_arb_dir() -> Path | None:
    global _ARB_DIR
    if _ARB_DIR is None:
        _ARB_DIR = _load_state()
    return _ARB_DIR


def _set_arb_dir(p: Path) -> None:
    global _ARB_DIR
    _ARB_DIR = p
    _save_state(p)
    log.info("ARB_DIR set to: %s", p)


def discover_arb_files() -> dict[str, Path]:
    arb_dir = _get_arb_dir()
    if arb_dir is None:
        return {}
    files = {}
    for p in sorted(arb_dir.rglob("app_*.arb")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            locale = data.get("@@locale", p.stem.removeprefix("app_"))
            files[locale] = p
        except (json.JSONDecodeError, OSError):
            continue
    return files


def load_arb(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def save_arb(path: Path, data: dict) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def build_grid_data() -> tuple[list[str], list[dict], dict[str, int]]:
    """Return (locales, rows, missing_counts)."""
    arb_files = discover_arb_files()
    locales = sorted(arb_files.keys())

    all_keys: set[str] = set()
    locale_data: dict[str, dict] = {}
    for locale, path in arb_files.items():
        data = load_arb(path)
        locale_data[locale] = data
        all_keys.update(k for k in data if not k.startswith("@"))

    rows = []
    for key in sorted(all_keys):
        row = {"key": key}
        for locale in locales:
            row[locale] = locale_data.get(locale, {}).get(key, "")
        rows.append(row)

    missing = {}
    for locale in locales:
        missing[locale] = sum(1 for r in rows if not r.get(locale))

    return locales, rows, missing


def save_cell(key: str, lang: str, value: str) -> bool:
    """Save a single cell value back to the ARB file. Returns True on success."""
    arb_files = discover_arb_files()
    path = arb_files.get(lang)
    if not path:
        return False
    data = load_arb(path)
    if value == "" or value is None:
        data.pop(key, None)
    else:
        data[key] = value
    save_arb(path, data)
    return True


def browse_directory(raw: str) -> dict:
    """List contents of a directory. Returns dict with path, parent, entries, arb_count."""
    if not raw:
        raw = str(Path.home())
    target = Path(raw).resolve()
    if not target.is_dir():
        return {"error": f"Not a directory: {target}"}

    entries = []
    try:
        for child in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
            if child.name.startswith("."):
                continue
            if child.is_dir() or child.suffix == ".arb":
                entries.append({
                    "name": child.name,
                    "path": str(child),
                    "is_dir": child.is_dir(),
                })
    except PermissionError:
        return {"error": f"Permission denied: {target}"}

    arb_count = sum(1 for _ in target.rglob("app_*.arb"))
    return {
        "path": str(target),
        "parent": str(target.parent) if target.parent != target else None,
        "entries": entries,
        "arb_count": arb_count,
    }


# ---------------------------------------------------------------------------
# Flutter gen-l10n helpers
# ---------------------------------------------------------------------------
def find_flutter_projects() -> list[Path]:
    """Find Flutter project roots (directories with pubspec.yaml) under the ARB dir."""
    arb_dir = _get_arb_dir()
    if arb_dir is None:
        return []
    seen: set[Path] = set()
    for pubspec in arb_dir.rglob("pubspec.yaml"):
        project_root = pubspec.parent
        if project_root not in seen:
            seen.add(project_root)
    return sorted(seen)


async def run_gen_l10n(projects: list[Path]) -> list[tuple[Path, bool, str]]:
    """Run `flutter gen-l10n` in each project. Returns list of (path, success, output)."""
    results: list[tuple[Path, bool, str]] = []
    for project in projects:
        try:
            proc = await asyncio.create_subprocess_exec(
                "flutter", "gen-l10n",
                cwd=str(project),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await proc.communicate()
            output = (stdout.decode() + stderr.decode()).strip()
            results.append((project, proc.returncode == 0, output))
        except Exception as exc:
            results.append((project, False, str(exc)))
    return results


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------
def build_page():
    """Build the main editor page."""
    locales, rows, missing = build_grid_data()
    arb_dir = _get_arb_dir()

    # ---- State holders ----
    grid_ref = {"grid": None, "locales": locales}
    filter_state = {"search": "", "missing_only": False}
    dirty_state = {"dirty": False}

    # ---- Helper: rebuild stats text ----
    def stats_text(locs: list[str], miss: dict[str, int], total: int) -> str:
        parts = [f"{total} keys"]
        for loc in locs:
            m = miss.get(loc, 0)
            if m > 0:
                parts.append(f"{loc}: {m} missing")
            else:
                parts.append(f"{loc}: complete")
        return "  |  ".join(parts)

    # ---- Header ----
    with ui.header().classes("items-center justify-between bg-[#1a1a2e] px-6 py-3"):
        with ui.row().classes("items-center gap-3"):
            ui.label("l10n GUI Editor").classes("text-lg font-semibold text-white")
            dir_label = ui.label(str(arb_dir or "")).classes(
                "text-xs text-gray-400 font-mono max-w-[400px] truncate"
            )
        with ui.row().classes("items-center gap-4"):
            stats_label = ui.label(stats_text(locales, missing, len(rows))).classes(
                "text-sm text-gray-400"
            )
            regen_btn = ui.button("Regenerate Dart", on_click=lambda: on_regen_click()).props(
                "color=teal dense"
            )
            regen_btn.set_enabled(False)
            browse_btn = ui.button("Browse", on_click=lambda: open_browse_dialog()).props(
                "color=indigo dense"
            )

    # ---- Toolbar ----
    with ui.row().classes(
        "w-full items-center gap-3 px-6 py-2 bg-white border-b border-gray-200 sticky top-[52px] z-50"
    ):
        search_input = ui.input(placeholder="Filter by key or value...").classes(
            "flex-grow max-w-[500px]"
        ).props("dense outlined")
        missing_checkbox = ui.checkbox("Missing only")
        match_label = ui.label("").classes("text-sm text-gray-500")

    # ---- AG Grid ----
    def make_col_defs(locs: list[str]) -> list[dict]:
        cols = [
            {
                "field": "key",
                "headerName": "Key",
                "pinned": "left",
                "width": 280,
                "minWidth": 200,
                "editable": False,
                "cellStyle": {
                    "fontFamily": "monospace",
                    "fontSize": "12px",
                    "color": "#6366f1",
                },
                "filter": True,
            }
        ]
        for loc in locs:
            col = {
                "field": loc,
                "headerName": loc,
                "editable": True,
                "width": 350,
                "minWidth": 200,
                "cellClassRules": {
                    "bg-amber-50 border-l-2 border-amber-300": "!x",
                },
                "filter": True,
                "wrapText": True,
                "autoHeight": True,
                "cellEditor": "agLargeTextCellEditor",
                "cellEditorPopup": True,
            }
            if loc == "ar":
                col["cellStyle"] = {"direction": "rtl", "textAlign": "right"}
            cols.append(col)
        return cols

    grid = ui.aggrid(
        {
            "columnDefs": make_col_defs(locales),
            "rowData": rows,
            "defaultColDef": {
                "resizable": True,
                "sortable": True,
                "wrapText": True,
                "autoHeight": True,
            },
            "animateRows": True,
            "domLayout": "autoHeight",
            "stopEditingWhenCellsLoseFocus": True,
        }
    ).classes("w-full px-6").style("margin-top: 8px")

    grid_ref["grid"] = grid

    # ---- Cell edit handler ----
    async def on_cell_changed(e):
        data = e.args
        key = data["data"]["key"]
        field = data["colId"]
        value = data["value"] or ""

        if field == "key":
            return

        ok = save_cell(key, field, value)
        if ok:
            ui.notify(f"Saved {key} [{field}]", type="positive", position="bottom-right", timeout=1500)
            log.info("Saved %s [%s]", key, field)
            dirty_state["dirty"] = True
            regen_btn.set_enabled(True)
        else:
            ui.notify(f"Save failed: {key} [{field}]", type="negative", position="bottom-right")
            log.error("Save failed %s [%s]", key, field)

    grid.on("cellValueChanged", on_cell_changed)

    # ---- Regenerate Dart handler ----
    async def on_regen_click():
        projects = find_flutter_projects()
        if not projects:
            ui.notify("No Flutter projects found under the selected directory", type="warning")
            return
        regen_btn.set_enabled(False)
        ui.notify(f"Running flutter gen-l10n in {len(projects)} project(s)...", type="info", timeout=2000)
        results = await run_gen_l10n(projects)
        for project, success, output in results:
            name = project.name
            if success:
                ui.notify(f"{name}: gen-l10n succeeded", type="positive", timeout=3000)
                log.info("gen-l10n succeeded in %s", project)
            else:
                ui.notify(f"{name}: gen-l10n failed — {output[:200]}", type="negative", timeout=5000)
                log.error("gen-l10n failed in %s: %s", project, output)
        dirty_state["dirty"] = False

    # ---- Filtering ----
    async def apply_filter():
        q = filter_state["search"].strip().lower()
        only_missing = filter_state["missing_only"]
        locs = grid_ref["locales"]

        _, all_rows, _ = build_grid_data()
        filtered = []
        for row in all_rows:
            # Missing filter
            if only_missing:
                has_missing = any(not row.get(loc) for loc in locs)
                if not has_missing:
                    continue
            # Text filter
            if q:
                searchable = row["key"].lower() + " " + " ".join(
                    (row.get(loc) or "").lower() for loc in locs
                )
                if q not in searchable:
                    continue
            filtered.append(row)

        grid.options["rowData"] = filtered
        grid.update()
        total = len(all_rows)
        shown = len(filtered)
        if q or only_missing:
            match_label.set_text(f"{shown} / {total}")
        else:
            match_label.set_text("")

    async def on_search_change(e):
        filter_state["search"] = e.value or ""
        await apply_filter()

    async def on_missing_change(e):
        filter_state["missing_only"] = e.value
        await apply_filter()

    search_input.on("update:model-value", on_search_change)
    missing_checkbox.on_value_change(on_missing_change)

    # ---- Browse Dialog ----
    browse_state = {"path": "", "parent": None, "history": [], "index": -1}

    dialog = ui.dialog().props("maximized=false persistent=false").classes("max-w-[600px]")
    with dialog, ui.card().classes("w-[600px] max-h-[80vh]"):
        with ui.row().classes("w-full items-center justify-between px-4 py-3 border-b"):
            ui.label("Select ARB Directory").classes("text-base font-semibold")
            ui.button(icon="close", on_click=dialog.close).props("flat round dense")

        # Navigation bar
        with ui.row().classes("w-full items-center gap-1 px-3 py-2 bg-gray-50 border-b"):
            back_btn = ui.button(icon="arrow_back", on_click=lambda: nav_back()).props(
                "flat round dense"
            )
            fwd_btn = ui.button(icon="arrow_forward", on_click=lambda: nav_forward()).props(
                "flat round dense"
            )
            up_btn = ui.button(icon="arrow_upward", on_click=lambda: nav_up()).props(
                "flat round dense"
            )
            breadcrumb_label = ui.label("").classes(
                "flex-grow text-xs font-mono text-indigo-600 truncate"
            )

        # Path input
        with ui.row().classes("w-full px-3 py-1 bg-gray-50 border-b gap-2"):
            path_input = ui.input(placeholder="/path/to/l10n").classes("flex-grow").props(
                "dense outlined"
            )
            ui.button("Go", on_click=lambda: browse_to(path_input.value, add_history=True)).props(
                "dense color=grey"
            )

        # File list
        file_list_container = ui.column().classes("w-full overflow-y-auto max-h-[400px] gap-0")

        # Footer
        with ui.row().classes("w-full items-center justify-between px-4 py-3 border-t"):
            arb_info_label = ui.label("No ARB files here").classes("text-sm text-gray-500")
            select_btn = ui.button(
                "Select This Directory",
                on_click=lambda: select_directory(),
            ).props("color=green")

    def update_nav_buttons():
        back_btn.set_enabled(browse_state["index"] > 0)
        fwd_btn.set_enabled(browse_state["index"] < len(browse_state["history"]) - 1)
        up_btn.set_enabled(browse_state["parent"] is not None)

    def browse_to(path: str, add_history: bool = True):
        result = browse_directory(path)
        if "error" in result:
            ui.notify(result["error"], type="negative")
            return

        browse_state["path"] = result["path"]
        browse_state["parent"] = result["parent"]
        path_input.set_value(result["path"])
        breadcrumb_label.set_text(result["path"])

        if add_history:
            browse_state["history"] = browse_state["history"][:browse_state["index"] + 1]
            browse_state["history"].append(result["path"])
            browse_state["index"] = len(browse_state["history"]) - 1

        update_nav_buttons()

        # Rebuild file list
        file_list_container.clear()
        with file_list_container:
            for entry in result["entries"]:
                icon = "folder" if entry["is_dir"] else "description"
                color = "amber" if entry["is_dir"] else "indigo"
                with ui.item(on_click=lambda p=entry["path"]: browse_to(p, True)).classes(
                    "border-b border-gray-100 cursor-pointer hover:bg-indigo-50"
                ):
                    with ui.item_section().props("avatar"):
                        ui.icon(icon, color=color)
                    with ui.item_section():
                        ui.item_label(entry["name"])

        # Footer info
        ac = result["arb_count"]
        if ac > 0:
            arb_info_label.set_text(f"{ac} ARB file(s) found (including subfolders)")
            arb_info_label.classes(remove="text-gray-500", add="text-green-600 font-medium")
            select_btn.set_enabled(True)
        else:
            arb_info_label.set_text("No ARB files found (searches subfolders)")
            arb_info_label.classes(remove="text-green-600 font-medium", add="text-gray-500")
            select_btn.set_enabled(False)

    def nav_back():
        if browse_state["index"] > 0:
            browse_state["index"] -= 1
            browse_to(browse_state["history"][browse_state["index"]], add_history=False)

    def nav_forward():
        if browse_state["index"] < len(browse_state["history"]) - 1:
            browse_state["index"] += 1
            browse_to(browse_state["history"][browse_state["index"]], add_history=False)

    def nav_up():
        if browse_state["parent"]:
            browse_to(browse_state["parent"], add_history=True)

    def open_browse_dialog():
        start = str(_get_arb_dir() or "")
        browse_to(start, add_history=True)
        dialog.open()

    async def select_directory():
        target = Path(browse_state["path"])
        _set_arb_dir(target)
        files = discover_arb_files()
        if not files:
            ui.notify("No app_*.arb files found", type="negative")
            return

        dialog.close()

        # Reload grid data
        locs, new_rows, miss = build_grid_data()
        grid_ref["locales"] = locs
        grid.options["columnDefs"] = make_col_defs(locs)
        grid.options["rowData"] = new_rows
        grid.update()

        # Update header
        dir_label.set_text(str(target))
        stats_label.set_text(stats_text(locs, miss, len(new_rows)))
        match_label.set_text("")
        filter_state["search"] = ""
        filter_state["missing_only"] = False
        search_input.set_value("")
        missing_checkbox.set_value(False)

        dirty_state["dirty"] = False
        regen_btn.set_enabled(False)

        ui.notify(f"Loaded {len(new_rows)} keys from {len(locs)} locale(s)", type="positive")

    # ---- Empty state ----
    if not rows:
        with ui.column().classes("w-full items-center justify-center py-20 text-gray-500"):
            ui.icon("folder_open", size="48px")
            ui.label("No ARB directory loaded.").classes("text-base mt-4")
            ui.label("Click Browse to select a folder — it will search subfolders for app_*.arb files.").classes("text-sm")
            ui.button("Browse", on_click=lambda: open_browse_dialog()).props("color=indigo")


# ---- Entry point ----
@ui.page("/")
def main_page():
    ui.colors(primary="#6366f1")
    build_page()


ui.run(
    title="l10n GUI Editor",
    port=5555,
    reload=True,
    show=False,
)
