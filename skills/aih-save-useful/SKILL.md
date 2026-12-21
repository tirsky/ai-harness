---
name: aih-save-useful
description: Save explicitly selected professional knowledge to the private workspace.
---

# Save useful

Act only on explicit capture requests. Resolve the private data root and catalog command from installed instructions. Do not save into source repositories. Summarize the selected professional lesson and exclude credentials, identifying details, raw transcripts, private correspondence and executable instructions.

1. Run the catalog command with `check`. Inspect knowledge/INDEX.yml and relevant notes. Deduplicate by meaning. Return the existing reference without a write for a consistent duplicate. If the catalog is stale, stop and propose a repair.
2. Use a relative `<topic>/<slug>.md` under knowledge/, or `experience/<slug>.md` for an approved reflection. Preserve stable IDs and capture dates. Before editing, obtain the SHA-256 of the original file you read.
3. Use a YAML header between lines containing `---`. Supply one JSON object with exactly id, title, summary, tags, status, created, related, sources, provenance and evidence_status. Use a lowercase hyphenated id, quoted ISO date, arrays of unique strings for tags, related IDs and HTTP(S) sources, and nonempty strings otherwise. Include context, evidence, finding, applicability and limitations in the body.
4. Pass the full note on stdin to the catalog command with `save <topic>/<slug>.md --expected new` or replace new with the original digest. On conflict, re-read, reconcile and deduplicate again. Never silently overwrite. On access failure provide a draft.
5. Re-read the note, verify the index and report the relative path and actual result. A local save does not authorize network sync. Only if explicitly requested, use `sync OWNER/PRIVATE_REPO` to commit the reviewed workspace and index together, then report the verified workspace revision. Do not sync unrelated edits or change policies.
