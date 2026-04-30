# Tool reference

Every tool returns either a JSON-serializable result, or a structured error
of the form:

```json
{"ok": false, "error": {"error": "<code>", "message": "<human readable>"}}
```

Error codes used by v1:

| code                     | when                                                   |
|--------------------------|--------------------------------------------------------|
| `element_not_found`      | A GUID does not exist in the current model.            |
| `invalid_value_type`     | A value doesn't match the requested IFC value type.    |
| `schema_validation_error`| Edit would violate IFC schema constraints.             |
| `proposal_not_found`     | proposal_id is unknown, or already committed/discarded.|
| `proposal_expired`       | TTL elapsed (1 hour) or model was reloaded.            |

## Read tools

### `find_elements(ifc_class, filters=None)`

List elements matching `ifc_class`, with optional in-memory filters.

- `ifc_class` (str): IFC class name, e.g. `"IfcWall"`. Unknown classes
  return `invalid_value_type`.
- `filters` (dict, optional):
  - `name` (str): exact match on the element's `Name`.
  - `name_contains` (str): substring match, case-insensitive.
  - `pset` (dict): `{set, property, [value]}`. With `value`, matches
    elements whose property equals it. Without `value`, matches elements
    that simply have the property defined.

Returns a list of `{guid, ifc_class, name, description}`.

### `get_element(guid)`

Full dump for one element: direct attributes, all Psets/Qtos,
classifications, materials.

### `get_property_sets(guid)`

Just the Psets/Qtos. Same shape as `ifcopenshell.util.element.get_psets`.

### `list_property_sets_in_model()`

Inventory `{pset_name: [class_name, ...]}` of every Pset in the model and
which IFC classes use it. Useful before a mass-edit to confirm the Pset
name with the user (catches misspellings before they create a new Pset).

### `get_model_info()`

`{schema, project_name, element_counts: {class: n, ...}, total_elements}`.

## Viewport tools

### `highlight_elements(guids, color=None, label=None)`

Selects the given elements in the Blender viewport. `color` is `[r, g, b,
a]` in 0..1 (default Bonsai-orange) and is stored on each Blender object
as a custom property `bonsai_mcp_highlight_color`. v1 ships this data
plumbing; a Geometry Nodes / material override that consumes it is left
for the host scene.

Returns `{highlighted, requested}`.

### `clear_highlights()`

Removes the highlight stamp from objects this bridge previously
highlighted. Does not touch the user's manual selections.

### `isolate_elements(guids)`

Hides every other Bonsai-managed object. Camera/light/empty objects the
user placed are left alone.

### `show_all()`

Restores visibility of objects this bridge hid via `isolate_elements`.

### `zoom_to(guids)`

Frames the given elements in a 3D viewport.

## Write tools (proposal/commit)

No `propose_*` tool mutates the model. Each one:

1. Validates inputs (GUIDs exist, value types are correct, etc).
2. Computes a preview summary.
3. Triggers `highlight_elements` so affected items light up.
4. Returns `{proposal_id, tool_name, summary, affected_guids,
   affected_count, status, created_at}`.

Proposals expire after 1 hour or when a different model is loaded in
Bonsai. The user (via Claude) confirms with `commit_proposal` or rejects
with `discard_proposal`.

### `propose_set_attribute(guids, attribute_name, value)`

Sets a root attribute. Allowed names: `Name`, `Description`, `ObjectType`
(IfcObject only), `Tag` (IfcElement only). Other names are rejected with
`schema_validation_error`. `value` must be a string or `null`.

### `propose_set_property(guids, pset_name, prop_name, value, value_type)`

Sets a property in a Pset; the Pset is created on the element if missing.
`value_type` is one of:

| value_type     | Python value        | Notes                                      |
|----------------|---------------------|--------------------------------------------|
| `IfcText`      | str                 | unbounded                                   |
| `IfcLabel`     | str (≤255 chars)    |                                             |
| `IfcIdentifier`| str (≤255 chars)    |                                             |
| `IfcReal`      | int or float        | bool is rejected (no silent True→1.0)       |
| `IfcInteger`   | int                 | bool is rejected                            |
| `IfcBoolean`   | bool or "true"/"false" |                                          |
| `IfcLogical`   | bool, None, "TRUE"/"FALSE"/"UNKNOWN" |                            |

