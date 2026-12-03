# Author new OKF+ Core 0.3 records

This is the supported source root for new authored Core 0.3 records. The root
index.md declares the pinned Core 0.3 specification. Add one UTF-8 Markdown
concept per file under records/, using the shared GIS AI GO record profile and
context.

Keep existing imported and authored Core 0.2 sources in ../okf-plus/records/.
Do not move, relabel or copy them here. The producer combines both roots into
one Core 0.3 candidate bundle: it applies the documented actor migration only
to Core 0.2 source records and includes Core 0.3 source records directly. IDs
must be unique across both roots.

For each new record, retain the source references and rights fields, keep
rights.executionAdmitted false, and describe missing evidence explicitly.
Use a valid Core 0.3 generated.by actor when present. Do not claim that metadata
discovery grants access to described data or authorises provider execution.

Run pnpm run build:okf-plus to produce the bundle and pnpm run check:okf-plus
for the complete offline source, schema, graph, retrieval and Reader checks.
The normal Core 0.2 source importer does not write to this directory.
A passing local build does not establish upstream registration, live publication
or installed Ask OKF acceptance.
