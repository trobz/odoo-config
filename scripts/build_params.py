"""Generate odoo_config/params.toml: the odoo-mined ir.config_parameter standard.

Mines Odoo's community sources across versions for the `ir.config_parameter`
keys the code reads or writes, with their default, type and a description. Pure
AST/XML parse, no Odoo execution. Like options.toml, this file is a vendored
snapshot: regenerate it only when the supported version set changes.

A key is collected from:

- `get_param` / `set_param` calls (12.0-19.0) and the typed `get_str`,
  `get_int`, `get_float`, `get_bool` / `set_*` calls (20.0+) whose key is a
  string literal, or a module-level string constant of the same file;
- settings fields declared with `config_parameter="<key>"` (their label, help,
  type and default);
- `<record model="ir.config_parameter">` data records and
  `<function model="ir.config_parameter" name="set_param">` calls (and the
  typed `set_str`/`set_int`/`set_float`/`set_bool` of 20.0+);
- `_default_parameters` in base's `ir_config_parameter.py` (set on every new
  database).

The default is the value a database gets without anyone setting the key: a
data record's value first (written on module install), then base's
`_default_parameters`, then the settings field default, then the most common
default given at the read sites. Keys built at runtime (f-strings, `%`) are out
of reach and skipped.

The odoo root is passed in (--odoo or the ODOO_PATH env var) and holds one full
checkout (`odoo/` and `addons/`) per supported version:

    <odoo-root>/
    ├── 12.0/{odoo,addons}/
    ├── 13.0/{odoo,addons}/
    └── ...  (through 20.0)

Usage: python scripts/build_params.py [--odoo PATH] [--versions 12.0,13.0,...]
"""

import argparse
import ast
import json
import os
import re
import sys
import warnings
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "odoo_config" / "params.toml"
sys.path.insert(0, str(ROOT / "scripts"))

from build_schema import _SENTINEL, DEFAULT_VERSIONS, _literal, _toml_key, _toml_value  # noqa: E402

GETTERS = {"get_param": None, "get_str": "str", "get_int": "int", "get_float": "float", "get_bool": "bool"}
SETTERS = {"set_param", "set_str", "set_int", "set_float", "set_bool"}
SETTER_TYPES = {"set_str": "str", "set_int": "int", "set_float": "float", "set_bool": "bool"}
FIELD_TYPES = {
    "Boolean": "bool",
    "Integer": "int",
    "Float": "float",
    "Char": "str",
    "Text": "str",
    "Selection": "str",
    "Many2one": "int",
}
# Hand-picked results of base's `_default_parameters` lambdas that can't be
# read statically (they call uuid/now or read the server config).
BASE_DEFAULTS = {"web.base.url": "http://localhost:8069"}
GENERATED = {"database.secret", "database.uuid", "database.create_date"}
KEY_RE = re.compile(r"[A-Za-z0-9_]+(\.[A-Za-z0-9_\-]+)+")


def _empty(v):
    return v is None or v is False or v == "" or v is _SENTINEL


