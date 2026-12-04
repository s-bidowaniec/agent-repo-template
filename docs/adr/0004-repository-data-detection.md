# ADR 0004 — Detect project data in STD-030

## Status

Accepted for the 1.0.0rc19 candidate.

## Context

The shared checker already covers the Git index, working-tree file types, file size, and
fixture provenance. A legacy project guard also checks survey, GIS and model artifacts and uses local
identifier lists. Repositories need one policy that can run in public CI and on private machines.

## Decision

- The owner decided to block CSV and XLSX at every size. All `STD-030.data-file` waivers
  require an exact path, SHA-256 digest and size cap in `.standard/fixtures.toml`.
- Carry over the legacy survey, GIS sidecar, raster, mesh, CAD and archive coverage where
  missing. This includes `.prj`, SMS `.map`, and legacy Excel `.xls`. General
  documentation and image formats continue to use the other applicable checks.
- Block a PDF if any ancestor directory has one of these case-insensitive words
  `data`, `daten`, `ergebnisse`, `project`, `projects`, `projekt`, `projekte`,
  `projekty`, or `results`. Split directory names on dots, hyphens, underscores and spaces.
  A reference PDF under `docs/` can pass when no matching directory is in its path.
- For files without a known data type, inspect complete lines in the first 64 KiB.
  Decode UTF-8 with optional BOM, falling back to Windows-1252. Skip NUL-containing samples.
  A standalone `MESH2D` header or a structurally recognizable `ND`, `E3T` or `E4Q` record
  is sufficient. The record checks require a node ID and three numeric coordinates for `ND`,
  or an element ID, the appropriate number of node IDs and a material ID for element records.
- Flag a dense coordinate series when at least eight nonblank rows and at least 80% of
  nonblank sampled lines share one delimiter and one width of two or three numeric columns.
  Rows can use whitespace, commas or semicolons. Numbers can be signed integers, decimals
  or scientific notation. Blank lines are ignored. One-column lists, wide tables and
  coordinate examples embedded in prose or source are less likely to trigger. A dense numeric
  table can still match, and longer preambles or wrapped data can keep a coordinate file
  below the threshold.
- Use `REPO_STANDARD_DATA_DENYLIST` to opt in to an externally stored pattern file.
  Built-in checks run in all environments. Migration maps existing private pattern files to
  this setting. Replace legacy glob-based file waivers with verified fixture entries.

## Consequences

An adoption PR should review newly blocked files and remove or relocate project assets.
Synthetic fixtures and rights-cleared public test assets can receive content-bound waivers.
The same checks run in the pre-commit hook and conformance gate.
