from typer.testing import CliRunner

from odoo_config.main import _compare_columns, _row_differs, app
from odoo_config.schema import (
    _merge,
    build,
    collect_env,
    default_for,
    drop_defaults,
    drop_outdated,
    explain_rows,
    load_params,
    load_preset_hints,
    load_schema,
    overlay_overrides,
    read_conf,
    render,
    resolve_given,
    resolve_hints,
    valid_for_version,
)


def test_overlay_overrides():
    overrides = overlay_overrides()
    assert {"proxy_mode", "unaccent", "workers", "max_cron_threads"} <= overrides  # trobz policy
    assert {"sentry_dsn", "running_env"} <= overrides  # trobz-only, absent from odoo
    assert "db_maxconn" not in overrides  # overlay default matches odoo


def test_merge_overlay_precedence():
    core = {"a": {"default": 1, "by_version": {"13.0": 1, "19.0": 9}, "max_version": "19.0"}}

    # overlay silent -> inherits mined default, by_version and bounds
    merged = _merge(core, {})
    assert merged["a"] == {"default": 1, "by_version": {"13.0": 1, "19.0": 9}, "max_version": "19.0"}

    # overlay pins a default -> wins and drops the mined by_version
    merged = _merge(core, {"a": {"default": 5}})
    assert merged["a"]["default"] == 5 and "by_version" not in merged["a"]

    # overlay supplies its own by_version -> wins over the mined one
    merged = _merge(core, {"a": {"by_version": {"18.0": 7}}})
    assert merged["a"]["by_version"] == {"18.0": 7}

    # odoo help is inherited into the merged schema (even when overlay touches the key)
    merged = _merge({"a": {"help": "odoo help"}}, {"a": {"default": 5}})
    assert merged["a"]["help"] == "odoo help"


def test_version_filtering():
    schema, _ = load_schema()
    assert valid_for_version(schema["gevent_port"], "19.0")
    assert not valid_for_version(schema["gevent_port"], "15.0")
    assert valid_for_version(schema["longpolling_port"], "15.0")
    assert not valid_for_version(schema["longpolling_port"], "16.0")

    # EE-only options are dropped for community (default), kept for enterprise
    assert not valid_for_version(schema["database.expiration_date"], "19.0")
    assert valid_for_version(schema["database.expiration_date"], "19.0", enterprise=True)


def test_precedence():
    _, presets = load_schema()
    given = resolve_given(
        presets,
        preset="integration",
        sources=[{"workers": "4"}],
        env={"workers": "8"},
        overrides={"workers": "0"},
    )
    assert given["max_cron_threads"] == 0
    assert given["workers"] == "0"


def test_output_formats():
    schema, _ = load_schema()
    given = {"workers": "8"}

    bare = build(schema, "19.0", "bare", given)
    assert set(bare) == {"workers"}

    explicit = build(schema, "19.0", "explicit", given)
    assert "admin_passwd" in explicit and "db_sslmode" not in explicit  # mandatory vs not

    full = build(schema, "19.0", "all", given)
    assert "db_maxconn" in full and "gevent_port" in full and "longpolling_port" not in full
    assert "database.expiration_date" not in full  # EE-only

    full_ee = build(schema, "19.0", "all", given, enterprise=True)
    assert "database.expiration_date" in full_ee


def test_render_round_trip():
    schema, presets = load_schema()
    given = resolve_given(presets, "production", [{"db_password": "secret"}], {}, {})
    text = render(build(schema, "19.0", "explicit", given), schema, given)
    assert "[options]" in text
    assert "max_cron_threads = 0" in text  # no scheduled actions until go live
    assert "db_password = secret" in text


def test_render_preset_hint():
    schema, presets = load_schema()
    hints = resolve_hints(load_preset_hints(), "production")
    assert hints == {"max_cron_threads": 2}

    given = resolve_given(presets, "production", [], {}, {})
    lines = render(build(schema, "19.0", "explicit", given), schema, given, hints=hints).splitlines()
    active = lines.index("max_cron_threads = 0")
    assert lines[active - 1] == "; max_cron_threads = 2"  # hint just above the active line

    # already switched (e.g. --from a live config): no redundant hint
    given = resolve_given(presets, "production", [{"max_cron_threads": "2"}], {}, {})
    text = render(build(schema, "19.0", "explicit", given), schema, given, hints=hints)
    assert "; max_cron_threads = 2" not in text
    assert "max_cron_threads = 2" in text

    assert resolve_hints(load_preset_hints(), "staging") == {}