def _key(node, consts):
    """The literal key of a call's first argument, or None."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        key = node.value
    elif isinstance(node, ast.Name) and isinstance(consts.get(node.id), str):
        key = consts[node.id]
    else:
        return None

    # A dotted name, so `email.message.get_param("charset")` and friends drop out.
    return key if KEY_RE.fullmatch(key) else None


def _consts(tree):
    """Module-level `NAME = <literal>` assignments, to resolve `get_param(NAME)`."""
    out = {}
    for n in tree.body:
        if isinstance(n, ast.Assign) and (v := _literal(n.value)) is not _SENTINEL and isinstance(v, str | int | float):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    out[t.id] = v
    return out


def _parse(path):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        return ast.parse(path.read_text(encoding="utf-8"))


def _core_consts(src):
    """Module-level constants of the odoo/ framework (outside addons), by name.

    Read sites pass framework constants as defaults (`default=
    DEFAULT_MAX_CONTENT_LENGTH`); a name bound to two different values is dropped.
    """
    out, clash = {}, set()
    for path in (src / "odoo").rglob("*.py"):
        if "addons" in path.relative_to(src).parts or "tests" in path.parts:
            continue
        try:
            consts = _consts(_parse(path))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for name, v in consts.items():
            if out.setdefault(name, v) != v:
                clash.add(name)
    return {k: v for k, v in out.items() if k not in clash}


def _value(node, consts):
    """A default argument's value: a literal, or a known constant's."""
    if isinstance(node, ast.Name):
        return consts.get(node.id, _SENTINEL)
    return _literal(node)


def _text(node):
    """A string literal (implicit concatenation included), whitespace collapsed."""
    v = _literal(node) if node is not None else None
    return " ".join(v.split()) if isinstance(v, str) else None


def _field(call, consts):
    """(type, label, help, default) of a `fields.X(..., config_parameter=...)` call."""
    name = call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, "id", "")
    kw = {k.arg: k.value for k in call.keywords if k.arg}
    label = _text(kw.get("string"))
    if label is None:
        # Selection's first positional arg is the choices; the label follows it.
        pos = call.args[1:] if name == "Selection" else call.args
        label = next((t for t in map(_text, pos) if t), None)
        if name == "Many2one" and label and "." in label and " " not in label:
            label = _text(call.args[1]) if len(call.args) > 1 else None

    default = _value(kw["default"], consts) if "default" in kw else _SENTINEL
    return FIELD_TYPES.get(name), label, _text(kw.get("help")), default


def _module(path, root):
    """The addon a file belongs to: the directory right under addons/ (framework: base)."""
    parts = path.relative_to(root).parts
    if "addons" not in parts:
        return "base"
    i = len(parts) - 1 - parts[::-1].index("addons")
    return parts[i + 1]


_HINT = re.compile(r"config_parameter|_default_parameters|\.(get|set)_(param|str|int|float|bool)\(")


def _scan_default_parameters(node, module, put, consts):
    """base's `_default_parameters = {key: lambda: value}`, set on every new database."""
    pairs = zip(node.value.keys, node.value.values, strict=True) if isinstance(node.value, ast.Dict) else []
    for k, v in pairs:
        key = _key(k, consts)
        if key:
            body = _literal(v.body) if isinstance(v, ast.Lambda) else _SENTINEL
            put(key, module, "base", default=BASE_DEFAULTS.get(key, body), generated=key in GENERATED)


def _scan_accessor(call, attr, module, put, consts, or_default):
    """A `get_*` / `set_*` call on ir.config_parameter."""
    key = _key(call.args[0], consts) if call.args else None
    if not key:
        return
    if attr in SETTERS:
        put(key, module, "write", type_=SETTER_TYPES.get(attr))
        return

    dflt = call.args[1] if len(call.args) > 1 else next((k.value for k in call.keywords if k.arg == "default"), None)
    if dflt is None:
        dflt = or_default.get(id(call))
    default = _value(dflt, consts) if dflt is not None else _SENTINEL
    put(key, module, "read", default=default, type_=GETTERS[attr])


def _scan_call(call, module, put, consts, or_default):
    attr = call.func.attr if isinstance(call.func, ast.Attribute) else None
    if attr in GETTERS or attr in SETTERS:
        _scan_accessor(call, attr, module, put, consts, or_default)
        return

    cp = next((k.value for k in call.keywords if k.arg == "config_parameter"), None)
    key = _key(cp, consts) if cp is not None else None
    if key:
        type_, label, help_, default = _field(call, consts)
        put(key, module, "settings", default=default, type_=type_, label=label, help_=help_)


def _is_default_parameters(node):
    return isinstance(node, ast.Assign) and any(
        isinstance(t, ast.Name) and t.id == "_default_parameters" for t in node.targets
    )


def _scan_py(path, module, put, core_consts):
    try:
        if not _HINT.search(path.read_text(encoding="utf-8")):
            return
        tree = _parse(path)
    except (SyntaxError, UnicodeDecodeError):
        return

    consts = core_consts | _consts(tree)
    # `get_int(key) or 80`: Odoo 20.0's typed getters take the fallback this way.
    or_default = {
        id(n.values[0]): n.values[1] for n in ast.walk(tree) if isinstance(n, ast.BoolOp) and isinstance(n.op, ast.Or)
    }
    for n in ast.walk(tree):
        if _is_default_parameters(n):
            _scan_default_parameters(n, module, put, consts)
        elif isinstance(n, ast.Call):
            _scan_call(n, module, put, consts, or_default)


