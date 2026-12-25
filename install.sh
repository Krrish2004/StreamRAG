#!/bin/sh
# StreamRAG installer: curl -fsSL https://raw.githubusercontent.com/Krrish2004/StreamRAG/main/install.sh | sh
set -eu
home="${STREAMRAG_HOME:-$HOME/.local/share/streamrag}"
source="${STREAMRAG_SOURCE:-https://github.com/Krrish2004/StreamRAG}"
bin="$HOME/.local/bin"

for tool in git python3; do
  command -v "$tool" >/dev/null || { echo "StreamRAG needs $tool. Install it and run this again." >&2; exit 1; }
done
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' ||
  { echo "StreamRAG needs Python 3.10 or newer; found $(python3 -V)." >&2; exit 1; }

if [ -d "$home/.git" ]; then
  echo "Updating $home"
  git -C "$home" pull --ff-only --quiet
else
  echo "Installing to $home"
  git clone --depth 1 --quiet "$source" "$home"
fi
mkdir -p "$bin"
ln -sf "$home/bin/streamrag" "$bin/streamrag"
"$home/bin/streamrag" setup || true
case ":$PATH:" in *":$bin:"*) ;; *) echo "Add $bin to your PATH to run 'streamrag' from anywhere." ;; esac
