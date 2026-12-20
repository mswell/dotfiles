#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export DOTFILES="$PWD" DOTFILES_REX=1
tmp=$(mktemp -d)
trap '/bin/rm -rf "$tmp"' EXIT
export HOME="$tmp/theme home"
unset THEME_HOME DOTFILES_DEFAULT_THEME REX_CONFIG XDG_CONFIG_HOME DOTFILES_DRY_RUN THEME_DRY_RUN TMUX
mkdir -p "$HOME/.config/hypr" "$tmp/bin"
printf '#!/bin/sh\necho Darwin\n' > "$tmp/bin/uname"
cat > "$tmp/bin/pkill" <<'SCRIPT'
#!/bin/sh
if [ "$3" = zsh ]; then
    zsh -f -c 'source config/zsh/runtime.zsh; reload_theme' > "$HOME/at-signal"
fi
exit 0
SCRIPT
chmod +x "$tmp/bin/"*
export PATH="$tmp/bin:$PATH"
echo wellpunk-light > "$HOME/.config/hypr/current-theme"
bash install.sh --rex install
export REX_BLOCK=fixture
startup() {
    env -i HOME="$HOME" REX_BLOCK=fixture PATH=/usr/bin:/bin zsh -f -c 'source config/zsh/.zshrc; :' 2>&1
}
[[ $(startup) != *'command not found: rex_terminal_theme'* ]] || exit 1
mkdir -p "$HOME/.config/zsh"
cp config/zsh/runtime.zsh "$HOME/.config/zsh/"
[[ $(startup) == *'#e1e2e7'* ]] || exit 1
render() {
    zsh -f -c 'source config/zsh/runtime.zsh; rex_terminal_theme'
}
[[ $(render) == *$'\033]11;#e1e2e7\a'* ]] || exit 1
[[ $(render) == *$'\033]4;4;#2e7de9\a'* ]] || exit 1
[[ -z $(TMUX=nested render) && -z $(DOTFILES_REX=0 render) && -z $(REX_BLOCK="" render) ]] || exit 1
# Allowlist commands so even a host with tmux and desktop services stays isolated.
for name in bash cat dirname ln mkdir readlink sleep zsh; do
    ln -s "$(command -v "$name")" "$tmp/bin/$name"
done
original_path=$PATH
export PATH="$tmp/bin"
switch_theme() { bash config/hypr/scripts/theme-switch.sh "$1"; }
[[ $(THEME_DRY_RUN=1 switch_theme wellpunk-dark) == *'rex|tokyonight-dark'* ]] || exit 1
[[ $(render) == *'#e1e2e7'* ]] || exit 1
switch_theme wellpunk-dark
[[ $(cat "$HOME/at-signal") == *'#1a1b26'* ]] || exit 1
[[ $(readlink "$HOME/.config/tmux/current-theme.conf") == */wellpunk-dark.conf ]] || exit 1
switch_theme wellpunk-light
[[ $(cat "$HOME/at-signal") == *'#e1e2e7'* ]] || exit 1
DOTFILES_REX=0 switch_theme tokyonight
[[ $(readlink "$HOME/.config/tmux/current-theme.conf") == */tokyonight.conf ]] || exit 1
export PATH="$original_path"
bash install.sh --rex rollback
[[ -z $(render) ]] || exit 1
[[ $(THEME_DRY_RUN=1 switch_theme wellpunk-light) != *'rex|'* ]] || exit 1

# A bare filename resolves in the current directory, like the installer.
cd "$HOME"
export REX_CONFIG=init.lua
bash "$DOTFILES/install.sh" --rex install
[[ $(THEME_DRY_RUN=1 bash "$DOTFILES/config/hypr/scripts/theme-switch.sh" wellpunk-light) == *'rex|tokyonight-light'* ]] || exit 1
after_cd=$(zsh -f -c 'source "$DOTFILES/config/zsh/runtime.zsh"; cd .config; reload_theme; :')
[[ "$after_cd" == *'#1a1b26'* ]] || exit 1
