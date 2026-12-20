# Dotfiles - Development Environment Management System

A comprehensive and modular system for automated configuration of Linux development environments, with Hyprland as the primary desktop target plus VPS and WSL flows.

<p align="center">
	<img src="https://raw.githubusercontent.com/mswell/dotfiles/master/images/dotfile.png" alt="Dotfiles Management System" style="max-width:100%;">
</p>

## 📋 Overview

This project offers a complete solution for setting up development environments, including:

- **Multiple Linux distributions** (Ubuntu, Arch Linux)
- **Hyprland** as the primary desktop target
- **Development tools** (Python, Go, Neovim)
- **Security tools** (pentest/hacking tools)
- **Optimized configurations** for terminal and editors
- **Custom templates** for reconnaissance and security testing

## 🚀 Installation

For agent skills only, skip the system setup and go to [Team skills](#team-skills).

### Prerequisites
- Linux system (Ubuntu 20.04+, Arch Linux)
- Git
- curl
- sudo (for system package installation)

### Quick Installation

```bash
git clone https://github.com/mswell/dotfiles.git
cd dotfiles
./install.sh
```

## Team skills

From the target project, run the interactive installer with Node.js, npm and Bash available.

```sh
npx github:mswell/dotfiles
```

Use [`prepare-issue`](.agents/skills/prepare-issue/SKILL.md) to define the work.
For one issue, install [`deliver-issue`](.agents/skills/deliver-issue/SKILL.md) with [`team-code-review`](.agents/skills/team-code-review/SKILL.md).
For a multi-ticket spec, also select [`deliver-spec`](.agents/skills/deliver-spec/SKILL.md), [`verify-pr`](.agents/skills/verify-pr/SKILL.md) for individual PRs and [`verify-spec`](.agents/skills/verify-spec/SKILL.md) for end-to-end acceptance.

See the [team skills guide](README.md#team-skills) for installation choices and [example prompts for Codex and Pi](README.md#try-a-local-delivery-or-verify-a-change).

## 📊 Installation Menu

The `install.sh` script offers 8 main options:

| Option | Description | Target |
|--------|-----------|---------|
| **[1] Ubuntu VPS** | Complete setup for Ubuntu Server | Servers, web development |
| **[2] Archlinux VPS** | Arch Linux CLI-only setup | Servers, CLI |
| **[3] Archlinux with Hyprland** | Arch Linux + Wayland + Hyprland | Modern desktop, Wayland |
| **[4] Install Hacktools** | Pentest/security tools | Security testing, CTF |
| **[5] Install Dev Environment** | Python + Node.js + pnpm via mise | Development environment |
| **[6] Archlinux WSL** | Arch Linux on Windows Subsystem | WSL, cross-platform development |
| **[7] Claude for Bug Bounty** | [Separate skill set](setup/install_skills.sh) for Claude Code and Pi | AI-assisted bug bounty |
| **[8] macOS Setup** | macOS environment setup | macOS |

### Optional Rex profile on macOS

With Python 3 available, run `bash install.sh --rex preview` to inspect the plan and destination without writing files.
Use `bash install.sh --rex install` for the Lua profile alone or select option 8 with `DOTFILES_REX=1 bash install.sh` for a full setup including Rex.
The profile adds custom shortcuts under `Ctrl+a`.
Run `rex config check` and see the [guide to shortcuts, validation and returning to tmux](docs/rex-en.md).
The default path is `~/.config/rex/init.lua`, honoring `XDG_CONFIG_HOME` and giving `REX_CONFIG` priority.
On conflict, review the file before using `bash install.sh --rex replace` to back it up in the adjacent hidden directory `.init.lua.dotfiles`.
Use `bash install.sh --rex rollback` with the same destination to restore the original or remove the new profile.
Rollback saves later edits to an adjacent `rex-edits-*` file and prints its path.
Standalone commands leave tmux untouched and do not start Rex.

With the managed profile and the updated Zsh files, open a local pane to apply TokyoNight from `~/.config/hypr/current-theme`.
Run `bash config/hypr/scripts/theme-switch.sh wellpunk-light` for Day or substitute `wellpunk-dark` or `tokyonight` for Night (also the default without a preference).
Switching sends SIGUSR1 and affects other dotfiles components.
Prefix the command with `THEME_DRY_RUN=1` to preview the plan.
On Rex 1.0.1 for Mac, the text, background and pane header changed without a Lua reload.
Rex retains control of the sidebar, borders and activity indicators.
OSC sequences also set the pane cursor and ANSI palette without changing global preferences.
Other shells and nested tmux are excluded.
Open a new pane after updating Zsh, rolling back the profile or setting `DOTFILES_REX=0` in the shell environment.

In the local Rex client, press `Ctrl+a f`, type an FZF query and press Enter.
Choose a session or path in the Rex list and press Enter to confirm or Esc to cancel.
Submit an empty query to list everything and narrow your search if there are more than 2,000 results.
The picker uses Python 3, FZF, open sessions and directories up to two levels under `~`, `~/Projects`, `~/Work` and `~/.config`.
It also includes Zoxide history and Git worktrees of discovered repositories when those tools are available.
Keep the generated name with its path identifier to resume the session after changing directories.

Press `Ctrl+a Space` to open a floating terminal and use `exit` to return to the pane.
With `Ctrl+a i`, use FZF to choose a language or command and type the query to send to cht.sh.
Press Enter after the response to close it.
Use `Ctrl+a u` to choose from up to 2,000 HTTP or HTTPS links in the pane history and open the selection in your default browser.
Esc cancels the pickers.
Lookups and links use `/usr/bin/python3` on the Mac.

Dev environment versions default to `mise latest` at install time. Pin when needed:
```bash
PYTHON_VERSION=3.12.7 NODE_VERSION=22 PNPM_VERSION=10 ./setup/devenv_install.sh
```

## 🏗️ System Architecture

### Modular Structure
Each distribution has its own setup directory with specialized scripts:

```
setup/
├── ubuntu/          # Ubuntu scripts (base.sh, devel.sh, apps.sh, terminal.sh)
├── ArchHypr/        # Arch + Hyprland (base.sh, apps.sh, fonts.sh, terminal.sh)
├── ArchVPS/         # Arch VPS / CLI-only (base.sh, apps.sh, terminal.sh)
└── ArchWSL/         # Arch WSL (base.sh, apps.sh, terminal.sh)
```

### Specialized Scripts
- **`devenv_install.sh`**: Python + Node.js + pnpm environment management via mise
- **`install_golang.sh`**: Go language installation
- **`install_hacktools.sh`**: Security tools
- **`terminal.sh`**: Terminal configuration
- **`copy_dots.sh`**: Copy configuration files

## 🛠️ Included Features

### Development
- **Python**: mise-managed versions and virtualenv tooling
- **Go**: Installation and configuration
- **Neovim**: Modern editor with Lua
- **Git**: Optimized configurations
- **Tmux**: Terminal multiplexer

### Terminal & Shell
- **ZSH**: Shell with Powerlevel10k
- **Kitty**: GPU-accelerated terminal
- **WezTerm**: Modern terminal
- **Ghostty**: Wayland-native terminal
- **Fish**: Alternative shell

### Desktop
- **Hyprland**: Wayland compositor
- **Waybar**: Wayland status bar
- **Walker**: App launcher
- **Mako**: Notifications

### Security Tools
- **Nuclei**: Vulnerability scanner
- **Custom templates**: Personalized templates
- **Recon tools**: Reconnaissance tools
- **MongoDB integration**: Database for results

### Themes & Appearance
- **Vantablack**: High-contrast dark theme
- **White**: Clean light theme
- **Tokyo Night**: Dark blue theme

## 📁 Configuration Structure

```
config/
├── zsh/              # ZSH configurations
│   ├── functions.zsh    # Custom functions
│   ├── alias.zsh        # Aliases
│   ├── custom.zsh       # Custom workflows
│   └── .zshrc           # Main file
├── kitty/            # Kitty themes
├── wezterm/          # WezTerm configurations
├── hypr/             # Hyprland configuration
├── nvim/             # Neovim configuration
├── pi/               # Sanitized Pi agent files
└── agents/           # Agent configs and prompts
```

## 🔧 ZSH Configurations

### Function Files
- **[`functions.zsh`](./config/zsh/functions.zsh)**: Utility functions
- **[`custom.zsh`](./config/zsh/custom.zsh)**: Custom workflow configurations
- **[`alias.zsh`](./config/zsh/alias.zsh)**: Productivity aliases

## 📖 Usage Guide

### Ubuntu VPS Setup (Option 1)
Ideal for servers and web development:
```bash
./install.sh # Choose option 1
```

### Arch Linux with Hyprland Setup (Option 3)
Modern desktop with Wayland:
```bash
./install.sh # Choose option 3
```

### Security Tools Installation (Option 4)
```bash
./install.sh # Choose option 4
```

### Dev Environment (Option 5)
```bash
./install.sh # Choose option 5
```

## 🎯 Bug Bounty Recon Toolkit

This dotfiles includes a **complete reconnaissance toolkit** for bug bounty hunters, with modular ZSH functions that automate the recon workflow.

### Reconnaissance Workflow

```
┌──────────────────────────────────────────────────────────────────────────┐
│                           RECON WORKFLOW                                 │
├──────────────────────────────────────────────────────────────────────────┤
│                                                                          │
│  workspaceRecon "target.com"  ← Creates workspace: target.com/YYYY-MM-DD │
│         │                                                                │
│         ▼                                                                │
│  ┌────────────────────────────────────────────────────────────────────┐  │
│  │                    SUBDOMAIN ENUMERATION                           │  │
│  │  subdomainenum     → subfinder, amass, crt.sh → dnsx resolve       │  │
│  │  subPermutation    → alterx + puredns (permutations)               │  │
│  │  Output: clean.subdomains                                          │  │
│  └────────────────────────────────────────────────────────────────────┘  │
│         │                                                                │
│         ▼                                                                │
│  ┌────────────────────────────────────────────────────────────────────┐  │
│  │                        PORT SCANNING                               │  │
│  │  naabuRecon        → Top 100 ports scan                            │  │
│  │  naabuFullPorts    → Full port range (excl. common)                │  │
│  │  Output: naabuScan                                                 │  │
│  └────────────────────────────────────────────────────────────────────┘  │
│         │                                                                │
│         ▼                                                                │
│  ┌────────────────────────────────────────────────────────────────────┐  │
│  │                        HTTP PROBING                                │  │
│  │  getalive          → httpx probe, categorizes by status code       │  │
│  │  Output: ALLHTTP, 200HTTP, 403HTTP, Without404                     │  │
│  └────────────────────────────────────────────────────────────────────┘  │
│         │                                                                │
│         ▼                                                                │
│  ┌────────────────────────────────────────────────────────────────────┐  │
│  │                       CRAWLING & DATA                              │  │
│  │  crawler           → gospider, waybackurls, gau, katana            │  │
│  │  JScrawler         → JavaScript file discovery                     │  │
│  │  getjsurls         → JS URL extraction + validation                │  │
│  │  secretfinder      → Secrets in JS files                           │  │
│  └────────────────────────────────────────────────────────────────────┘  │
│         │                                                                │
│         ▼                                                                │
│  ┌────────────────────────────────────────────────────────────────────┐  │
│  │                    VULNERABILITY SCANNING                          │  │
│  │  Nuclei Scans      → exposureNuc, GitScan, XssScan, nucTakeover    │  │
│  │  xsshunter         → Multi-tool XSS detection                      │  │
│  │  bypass4xx         → 403/401 bypass attempts                       │  │
│  │  prototypefuzz     → Prototype pollution testing                   │  │
│  └────────────────────────────────────────────────────────────────────┘  │
│                                                                          │
└──────────────────────────────────────────────────────────────────────────┘
```

### Available Functions

#### 🔍 Subdomain Enumeration (`functions/recon.zsh`)

| Function | Description | Input | Output |
|----------|-------------|-------|--------|
| `workspaceRecon <domain>` | Creates organized workspace by date | domain | `domain/YYYY-MM-DD/` |
| `wellSubRecon` | Complete subdomain enum pipeline | `domains` | `clean.subdomains` |
| `subdomainenum` | Passive enum (subfinder, amass, crt.sh) | `domains` | `all.subdomains`, `clean.subdomains` |
| `subPermutation` | Generates permutations with alterx + puredns | `clean.subdomains` | `permutations.txt` |
| `subtakeover` | Detects subdomain takeover | `clean.subdomains` | `subtakeover.txt` |

#### 🌐 Port Scanning & HTTP Probing (`functions/scanning.zsh`)

| Function | Description | Input | Output |
|----------|-------------|-------|--------|
| `naabuRecon` | Port scan top 100 ports | `clean.subdomains` | `naabuScan` |
| `naabuFullPorts` | Full port scan | `clean.subdomains` | `full_ports.txt` |
| `getalive` | HTTP probe + categorization | `naabuScan` | `ALLHTTP`, `200HTTP`, `403HTTP` |
| `screenshot` | Screenshots with aquatone | `ALLHTTP` | `aqua_out/` |

#### 🕷️ Crawling & Data Collection (`functions/crawling.zsh`)

| Function | Description | Input | Output |
|----------|-------------|-------|--------|
| `crawler` | Multi-tool crawler | `Without404` | `crawlerResults.txt` |
| `JScrawler` | Discovers JS files | `200HTTP` | `crawlJS`, `JSroot/` |
| `getjsurls` | Extracts and validates JS URLs | `crawlerResults.txt` | `js_livelinks.txt` |
| `secretfinder` | Searches secrets in JS | `js_livelinks.txt` | `js_secrets_result` |
| `getdata` | Saves all responses | `ALLHTTP` | `AllHttpData/` |

#### ⚡ Nuclei Workflows (`functions/nuclei.zsh`)

| Function | Description | Tags/Template |
|----------|-------------|---------------|
| `exposureNuc` | Detects exposures | `exposure` |
| `GitScan` | Detects exposed .git | `git` |
| `XssScan` | XSS scan | `xss` |
| `nucTakeover` | Subdomain takeover | `takeover` |
| `graphqldetect` | Detects GraphQL endpoints | `graphql-detect` |
| `swaggerUIdetect` | Detects Swagger UI | `swagger` |
| `APIRecon` | API reconnaissance | custom workflow |
| `OpenRedirectScan` | Open redirect | `redirect` |
| `lfiScan` | LFI vulnerabilities | `lfi` |

#### 🔓 Vulnerability Scanning (`functions/vulns.zsh`)

| Function | Description | Input | Output |
|----------|-------------|-------|--------|
| `xsshunter` | XSS multi-scanner (airixss, freq, xsstrike) | `domains` | `airixss.txt`, `FreqXSS.txt` |
| `bypass4xx` | Bypass 403/401 | `403HTTP` | `4xxbypass.txt` |
| `prototypefuzz` | Prototype pollution | `ALLHTTP` | notifications |
| `Corstest` | CORS misconfiguration | `roots` | `CORSHTTP` |
| `smuggling` | HTTP Request Smuggling | `hosts` | `smuggler_op.txt` |
| `fufdir <url>` | Directory fuzzing | URL | stdout |
| `fufapi <url>` | API endpoint fuzzing | URL | stdout |

#### 🛠️ Utilities (`functions/utils.zsh`)

| Function | Description |
|----------|-------------|
| `getfreshresolvers` | Downloads updated DNS resolvers list |
| `getalltxt` | Downloads jhaddix's all.txt wordlist |
| `certspotter <domain>` | Fetches subdomains via CertSpotter |
| `crtsh <domain>` | Fetches subdomains via crt.sh |
| `ipinfo <ip>` | IP information via ipinfo.io |

### Ready-to-Use Workflows (`custom.zsh`)

```bash
# Complete automated recon
wellRecon

# API-focused recon
newRecon

# Nuclei scans only
wellNuclei
```

### Usage Example

```bash
# 1. Setup workspace
workspaceRecon example.com

# 2. Complete subdomain enumeration (includes permutations)
wellSubRecon

# 3. Port scan + HTTP probe
naabuRecon
getalive

# 4. Crawling and JS collection
crawler
getjsurls
secretfinder

# 5. Vulnerability scanning
exposureNuc
XssScan
nucTakeover
bypass4xx
```

## 🔒 Security and Hacking Tools

The system includes a vast collection of tools for:
- **Web Application Security**
- **Network Reconnaissance**
- **Vulnerability Assessment**
- **Penetration Testing**
- **Custom Nuclei Templates**

## 🛠️ Customization

### Adding New Distributions
1. Create directory in `setup/`
2. Add base.sh, apps.sh, terminal.sh scripts
3. Update menu in install.sh
4. Document changes

### Modifying Configurations
- Edit files in `config/`
- Setup scripts copy automatically
- Test changes before committing

## 🤝 Contributing

1. Fork the project
2. Create a feature branch (`git checkout -b feature/AmazingFeature`)
3. Commit your changes (`git commit -m 'Add some AmazingFeature'`)
4. Push to the branch (`git push origin feature/AmazingFeature`)
5. Open a Pull Request

## 📝 License

This project is licensed under the MIT License. See the [`LICENSE`](./LICENSE) file for details.

## 👤 Author

**Wellington Moraes**

---

<h6 align="center">
	<a href="https://raw.githubusercontent.com/mswell/dotfiles/master/LICENSE">MIT</a>
	© 2024
	Wellington Moraes
</h6>

## 🌐 Languages

- [Portuguese (Português)](./README.md) - Versão em português
- [English](./README_EN.md) - English version