def _xml_records(tree, module, put):
    """`<record model="ir.config_parameter">` data records."""
    for rec in tree.iter("record"):
        if rec.get("model") != "ir.config_parameter":
            continue
        vals = {}
        for f in rec.iter("field"):
            raw = f.get("eval")
            vals[f.get("name")] = _literal(ast.parse(raw, mode="eval").body) if raw else (f.text or "").strip()
        key = vals.get("key")
        if isinstance(key, str) and KEY_RE.fullmatch(key):
            put(key, module, "data", default=vals.get("value", _SENTINEL))


def _xml_function_args(fn):
    """The (key, value) literals of a `<function model="ir.config_parameter" name="set_*">`, or None."""
    raw = fn.get("eval")
    if fn.get("model") != "ir.config_parameter" or fn.get("name") not in SETTERS or not raw:
        return None
    try:
        body = ast.parse(raw, mode="eval").body
    except SyntaxError:
        return None
    if not isinstance(body, ast.Tuple | ast.List) or len(body.elts) != 2:
        return None
    # The value may be an expression (`ref(...)`): keep the key, skip the default.
    return tuple(_literal(e) for e in body.elts)


def _xml_functions(tree, module, put):
    """`<function model="ir.config_parameter" name="set_param">` calls (and 20.0's typed setters)."""
    for fn in tree.iter("function"):
        args = _xml_function_args(fn)
        if args is None:
            continue
        key, value = args
        if isinstance(key, str) and KEY_RE.fullmatch(key):
            put(key, module, "data", default=value, type_=SETTER_TYPES.get(fn.get("name")))


def _scan_xml(path, module, put):
    try:
        tree = ET.parse(path)  # noqa: S314 - Odoo's own data files
    except ET.ParseError:
        return

    _xml_records(tree, module, put)
    _xml_functions(tree, module, put)


# Default precedence: what a fresh database holds when nobody set the key.
_PRIORITY = ("data", "base", "settings", "read")


def _put(found, key, module, kind, default=_SENTINEL, type_=None, label=None, help_=None, generated=False):
    """Record one sighting of `key` (of `kind`: data, base, settings, read, write) in `found`."""
    m = found.setdefault(key, {"modules": set(), "kinds": set(), "defaults": {k: [] for k in _PRIORITY}})
    m["modules"].add(module)
    m["kinds"].add(kind)
    if kind in m["defaults"] and not _empty(default):
        m["defaults"][kind].append(default)
    if type_:
        # A settings field's type beats a typed getter's, which beats a setter's.
        m.setdefault("types", {}).setdefault(kind, type_)
    if label:
        m.setdefault("label", label)
    if help_:
        m.setdefault("help", help_)
    if generated:
        m["generated"] = True


def _scan_sources(src, put):
    """Feed every non-test Python file and data XML file of a checkout to `put`."""
    core_consts = _core_consts(src)
    for path in sorted((src / "odoo").rglob("*.py")) + sorted((src / "addons").rglob("*.py")):
        module = _module(path, src)
        if not {"tests", "upgrades", "migrations"} & set(path.parts) and not module.startswith("test_"):
            _scan_py(path, module, put, core_consts)
    for base in (src / "odoo" / "addons", src / "addons"):
        for path in sorted(base.rglob("*.xml")):
            module = _module(path, src)
            if "data" in path.relative_to(base).parts and "tests" not in path.parts and not module.startswith("test_"):
                _scan_xml(path, module, put)


def _summarize(m):
    """A key's sightings, reduced to its meta: default by precedence, type, label, help."""
    meta = {"modules": sorted(m["modules"]), "settings": "settings" in m["kinds"]}
    vals = next((m["defaults"][kind] for kind in _PRIORITY if m["defaults"][kind]), None)
    if vals:
        meta["default"] = Counter(map(_norm_value, vals)).most_common(1)[0][0]
    types = m.get("types", {})
    if types:
        meta["type"] = next(types[k] for k in ("settings", "read", "data", "write") if k in types)
    meta |= {f: m[f] for f in ("label", "help", "generated") if f in m}
    return meta


