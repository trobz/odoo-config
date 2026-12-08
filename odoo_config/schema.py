"""Schema loading and config resolution for odoo-config."""

import configparser
import os
import re
import shlex
import subprocess
import sys
from importlib.resources import files

import typer

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib  # type: ignore[import-unresolved]


def _read_toml(name):
    return tomllib.loads(files("odoo_config").joinpath(name).read_text())


_PARAM_FIELDS = ("section", "param", "type", "label", "modules", "settings", "generated")


def _merge(core, ov_opts):
    """Layer the trobz overlay on top of the odoo-mined standard (overlay wins).

    Overlay options come first (curated order), then any mined-only options. A
    pinned overlay default forces that value for every version, so it drops the
    mined per-version `by_version`; bounds and `by_version` are inherited from
    the mined standard only where the overlay stays silent. A config parameter's
    mined bounds are a heuristic, so an overlay entry never inherits them: the
    overlay sets its own range, or none.
    """
    options = {key: dict(ov_opts[key]) for key in ov_opts}
    for key in sorted(core):
        options.setdefault(key, {})

    for key, meta in options.items():
        c = core.get(key, {})
        overlay_pins_default = key in ov_opts and "default" in ov_opts[key]

        if "default" not in meta and c.get("default") is not None:
            meta["default"] = c["default"]

        if not overlay_pins_default and "by_version" not in meta and "by_version" in c:
            meta["by_version"] = c["by_version"]

        if meta.pop("unbounded", False):
            meta.pop("min_version", None)
            meta.pop("max_version", None)
        else:
            inherit_bounds = not (key in ov_opts and c.get("param"))
            for b in ("min_version", "max_version"):
                if inherit_bounds and b not in meta and b in c:
                    meta[b] = c[b]

        # Odoo's help, and the descriptive fields of mined config parameters.
        for f in ("help", *_PARAM_FIELDS):
            if f not in meta and f in c:
                meta[f] = c[f]

    return options


PARAM_SECTION = "ir.config_parameter"


def load_params():
    """The odoo-mined ir.config_parameter keys (params.toml), as schema entries.

    Each entry is tagged `param` and lands in the `[ir.config_parameter]`
    section, the one OCA's server_environment_ir_config_parameter reads.
    """
    return {
        key: {**meta, "section": PARAM_SECTION, "param": True}
        for key, meta in _read_toml("params.toml")["params"].items()
    }


def load_core():
    """The odoo-mined standard: options.toml plus params.toml (options win a clash)."""
    return {**load_params(), **_read_toml("options.toml")["options"]}


def load_schema():
    """Return (options, presets): the odoo-mined standard merged with the overlay.

    `options.toml` and `params.toml` are the vendored odoo schemas; `overlay.toml`
    is the trobz customization layer, merged on top here at load time (not baked
    in).
    """
    overlay = _read_toml("overlay.toml")
    return _merge(load_core(), overlay["options"]), overlay.get("presets", {})


def load_preset_hints():
    """Return the overlay's preset hints: {preset: {key: value to switch to later}}."""
    return _read_toml("overlay.toml").get("preset_hints", {})


def resolve_hints(hints, preset):
    """Merge the hints of the selected (comma-separated) presets, later ones winning."""
    out = {}
    for name in str(preset or "").split(","):
        out.update(hints.get(name.strip(), {}))

    return out


def canon(value):
    """Normalise a value for comparison: bool casing and typed/string form.

    File values are strings (configparser) while built defaults are typed, and
    odoo parses booleans case-insensitively, so "5432" == 5432 == 5432.0 and
    "False" == False == "false".
    """
    s = str(value).strip()
    return s.lower() if s.lower() in ("true", "false") else s


def overlay_overrides():
    """Option keys whose effective default the trobz overlay changes or adds.

    An option is flagged when it is absent from odoo's mined standard (a pure
    trobz addition) or its merged default differs from odoo's. Useful to mark
    non-stock defaults in a comparison.
    """
    core = load_core()
    merged = _merge(core, _read_toml("overlay.toml")["options"])
    return {
        key
        for key, meta in merged.items()
        if key not in core or canon(default_for(meta, None)) != canon(default_for(core[key], None))
    }


