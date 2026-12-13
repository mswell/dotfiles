#!/usr/bin/env bash
set -euo pipefail

if [[ ! -t 0 ]]; then
    printf '%s\n' 'Abra um terminal para escolher as opções de instalação.' >&2
    exit 1
fi

if ! command -v npx >/dev/null 2>&1; then
    printf '%s\n' 'Instale o Node.js com npm para usar npx.' >&2
    exit 1
fi

if [[ "${1:-}" == "--remote" ]]; then
    catalog=mswell/dotfiles
else
    catalog=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
fi

confirm() {
    local answer
    read -r -p "$1 [s/N] " answer || return 1
    case "$answer" in
        s|S|sim|Sim) return 0 ;;
        *) return 1 ;;
    esac
}

printf '%s\n' 'Skills do time' 'Para as etapas opcionais, use o mesmo escopo e os mesmos agentes.'
npx skills@latest add "$catalog"

if confirm 'Abrir o catálogo de skills de Matt Pocock?'; then
    npx skills@latest add mattpocock/skills
fi

if confirm 'Instalar how, reflect e correct do pstack de Poteto?'; then
    npx skills@latest add https://github.com/cursor/plugins/tree/main/pstack/skills \
        --skill how reflect correct
fi

if confirm 'Instalar poteto/brainmaxxing?'; then
    npx skills@latest add poteto/brainmaxxing
fi
