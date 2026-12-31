#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
export PREFIX="$tmp/local prefix" CODEX_HOME="$tmp/codex" REFLEX_HOME="$tmp/state" REFLEX_PLUGINS="$tmp/plugins"
scripts/install.sh --with-skill
scripts/install.sh --with-skill
test -r "$CODEX_HOME/skills/codex-reflex/SKILL.md"
test "$("$PREFIX/bin/reflex" list --json)" = "[]"
"$PREFIX/bin/reflex" stats > /dev/null
scripts/install.sh --remove
test ! -L "$PREFIX/bin/reflex"
test ! -L "$CODEX_HOME/skills/codex-reflex"
test -f "$REFLEX_HOME/reflex.sqlite3"
printf 'existing command\n' > "$PREFIX/bin/reflex"
if scripts/install.sh; then exit 1; fi
grep -qx 'existing command' "$PREFIX/bin/reflex"
