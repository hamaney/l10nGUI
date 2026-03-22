"""l10n GUI — A local-first ARB file editor."""

import json
import logging
import sys
from pathlib import Path

from flask import Flask, jsonify, render_template, request

logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("l10n")

app = Flask(__name__)

# Persist selected directory so it survives restarts
_STATE_FILE = Path(__file__).parent / ".l10n_state.json"

# In-memory cache — restored lazily from state file on first access
_ARB_DIR: Path | None = None


def _save_state(arb_dir: Path) -> None:
    _STATE_FILE.write_text(json.dumps({"arb_dir": str(arb_dir)}), encoding="utf-8")
    log.info("State saved: %s", arb_dir)


def _load_state() -> Path | None:
    try:
        data = json.loads(_STATE_FILE.read_text(encoding="utf-8"))
        p = Path(data["arb_dir"])
        if p.is_dir():
            log.info("State loaded: %s", p)
            return p
        log.warning("State file points to missing dir: %s", p)
    except (OSError, json.JSONDecodeError, KeyError) as e:
        log.debug("No state file or invalid: %s", e)
    return None


def _get_arb_dir() -> Path | None:
    global _ARB_DIR
    if _ARB_DIR is None:
        _ARB_DIR = _load_state()
    return _ARB_DIR


def _set_arb_dir(p: Path | None) -> None:
    global _ARB_DIR
    _ARB_DIR = p
    log.info("ARB_DIR set to: %s", p)
    if p:
        _save_state(p)


def discover_arb_files() -> dict[str, Path]:
    """Return {locale: path} for all app_*.arb files, searching recursively."""
    arb_dir = _get_arb_dir()
    if arb_dir is None:
        log.debug("discover_arb_files: no dir set")
        return {}
    files = {}
    for p in sorted(arb_dir.rglob("app_*.arb")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            locale = data.get("@@locale", p.stem.removeprefix("app_"))
            files[locale] = p
        except (json.JSONDecodeError, OSError):
            continue
    log.debug("discover_arb_files: %d files in %s", len(files), arb_dir)
    return files


def load_arb(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def save_arb(path: Path, data: dict) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def translatable_keys(data: dict) -> list[str]:
    return [k for k in data if not k.startswith("@")]


def _build_strings_data() -> dict:
    """Shared logic for building the strings payload."""
    arb_files = discover_arb_files()
    locales = sorted(arb_files.keys())

    all_keys: set[str] = set()
    locale_data: dict[str, dict] = {}
    for locale, path in arb_files.items():
        data = load_arb(path)
        locale_data[locale] = data
        all_keys.update(translatable_keys(data))

    keys = sorted(all_keys)
    rows = []
    for key in keys:
        values = {}
        for locale in locales:
            values[locale] = locale_data.get(locale, {}).get(key, "")
        rows.append({"key": key, "values": values})

    missing = {}
    for locale in locales:
        missing[locale] = sum(1 for row in rows if not row["values"].get(locale))

    return {
        "locales": locales,
        "rows": rows,
        "total_keys": len(keys),
        "missing": missing,
    }


@app.route("/")
def index():
    arb_dir = _get_arb_dir()
    log.info("GET / — arb_dir=%s", arb_dir)

    d = _build_strings_data()
    log.info("GET / — rendering %d keys, %d locales", d["total_keys"], len(d["locales"]))

    return render_template(
        "index.html",
        locales=d["locales"],
        rows=d["rows"],
        total_keys=d["total_keys"],
        missing=d["missing"],
        arb_dir=str(arb_dir or ""),
    )


@app.route("/api/strings")
def api_strings():
    d = _build_strings_data()
    log.info("GET /api/strings — %d keys", d["total_keys"])
    return jsonify(d)


@app.route("/api/browse")
def api_browse():
    raw = request.args.get("path", "")
    if not raw:
        raw = str(Path.home())

    target = Path(raw).resolve()
    if not target.is_dir():
        return jsonify({"error": "Not a directory", "path": str(target)}), 400

    entries = []
    try:
        for child in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
            if child.name.startswith("."):
                continue
            entries.append({
                "name": child.name,
                "path": str(child),
                "is_dir": child.is_dir(),
                "is_arb": child.suffix == ".arb",
            })
    except PermissionError:
        return jsonify({"error": "Permission denied", "path": str(target)}), 403

    arb_count = sum(1 for _ in target.rglob("app_*.arb"))
    log.debug("GET /api/browse path=%s arb_count=%d", target, arb_count)

    return jsonify({
        "path": str(target),
        "parent": str(target.parent) if target.parent != target else None,
        "entries": entries,
        "arb_count": arb_count,
    })


@app.route("/api/set-directory", methods=["POST"])
def api_set_directory():
    body = request.get_json(force=True)
    dir_path = body.get("path", "")
    log.info("POST /api/set-directory path=%s", dir_path)

    target = Path(dir_path).resolve()
    if not target.is_dir():
        return jsonify({"error": "Not a directory"}), 400

    _set_arb_dir(target)
    files = discover_arb_files()
    if not files:
        _set_arb_dir(None)
        return jsonify({"error": f"No app_*.arb files found under '{target}'"}), 400

    log.info("Directory set: %s (%d ARB files)", target, len(files))
    return jsonify({"ok": True, "path": str(target), "locales": sorted(files.keys())})


@app.route("/api/strings/<key>", methods=["PATCH"])
def api_update_string(key: str):
    body = request.get_json(force=True)
    lang = body.get("lang")
    value = body.get("value")
    log.info("PATCH /api/strings/%s lang=%s value=%s", key, lang, repr(value)[:60])

    if not lang:
        return jsonify({"error": "lang is required"}), 400

    arb_files = discover_arb_files()
    path = arb_files.get(lang)

    if not path:
        return jsonify({"error": f"No ARB file for locale '{lang}'"}), 404

    data = load_arb(path)

    if value == "" or value is None:
        data.pop(key, None)
    else:
        data[key] = value

    save_arb(path, data)
    return jsonify({"ok": True, "key": key, "lang": lang, "value": value})


if __name__ == "__main__":
    if len(sys.argv) >= 2:
        arb_dir = Path(sys.argv[1])
        if not arb_dir.is_dir():
            log.error("'%s' is not a directory", arb_dir)
            sys.exit(1)
        _set_arb_dir(arb_dir)
        files = discover_arb_files()
        if not files:
            log.error("No app_*.arb files in '%s'", arb_dir)
            sys.exit(1)
        log.info("Found %d ARB file(s): %s", len(files), ", ".join(files.keys()))
    else:
        restored = _load_state()
        if restored:
            log.info("Will restore directory on first request: %s", restored)
        else:
            log.info("No directory — use Browse in the UI")

    log.info("Starting server at http://localhost:5555")
    app.run(host="0.0.0.0", port=5555)
