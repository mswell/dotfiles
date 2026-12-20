#!/usr/bin/env bash
# Shared theme orchestration for install-time defaults and runtime switching.
# This file intentionally separates pure planning helpers from host-mutating apply steps.

# shellcheck shell=bash

THEME_NAMES=(wellpunk-dark wellpunk-light tokyonight)
THEME_DEFAULT="wellpunk-dark"

_theme_home() {
    printf '%s\n' "${THEME_HOME:-$HOME}"
}

theme_supported_names() {
    printf '%s\n' "${THEME_NAMES[@]}"
}

theme_is_supported() {
    local candidate="${1:-}"
    local theme
    for theme in "${THEME_NAMES[@]}"; do
        [[ "$theme" == "$candidate" ]] && return 0
    done
    return 1
}

theme_usage() {
    printf 'Usage: theme-switch.sh [%s|next|toggle]\n' "$(IFS='|'; echo "${THEME_NAMES[*]}")"
}

theme_current_file() {
    printf '%s/.config/hypr/current-theme\n' "$(_theme_home)"
}

_theme_catalog_persist_current_theme() {
    local theme="$1"
    printf 'persist|%s|%s\n' "$(theme_current_file)" "$theme"
}

_theme_apply_catalog_action() {
    local action="$1" target="$2" value="$3"

    case "$action" in
        persist)
            mkdir -p "$(dirname "$target")"
            printf '%s\n' "$value" > "$target"
            ;;
        *)
            return 1
            ;;
    esac
}

_theme_apply_catalog_entry() {
    local entry="$1"
    local action target value

    IFS='|' read -r action target value <<< "$entry"
    _theme_apply_catalog_action "$action" "$target" "$value"
}

theme_current() {
    local current_file
    current_file="$(theme_current_file)"
    if [[ -s "$current_file" ]]; then
        read -r current < "$current_file"
        if theme_is_supported "$current"; then
            printf '%s\n' "$current"
            return 0
        fi
    fi
    printf '%s\n' "$THEME_DEFAULT"
}

theme_resolve() {
    local requested="${1:-}"
    local current idx theme

    case "$requested" in
        next|toggle)
            current="$(theme_current)"
            for idx in "${!THEME_NAMES[@]}"; do
                if [[ "${THEME_NAMES[$idx]}" == "$current" ]]; then
                    printf '%s\n' "${THEME_NAMES[$(( (idx + 1) % ${#THEME_NAMES[@]} ))]}"
                    return 0
                fi
            done
            printf '%s\n' "$THEME_DEFAULT"
            ;;
        *)
            if theme_is_supported "$requested"; then
                printf '%s\n' "$requested"
            else
                theme_usage >&2
                return 1
            fi
            ;;
    esac
}

theme_gsettings_color_scheme() {
    local theme="$1"
    if [[ "$theme" == "wellpunk-light" ]]; then
        printf 'prefer-light\n'
    else
        printf 'prefer-dark\n'
    fi
}

theme_gtk_values() {
    local theme="$1"
    if [[ "$theme" == "wellpunk-light" ]]; then
        printf '%s|%s|%s|%s|%s\n' "Adwaita" "0" "$(theme_gsettings_color_scheme "$theme")" "Papirus-Light" "Bibata-Modern-Ice"
    else
        printf '%s|%s|%s|%s|%s\n' "Adwaita-dark" "1" "$(theme_gsettings_color_scheme "$theme")" "Papirus-Dark" "Bibata-Modern-Classic"
    fi
}

theme_mako_values() {
    local theme="$1"
    case "$theme" in
        wellpunk-light) printf '%s|%s|%s\n' "#000000" "#4f46e5" "#ffffff" ;;
        tokyonight) printf '%s|%s|%s\n' "#c0caf5" "#7aa2f7" "#1a1b26" ;;
        *) printf '%s|%s|%s\n' "#ffffff" "#6366f1" "#000000" ;;
    esac
}

