# Changelog

## 0.2.6 (preview)

- First public preview of the independent v2 implementation, Apache-2.0.
- `workspace_info` exposes the connector version.
- `create_file` creates new UTF-8 files in an existing workspace directory; no overwrites; available only in real-workspace profiles. `edit_file` accepts empty replacement text.
- File tools refuse symlink and Windows reparse-point components, including aliases to hidden or denied paths. This is not a sandbox against concurrent changes by a local process with OS access.
- Background job manager waits for bounded cleanup during graceful service shutdown.
- Windows job worker avoids the venv executable redirector; smoke tests verify CRLF preservation and bound test-server cleanup.
- CI setup-uv uses its checksum-pinned latest-known version.
- Expanded integration tests for file creation, empty text, overwrite rejection, and denied paths. Existing read/write/demo/job and OAuth smoke tests retained.

Limitations: shell is non-interactive; remote mode runs an offline Linux container, not a native Windows/macOS remote shell. Live OAuth and Docker in the ordinary Web Chat clients remain to be validated.
