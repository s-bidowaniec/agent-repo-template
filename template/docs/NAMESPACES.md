<!-- Generated from standard/namespaces.toml by `repo-standard namespaces`. Do not edit. -->
# Namespace registry

Every MCP server owns one tool-name prefix and every tool reads only environment variables with its own prefix. Two repositories never share a prefix. Deprecated aliases stay for at least one release and 90 days.

| Repository | MCP prefix | Deprecated aliases | Extra prefixes | Env prefix | Status | Note |
| --- | --- | --- | --- | --- | --- | --- |
| octomesh-cli | `octo_` | `mesh_` | - | `OCTOMESH_` | active | Code today exposes mesh_* tools; octo_ is the target namespace (ticket S12). |
| spatial-cad-mcp | `cadmesh_` | `mesh_` | `dxf_`, `gis_`, `hdm_`, `ifc_` | `MCP_CAD_` | active | dxf_/gis_/hdm_/ifc_ are format groups owned by this repo and verified in code; mesh_ moves to cadmesh_. |
| meshforge | `meshforge_` | - | - | `MESHFORGE_` | planned | No MCP server yet. MESHFORGE_* variables exist in code (test injection only). |
| qgis-maps | `maps_` | `karten_` | - | `QGIS_MAPS_` | planned | No MCP tools in code yet. QGIS_MAPS_* exists; TOOLKIT_*, Q04_PROOFS are unprefixed and must migrate. |
| hydro-profiles | `profiles_` | - | - | `PROFILES_` | planned | PROFILES_UPDATE_REFERENCE exists in code. Owner may prefer HYDRO_PROFILES_ for consistency; decide before the first release. |
| hydro-core | `hydroc_` | - | - | `HYDRO_CORE_` | planned | - |
| hydro-reports | `reports_` | - | - | `HYDRO_REPORTS_` | reserved | Env prefix is a proposal (not given by the owner); verify when the repo gets code. |
| agent-platform | `platform_` | - | - | `AGENT_PLATFORM_` | planned | - |
| house-patterns | - | - | - | `HOUSE_PATTERNS_` | reserved | Assets repository without MCP tools. |
| ai-bridges | - | - | - | `AI_BRIDGES_` | legacy | Uses unprefixed MATRIX_*, VIBE_*, STATE_DIR, UPLOADS_DIR, TMUX_*; needs an exception until migrated. Adapters call octo_* tools. |
| DroidOps | - | - | - | `DROIDOPS_` | legacy | Frozen. Per-module prefixes (HYDROAS_, MESHEDITOR_, LIDAR_LAS_, GEOM_RS_, ...) and mesh_* tools stay under legacy exceptions. |

Status: `active` = verified in code, `planned` = target namespace not yet in code, `reserved` = reserved for a new repository, `legacy` = frozen, covered by exceptions.

Generic variables that need no prefix: `HOME`, `PATH`, `USER`, `TMPDIR`, `TEMP`, `TMP`, `LANG`, `LC_ALL`, `TERM`, `CI`, `NO_COLOR`, `FORCE_COLOR`, `PWD`, `SHELL`, `XDG_CONFIG_HOME`, `XDG_STATE_HOME`, `XDG_DATA_HOME`, `XDG_CACHE_HOME`, `LOCALAPPDATA`, `APPDATA`, `USERPROFILE`, `SYSTEMROOT`, `WINDIR`, `VIRTUAL_ENV`, `PYTHONPATH`, `RUST_LOG`, `RUST_BACKTRACE`, `CARGO_TARGET_DIR`, `GITHUB_ACTIONS`, `GITHUB_STEP_SUMMARY`, `RUNNER_OS`, `RUNNER_TEMP`.

Change the registry through a PR to agent-repo-template (a standard release).
