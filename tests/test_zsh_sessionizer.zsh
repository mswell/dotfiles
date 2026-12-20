# Run with zsh -f. Drive the real ZLE through a disposable terminal.
set -eu
zmodload zsh/zpty
tmp=$(mktemp -d)
trap 'zpty -d 2>/dev/null || true; rm -rf "$tmp"' EXIT
mkdir -p "$tmp/.local/bin"
cp config/zsh/.zshrc "$tmp/.zshrc"

stub() {
    print -rl -- '#!/bin/sh' "echo $1 \"\$@\" >> \"\$HOME/log\"" > "$tmp/.local/bin/$1"
    chmod +x "$tmp/.local/bin/$1"
}

check() {
    local output
    : > "$tmp/log"
    zpty shell env -i HOME="$tmp" PATH=/bin:/usr/bin TERM=xterm TMUX="$1" REX_BLOCK="$2" zsh -fi
    zpty -w shell 'source ~/.zshrc; source ~/.zshrc; PATH="$HOME/.local/bin"; print READY-$((1+1))'
    zpty -r shell output '*READY-2*'
    [[ ! -s "$tmp/log" ]] || return 1
    zpty -w -n shell $'\x06'
    zpty -w shell 'print DONE-$((1+1))'
    zpty -r shell output '*DONE-2*'
    zpty -d shell
    [[ $output == *"${4:-}"* ]] || { print -u2 "$output"; return 1; }
    if [[ $(<"$tmp/log") != "$3" ]]; then
        print -u2 "Expected '$3', observed '$(<"$tmp/log")' in $output"
        return 1
    fi
}

stub tmux-sessionizer
stub rex
check '' block:123 'rex --autostart=false do -s block:123 -b block:123 sessionizer'
check tmux:123 block:123 tmux-sessionizer
check tmux:123 '' tmux-sessionizer
check '' '' tmux-sessionizer
rm "$tmp/.local/bin/rex"
check '' block:123 '' 'Rex CLI'
