# Setup

End-to-end install: Blender + Bonsai, the bridge add-on, the MCP server,
and Claude Desktop wiring.

## Versions

| Component       | Version             | Notes                                    |
|-----------------|---------------------|------------------------------------------|
| Blender         | 4.x                 | Match what the Bonsai release supports.  |
| Bonsai          | 0.8.x               | Formerly BlenderBIM.                     |
| ifcopenshell    | 0.8.x (pinned)      | Comes bundled inside Bonsai.             |
| Python (server) | 3.11+               | For the MCP server process.              |

If you upgrade Bonsai, double-check `pyproject.toml`'s `ifcopenshell` pin
and bump it together. The `ifcopenshell.api` function signatures
occasionally shift between minor releases.

## 1. Install Blender + Bonsai

1. Install a recent Blender 4.x.
2. Install Bonsai from <https://bonsaibim.org/>. Once enabled, you should
   see the Bonsai sidebar in the 3D viewport.
3. Open any IFC file via Bonsai > Open IFC. The viewport should populate.

## 2. Install the bridge add-on

The bridge add-on lives in this repo at `bonsai_mcp_bridge/`. Blender's
add-on installer expects either a single `.py` file or a zipped folder.

```bash
cd /path/to/this/repo
zip -r bonsai_mcp_bridge.zip bonsai_mcp_bridge -x "*/__pycache__/*"
```

In Blender:
1. Edit > Preferences > Add-ons > Install...
2. Select `bonsai_mcp_bridge.zip`.
3. Enable "Bonsai MCP Bridge".

Open the 3D viewport sidebar (`N` key) > Bonsai MCP > Start Bonsai MCP
Bridge. The bridge will listen on `127.0.0.1:9876` by default.

The bridge add-on imports `ifc_metadata_core` from the same source tree.
For Blender to find it, either:

- Install this repo's `ifc_metadata_core` package into Blender's Python
  environment (`<blender>/python/bin/python -m pip install -e <repo>`), or
- Add the repo path to `sys.path` from a Blender startup script, or
- Bundle `ifc_metadata_core` into the zip alongside `bonsai_mcp_bridge`.

The first option is the most reliable.

## 3. Install the MCP server

In a regular Python 3.11+ environment (separate from Blender):

```bash
cd /path/to/this/repo
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Sanity check:

```bash
pytest
```

All core tests should pass without Blender.

## 4. Wire Claude Desktop

Add an entry to your Claude Desktop MCP server config:

```json
{
  "mcpServers": {
    "ifc-metadata": {
      "command": "/path/to/.venv/bin/ifc-mcp-server",
      "env": {
        "BONSAI_MCP_HOST": "127.0.0.1",
        "BONSAI_MCP_PORT": "9876"
      }
    }
  }
}
```

Restart Claude Desktop.

## 5. End-to-end smoke test

1. Start Blender, load an IFC file in Bonsai.
2. Start the bridge from the Bonsai MCP sidebar.
3. Open Claude Desktop. Ask:
   > "Find all walls in the model and highlight them."
4. Walls should be selected/highlighted in the Blender viewport.
5. Ask:
   > "Propose setting Pset_WallCommon.FireRating to 'EI60' on those walls."
6. Claude should call `propose_set_property` and return a proposal id and
   a summary like `"47 walls will get Pset_WallCommon.FireRating set to
   'EI60'. 12 already have this value..."`. The walls light up.
7. Confirm with:
   > "Yes, commit it."
8. Claude calls `commit_proposal`. Walls now carry the property.
9. Save:
   > "Save the model to /tmp/edited.ifc"
10. Reopen `/tmp/edited.ifc` in a fresh Bonsai session and verify the
    properties persisted.

## Troubleshooting

- **"No IFC model is currently loaded in Bonsai"**: open an IFC file in
  Bonsai before the first tool call.
- **Connection refused on port 9876**: the bridge isn't running. Start it
  from the Bonsai MCP sidebar.
- **Properties seem to apply but disappear on save**: check that the
  writer is going through `ifcopenshell.api`. Direct entity mutation
  bypasses Bonsai's change tracking and gets discarded. Run `pytest
  tests/test_boundaries.py` — those tests catch this regression.
- **Highlighted color not visible**: selection works out of the box; full
  color overlay needs a Geometry Nodes / material override that reads
  `obj["bonsai_mcp_highlight_color"]`. v1 ships the data plumbing only.