def extract(src):
    """{key: meta} for one version's checkout."""
    found = {}
    _scan_sources(src, lambda *a, **kw: _put(found, *a, **kw))
    return {key: _summarize(m) for key, m in found.items()}


def _norm_value(v):
    """A default as stored in the database: ir.config_parameter values are text."""
    if isinstance(v, bool):
        return "True" if v else "False"
    return str(v)


def _param_meta(key, by_ver, versions):
    """One key's meta across versions: newest values, version range, per-version defaults."""
    present = [v for v in versions if key in by_ver[v]]
    seen = [by_ver[v][key] for v in present]
    newest = seen[-1]
    meta = {}
    if newest.get("default") is not None:
        meta["default"] = newest["default"]

    # Type, label and help from the newest version that knows them.
    for f in ("type", "label", "help"):
        found = next((m[f] for m in reversed(seen) if f in m), None)
        if found is not None:
            meta[f] = found

    meta["modules"] = newest["modules"]
    if any(m["settings"] for m in seen):
        meta["settings"] = True
    if newest.get("generated"):
        meta["generated"] = True
    # Range ends only: a key read through a dynamic name in between versions
    # (e.g. publisher_warranty's database.expiration_date) leaves false gaps.
    if versions[0] not in present:
        meta["min_version"] = present[0]
    if versions[-1] not in present:
        meta["max_version"] = present[-1]

    statics = {v: m["default"] for v, m in zip(present, seen, strict=True) if "default" in m}
    if len({repr(d) for d in statics.values()}) > 1 or (statics and len(statics) != len(present)):
        meta["by_version"] = {v: statics.get(v, "") for v in present}
    return meta


def params_schema(odoo, versions):
    by_ver = {v: extract(odoo / v) for v in versions}
    return {key: _param_meta(key, by_ver, versions) for key in sorted(set().union(*by_ver.values()))}


def emit(params, versions):
    lines = [
        "# GENERATED by scripts/build_params.py — do not edit by hand.",
        "# Vendored snapshot of the ir.config_parameter keys odoo's community code",
        "# reads or writes; regenerate only when the supported odoo version set",
        "# changes. Merged into the schema at runtime (schema.load_schema) under the",
        '# "ir.config_parameter" section. Trobz values live in overlay.toml.',
        "",
        f"versions = {json.dumps(versions)}",
        "",
    ]
    for key, meta in params.items():
        lines.append(f"[params.{_toml_key(key)}]")
        for field in ("default", "type", "label", "help", "settings", "generated", "min_version", "max_version"):
            if field in meta:
                lines.append(f"{field} = {_toml_value(meta[field])}")
        lines.append(f"modules = {json.dumps(meta['modules'])}")
        lines.append("")
        if meta.get("by_version"):
            lines.append(f"[params.{_toml_key(key)}.by_version]")
            for ver, val in meta["by_version"].items():
                lines.append(f"{_toml_key(ver)} = {_toml_value(val)}")
            lines.append("")

    OUT.write_text("\n".join(lines).rstrip() + "\n")


def build(odoo, versions):
    missing = [v for v in versions if not (odoo / v / "addons").is_dir() or not (odoo / v / "odoo" / "addons").is_dir()]
    if missing:
        print(f"error: missing {odoo}/<version>/{{odoo,addons}} checkout for: {', '.join(missing)}", file=sys.stderr)
        raise SystemExit(1)

    params = params_schema(odoo, versions)
    emit(params, versions)
    print(f"Wrote {OUT.relative_to(ROOT)}: {len(params)} parameters from {odoo}")


def _parse_args():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument(
        "--odoo",
        default=os.environ.get("ODOO_PATH"),
        type=Path,
        help="Odoo root holding one <version>/{odoo,addons} checkout per version (or set ODOO_PATH).",
    )
    ap.add_argument(
        "--versions",
        default=",".join(DEFAULT_VERSIONS),
        help=f"Comma-separated versions to mine (default: {','.join(DEFAULT_VERSIONS)}).",
    )
    args = ap.parse_args()
    if args.odoo is None:
        ap.error("no odoo path: pass --odoo PATH or set ODOO_PATH")

    return args.odoo, [v.strip() for v in args.versions.split(",") if v.strip()]


if __name__ == "__main__":
    build(*_parse_args())
