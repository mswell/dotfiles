# From tmux to Rex on Mac

[Português](rex.md) · [Installation, conflicts, themes and Neovim](../README_EN.md#optional-rex-profile-on-macos)

From the dotfiles root, run `bash install.sh --rex preview`, check the destination and run `bash install.sh --rex install`.
If you have a personal profile, compare both files before choosing `replace`.
Run `rex config check` and reload the configuration from the Rex command palette.
The standalone installer copies only Lua.
Keep the dotfiles Zsh files current for theme and picker integration.

## First project

Press and release `Ctrl+a`, then press the key in the table.
Use Shift for uppercase letters.

| Key | Result |
| --- | --- |
| `f` | Filter worktrees with FZF, press Enter, check the full path and press Enter again. |
| `s` | Switch between open sessions. |
| `A`, `P`, `C` | Open Pi, a named Pi tab or Codex in the foreground process directory. |
| `c`, `1` to `9`, `n`, `,` | Create, select by position in the client sidebar, advance or rename a tab. |
| `\|`, `-`, `z` | Split right, split below or toggle zoom. |
| `h j k l`, `H J K L` | Move focus or move the divider by 5% of the split. |
| `Ctrl+r` | Repeat directional resizing until Esc or Enter. |
| `Ctrl+a`, `r` | Send Ctrl+a to the program or reload the profile. |
| Esc | Move with hjkl, select with v, copy with y or Enter and cancel with Esc. |
| `p` | Paste from the Mac clipboard. |
| Space, `i`, `u` | Open a floating terminal, query cht.sh or pick a URL from pane history. |

In local interactive Zsh, `Ctrl+f` also opens the picker.
Inside nested tmux, Zsh keeps the tmux picker.
Keep the generated name to reuse a session even after changing directories.
Wait for the prompt and check `pwd -P` before opening agents.
Rex may still lack the working directory during startup.
Place `pi` and `codex` in `~/.local/bin` or on the server PATH.
A, P and C keep focus in the original pane.
Select the new tab by name to use the agent.

## Reproducing the checks

Observed in December 2026 on macOS 27.2.1 with Rex 1.0.1 API 31, Python 3.14.6, Git 2.54, FZF 0.75, Zsh 5.9, tmux 3.8 and Neovim 0.12.7.
Run from the repository root and check for tests skipped due to missing dependencies.

```sh
bash tests/test_rex_install.sh
python3 -B -m unittest discover -s tests -p 'test_rex*.py' -v
bash tests/test_rex_theme.sh
zsh -f tests/test_zsh_sessionizer.zsh
nvim --clean -i NONE -n -l tests/test_rex_nvim.lua
```

`Migration.test_migration` installed into a temporary HOME, selected an external Git worktree with a space and opened a Pi stub in the directory confirmed by the shell.
Immediately after launch, the test checked the active tab and original pane on the server without resetting focus.
With the profile from `bb9d267`, the active tab changed and the check failed.
With the [fix from PR #136](https://github.com/mswell/dotfiles/pull/136), all 16 Rex Python tests passed with no skips.
It used a disposable local server and simulated client prompts and selection.
Using the same profile, it checked Day and Night background codes emitted by Zsh with a no-op pkill, started a private tmux server, rolled back Lua and read `back-in-tmux` with the personal prefix preserved.
Other tests cover conflicts, restoration, duplicate names, cancellation, missing agents, focus, bindings and stubbed lookups.

## Guided focus check

Use a disposable Mac account with Rex running, FZF installed and no existing profile.
Run from the repository root in another terminal visible alongside Rex.
Reloading affects all sessions in that account.
The script creates local stand-ins for Pi, Codex, curl and open without enabling Remote Control.
The example creates a temporary symlink and removes it only if it still points to the test profile.

```sh
(
  set -e
  fixture=$(python3 tests/verify_rex_focus.py)
  profile="$HOME/.config/rex/init.lua"
  mkdir -p "$HOME/.config/rex"
  test ! -e "$profile" && test ! -L "$profile" || exit 1
  ln -s "$fixture/init.lua" "$profile"
  trap 'if [ "$(readlink "$profile")" = "$fixture/init.lua" ]; then unlink "$profile" && rex config reload; fi' EXIT
  python3 tests/verify_rex_focus.py "$fixture"
)
```

Select the indicated `from…` tab, press Ctrl+f, search for the displayed `to…` name and confirm twice.
Follow the printed steps without clicking or correcting focus until explicitly selecting Codex.
Type 1 and Enter at the destination, look up golang/map, wait for RESULT, press Enter to close and type 2 and Enter.
After each launch with A, P and C, use Ctrl+a u and confirm the single origin URL.
Only selecting Codex should switch to its URL.
The verifier compares events in order, fails after 120 seconds without progress and closes the two sessions it created.
The graphical check requires typing in the client and runs separately from the automated suite, which tests the verifier with valid and invalid sequences.

## Client checks

Use a disposable account with the same profile.
To reproduce without agents or network, restrict the Lua agent lookup PATH to a temporary directory containing pi and codex stubs that print `pwd -P` and run `/bin/cat`.
In the test copy, also replace the absolute curl and open paths with local scripts that log arguments and print a synthetic response.
Check all three changes before reloading.
The graphical check for #123 started directly in the worktree via `rex new`.

- With a raw input reader displaying a test HTTP URL, “ação” and “café” on separate lines, press `Ctrl+a Esc` and `k k v j l l h l l y`.
  The clipboard contained the last two lines and `Ctrl+a p` delivered both with accents intact.
  Repeating the prefix sent byte 01.
- `Ctrl+a A` started the stub in the worktree and kept the original pane visible on the Mac.
  In the graphical check for PR #136, `Ctrl+a u` offered only the original URL immediately after each of A, P and C.
  After selecting Codex, the picker offered only the Codex URL.
  With multiple sessions, `Ctrl+a 2` selected the second global tab in another session.
  tmux numbers windows per session and resizes by five cells.
- `Ctrl+a u` passed only the selected URL to the stub.
  In `Ctrl+a i`, golang and map produced `https://cht.sh/golang/map` and Enter restored focus.
  Without stubs, the service receives the query and the browser opens the chosen link.
- The installed keymap had no diagnostics or duplicate sequences within a mode.
  Check for local preferences and system shortcuts on each Mac.
  To test repeat mode, split right, enter `Ctrl+a Ctrl+r`, press h twice and exit with Esc.
  Check typing in the pane and repeat with Enter.
  Graphical coverage of every sequence and exit remains pending.
- In legacy mode, Shift, Ctrl and Alt with Enter sent `ESC [27;2;13~`, `ESC [27;5;13~` and `ESC CR` respectively.
  With Kitty enabled, [earlier checks](https://github.com/mswell/dotfiles/pull/128) recorded `ESC [13;2u`, `ESC [13;5u` and `ESC [13;3u`.
  The effect depends on the application and remains unverified in live agents in this exercise.
- These dotfiles configure tmux for 10,000 history lines and visual activity alerts.
  Rex provides pane text and the picker lists up to 2,000 distinct URLs.
  The [history test](https://github.com/mswell/dotfiles/pull/132) recovered a link after 100 lines.
  The sidebar showed native working and done states.
  The [visual theme check](https://github.com/mswell/dotfiles/pull/133) changed text, background and pane header.
  Total capacity and alert parity remain unverified.

## Persistence and rollback

| Scenario | Layout | Directories | Process |
| --- | --- | --- | --- |
| New CLI connections to the live server | Same two tab IDs | Same worktree | Same cat PID |
| Restart only the disposable server with `--restore=true` | Same IDs and 50/50 horizontal split | Both directories preserved | Two new Zsh shells replaced both cat processes |
| Disconnect and reconnect the graphical client | Pending | Pending | Pending |
| Restart the application | Pending | Pending | Pending |
| Reboot macOS | Pending | Pending | Pending |

To compare during a maintenance window, record `rex session inspect ID --json` and `rex block call -b BLOCK process` before and after each scenario with an identifiable test process.
Check whether the server stayed alive and whether the process responds with its previous state.
Returning to a tab does not establish reconnection.
The server test used `rex server run` with private HOME, `--listen` and `--state-dir`, two panes running `/bin/cat` in different directories and SIGTERM only on the test server.
Starting another server with the same state produced new PIDs.
The app and Mac stayed running.

To return, save your work and run `bash install.sh --rex rollback` with the same destination.
Check the restored original or file removal and keep any later edits saved as `rex-edits-*`.
Reload from the palette, open a fresh shell outside Rex and run `tmux new-session -A -s work`.
Standalone rollback preserves tmux and leaves the rest of a full installation and live processes in place.
