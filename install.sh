#!/bin/sh
# Install into a new user-owned checkout and launch a disposable MCP fixture.
set -eu
ref=${CODING_MCP_REF:-master}
case "$ref" in *[!A-Za-z0-9._-]*|'') echo 'Invalid CODING_MCP_REF' >&2; exit 2;; esac
base=${CODING_MCP_INSTALL_ROOT:-"${XDG_DATA_HOME:-$HOME/.local/share}/coding-mcp"}
mkdir -p "$base"
base=$(cd "$base" && pwd)
root=$(mktemp -d "$base/install-XXXXXXXX")
archive="$root/source.tar.gz"
curl -fLsS "https://codeload.github.com/xiongnemo/coding-mcp/tar.gz/$ref" -o "$archive"
tar -xzf "$archive" -C "$root" --strip-components=1
rm -f "$archive"
if ! test -f "$root/quickstart.py"; then echo 'Source archive does not contain quickstart.py' >&2; exit 1; fi
if command -v uv >/dev/null 2>&1; then uv_bin=$(command -v uv); else
  mkdir -p "$root/.tools/uv"
  curl -fLsS https://astral.sh/uv/0.14.0/install.sh -o "$root/.tools/install-uv.sh"
  UV_UNMANAGED_INSTALL="$root/.tools/uv" sh "$root/.tools/install-uv.sh"
  uv_bin="$root/.tools/uv/uv"
fi
cd "$root"
printf 'Installed Coding MCP in %s\n' "$root"
exec "$uv_bin" run --locked quickstart.py "$@"
