# dotfiles

Personal development environment for Arch Linux + Hyprland, focused on security research and bug bounty hunting.

<p align="center">
  <img src="https://raw.githubusercontent.com/mswell/dotfiles/master/images/dotfile.png" alt="dotfiles" style="max-width:100%;">
</p>

## Overview

Automated setup for a minimal, consistent Linux environment with:

- **Arch Linux + Hyprland** as the primary desktop target
- **Vantablack / White / Tokyo Night** three-theme system synced across all components
- **LazyVim** with Omarchy-style dynamic colorschemes
- **Bug bounty toolkit** with full automated recon workflow
- Support for Ubuntu VPS, WSL, and headless Arch variants

## Install

If you only want the [team skills](#team-skills), skip the system setup and run the [skills installer](#install-team-skills) in your project.

```bash
git clone https://github.com/mswell/dotfiles.git
cd dotfiles
./install.sh
```

### Rex opcional no macOS

Com Python 3 disponível, use `bash install.sh --rex preview` para ver o plano e o destino sem escrever arquivos.
Use `bash install.sh --rex install` para instalar apenas o perfil Lua ou escolha a opção 8 com `DOTFILES_REX=1 bash install.sh` para incluí-lo na instalação completa.
O perfil personaliza os atalhos com o prefixo `Ctrl+a`.
Confira o arquivo com `rex config check` e consulte o [guia de atalhos, validação e retorno ao tmux](docs/rex.md).
O destino padrão é `~/.config/rex/init.lua`, respeitando `XDG_CONFIG_HOME` e, com prioridade, `REX_CONFIG`.
Se houver conflito, revise o arquivo antes de usar `bash install.sh --rex replace`, que guarda o original na pasta oculta adjacente `.init.lua.dotfiles`.
Use `bash install.sh --rex rollback` com o mesmo destino para restaurar o original ou remover o perfil novo.
A reversão salva edições posteriores em um arquivo vizinho `rex-edits-*` e imprime o caminho.
Os comandos isolados não iniciam o Rex nem alteram o tmux.

Com o perfil gerenciado e o Zsh atualizado destes dotfiles, abra um painel local para aplicar TokyoNight a partir de `~/.config/hypr/current-theme`.
Use `bash config/hypr/scripts/theme-switch.sh wellpunk-light` para Day e substitua por `wellpunk-dark` ou `tokyonight` para Night (também o padrão sem preferência).
A troca usa SIGUSR1 e afeta os outros componentes dos dotfiles.
Para ver apenas o plano, use `THEME_DRY_RUN=1` antes do comando.
No Rex 1.0.1 para Mac, o texto, o fundo e o cabeçalho do painel acompanharam a troca sem recarregar o Lua.
A barra lateral, as bordas e os indicadores de atividade continuam sob controle do Rex.
Os códigos OSC ajustam também o cursor e a paleta ANSI do painel, sem alterar as preferências globais.
Outros shells e o tmux aninhado ficam de fora.
Abra um novo painel depois de atualizar o Zsh, reverter o perfil ou definir `DOTFILES_REX=0` no ambiente do shell.

No cliente local do Rex, pressione `Ctrl+a f`, digite uma busca do FZF e pressione Enter.
Escolha uma sessão ou caminho na lista do Rex e confirme com Enter ou cancele com Esc.
Para listar tudo, envie uma busca vazia e refine se houver mais de 2.000 resultados.
O seletor usa Python 3, FZF, sessões abertas e diretórios até dois níveis abaixo de `~`, `~/Projects`, `~/Work` e `~/.config`.
Também inclui o histórico do Zoxide e worktrees dos repositórios encontrados quando as ferramentas estão disponíveis.
Mantenha o nome gerado com o identificador do caminho para retomar a sessão após mudar de pasta.

Pressione `Ctrl+a Espaço` para abrir um terminal flutuante e use `exit` para voltar ao painel.
Com `Ctrl+a i`, use o FZF para escolher uma linguagem ou comando e digitar a consulta que será enviada ao cht.sh.
Pressione Enter após a resposta para fechar a consulta.
Use `Ctrl+a u` para escolher entre até 2.000 links HTTP ou HTTPS do histórico do painel e abrir o escolhido no navegador padrão.
Esc cancela os seletores.
Esses atalhos de consulta e links usam `/usr/bin/python3` no Mac.

#### Navegação opcional no Neovim

O instalador do Rex copia apenas o perfil do terminal.
Para ativar a navegação em uma abertura do Neovim, execute na raiz deste repositório com `rex` no PATH e Neovim 0.10 ou posterior.

```sh
REX_NVIM="$PWD/config/rex/nvim.lua" nvim -c 'lua dofile(vim.env.REX_NVIM)'
```

No modo normal, use `Ctrl+w` seguido de `h` (esquerda), `j` (baixo), `k` (cima) ou `l` (direita).
Cada passo prefere uma divisão interna e só na borda procura um painel do Rex.
Contagens maiores que um ficam no editor.
Com tmux ativo ou fora do Rex, o arquivo mantém os mapas existentes.
Para desativar, reabra o editor sem a opção acima.

Para testar, posicione o editor entre painéis do Rex e execute `:vsplit` e `:split`.
Atravesse cada divisão, repita o comando na borda e volte pelo perfil do Rex com `Ctrl+a` e a direção oposta.
No Rex 1.0.1, um painel largo acima ou abaixo de várias colunas pode voltar pela coluna esquerda, exigindo mais um passo com `Ctrl+a l`.
Em uma aba sem outros painéis, repita o movimento na borda e digite `ihjkl` seguido de Esc para confirmar que o texto ficou no editor.
Servidores antigos podem ignorar o limite da borda e circular para o lado oposto.

## Team skills

Choose a skill based on what you want to do next.
If a pull request is already open, you can go straight to review or verification.

| What you have | Skill | What you get |
| --- | --- | --- |
| A request with a clear goal | [`prepare-issue`](.agents/skills/prepare-issue/SKILL.md) | An issue with a concrete example, expected behavior and a way to test it. |
| An issue ready to implement | [`deliver-issue`](.agents/skills/deliver-issue/SKILL.md) | A tested change, a code review and a local PR draft or a published PR if requested. |
| A diff, branch or PR to review | [`team-code-review`](.agents/skills/team-code-review/SKILL.md) | Findings ranked by impact, covering regressions, missed requirements and project conventions. |
| A PR to verify before merge | [`verify-pr`](.agents/skills/verify-pr/SKILL.md) | An independent verdict from running the acceptance scenario on the base and PR revisions. |
| A GitHub parent issue with dependent tickets | [`deliver-spec`](.agents/skills/deliver-spec/SKILL.md) | One PR at a time in dependency order, with separate sessions for implementation and verification. |
| A spec to check across multiple PRs | [`verify-spec`](.agents/skills/verify-spec/SKILL.md) | An independent check of affected journeys before merge or all parent criteria on the integrated revision. |

For a single issue, install `deliver-issue` and `team-code-review` together.
For a multi-ticket spec, add `deliver-spec`, `verify-pr` and `verify-spec` to that pair.
`deliver-spec` can merge PRs after independent verification and passing CI, subject to repository protections.

### Install team skills

Run this in the target project with Node.js, npm and Bash available.
You can run the installer without cloning the dotfiles or running `install.sh`.

```sh
npx github:mswell/dotfiles
```

1. Select skills with **Space** and confirm with **Enter**.
2. Choose **Project** for this repository or **Global** for all projects.
3. Select your agents.
   Codex and Pi share the **Universal** group.
   If you also select Claude Code, choose **Symlink** when prompted.
4. Review any overwrite warnings before confirming.
   You can decline all three optional catalogs (Matt Pocock, pstack and Brainmaxxing).

### Try a local delivery or verify a change

Paste one of these prompts into your agent chat, replacing `<issue-url>` with the GitHub issue link.

| Agent | Prompt |
| --- | --- |
| Codex | `$deliver-issue <issue-url> Keep the changes local and draft the PR description.` |
| Pi | `/skill:deliver-issue <issue-url> Keep the changes local and draft the PR description.` |

For an existing PR, use `$team-code-review <pr-url>` in Codex to review the diff.
For independent verification, start a fresh session and choose the scope you want to check.

| Scope | Codex | Pi |
| --- | --- | --- |
| One PR against its base | `$verify-pr <pr-url>` | `/skill:verify-pr <pr-url>` |
| The whole spec after merge | `$verify-spec <spec-url> final_base <commit-sha>` | `/skill:verify-spec <spec-url> final_base <commit-sha>` |

Use the parent issue URL for `<spec-url>` and the exact commit on the integrated branch for `<commit-sha>`.

See the [Portuguese workflow guide](docs/agents/team-skills.md) for verdicts, [installation options](docs/agents/team-skills.md#instalação-interativa) and [links or copies from a local checkout](docs/agents/team-skills.md#links-diretos-ou-cópias-a-partir-de-um-checkout).

## Setup Options

| Option | Description |
|--------|-------------|
| [1] Ubuntu VPS | Servers and web development |
| [2] Arch VPS | CLI-only, no GUI |
| [3] Arch + Hyprland | Primary desktop (Wayland) |
| [4] Hacktools | Security tools, CTF, bug bounty |
| [5] Dev Environment | Python + Node.js + pnpm via mise |
| [6] Arch WSL | Windows Subsystem for Linux |
| [7] Claude for Bug Bounty | [Separate skill set](setup/install_skills.sh) for Claude Code and Pi |
| [8] macOS Setup | macOS environment setup |

Option 7 installs [`xp`](setup/Skills/xp/SKILL.md), [`tmux-pilot`](setup/Skills/tmux-pilot/SKILL.md), [`security-audit`](setup/Skills/security-audit/SKILL.md) and [`web-browser`](setup/Skills/web-browser/SKILL.md).

**Order matters:** run system setup (1/2/3/6) before dev env (5) or hacktools (4).

Dev env versions default to `mise latest` at install time. Pin when needed:
```bash
PYTHON_VERSION=3.12.7 NODE_VERSION=22 PNPM_VERSION=10 ./setup/devenv_install.sh
```

## Desktop

Minimal Wayland setup inspired by [Omarchy](https://github.com/basecamp/omarchy):

- **Theme**: `SUPER+SHIFT+T` cycles wellpunk-dark → wellpunk-light → tokyonight, syncing Hyprland, Kitty, Waybar, Walker, tmux, fzf, ZSH prompt, and Neovim
- **Launcher**: Walker (`SUPER+A`)
- **Power menu**: Walker dmenu (`SUPER+ESC`) — Lock / Suspend / Logout / Restart / Shutdown
- **Lock screen**: Hyprlock — blurred screenshot background, minimal centered input field
- **Notifications**: Mako
- **Status bar**: Waybar
- **Terminal**: Kitty

### Key Bindings

| Key | Action |
|-----|--------|
| `SUPER+Return` | Terminal |
| `SUPER+A` | App launcher (Walker) |
| `SUPER+ESC` | Power menu |
| `SUPER+SHIFT+L` | Lock screen |
| `SUPER+SHIFT+T` | Cycle theme (wellpunk-dark → wellpunk-light → tokyonight) |
| `SUPER+CTRL+W` | Next wallpaper |
| `SUPER+V` | Clipboard history |

## Shell & Editor

- **ZSH** with Powerlevel10k — prompt and autosuggestion colors sync with the active theme
- **Neovim** config installed from [`mswell/nvim`](https://github.com/mswell/nvim)
- **tmux** with theme-synced status bar
- **fzf** with per-theme color config

## Bug Bounty Toolkit

ZSH functions for automated recon. Each step produces files consumed by the next.

### Workflow

```
workspaceRecon <domain>
  └── wellSubRecon          # subfinder + amass + crt.sh + DNS resolution
      └── naabuRecon        # top-100 port scan
          └── getalive      # HTTP probe → ALLHTTP / 200HTTP / 403HTTP
              └── crawler   # gospider + waybackurls + gau + katana
                  └── JScrawler / secretfinder / exposureNuc / XssScan
```

### Recon Functions

| Function | Description | Output |
|----------|-------------|--------|
| `workspaceRecon <domain>` | Creates dated workspace | `domain/YYYY-MM-DD/` |
| `wellSubRecon` | Full subdomain pipeline | `clean.subdomains` |
| `subdomainenum` | Passive enum (subfinder, amass, crt.sh) | `all.subdomains` |
| `subPermutation` | Permutations via alterx + puredns | `permutations.txt` |
| `naabuRecon` | Top-100 port scan | `naabuScan` |
| `naabuFullPorts` | Full port range scan | `full_ports.txt` |
| `getalive` | HTTP probe, categorized by status | `ALLHTTP`, `200HTTP`, `403HTTP` |
| `crawler` | Multi-tool crawler | `crawlerResults.txt` |
| `JScrawler` | JS file discovery | `crawlJS`, `JSroot/` |
| `secretfinder` | Secret scanning in JS files | `js_secrets_result` |
| `xsshunter` | XSS detection (airixss, freq, xsstrike) | `airixss.txt`, `FreqXSS.txt` |
| `bypass4xx` | 403/401 bypass attempts | `4xxbypass.txt` |
| `prototypefuzz` | Prototype pollution testing | — |
| `subtakeover` | Subdomain takeover detection | `subtakeover.txt` |
| `exposureNuc` | Nuclei exposure scan | — |
| `XssScan` | Nuclei XSS scan | — |
| `nucTakeover` | Nuclei takeover scan | — |

Security tools installed via option [4]: nuclei, httpx, subfinder, naabu, katana, ffuf, amass, and others from ProjectDiscovery.

## Configuration Structure

```
config/
├── zsh/
│   ├── env.zsh              # central path config (source of truth)
│   ├── functions.zsh        # bug bounty recon functions
│   ├── themes/              # p10k + autosuggestion colors per theme
│   └── .zshrc
├── hypr/
│   ├── hyprland.lua
│   ├── hyprlock.conf
│   ├── themes/              # wellpunk-dark.conf + wellpunk-light.conf + tokyonight.conf
│   └── scripts/
│       ├── theme-switch.sh  # syncs all components on theme change
│       └── power-menu.sh    # walker dmenu power menu
├── nvim/                    # legacy/local reference; installer clones https://github.com/mswell/nvim
├── Ghostty/                 # shared Ghostty config and themes for macOS/Linux
├── herdr/                   # Herdr agent multiplexer configuration
├── hunk/                    # Hunk diff viewer configuration
├── kitty/themes/
├── waybar/themes/
├── walker/
└── tmux/themes/
```

## Inspiration

Desktop configuration inspired by [Omarchy](https://github.com/basecamp/omarchy) by DHH / Basecamp — theme system architecture, Walker integration, Hyprlock style, and Neovim colorschemes (`bjarneo/vantablack.nvim`, `bjarneo/white.nvim`).

## License

MIT — Wellington Moraes