def test_default_for_by_version():
    meta = {"default": 65536, "by_version": {"13.0": 8192, "16.0": 65536}}
    assert default_for(meta, "15.0") == 8192
    assert default_for(meta, "19.0") == 65536
    assert default_for(meta, None) == 65536  # no version -> newest
    assert default_for({"default": 7}, "19.0") == 7  # no by_version -> plain default


def test_transforms():
    schema, _ = load_schema()
    admin_default = default_for(schema["admin_passwd"], "19.0")
    values = {"admin_passwd": admin_default, "workers": "8", "bogus_opt": "x"}

    compact = drop_defaults(values, schema, "19.0")
    assert "admin_passwd" not in compact  # equals default -> dropped
    assert compact["workers"] == "8"  # differs from default -> kept
    assert compact["bogus_opt"] == "x"  # unknown -> kept (no default to compare)

    # value equals the trobz overlay default (odoo stock differs) -> kept
    overlaid = drop_defaults({"max_cron_threads": "1"}, schema, "19.0")
    assert overlaid["max_cron_threads"] == "1"

    # invalid for the version -> dropped even when at its default
    assert "longpolling_port" not in drop_defaults({"longpolling_port": "8072"}, schema, "19.0")  # max 15
    # compact keeps EE overlay keys (edition is not filtered here)
    # -> `clean` drops them
    ee = {"database.expiration_date": "x"}
    assert drop_defaults(ee, schema, "19.0") == ee

    cleaned = drop_outdated(values, schema, "19.0")
    assert "bogus_opt" not in cleaned  # unknown -> dropped
    assert "workers" in cleaned
    assert "longpolling_port" not in drop_outdated({"longpolling_port": "8072"}, schema, "19.0")  # invalid >15

    # EE-only key dropped for community, kept for enterprise
    assert drop_outdated(ee, schema, "19.0") == {}
    assert drop_outdated(ee, schema, "19.0", enterprise=True) == ee

    rows = {k: (help_text, default) for k, _v, help_text, default in explain_rows(values, schema, "19.0")}
    assert rows["workers"][1] == default_for(schema["workers"], "19.0")  # default surfaced
    assert rows["bogus_opt"] == ("", "")  # unknown -> empty help/default

    # version given -> invalid in-schema keys dropped; none -> kept
    explained = {k for k, *_ in explain_rows({"longpolling_port": "8072"}, schema, "19.0")}
    assert "longpolling_port" not in explained
    assert "longpolling_port" in {k for k, *_ in explain_rows({"longpolling_port": "8072"}, schema, None)}

    # overlay comment overrides odoo help; help is the fallback when no comment
    fake = {"a": {"help": "odoo help", "comment": "trobz note"}, "b": {"help": "odoo help"}}
    helps = {k: h for k, _v, h, _d in explain_rows({"a": "1", "b": "2"}, fake, None)}
    assert helps == {"a": "trobz note", "b": "odoo help"}


def test_compare_columns():
    schema, presets = load_schema()
    cols = _compare_columns(schema, presets, {"a.conf": {"workers": "8"}}, ["19.0"], ["production"])

    assert set(cols) == {"a.conf", "19.0+production"}
    assert cols["a.conf"] == {"workers": "8"}  # file shown as written, not padded
    assert cols["19.0+production"]["is_production_instance"] == "True"  # preset overlay
    assert "gevent_port" in cols["19.0+production"]  # full version defaults
    assert "longpolling_port" not in cols["19.0+production"]  # version-filtered


