# IFC Metadata MCP

MCP server for editing IFC metadata (properties, classifications, attributes,
materials) through Bonsai, with visual feedback in Blender's viewport.

**Strict scope:** metadata only. No geometry, no spatial structure. No
creation or deletion of *rooted* elements (walls, columns, etc.); the one
exception is material entities (`IfcMaterial`, `IfcMaterialLayer`,
`IfcMaterialLayerSet`, `IfcMaterialLayerSetUsage`), which the layered-
material tool creates as part of enriching LOI.

## Components

```
Claude Desktop ── MCP ──> ifc_mcp_server ── socket ──> bonsai_mcp_bridge ──> Bonsai / ifcopenshell ──> IFC model
```

- `ifc_metadata_core/` — pure-Python core. Operates on an `ifcopenshell.file`
  object. No Blender imports. Unit-testable standalone.
- `bonsai_mcp_bridge/` — thin Blender add-on. Runs a socket listener inside
  Blender, dispatches to the core module against the live Bonsai model, handles
  viewport feedback. Only `viewport.py` imports `bpy`.
- `ifc_mcp_server/` — FastMCP server. Exposes tools to Claude. Forwards calls
  to the Blender add-on over a socket. Owns the proposal/commit state.

## Design rules (do not relax)

1. **Always use `ifcopenshell.api`** for writes. Never mutate entities directly.
2. **`ifc_metadata_core/` never imports `bpy`.** Tests must run without Blender.
3. **`bonsai_mcp_bridge/viewport.py` is the only file that imports `bpy`.**
4. **GlobalId is the stable identifier.** Never use step IDs or Blender names.
5. **Writes go through proposals.** No `propose_*` tool mutates the model; only
   `commit_proposal` does.

## Quick start

See `docs/setup.md` for full installation. Tools are documented in
`docs/tool_reference.md`.

## Running tests

```bash
pip install -e ".[dev]"
pytest
```

The core module's tests run without Blender.
