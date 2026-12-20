#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export DOTFILES="$PWD"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export HOME="$tmp/test home" DOTFILES_REX=1
unset XDG_CONFIG_HOME CONFIG_DIR REX_CONFIG DOTFILES_DRY_RUN
mkdir -p "$HOME" "$tmp/bin"
printf '#!/bin/sh\necho Darwin\n' > "$tmp/bin/uname"
chmod +x "$tmp/bin/uname"
export PATH="$tmp/bin:$PATH"
source setup/lib/dotfiles_manifest.sh
source setup/lib/setup_plans.sh
target="$HOME/.config/rex/init.lua"
assert_contains() {
    [[ "$1" == *"$2"* ]] || { echo "Expected $2" >&2; exit 1; }
}
assert_contains "$(setup_plan_print 8)" "$target"
assert_contains "$(dotfiles_plan)" "$target"
assert_contains "$(bash install.sh --rex preview)" "$target"
[[ -z "$(ls -A "$HOME")" ]] || exit 1
[[ "$(DOTFILES_REX=0 dotfiles_plan)" != *"$target"* ]] || exit 1
[[ "$(setup_plan_print 1)" != *rex* ]] || exit 1
echo tmux > "$HOME/.tmux.conf"
for _ in 1 2; do
    bash install.sh --rex install
    cmp config/rex/init.lua "$target"
    [[ "$(cat "$HOME/.tmux.conf")" == tmux ]] || exit 1
done
if command -v rex >/dev/null; then
    REX_CONFIG="$target" rex config check --autostart=false >/dev/null
fi
bash install.sh --rex rollback
[[ ! -e "$target" ]] || exit 1
echo original > "$target"
if bash install.sh --rex install; then exit 1; fi
[[ "$(cat "$target")" == original ]] || exit 1
ln "$target" "$HOME/other"
bash install.sh --rex replace
echo changed > "$HOME/other"
bash install.sh --rex install
echo edited > "$target"
if bash install.sh --rex replace; then exit 1; fi
bash install.sh --rex rollback
[[ "$(cat "$target")" == original ]] || exit 1
[[ "$(cat "$HOME/other")" == changed ]] || exit 1
grep -qx edited "$(dirname "$target")"/rex-edits-*
bash install.sh --rex rollback
[[ "$(cat "$target")" == original ]] || exit 1

# An unrelated directory containing a file named installed is not ours.
mkdir "$(dirname "$target")/.init.lua.dotfiles"
echo original > "$(dirname "$target")/.init.lua.dotfiles/installed"
if bash install.sh --rex rollback; then exit 1; fi
[[ "$(cat "$target")" == original ]] || exit 1

# Real manifest with no Rex or Git on PATH. Keep all writes in the fixture.
export HOME="$tmp/manifest home"
mkdir -p "$HOME"
for cmd in dirname chmod mkdir cp ln cat cmp grep; do
    ln -s "$(command -v "$cmd")" "$tmp/bin/$cmd"
done
ln -s "$(command -v python3)" "$tmp/bin/python3"
PATH="$tmp/bin" dotfiles_apply_manifest > "$tmp/output"
cmp config/rex/init.lua "$HOME/.config/rex/init.lua"
cmp config/tmux/.tmux.conf "$HOME/.tmux.conf"
[[ -x "$HOME/.local/bin/tmux-sessionizer" ]] || exit 1
