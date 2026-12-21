# Privacy and reporting

Install from a checkout you trust. Linked skills change as soon as you change the checkout. Review changes before updating. The installer writes a marked block in each selected client’s user instructions and can register user-level hooks. Both can affect work across projects.

Keep the data directory outside any source tree. Local files follow OS account permissions. A client that can read notes may send them to its model provider. Keep secrets out of notes. The installer does not grant additional client permissions.

Metrics start disabled. Enabled hooks receive client event payloads on standard input. Only enumerated outcomes, UTC timestamps and optional numeric counters are written as events. Temporary Codex files use a digest of session and turn identifiers as the filename. A crash can leave pending files. Activity times, token counts and Git commit metadata can still reveal working habits.

Only the optional GitHub mode copies new events to a user-selected private repository. Use a dedicated data repository and keep it private. Run `python3 install.py --metrics off` and restart clients to stop collection. Uninstall retains local notes, events and configuration backups ending in `.before-aih`. Neither command removes prior Git history or workflow logs.

For sensitive reports use GitHub private vulnerability reporting if enabled. Otherwise ask a maintainer for a private channel without posting details. Include affected versions and a synthetic reproducer. Never attach user settings, real notes, transcripts, credentials or raw hook payloads.
