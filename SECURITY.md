# Security policy and deployment boundaries

This is preview software. Report security issues privately to the repository owner via GitHub private vulnerability reporting if enabled; do not post access tokens, private URLs, source code or logs containing secrets publicly.

- The web demo is a disposable fixture, not a secure general-purpose server. Its capability URL must be treated as a password and is not an OAuth identity.
- The trusted native shell is intentionally loopback-only and **must not be tunneled or forwarded**, even with a bearer token. It inherits the OS user’s authority and is not confined to its working directory.
- The OAuth remote profile requires an external issuer, exact resource audience, owner identity and `workspace:execute` scope. Its isolated Linux command runner mounts only the explicitly selected checkout, read-only, with networking disabled. The workspace must contain no sensitive data or credentials, including hidden files, because any file mounted in the container can be read by a shell command.
- File tools apply bounded, relative path checks; they are not designed to resist concurrent local filesystem tampering by a privileged process. Never run as administrator/root, and use a disposable account/VM/checkout when evaluating the preview.
- Diagnostic payloads are only logged for the fixture profile. Auth headers, URL keys and real-project payloads are not intended for logs. Avoid sharing startup URLs; revoke demo capability URLs by changing keys and stopping old tunnels.
- No third-party source archives, credentials, local logs, generated `.venv` or test machine files belong in commits.