theme_portal_color_scheme() {
    local theme="$1"
    if [[ "$theme" == "wellpunk-light" ]]; then
        printf '2\n' # org.freedesktop.appearance color-scheme: prefer-light
    else
        printf '1\n' # org.freedesktop.appearance color-scheme: prefer-dark
    fi
}

_theme_portal_current_color_scheme() {
    dbus-send --print-reply --dest=org.freedesktop.portal.Desktop \
        /org/freedesktop/portal/desktop \
        org.freedesktop.portal.Settings.Read \
        string:"org.freedesktop.appearance" string:"color-scheme" 2>/dev/null \
        | awk '/uint32/ {print $NF; exit}'
}

_theme_validate_portal_color_scheme() {
    local theme="$1" expected="$2" current message
    command -v dbus-send >/dev/null 2>&1 || return 0

    current="$(_theme_portal_current_color_scheme || true)"
    [[ "$current" == "$expected" ]] && return 0

    message="XDG portal color-scheme mismatch after switching to $theme: expected $expected, got ${current:-unavailable}. Chrome/GTK apps in Device/System mode may not follow the theme until the portal is healthy. Restart xdg-desktop-portal only when it is safe."
    printf 'theme-switch warning: %s\n' "$message" >&2
    command -v notify-send >/dev/null 2>&1 && notify-send "Theme portal mismatch" "$message" --icon=dialog-warning -t 6000 || true
}

