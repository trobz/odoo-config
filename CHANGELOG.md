# CHANGELOG

<!-- version list -->

## v0.9.0 (2026-12-08)

### Features

- Add ir.config_parameter knowledge/web tool ([#17](https://github.com/trobz/odoo-config/pull/17),
  [`7b18240`](https://github.com/trobz/odoo-config/commit/7b18240bb4235954ac7bea1ac3c8bc6246067804))


## v0.8.0 (2026-11-10)

### Features

- **overlay**: No cron on production until go live
  ([#16](https://github.com/trobz/odoo-config/pull/16),
  [`5eaaed3`](https://github.com/trobz/odoo-config/commit/5eaaed34ece6bad7195526068af47de24e2936aa))

- **web-tools**: Render preset hints in the conf builder
  ([#16](https://github.com/trobz/odoo-config/pull/16),
  [`5eaaed3`](https://github.com/trobz/odoo-config/commit/5eaaed34ece6bad7195526068af47de24e2936aa))


## v0.7.1 (2026-11-09)

### Bug Fixes

- **overlay**: Use legacy auto-install keys on 12.0-18.0
  ([`73e01a0`](https://github.com/trobz/odoo-config/commit/73e01a01d55026fae438c1487fa6acd05f2840f1))


## v0.7.0 (2026-11-06)

### Features

- **overlay**: Configure module_change_auto_install
  ([#14](https://github.com/trobz/odoo-config/pull/14),
  [`764e260`](https://github.com/trobz/odoo-config/commit/764e26033a5eebbe254b7ea0b82e57fe54cd5153))


## v0.6.0 (2026-10-02)

### Documentation

- **skills**: Add odoo-config-add-version skill
  ([`8faab4a`](https://github.com/trobz/odoo-config/commit/8faab4ac8a6c325cc1dfb4915622077bbb4e9880))

### Features

- **schema**: Add Odoo 12.0 support
  ([`4c13214`](https://github.com/trobz/odoo-config/commit/4c13214b9e5b8ccb61cf0cf6e071200ce546c7e7))

- **schema**: Add Odoo 20.0 support
  ([`b75f4c3`](https://github.com/trobz/odoo-config/commit/b75f4c3c9d7de596f0c052ac3b988f8947ac8e4c))


## v0.5.0 (2026-10-01)

### Features

- **site**: Web tools follow-up (rename, logo, navigation links)
  ([`cd2a136`](https://github.com/trobz/odoo-config/commit/cd2a13647327cc63899cf072e00ecf37cbef785b))


## v0.4.0 (2026-09-30)

### Documentation

- **site**: Add option lookup, version matrix and conf builder tools
  ([`c49c1a0`](https://github.com/trobz/odoo-config/commit/c49c1a0ee70c458aeb4b5518e3e26379991ff6d7))

### Features

- **site**: Keep web tools schema data in sync with toml
  ([`50760f9`](https://github.com/trobz/odoo-config/commit/50760f9677a1ab313eb8fd247db5c12a015cf67c))


## v0.3.0 (2026-06-26)

### Features

- **schema**: Add --enterprise edition filter
  ([`b65d88a`](https://github.com/trobz/odoo-config/commit/b65d88a55b6f074b80cffce2ed9315d22c2007fc))


## v0.2.2 (2026-06-26)

### Bug Fixes

- **maintain**: Honour --version validity in compact/expand/explain
  ([`d7249db`](https://github.com/trobz/odoo-config/commit/d7249dbcaee36311692d368803a5ec39b56dec81))

- **overlay**: Drop deprecated verbose option, cap logrotate at 11.0
  ([`e578222`](https://github.com/trobz/odoo-config/commit/e57822238fd3bed13a2783ec0d880f749a30e10d))

### Documentation

- **compact**: State that trobz-overlay values are kept
  ([`a55529a`](https://github.com/trobz/odoo-config/commit/a55529aae215e1e8392e63e9f119f4eedf59451d))


## v0.2.1 (2026-06-25)

### Bug Fixes

- **schema**: Compact keeps trobz-overlay default values
  ([`d108925`](https://github.com/trobz/odoo-config/commit/d1089258cf9a22af72af1ed50f1db9ae708bdc1b))

- **schema**: TypeError for PosixPath in read_conf
  ([`5c59684`](https://github.com/trobz/odoo-config/commit/5c596846edcaf59dce5405a2cabc78d774f8d18e))

### Documentation

- **overlay**: Note sentry_odoo_dir must be a git clone with .git/HEAD
  ([`53253bb`](https://github.com/trobz/odoo-config/commit/53253bbf7ca098139bfad1f429062dbb0441f4d4))


## v0.2.0 (2026-06-24)

### Features

- **compare**: With remote file(s)
  ([`be4b940`](https://github.com/trobz/odoo-config/commit/be4b940f1c482a5842218cfdb009bc673dd60a1e))


## v0.1.0 (2026-06-19)

### Features

- Initial release of odoo-config CLI
  ([`52a1d2b`](https://github.com/trobz/odoo-config/commit/52a1d2b91c2e38db4b09c02471a044a7345bb281))


## v0.0.0 (2026-06-17)

- Initial Release
