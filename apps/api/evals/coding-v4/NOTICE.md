# Source snapshots and licenses

Each entry of `sources.json` specifies the upstream repository, parent commit,
fix commit and original LICENSE blob. The `blobs` table contains the actual text,
including copyright, permission notices and disclaimers. Each source is kept
unaltered. Export writes the matching notice as LICENSE next to the source.
Keep the notice with the corresponding source when redistributing it.

See the [upstream revisions](../../../../openspec/changes/agenthub-coding-v4/catalog.md).
The snapshot contains portions of more-itertools, boltons, es-toolkit, d3-array,
d3-format and d3-color. The quickselect source also credits Vladimir Agafonkin.
The exercise descriptions, inputs, expected results and probes are maintained
separately from the upstream sources.
