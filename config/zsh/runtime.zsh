# Runtime shell bootstrap helpers. Keep install-time work out of normal startup.

zsh_compose_path() {
  export PATH="/usr/sbin:/usr/bin:/usr/local/bin:/sbin:/bin:/usr/games:/usr/local/games:/var/lib/snapd/snap/bin:$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
  [ -d "$HOME/.pdtm/go/bin" ] && export PATH="$PATH:$HOME/.pdtm/go/bin"
  [ -d "$HOME/.opencode/bin" ] && export PATH="$HOME/.opencode/bin:$PATH"
}

zsh_bootstrap_zinit() {
  local zinit_home="${ZINIT_HOME:-${XDG_DATA_HOME:-${HOME}/.local/share}/zinit/zinit.git}"
  if [ ! -d "$zinit_home" ]; then
    mkdir -p "$(dirname "$zinit_home")"
    git clone https://github.com/zdharma-continuum/zinit.git "$zinit_home"
  fi
}

zsh_load_zinit_runtime() {
  ZINIT_HOME="${ZINIT_HOME:-${XDG_DATA_HOME:-${HOME}/.local/share}/zinit/zinit.git}"
  if [ -r "$ZINIT_HOME/zinit.zsh" ]; then
    source "$ZINIT_HOME/zinit.zsh"
    return 0
  fi

  if [ "${DOTFILES_ALLOW_RUNTIME_BOOTSTRAP:-0}" = "1" ]; then
    zsh_bootstrap_zinit && source "$ZINIT_HOME/zinit.zsh"
    return $?
  fi

  echo "[WARN] zinit is not installed. Run zsh_bootstrap_zinit or setup/terminal.sh to install plugins." >&2
  zinit() { return 0; }
  return 1
}

zsh_setup_go_path() {
  if command -v go >/dev/null 2>&1; then
    export GOPATH="$HOME/go"
    export PATH="$PATH:$GOPATH/bin"
  elif [ -d "/usr/local/go" ]; then
    export GOROOT=/usr/local/go
    export GOPATH="$HOME/go"
    export PATH="$PATH:$GOROOT/bin:$GOPATH/bin"
  fi
}

reload_theme() {
  rex_terminal_theme
  [ -f "$HOME/.config/zsh/current-theme.zsh" ] && source "$HOME/.config/zsh/current-theme.zsh"
  [ -f "$HOME/.config/fzf/current-theme.sh" ] && source "$HOME/.config/fzf/current-theme.sh"
  zstyle ':fzf-tab:*' fzf-flags $(echo "$FZF_DEFAULT_OPTS")
  zle && zle reset-prompt
}

# Resolve relative paths once, before the shell changes project directories.
if [[ -n ${REX_BLOCK:-} ]]; then
  _dotfiles_rex_profile="${REX_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/rex/init.lua}"
  _dotfiles_rex_profile="${_dotfiles_rex_profile:a}"
fi

rex_terminal_theme() {
  local profile="${_dotfiles_rex_profile:-}"
  [[ -n ${REX_BLOCK:-} && -z ${TMUX:-} && ${DOTFILES_REX:-1} == 1 ]] || return 0
  [[ -f $profile && -f ${profile:h}/.${profile:t}.dotfiles/rex-v1.sha256 ]] || return 0
  local theme_file="$HOME/.config/hypr/current-theme" theme=""
  [[ -r $theme_file ]] && read -r theme < "$theme_file"
  local -a palette
  local fg bg index=0 color
  if [[ $theme == wellpunk-light ]]; then
    fg=3760bf bg=e1e2e7
    palette=(e9e9ed f52a65 587539 8c6c3e 2e7de9 9854f1 007197 6172b0
             a1a6c5 f52a65 587539 8c6c3e 2e7de9 9854f1 007197 3760bf)
  else
    fg=c0caf5 bg=1a1b26
    palette=(15161e f7768e 9ece6a e0af68 7aa2f7 bb9af7 7dcfff a9b1d6
             414868 f7768e 9ece6a e0af68 7aa2f7 bb9af7 7dcfff c0caf5)
  fi
  # OSC affects only this terminal. Never import a global Rex theme.
  printf '\033]10;#%s\a\033]11;#%s\a\033]12;#%s\a' "$fg" "$bg" "$fg"
  for color in "${palette[@]}"; do
    printf '\033]4;%d;#%s\a' "$index" "$color"
    index=$((index + 1))
  done
}