def test_row_differs():
    cols = {"a": {"x": "1", "same": "z"}, "b": {"x": "2", "same": "z"}}
    names = list(cols)
    assert _row_differs(cols, names, "x", set())  # differing values
    assert not _row_differs(cols, names, "same", set())  # identical

    # presence diff counts between same-kind columns (file/file, version/version)
    assert _row_differs({"a": {"k": "1"}, "b": {}}, ["a", "b"], "k", {"a", "b"})
    assert _row_differs({"18.0": {}, "19.0": {"k": "1"}}, ["18.0", "19.0"], "k", set())

    # a key absent from a sparse file but present in version columns is NOT a diff
    cols = {"f.conf": {}, "19.0": {"k": "1"}, "18.0": {"k": "1"}}
    assert not _row_differs(cols, list(cols), "k", {"f.conf"})

    # string file value vs typed built default are equal after normalisation
    cols = {"f.conf": {"db_port": "5432", "workers": "4"}, "19.0": {"db_port": 5432, "workers": 4}}
    assert not _row_differs(cols, list(cols), "db_port", {"f.conf"})
    assert not _row_differs({"f.conf": {"v": "False"}, "19.0": {"v": False}}, ["f.conf", "19.0"], "v", {"f.conf"})

    # bool casing is normalised: "False" == "false", "True" == "true"
    assert not _row_differs({"f.conf": {"v": "False"}, "19.0": {"v": "false"}}, ["f.conf", "19.0"], "v", {"f.conf"})
    assert not _row_differs({"f.conf": {"v": "True"}, "19.0": {"v": "true"}}, ["f.conf", "19.0"], "v", {"f.conf"})


def test_read_conf(tmp_path):
    conf_file = tmp_path / "odoo.conf"
    conf_file.write_text("[options]\nworkers = 4\n[other]\ncustom_val = x\n")

    # Test reading with pathlib.Path
    values, sections = read_conf(conf_file)
    assert values == {"workers": "4", "custom_val": "x"}
    assert sections == {"workers": "options", "custom_val": "other"}

    # Test reading with str path
    values, sections = read_conf(str(conf_file))
    assert values == {"workers": "4", "custom_val": "x"}
    assert sections == {"workers": "options", "custom_val": "other"}


def test_read_conf_remote(monkeypatch):
    # Mock read_remote to return a dummy config content
    def mock_read_remote(path):
        assert path == "remote-host:/path/to/odoo.conf"
        return "[options]\nworkers = 8\n"

    import odoo_config.schema

    monkeypatch.setattr(odoo_config.schema, "read_remote", mock_read_remote)

    # Test with string path containing ":"
    values, sections = read_conf("remote-host:/path/to/odoo.conf")
    assert values == {"workers": "8"}
    assert sections == {"workers": "options"}


def test_module_change_auto_install():
    schema, _ = load_schema()
    swm = schema["server_wide_modules"]
    assert default_for(swm, "19.0") == "base,web,module_change_auto_install"
    assert default_for(swm, "13.0") == "base,web"  # no 13.0 release of the module
    assert default_for(swm, "10.0") == "base,web"

    text = render(build(schema, "19.0", "explicit", {}), schema, {})
    assert "[module_change_auto_install]" in text
    assert "modules_enabled = disable_odoo_online" in text
    assert "iap,iap_mail," in text
    assert "modules_auto_install_" not in text
    assert "modules_disabled" not in build(schema, "10.0", "explicit", {})

    # 12.0-18.0 branches read the legacy keys from [options]
    text = render(build(schema, "18.0", "explicit", {}), schema, {})
    assert "[module_change_auto_install]" not in text
    assert "modules_auto_install_enabled = disable_odoo_online" in text
    assert "modules_auto_install_disabled = iap,iap_mail," in text


def test_params_loaded_into_schema():
    params = load_params()
    assert params and all(m["section"] == "ir.config_parameter" and m["param"] for m in params.values())

    schema, _ = load_schema()
    # mined params reach the merged schema with their section and metadata
    assert schema["web.base.url"]["section"] == "ir.config_parameter"
    assert schema["web.base.url"]["param"] is True
    assert "base" in schema["web.base.url"]["modules"]
    # an overlay entry on a mined param keeps the param tag and its own values
    assert schema["web.max_file_upload_size"]["param"] is True
    assert schema["web.max_file_upload_size"]["mandatory"] is True
    # trobz-only keys of the section are not odoo params
    assert "param" not in schema["ribbon.name"]


def test_params_not_emitted_unless_given():
    schema, _ = load_schema()
    full = build(schema, "19.0", "all", {})
    params = {k for k, m in schema.items() if m.get("param")}
    # only the overlay's mandatory params are written by default
    assert {k for k in full if k in params} == {k for k in params & full.keys() if schema[k].get("mandatory")}
    assert "web.base.url" not in full
    assert build(schema, "19.0", "bare", {"web.base.url": "https://x"})["web.base.url"] == "https://x"