# Emit a host-independent plan. Tests consume this instead of touching a real desktop.
theme_plan() {
    local theme="$1"
    local home
    home="$(_theme_home)"
    theme_is_supported "$theme" || return 1

    cat <<PLAN
$(_theme_catalog_persist_current_theme "$theme")
symlink|$home/.config/hypr/themes/$theme.conf|$home/.config/hypr/colors.conf
symlink|$home/.config/hypr/themes/$theme.lua|$home/.config/hypr/colors.lua
symlink|$home/.config/waybar/themes/$theme.css|$home/.config/waybar/themes/current.css
symlink|$home/.config/kitty/themes/$theme.conf|$home/.config/kitty/current-theme.conf
symlink|$home/.config/rofi/colors/$theme.rasi|$home/.config/rofi/colors/current.rasi
symlink|$home/.config/tmux/themes/$theme.conf|$home/.config/tmux/current-theme.conf
symlink|$home/.config/ghostty/themes/$theme.conf|$home/.config/ghostty/themes/current-theme.conf
symlink|$home/.config/fzf/themes/$theme.sh|$home/.config/fzf/current-theme.sh
symlink|$home/.config/tofi/themes/$theme.conf|$home/.config/tofi/current-configV
symlink|$home/.config/zsh/themes/$theme.zsh|$home/.config/zsh/current-theme.zsh
symlink|$home/.config/Kvantum/themes/$theme.kvconfig|$home/.config/Kvantum/kvantum.kvconfig
symlink|$home/.config/bat/themes/$theme.conf|$home/.config/bat/config
symlink|$home/.config/git/themes/$theme.gitconfig|$home/.config/git/current-theme.gitconfig
write|$home/.config/gtk-3.0/settings.ini|gtk3-settings
write|$home/.config/gtk-4.0/settings.ini|gtk4-settings
write|$home/.gtkrc-2.0|gtk2-settings
write|$home/.config/xsettingsd/xsettingsd.conf|xsettingsd-settings
write|$home/.icons/default/index.theme|cursor-index
set|gsettings org.gnome.desktop.interface color-scheme|$(theme_gsettings_color_scheme "$theme")
check|xdg-desktop-portal Settings color-scheme|$(theme_portal_color_scheme "$theme")
reload|hyprctl reload
reload|waybar SIGUSR2-or-restart
reload|kitty SIGUSR1
reload|tmux source-file
reload|zsh SIGUSR1
reload|mako reload
reload|pi hypr-theme-sync extension
PLAN
    local profile="${REX_CONFIG:-${XDG_CONFIG_HOME:-$home/.config}/rex/init.lua}"
    [[ "$profile" == */* ]] || profile="./$profile"
    if [[ "${DOTFILES_REX:-1}" == 1 && -f "$profile" &&
          -f "${profile%/*}/.${profile##*/}.dotfiles/rex-v1.sha256" ]]; then
        local mode=dark
        [[ "$theme" == wellpunk-light ]] && mode=light
        printf 'rex|tokyonight-%s|managed Zsh panes only\n' "$mode"
    fi
}

_theme_ln_sf() {
    local source="$1" destination="$2"
    mkdir -p "$(dirname "$destination")"
    ln -sf "$source" "$destination"
}

theme_apply() {
    local requested="${1:-}"
    local theme home hypr_themes waybar_themes kitty_themes rofi_colors tmux_themes fzf_themes zsh_themes kvantum_themes bat_themes git_themes ghostty_themes current_file bg_dir
    local walker_cfg current_fzf new_fzf_opts gtk_values gtk_theme_name gtk_dark gtk_color_scheme gtk_icons gtk_cursor mako_values mako_text mako_border mako_bg pi_settings pi_theme tmp

    theme="$(theme_resolve "$requested")" || return 1
    home="$(_theme_home)"

    if [[ "${THEME_DRY_RUN:-0}" == "1" || "${DOTFILES_DRY_RUN:-0}" == "1" ]]; then
        theme_plan "$theme"
        return 0
    fi

    hypr_themes="$home/.config/hypr/themes"
    waybar_themes="$home/.config/waybar/themes"
    kitty_themes="$home/.config/kitty/themes"
    rofi_colors="$home/.config/rofi/colors"
    tmux_themes="$home/.config/tmux/themes"
    fzf_themes="$home/.config/fzf/themes"
    zsh_themes="$home/.config/zsh/themes"
    kvantum_themes="$home/.config/Kvantum/themes"
    bat_themes="$home/.config/bat/themes"
    git_themes="$home/.config/git/themes"
    ghostty_themes="$home/.config/ghostty/themes"
    bg_dir="$home/.config/backgrounds"

    _theme_ln_sf "$hypr_themes/$theme.conf" "$home/.config/hypr/colors.conf"
    _theme_ln_sf "$hypr_themes/$theme.lua" "$home/.config/hypr/colors.lua"
    _theme_ln_sf "$waybar_themes/$theme.css" "$home/.config/waybar/themes/current.css"
    _theme_ln_sf "$kitty_themes/$theme.conf" "$home/.config/kitty/current-theme.conf"
    pkill -SIGUSR1 -x kitty 2>/dev/null || true

    if [[ -d "$rofi_colors" ]]; then
        _theme_ln_sf "$rofi_colors/$theme.rasi" "$home/.config/rofi/colors/current.rasi"
    fi

    walker_cfg="$home/.config/walker/config.toml"
    if [[ -f "$walker_cfg" ]]; then
        sed -i "s/^theme = .*/theme = \"$theme\"/" "$walker_cfg"
        pkill -x walker 2>/dev/null || true
        sleep 0.2
        if command -v walker >/dev/null 2>&1; then
            walker --gapplication-service &
            disown $! 2>/dev/null || true
        fi
    fi

    _theme_ln_sf "$tmux_themes/$theme.conf" "$home/.config/tmux/current-theme.conf"
    command -v tmux >/dev/null 2>&1 && tmux source-file "$home/.tmux.conf" 2>/dev/null || true

    _theme_ln_sf "$home/.config/tofi/themes/$theme.conf" "$home/.config/tofi/current-configV"

    _theme_ln_sf "$fzf_themes/$theme.sh" "$home/.config/fzf/current-theme.sh"
    if command -v tmux >/dev/null 2>&1 && tmux info >/dev/null 2>&1; then
        current_fzf=$(tmux show-environment FZF_DEFAULT_OPTS 2>/dev/null | sed 's/^FZF_DEFAULT_OPTS=//' || echo "")
        new_fzf_opts=$(env -i bash -c "export FZF_DEFAULT_OPTS='$current_fzf'; source '$home/.config/fzf/current-theme.sh' && echo \"\$FZF_DEFAULT_OPTS\"" 2>/dev/null || true)
        [[ -n "$new_fzf_opts" ]] && tmux set-environment -g FZF_DEFAULT_OPTS "$new_fzf_opts"
    fi

    _theme_ln_sf "$zsh_themes/$theme.zsh" "$home/.config/zsh/current-theme.zsh"

    if [[ -d "$ghostty_themes" && -f "$ghostty_themes/$theme.conf" ]]; then
        _theme_ln_sf "$ghostty_themes/$theme.conf" "$ghostty_themes/current-theme.conf"
    fi

    [[ -d "$kvantum_themes" ]] && _theme_ln_sf "$kvantum_themes/$theme.kvconfig" "$home/.config/Kvantum/kvantum.kvconfig"
    [[ -d "$bat_themes" ]] && _theme_ln_sf "$bat_themes/$theme.conf" "$home/.config/bat/config"
    [[ -d "$git_themes" ]] && _theme_ln_sf "$git_themes/$theme.gitconfig" "$home/.config/git/current-theme.gitconfig"

    if [[ -d "$bg_dir/$theme" && -x "$home/.config/hypr/scripts/wpaperd-set.sh" ]]; then
        "$home/.config/hypr/scripts/wpaperd-set.sh" "$bg_dir/$theme" || true
    fi

    command -v hyprctl >/dev/null 2>&1 && hyprctl reload || true
    sleep 0.3
    if ! pkill -SIGUSR2 -x waybar 2>/dev/null; then
        pkill -x waybar 2>/dev/null || true
        sleep 0.2
        if command -v waybar >/dev/null 2>&1; then
            waybar &
            disown $! 2>/dev/null || true
        fi
    fi

    IFS='|' read -r gtk_theme_name gtk_dark gtk_color_scheme gtk_icons gtk_cursor <<< "$(theme_gtk_values "$theme")"

    mkdir -p "$home/.config/gtk-3.0"
    cat > "$home/.config/gtk-3.0/settings.ini" <<EOF
[Settings]
gtk-theme-name=$gtk_theme_name
gtk-icon-theme-name=$gtk_icons
gtk-cursor-theme-name=$gtk_cursor
gtk-cursor-theme-size=24
gtk-font-name=Adwaita Sans 11
gtk-application-prefer-dark-theme=$gtk_dark
EOF

    mkdir -p "$home/.config/gtk-4.0"
    cat > "$home/.config/gtk-4.0/settings.ini" <<EOF
[Settings]
gtk-application-prefer-dark-theme=$gtk_dark
gtk-icon-theme-name=$gtk_icons
gtk-cursor-theme-name=$gtk_cursor
gtk-cursor-theme-size=24
EOF

    cat > "$home/.gtkrc-2.0" <<EOF
# Managed by theme_orchestrator.sh
gtk-theme-name="$gtk_theme_name"
gtk-icon-theme-name="$gtk_icons"
gtk-font-name="Adwaita Sans 11"
gtk-cursor-theme-name="$gtk_cursor"
gtk-cursor-theme-size=24
gtk-toolbar-style=GTK_TOOLBAR_ICONS
gtk-toolbar-icon-size=GTK_ICON_SIZE_LARGE_TOOLBAR
gtk-button-images=0
gtk-menu-images=0
gtk-enable-event-sounds=1
gtk-enable-input-feedback-sounds=0
gtk-xft-antialias=1
gtk-xft-hinting=1
gtk-xft-hintstyle="hintslight"
gtk-xft-rgba="rgb"
EOF

    mkdir -p "$home/.icons/default"
    cat > "$home/.icons/default/index.theme" <<EOF
[Icon Theme]
Inherits=$gtk_cursor
EOF

    mkdir -p "$home/.config/xsettingsd"
    cat > "$home/.config/xsettingsd/xsettingsd.conf" <<EOF
# Managed by theme_orchestrator.sh
Net/ThemeName "$gtk_theme_name"
Net/IconThemeName "$gtk_icons"
Gtk/CursorThemeName "$gtk_cursor"
Gtk/CursorThemeSize 24
Gtk/ApplicationPreferDarkTheme $gtk_dark
EOF
    pkill -HUP -x xsettingsd 2>/dev/null || true

    if command -v gsettings >/dev/null 2>&1; then
        gsettings set org.gnome.desktop.interface color-scheme "$gtk_color_scheme" || true
        gsettings set org.gnome.desktop.interface gtk-theme "$gtk_theme_name" || true
        gsettings set org.gnome.desktop.interface icon-theme "$gtk_icons" || true
        gsettings set org.gnome.desktop.interface cursor-theme "$gtk_cursor" || true
        gsettings set org.gnome.desktop.interface cursor-size 24 || true
    fi
    _theme_validate_portal_color_scheme "$theme" "$(theme_portal_color_scheme "$theme")"
    command -v hyprctl >/dev/null 2>&1 && hyprctl setcursor "$gtk_cursor" 24 || true
    command -v nautilus >/dev/null 2>&1 && nautilus -q 2>/dev/null || true

    if command -v mako >/dev/null 2>&1; then
        local mako_cfg="$home/.config/mako/config"
        if [[ -f "$mako_cfg" ]]; then
            IFS='|' read -r mako_text mako_border mako_bg <<< "$(theme_mako_values "$theme")"
            sed -i "s/^text-color=.*/text-color=$mako_text/" "$mako_cfg"
            sed -i "s/^border-color=.*/border-color=$mako_border/" "$mako_cfg"
            sed -i "s/^background-color=.*/background-color=$mako_bg/" "$mako_cfg"
            command -v makoctl >/dev/null 2>&1 && makoctl reload 2>/dev/null || true
        fi
    fi

    # Update Obsidian vault themes if they exist
    local obsidian_vaults_config="$home/.config/obsidian/obsidian.json"
    if [[ -f "$obsidian_vaults_config" ]] && command -v jq >/dev/null 2>&1; then
        local obsidian_theme
        if [[ "$theme" == "wellpunk-light" ]]; then
            obsidian_theme="moonstone"
        else
            obsidian_theme="obsidian"
        fi
        # Read paths from .config/obsidian/obsidian.json and update appearance.json in each vault
        jq -r '.vaults[].path' "$obsidian_vaults_config" 2>/dev/null | while read -r vault_path; do
            local app_json="$vault_path/.obsidian/appearance.json"
            if [[ -f "$app_json" ]]; then
                tmp=$(mktemp)
                jq --arg t "$obsidian_theme" '.theme = $t' "$app_json" > "$tmp" && mv "$tmp" "$app_json"
            fi
        done
    fi

    pi_settings="$home/.pi/agent/settings.json"
    if [[ -f "$pi_settings" ]]; then
        if [[ -f "$home/.pi/agent/themes/$theme.json" ]]; then
            pi_theme="$theme"
        else
            pi_theme=$([[ "$theme" == "wellpunk-light" ]] && echo "light" || echo "dark")
        fi
        if command -v jq >/dev/null 2>&1; then
            tmp=$(mktemp)
            jq --arg t "$pi_theme" '.theme = $t' "$pi_settings" > "$tmp" && mv "$tmp" "$pi_settings"
        else
            sed -i "s/\"theme\": \"[^\"]*\"/\"theme\": \"$pi_theme\"/" "$pi_settings"
        fi
    fi

    _theme_apply_catalog_entry "$(_theme_catalog_persist_current_theme "$theme")"

    # Shells read both current-theme.zsh and the persisted theme on SIGUSR1.
    pkill -SIGUSR1 -x zsh 2>/dev/null || true

    command -v notify-send >/dev/null 2>&1 && notify-send "Theme" "Switched to: $theme" --icon=preferences-desktop-theme -t 2000 || true
}
