"""Bounded project browsing and preview diffs; not a native-shell sandbox."""
from collections import deque
from difflib import unified_diff
from fnmatch import fnmatchcase
import os
from pathlib import Path
import stat

SKIP_DIRS = {".git", ".venv", "node_modules", "__pycache__", "vendor", "dist", "build"}
SCAN_MAX = 1500
SEARCH_MAX_FILES = 150
DIFF_MAX_CHARS = 16384
ANSWER = "src/answer.py"
EXPECTED = "tests/expected.txt"
MARKER = "test-state.txt"
FIXTURE = {
    "README.md": "Tiny demo: answer() should match the number in tests/expected.txt.\n",
    ANSWER: "def answer():\n    return 41\n",
    EXPECTED: "42\n",
    MARKER: "FAIL\n",
}


def fixtures(root):
    for path, content in FIXTURE.items():
        f = root / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(content.encode("utf-8"))


def project_files(root, prefix, allowed):
    """Return relative paths and whether the directory scan hit its cap."""
    if allowed is not None:
        return sorted(p for p in allowed if not prefix or p.startswith(prefix + "/")), False
    pending = deque([root / prefix])
    seen = 0
    files = []
    incomplete = False
    while pending:
        here = pending.popleft()
        try:
            with os.scandir(here) as entries:
                for e in entries:
                    if seen >= SCAN_MAX:
                        return sorted(files), True
                    seen += 1
                    if e.name.startswith(".") or e.name.casefold() in SKIP_DIRS:
                        continue
                    try:
                        meta = e.stat(follow_symlinks=False)
                    except OSError:
                        incomplete = True
                        continue
                    if (stat.S_ISLNK(meta.st_mode) or getattr(meta, "st_file_attributes", 0)
                            & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)):
                        continue
                    if stat.S_ISDIR(meta.st_mode):
                        pending.append(Path(e.path))
                    elif stat.S_ISREG(meta.st_mode):
                        files.append(Path(e.path).relative_to(root).as_posix())
        except OSError:
            incomplete = True
    return sorted(files), incomplete


def file_matches(paths, pattern):
    if pattern is None:
        return paths
    # A basename-only pattern applies regardless of the parent directory.
    return [p for p in paths if fnmatchcase(p if "/" in pattern else p.rsplit("/", 1)[-1], pattern)]


def diff_preview(name, old, new):
    a, b = old.splitlines(keepends=True), new.splitlines(keepends=True)
    if len(a) > 4000 or len(b) > 4000:
        return {"path": name, "changed": old != new, "diff": "", "truncated": True,
                "reason": "diff omitted above 4000 lines"}
    parts = []
    used = 0
    truncated = False
    for line in unified_diff(a, b, fromfile="before/" + name, tofile="after/" + name):
        if used + len(line) > DIFF_MAX_CHARS:
            truncated = True
            break
        parts.append(line)
        used += len(line)
    return {"path": name, "changed": old != new, "diff": "".join(parts), "truncated": truncated}
