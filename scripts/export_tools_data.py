"""Refresh the schema snapshot embedded in the 4 web tools.

Each page under site-docs/docs/web-tools/ carries a `<script id="schema-data">`
JSON copy of the merged schema, so it works as a plain static page: the option
pages get the `[options]` schema (plus the overlay's other sections), the
parameter lookup gets the `ir.config_parameter` keys (params.toml + overlay).
Run `make tools-data` after editing odoo_config/options.toml, params.toml or
overlay.toml;
`--check` exits 1 when a page is stale. The "source" stamp is ignored when
comparing, since a committed page can never hold its own commit hash.
"""

import json
import re
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

from odoo_config.schema import PARAM_SECTION, _fmt, _merge, _read_toml, canon, default_for, load_core, valid_for_version

ROOT = Path(__file__).resolve().parent.parent
VERSIONS = _read_toml("options.toml")["versions"]
TOOLS = ROOT / "site-docs/docs/web-tools"
OPTION_PAGES = [
    TOOLS / f"{slug}/index.html" for slug in ("odoo-option-lookup", "odoo-option-matrix", "odoo-conf-builder")
]
PARAM_PAGE = TOOLS / "odoo-param-lookup/index.html"
BLOCK = re.compile(r'(?<=id="schema-data">)(.*?)(?=</script>)', re.DOTALL)
FIELDS = ("section", "help", "comment", "mandatory", "edition", "commented", "min_version", "max_version")


def per_version(meta):
    # Ignore edition: the page shows the value and gates on "edition" itself.
    return {v: _fmt(default_for(meta, v)) if valid_for_version(meta, v, enterprise=True) else None for v in VERSIONS}


def _source():
    commit = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True)  # noqa: S607
    return {"repo": "trobz/odoo-config", "commit": commit.strip(), "describe": f"v{version('odoo-config')}"}


def _presets(overlay):
    return {
        "presets": {name: {k: _fmt(v) for k, v in p.items()} for name, p in overlay.get("presets", {}).items()},
        "preset_hints": {
            name: {k: _fmt(v) for k, v in h.items()} for name, h in overlay.get("preset_hints", {}).items()
        },
    }


def build_data():
    core = load_core()
    overlay = _read_toml("overlay.toml")

    options = []
    for key, meta in _merge(core, overlay["options"]).items():
        # Mined config parameters have their own page; keep those the overlay sets.
        if meta.get("param") and key not in overlay["options"]:
            continue
        in_core = key in core
        entry = {"key": key}
        if "default" in meta:
            entry["default"] = _fmt(meta["default"])
        entry |= {f: meta[f] for f in FIELDS if f in meta}
        if meta.get("by_version"):
            entry["by_version"] = {v: _fmt(val) for v, val in meta["by_version"].items()}
        entry |= {
            "type": type(meta.get("default", "")).__name__,
            "in_core": in_core,
            "in_overlay": key in overlay["options"],
            "trobz": not in_core or canon(default_for(meta, None)) != canon(default_for(core[key], None)),
            "core_default": _fmt(default_for(core[key], None)) if in_core else None,
            "versions": per_version(meta),
        }
        if in_core:
            entry["core_versions"] = per_version(core[key])
        options.append(entry)

    return {"source": _source(), "versions": VERSIONS, **_presets(overlay), "options": options}


OVERLAY_FIELDS = ("default", "comment", "mandatory", "edition")
PARAM_FIELDS = ("type", "label", "help", "modules", "settings", "generated", "min_version", "max_version")


def build_param_data():
    """The `[ir.config_parameter]` keys: Odoo's mined ones, then the overlay's own."""
    core = load_core()
    overlay = _read_toml("overlay.toml")
    merged = _merge(core, overlay["options"])

    params = []
    for key, meta in merged.items():
        if not meta.get("param") and meta.get("section") != PARAM_SECTION:
            continue
        mined = core.get(key) if core.get(key, {}).get("param") else None
        entry = {"key": key}
        if mined:
            entry |= {f: mined[f] for f in PARAM_FIELDS if f in mined}
            entry["odoo_default"] = _fmt(mined["default"]) if "default" in mined else None
            entry["odoo_versions"] = per_version(mined)
        if key in overlay["options"]:
            entry["overlay"] = {f: _fmt(meta[f]) if f == "default" else meta[f] for f in OVERLAY_FIELDS if f in meta}
        entry["versions"] = per_version(meta)
        entry["in_core"] = mined is not None
        entry["trobz"] = key in overlay["options"] and (
            not mined or canon(default_for(meta, None)) != canon(default_for(mined, None))
        )
        params.append(entry)

    params.sort(key=lambda e: e["key"].lower())
    return {"source": _source(), "versions": VERSIONS, **_presets(overlay), "params": params}


def main(check):
    pages = dict.fromkeys(OPTION_PAGES, build_data) | {PARAM_PAGE: build_param_data}
    cache = {}
    for path, builder in pages.items():
        data = cache.setdefault(builder, builder())
        payload = json.dumps(data, separators=(",", ":"))
        head, old, tail = BLOCK.split(path.read_text(), maxsplit=1)
        if {**json.loads(old), "source": data["source"]} != data:
            print(f"{'stale' if check else 'updated'}: {path.relative_to(ROOT)}")
            if check:
                sys.exit("run `make tools-data` to refresh")
            path.write_text(head + payload + tail)


if __name__ == "__main__":
    main("--check" in sys.argv[1:])
