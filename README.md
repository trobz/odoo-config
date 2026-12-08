# odoo-config

A small CLI that generates an Odoo config file, adapted for the target Odoo
version. Replaces the hand-maintained `server.conf` template in remoteoi and is
meant to be called as a configuration step by
[deploy.py](https://github.com/trobz/deploy.py), with per-instance values coming
from `deploy.yml`.

## Local development

Standard template tooling (uv + make):

```bash
make install   # uv sync + pre-commit install
make check     # lock check + pre-commit + ty
make test      # pytest
```

Other tasks: regenerate the CLI reference with
`uv run typer odoo_config.main utils docs --name odoo-config --output CLI.md`,
and the schema with `uv run python scripts/build_schema.py` (see Schema below).

## Commands

See **[CLI.md](CLI.md)** — generated from the code, the source of truth — or
`odoo-config <command> --help` for every command and flag (including the
`--output-format` values).

Two behaviours the flag list can't express:

- **Ad-hoc overrides:** beyond the documented flags, **any** `--<key>=<value>`
  overrides a single option, e.g. `--max-cron-threads=0` (dashes → underscores).
- **Merge precedence**, low to high: preset → `--from` files → environment →
  `--*` overrides.

## Schema

The schema is three files, merged at runtime by `schema.load_schema()`:

- **[`odoo_config/options.toml`](odoo_config/options.toml)** — the *odoo
  standard*: option set, defaults, version availability (`min`/`max_version`)
  and per-version default drift (`by_version`), mined from Odoo's
  `tools/config.py` across 12.0–20.0. It is **generated** (a vendored snapshot,
  like a lockfile) — do not edit by hand. Regenerate it only when the supported
  odoo version set changes:

  ```bash
  uv run python scripts/build_schema.py --odoo /path/to/odoo   # or set ODOO_PATH
  ```

  The odoo root is a parameter, but its layout is fixed: one numeric version
  directory per version, each holding `odoo/tools/config.py`. Limit the set with
  `--versions 17.0,18.0,19.0,20.0`.

- **[`odoo_config/params.toml`](odoo_config/params.toml)** — the *odoo
  config parameters*: every `ir.config_parameter` key Odoo's community code
  reads or writes (`get_param`, the typed `get_str`/`get_int`/`get_bool`/
  `get_float` of 20.0+, Settings fields with `config_parameter=`, data records),
  with its default, type, Settings label/help, the modules using it and its
  version range, across 12.0–20.0. Also **generated**; it needs full Odoo
  checkouts (`odoo/` and `addons/`) in the same layout:

  ```bash
  uv run python scripts/build_params.py --odoo /path/to/odoo   # or set ODOO_PATH
  ```

  These keys land in the `[ir.config_parameter]` section, which only OCA's
  `server_environment_ir_config_parameter` reads: the file value wins over the
  database (written there on first read, re-imposed on every later write; an
  empty value raises an error). So the CLI never writes a parameter you didn't
  give (or the overlay didn't make mandatory), `compact` never drops one,
  `clean` keeps every key of that section (custom modules add their own) and
  `explain` shows their Settings label. The mined version ranges are a
  heuristic, so no command drops a parameter for being out of range.

- **[`odoo_config/overlay.toml`](odoo_config/overlay.toml)** — the *trobz layer*:
  customized defaults, comments, sections (`ir.config_parameter`, `queue_job`, `module_change_auto_install`),
  presets, and non-core extras (`sentry_*`, legacy networking, etc.). Edit this
  freely; changes take effect immediately, **no regeneration needed**.

  **Dotted keys in presets** (e.g. `ir.config_parameter` options like `ribbon.name`) must be
  quoted in TOML so the dot is treated as part of the name, not a sub-table separator:
  `"ribbon.name" = ""` — not `ribbon.name = ""`.

  **Preset hints** (`[preset_hints.<preset>]`) hold values to switch to by hand
  later. `create`/`update --preset` renders each one as a commented line just
  above the active key, unless the value already matches. The production preset
  uses it for cron: it ships `max_cron_threads = 0` so no scheduled action runs
  before go live, with `; max_cron_threads = 2` above it for the TPM to apply.

Overlay values win. A pinned overlay `default` forces that value on every
version (the mined `by_version` is dropped); to keep per-version trobz values,
add a `[options.<key>.by_version]` table in the overlay.