def _vnum(version):
    """Parse a leading numeric Odoo version (e.g. '19.0', 'saas~16.1') to float."""
    if not version:
        return None

    m = re.search(r"(\d+(?:\.\d+)?)", str(version))
    return float(m.group(1)) if m else None


def valid_for_version(meta, version, enterprise=False):
    """Whether an option applies to the given version and edition.

    Version is not filtered when None. Options tagged `edition = "enterprise"`
    are dropped unless `enterprise` is set (community is the default edition).
    """
    if meta.get("edition") == "enterprise" and not enterprise:
        return False

    v = _vnum(version)
    if v is None:
        return True

    if "min_version" in meta and v < _vnum(meta["min_version"]):
        return False

    return not ("max_version" in meta and v > _vnum(meta["max_version"]))


def is_param(meta, section=None):
    """Whether a key is a config parameter: in-schema, or read from that section."""
    return (meta.get("section") or section) == PARAM_SECTION


def keep_for_version(meta, version, enterprise=False, section=None):
    """Whether an existing key survives version/edition filtering.

    Config parameters are filtered on edition only: their mined version range
    is a heuristic (a key built at runtime in older code looks new), and a key
    out of range is at worst ignored by Odoo, so a value already set is kept.
    """
    return valid_for_version(meta, None if is_param(meta, section) else version, enterprise)


class _CaseSensitiveParser(configparser.ConfigParser):
    """ConfigParser that preserves option-name case (Odoo keys stay as written)."""

    def optionxform(self, optionstr: str) -> str:
        return optionstr


