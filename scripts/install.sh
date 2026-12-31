#!/usr/bin/env bash
# Install a versioned local copy. Existing unrelated commands and skills are left alone.
set -euo pipefail
cd "$(dirname "$0")/.."
prefix=${PREFIX:-"$HOME/.local"}
store="$prefix/lib/codex-reflex"
bin="$prefix/bin/reflex"
skill="${CODEX_HOME:-$HOME/.codex}/skills/codex-reflex"
mode=${1:-}
case "$mode" in
    ""|--with-skill|--remove) ;;
    *) echo "Usage: scripts/install.sh [--with-skill|--remove]" >&2; exit 2;;
esac
[[ "$prefix" == /* && "$skill" == /* ]] || exit 2

managed() {
    [[ -L "$1" && "$(readlink "$1")" == "$store"/releases/* ]]
}
if [[ "$mode" == --remove ]]; then
    for link in "$bin" "$skill"; do
        if managed "$link"; then unlink "$link"; fi
    done
    exit 0
fi

for link in "$bin" "$skill"; do
    if [[ "$link" == "$skill" && "$mode" != --with-skill ]]; then continue; fi
    if [[ -e "$link" || -L "$link" ]] && ! managed "$link"; then
        printf 'Refusing to replace %s\n' "$link" >&2
        exit 1
    fi
done
test -x target/release/reflex || { echo 'Build with cargo build --release --locked first.' >&2; exit 1; }
python3.11 -I -B -c 'import sqlite3, tomllib'
files=(runtime/{cli,learning,metrics,protocol,recipes,report}.py skills/codex-reflex/{SKILL.md,agents/openai.yaml})
release=$(sha256sum target/release/reflex "${files[@]}" | sha256sum | cut -c1-16)
dest="$store/releases/$release"
mkdir -p "$prefix/bin" "$store/releases"
stage=$(mktemp -d "$store/releases/.install.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT
install -Dm755 target/release/reflex "$stage/bin/reflex"
for f in "${files[@]}"; do install -Dm644 "$f" "$stage/$f"; done
REFLEX_PLUGINS="$stage/empty" "$stage/bin/reflex" list --json >/dev/null
if [[ ! -e "$dest" ]]; then
    mv -T "$stage" "$dest"
fi
ln -sfnT "$dest/bin/reflex" "$bin"
if [[ "$mode" == --with-skill ]]; then
    mkdir -p "$(dirname "$skill")"
    ln -sfnT "$dest/skills/codex-reflex" "$skill"
fi
"$bin" --version