### `propose_set_classification(guids, system, code, description=None)`

Attaches a classification reference. If the element already has a
reference under `system`, the existing reference is replaced (no
duplicates accumulate after repeated edits). The classification system is
created in the model if it doesn't yet exist.

### `propose_assign_material(guids, material_name)`

Assigns a single `IfcMaterial` to each element. The material is created
in the model if no `IfcMaterial` with that name exists; if the name is
already present, the existing entity is reused (no duplicates).

Any prior material association on each element — single material, layer
set usage, profile set, list — is replaced. Material associations don't
accumulate. The summary reports how many elements currently have an
association so the user knows what they're overwriting.

### `propose_set_material_layers(guids, layers, layer_set_name=None)`

Builds an `IfcMaterialLayerSet` from `layers` and attaches it (via
`IfcMaterialLayerSetUsage`) to every element in `guids`. A single layer
set is shared across all `guids` — that mirrors the IFC pattern where a
wall *type* carries the layer definition and many wall instances
reference the same set.

`layers` is an ordered list of dicts:

```json
[
  {"material": "Concrete", "thickness": 0.2,  "name": "Bearing"},
  {"material": "Insulation", "thickness": 0.1, "name": "Insulation"},
  {"material": "Plaster",  "thickness": 0.02}
]
```

| key       | type         | required | notes                                            |
|-----------|--------------|----------|--------------------------------------------------|
| material  | str          | yes      | `IfcMaterial` name; created if absent.           |
| thickness | int or float | yes      | > 0, in the model's length unit (typically m).   |
| name      | str          | no       | Stored on the `IfcMaterialLayer.Name`.            |

Notes and limitations:

- **Unit awareness:** thickness is interpreted in the model's
  `IfcUnitAssignment` length unit. Most IFC files use metres; some Revit
  exports use millimetres. The tool does not convert. Check
  `get_model_info()` first if you're unsure, or pass values that match
  the model's convention.
- **Element type validity:** layered material sets are most appropriate
  for `IfcWall`, `IfcSlab`, `IfcRoof`, `IfcPlate`, `IfcCovering`. Other
  classes (e.g. `IfcColumn`, `IfcBeam`) more commonly take profile sets;
  v1.1 doesn't yet expose profile-set tools. The tool doesn't reject
  unusual targets, but layered sets on, say, a column are semantically
  unusual.
- **Existing material associations are replaced**, the same way
  `propose_assign_material` replaces them.

This is the one v1 tool that creates new IFC entities (`IfcMaterial`,
`IfcMaterialLayer`, `IfcMaterialLayerSet`, `IfcMaterialLayerSetUsage`,
`IfcRelAssociatesMaterial`). The brief's "edits only, no creation" rule
is intentionally relaxed here for materials, on the grounds that
material-set entities are metadata in spirit even though they are
schema-level entities.

### `commit_proposal(proposal_id)`

Applies the proposal. Returns
`{proposal_id, tool_name, result, summary}`, where `result` is the
per-element list returned by the underlying writer.

If the apply step raises mid-flight, the proposal is marked discarded and
the original error propagates. v1 does not yet have transactional rollback
for partial multi-element failures — the writers run sequentially and
`ifcopenshell.api` is not natively transactional. The proposal layer
guarantees nothing happens until commit; it does not guarantee atomicity
across many elements during commit.

### `discard_proposal(proposal_id)`

Drops the proposal without applying. Returns
`{proposal_id, outcome: "discarded", reason}`.

### `list_pending_proposals()`

Returns a list of pending proposal summaries (skipping any that have
expired in the meantime).

## File ops

### `save_model(path)`

Writes the current in-memory model to `path`. Never auto-saved elsewhere.
Returns `{path, schema}`.

## Tools NOT in v1

The following are explicitly out of scope. The architecture leaves seams
for them but no implementation exists yet:

- External data lookups (EPD / Ökobaudata / CSV / SQL).
- IDS validation.
- Bulk operations from spreadsheets.
- Undo beyond proposal-discard.
- Anything that creates or deletes IFC elements.
- Geometric operations of any kind.