def read_remote(path):
    """Read a remote odoo.conf file from a <machine>:<path> pattern."""
    machine, file = path.split(":")
    args = ["ssh", machine, "cat", shlex.quote(file)]
    result = subprocess.run(  # noqa: S603
        args,
        shell=False,
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        err = (result.stderr or "").strip()
        msg = f"Command failed (exit {result.returncode}): {path}"
        if err:
            msg = f"{msg}: {err}"
        raise typer.BadParameter(msg)
    return result.stdout


def read_conf(path):
    """Parse an odoo.conf into (flat values, key->section map) across all sections.

    Keys form a single namespace. Odoo's sections never share key names
    (`[options]` is flat, `[ir.config_parameter]` is dotted), so this is safe.
    """
    # flat key namespace; a key duplicated across sections collapses
    # (last wins). Re-key by (section, key) if Odoo ever shares a name.
    cp = _CaseSensitiveParser()
    if ":" in str(path):
        content = read_remote(path)
        cp.read_string(content)
    else:
        cp.read(path)

    values, sections = {}, {}
    for section in cp.sections():
        for key, value in cp[section].items():
            values[key] = value
            sections[key] = section

    return values, sections


def collect_env(schema, prefix):
    """Read known option values from the environment, optionally behind a prefix."""
    out = {}
    for key, meta in schema.items():
        # Config parameters are dotted names, which most shells can't export.
        if meta.get("param"):
            continue

        name = (f"{prefix}_{key}" if prefix else key).upper()
        if name in os.environ:
            out[key] = os.environ[name]

    return out


def default_for(meta, version):
    """The option's default for a version, honouring per-version overrides."""
    by_version = meta.get("by_version")
    if by_version:
        v = _vnum(version)
        chosen = None
        for ver in sorted(by_version, key=_vnum):
            if v is None or _vnum(ver) <= v:
                chosen = ver
        return by_version[chosen if chosen is not None else min(by_version, key=_vnum)]

    return meta.get("default", "")


def build(schema, version, fmt, given, enterprise=False):
    """Resolve the option map to emit for a given output format.

    bare     -> only explicitly given keys
    explicit -> given keys plus all mandatory keys (filled from defaults)
    all      -> every option valid for the version

    Config parameters (keys of the `[ir.config_parameter]` section) are written only when given or made
    mandatory by the overlay: server_environment_ir_config_parameter makes the
    file value win over the database (written on first read, re-imposed on
    every write), so a default written there would pin a value Odoo otherwise
    leaves unset and editable. A given parameter is kept even out of its
    (heuristic) version range.
    """
    out = {}
    for key, meta in schema.items():
        if key in given:
            if keep_for_version(meta, version, enterprise):
                out[key] = given[key]
        elif not valid_for_version(meta, version, enterprise) or (
            fmt == "bare" or ((fmt == "explicit" or is_param(meta)) and not meta.get("mandatory"))
        ):
            continue
        else:
            out[key] = default_for(meta, version)

    for key, value in given.items():
        # keep unknown given keys (no schema)
        if key not in schema:
            out[key] = value

    return out


def _fmt(value):
    if isinstance(value, bool):
        return "True" if value else "False"

    return str(value)


def render(built, schema, given, secmap=None, hints=None):
    """Render a resolved option map back to odoo.conf text, grouped by section.

    `hints` maps keys to a value to switch to later by hand (e.g. production
    cron threads at go live): it is rendered commented above the active line.
    """
    secmap = secmap or {}
    hints = hints or {}
    grouped = {"options": []}
    for key, value in built.items():
        section = schema.get(key, {}).get("section") or secmap.get(key, "options")
        grouped.setdefault(section, []).append((key, value))

    lines = []
    for section, items in grouped.items():
        if lines:
            lines.append("")

        lines.append(f"[{section}]")
        for key, value in items:
            meta = schema.get(key, {})
            if meta.get("comment"):
                lines.append(f"; {meta['comment']}")

            if key in hints and canon(hints[key]) != canon(value):
                lines.append(f"; {key} = {_fmt(hints[key])}")

            line = f"{key} = {_fmt(value)}"
            if meta.get("commented") and key not in given:
                line = "; " + line

            lines.append(line)

    return "\n".join(lines) + "\n"


def drop_defaults(values, schema, version):
    """Drop keys whose value equals odoo's stock default for the version (compact).

    Keys invalid for the version are dropped — they don't exist in it, so no
    value is meaningful (matches `clean`/`expand`, which also honour validity).
    Config parameters are not version-filtered (see `keep_for_version`).

    Keys the trobz overlay re-defaults or adds are kept: their default is not
    odoo's, so dropping them would silently fall back to odoo's stock value.
    Unknown keys (absent from the schema) are kept — no default to compare.
    Config parameters are kept too: a file value pins the key in the database
    (server_environment_ir_config_parameter), unlike Odoo's unset default.

    Edition validity is not checked here (compact keeps overlay keys); use
    `clean` to drop options invalid for the version/edition.
    """
    overridden = overlay_overrides()
    out = {}
    for key, value in values.items():
        meta = schema.get(key)
        if meta is not None and not keep_for_version(meta, version, enterprise=True):
            continue

        if (
            meta is not None
            and not is_param(meta)
            and key not in overridden
            and canon(value) == canon(default_for(meta, version))
        ):
            continue

        out[key] = value

    return out


def drop_outdated(values, schema, version, enterprise=False, sections=None):
    """Drop keys unknown to the schema or invalid for the version/edition (clean).

    Config parameters are an open set (custom and OCA modules add their own), so
    unknown keys read from the `[ir.config_parameter]` section (`sections` maps
    key -> section) are kept, and known ones are not version-filtered.
    """
    sections = sections or {}
    return {
        key: value
        for key, value in values.items()
        if (
            keep_for_version(schema[key], version, enterprise, sections.get(key))
            if key in schema
            else is_param({}, sections.get(key))
        )
    }


def explain_rows(values, schema, version, enterprise=False):
    """(key, value, help, default) for each key present in `values`.

    Help is odoo's option description from the vendored snapshot (options.toml);
    an overlay `comment`, when present, overrides it as a trobz-specific note.
    With a version, in-schema keys invalid for it are dropped (config
    parameters: edition only); without one (version None) every row is shown.
    """
    rows = []
    for key, value in values.items():
        meta = schema.get(key, {})
        if meta and not keep_for_version(meta, version, enterprise):
            continue

        help_text = meta.get("comment") or meta.get("help") or meta.get("label") or ""
        default = default_for(meta, version) if meta else ""
        rows.append((key, value, help_text, default))

    return rows


def resolve_given(presets, preset, sources, env, overrides):
    """Merge value sources by precedence: preset < files < env < overrides."""
    given = {}
    if preset:
        for name in str(preset).split(","):
            given.update(presets.get(name.strip(), {}))

    for source in sources:
        given.update(source)

    given.update(env)
    given.update(overrides)
    return given
