# Changelog

## 0.2.0 - 2026-12-03

### Added
- `rank`, `notify` and `plan` sync automatically when the cache is missing or older than 12 h; if the fetch
  fails they fall back to cached data and flag it as stale.
- `-r` as a short form of `--region`.
- `plan`: `--date` defaults to the coming Saturday and `--partner` is optional.

### Changed
- The day for `rank` and `notify` is a positional argument (`powline rank sunday`), defaulting to `saturday`.
- README rewritten with a quick start and corrected scoring, treeline and override details.

### Fixed
- README and systemd example used `notify saturday` / `--day`, which did not match the CLI.

## 0.1.0 - 2026-12-03

- Initial release: `sync`, `rank`, `outlook`, `plan`, `notify`, `log`; 18-zone Colorado catalog with region and
  home-radius filtering; CAIC, SNOTEL and Open-Meteo sources cached in DuckDB; scoring with CAIC safety overrides;
  Markdown/GPX briefings and HTML Telegram cards.