def test_params_kept_by_clean_and_compact():
    schema, _ = load_schema()
    values = {"base.login_cooldown_after": "10", "unknown.param": "1", "workers": "4"}
    # clean keeps known params, drops unknown keys
    assert set(drop_outdated(values, schema, "19.0")) == {"base.login_cooldown_after", "workers"}
    # compact never drops a param, even at Odoo's default
    assert "base.login_cooldown_after" in drop_defaults(values, schema, "19.0")


def test_params_explain_uses_label():
    schema, _ = load_schema()
    key = next(k for k, m in schema.items() if m.get("param") and m.get("label") and not m.get("help"))
    ((_, _, help_text, _),) = explain_rows({key: "x"}, schema, None)
    assert help_text == schema[key]["label"]


def test_params_not_dropped_out_of_version_range():
    # Mined param ranges are heuristic: base.image_autoresize_max_px reads as
    # 20.0+ because older code builds the key at runtime. A set value survives.
    schema, _ = load_schema()
    key = "base.image_autoresize_max_px"
    assert not valid_for_version(schema[key], "16.0")
    values = {key: "2048x2048", "without_demo": "True"}  # without_demo: max 18.0
    assert set(drop_outdated(values, schema, "19.0")) == {key}  # clean
    assert key in drop_defaults(values, schema, "16.0")  # compact
    assert key in build(schema, "16.0", "all", values)  # expand / update
    assert [r[0] for r in explain_rows(values, schema, "16.0")] == [key, "without_demo"]
    assert [r[0] for r in explain_rows(values, schema, "20.0")] == [key]
    # but its default is not written out of range
    assert key not in build(schema, "16.0", "all", {})
    # edition still applies to params
    assert "database.expiration_date" not in drop_outdated({"database.expiration_date": "x"}, schema, "19.0")


def test_clean_keeps_unknown_params(tmp_path):
    # Custom and OCA modules add their own ir.config_parameter keys: clean keeps
    # unknown keys of that section, and still drops unknown [options] keys.
    conf = tmp_path / "odoo.conf"
    conf.write_text(
        "[options]\nworkers = 4\nmy_custom_option = 1\n\n"
        "[ir.config_parameter]\nmy_module.api_key = abc\nweb.base.url = https://x\n"
    )
    values, sections = read_conf(conf)
    kept = drop_outdated(values, schema := load_schema()[0], "19.0", sections=sections)
    assert set(kept) == {"workers", "my_module.api_key", "web.base.url"}
    # without the section map, an unknown dotted key is just unknown
    assert "my_module.api_key" not in drop_outdated(values, schema, "19.0")

    result = CliRunner().invoke(app, ["clean", "--version", "19.0", "--inplace", str(conf)])
    assert result.exit_code == 0, result.output
    text = conf.read_text()
    assert "my_module.api_key = abc" in text and "[ir.config_parameter]" in text
    assert "my_custom_option" not in text


def test_overlay_params_keep_no_mined_range():
    # web.max_file_upload_size is mined as 13.0+, but the overlay sets no range:
    # it stays mandatory on every version, 12.0 included.
    schema, _ = load_schema()
    assert "min_version" not in schema["web.max_file_upload_size"]
    for fmt in ("explicit", "all"):
        for enterprise in (False, True):
            assert "web.max_file_upload_size" in build(schema, "12.0", fmt, {}, enterprise)


def test_section_params_not_emitted_unless_mandatory():
    # The rule follows the section, not the mined `param` flag: an overlay-only
    # key of [ir.config_parameter] is not written with its default either.
    schema = {
        "custom.key": {"section": "ir.config_parameter", "default": "x"},
        "workers": {"default": "2"},
    }
    assert build(schema, "19.0", "all", {}) == {"workers": "2"}
    assert "custom.key" in drop_defaults({"custom.key": "x"}, schema, "19.0")


def test_collect_env_skips_params(monkeypatch):
    schema, _ = load_schema()
    monkeypatch.setenv("WEB.BASE.URL", "https://x")
    monkeypatch.setenv("WORKERS", "4")
    assert collect_env(schema, None) == {"workers": "4"}
