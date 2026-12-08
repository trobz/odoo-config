---
icon: lucide/database
description: Options, config parameters and overlay schemas; keys,
  defaults, version ranges, and trobz overrides.
---

# Schema

## Options

All supported config keys across Odoo 12.0 to 20.0, with their types,
defaults, and version availability. Generated from Odoo's source, so
do not edit by hand.

[`options.toml` on GitHub](https://github.com/trobz/odoo-config/blob/main/odoo_config/options.toml)

## Config parameters

Every `ir.config_parameter` key Odoo's community code reads or writes
across Odoo 12.0 to 20.0, with its default, type, Settings label, the
modules using it, and its version range. Generated from Odoo's source
by `scripts/build_params.py`, so do not edit by hand.

These keys belong to the `[ir.config_parameter]` section, which only
the OCA module `server_environment_ir_config_parameter` reads. With it,
the file value wins over the database: it is written there on first
read and re-imposed on every later write, and an empty value raises an
error. The CLI writes a parameter only when you give it (or the overlay
marks it mandatory), `compact` keeps them, `clean` keeps every key of
the section, and no command drops one for being out of its (heuristic)
version range.

[`params.toml` on GitHub](https://github.com/trobz/odoo-config/blob/main/odoo_config/params.toml)

## Overlay

Trobz-specific overrides layered on top of Odoo defaults: preset
definitions, per-version tweaks, and mandatory key baselines.

[`overlay.toml` on GitHub](https://github.com/trobz/odoo-config/blob/main/odoo_config/overlay.toml)

## Web tools

The [web tools](../web-tools/index.md) embed a snapshot of this schema.
After changing any toml above, run `make tools-data` to refresh it
(CI fails otherwise).
