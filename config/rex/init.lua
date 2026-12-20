local prefix = "ctrl+a>"
rex.bind(prefix .. "ctrl+a", "pane.send_key", { key = "ctrl+a" })
rex.bind(prefix .. "r", "client.config.reload")

-- Leave Vim motions and selection to the native copy mode.
rex.bind(prefix .. "escape", "pane.copy_mode.enter")
rex.bind(prefix .. "p", "pane.paste")

-- Rex matches the unshifted key for |.
rex.bind(prefix .. "shift+\\", "pane.split", { direction = "right" })
rex.bind(prefix .. "-", "pane.split", { direction = "down" })
rex.bind(prefix .. "ctrl+r", "client.mode.enter", { name = "resize" })
rex.bind("resize/escape", "client.mode.exit")
rex.bind("resize/enter", "client.mode.exit")
for key, direction in pairs({ h = "left", j = "down", k = "up", l = "right" }) do
  rex.bind(prefix .. key, "pane.focus", { direction = direction })
  -- Rex measures the step as a percentage of the split.
  local step = { direction = direction, amount = 5 }
  rex.bind(prefix .. "shift+" .. key, "pane.resize", step)
  rex.bind("resize/" .. key, "pane.resize", step)
  rex.bind("resize/shift+" .. key, "pane.resize", step)
end

rex.bind(prefix .. "c", "client.tab.new")
for index = 1, 9 do
  rex.bind(prefix .. index, "client.tab.goto", { index = index })
end
rex.bind(prefix .. "n", "client.tab.next")
rex.bind(prefix .. ",", "client.tab.rename")
rex.bind(prefix .. "z", "pane.zoom")
rex.bind(prefix .. "s", "session.switch")

-- Keep both prompts and the final selection on the originating client.
-- The installer copies a single profile. Pass sessions as JSON on stdin and
-- the search as one argument, never through shell interpolation.
local discover = [=[
import hashlib, json, os, shutil, subprocess, sys
from pathlib import Path

os.environ["PATH"] += ":/opt/homebrew/bin:/usr/local/bin"
if not shutil.which("fzf"):
    sys.exit("Instale o FZF com brew install fzf e confira o PATH do Rex")

home = Path.home()
paths = set()
def add(path):
    try:
        if path.is_absolute() and path.is_dir():
            paths.add(path.resolve())
    except (OSError, RuntimeError):
        pass

for root in (home, home / "Projects", home / "Work", home / ".config"):
    for level, (directory, dirs, _) in enumerate(os.walk(root)):
        for name in dirs:
            add(Path(directory) / name)
        if level:
            dirs.clear()

def optional(*args):
    try:
        return subprocess.check_output(args, stderr=subprocess.DEVNULL, timeout=2)
    except (OSError, subprocess.SubprocessError):
        return b""

if shutil.which("zoxide"):
    for entry in optional("zoxide", "query", "-l").splitlines():
        add(Path(os.fsdecode(entry)))

for repo in list(paths):
    if (repo / ".git").exists():
        listing = optional("git", "-C", str(repo), "worktree", "list", "--porcelain", "-z")
        for field in listing.split(b"\0"):
            if field.startswith(b"worktree "):
                add(Path(os.fsdecode(field[9:])))

sessions = json.load(sys.stdin).get("sessions") or []
rows = {}
for session in sessions:
    key = session["session_id"]
    rows[key] = dict(title=session.get("label") or key, subtitle=key, session=key)

for path in sorted(paths):
    # A stable label survives shell directory changes.
    digest = hashlib.sha256(os.fsencode(path)).hexdigest()[:16]
    label = path.name[:96] + " [" + digest + "]"
    key = next((s["session_id"] for s in sessions if s.get("label") == label), str(path))
    rows[key] = dict(title=path.name, subtitle=str(path), label=label, path=str(path))
    if key != str(path):
        rows[key].update(session=key, title=path.name + " (aberta)")

choices = list(rows.values())
lines = [str(i) + "\t" + row["title"] + " " + row["subtitle"]
         for i, row in enumerate(choices)]
for var in ("FZF_DEFAULT_OPTS", "FZF_DEFAULT_OPTS_FILE"):
    os.environ.pop(var, None)
result = subprocess.run(["fzf", "--read0", "--print0", "--delimiter=\t", "--nth=2..", "--filter=" + sys.argv[1]],
                        input="\0".join(lines).encode(), stdout=subprocess.PIPE)
if result.returncode not in (0, 1):
    sys.exit("Falha ao executar FZF")
records = result.stdout.split(b"\0")
print(json.dumps([choices[int(line.split(b"\t", 1)[0])] for line in records if line]))
]=]

local function answer(value, reason, detail)
  if not value and reason ~= "cancelled" then
    error("Use Ctrl+a f no cliente Rex de origem: " .. (detail or reason), 0)
  end
  return value
end

local function sessionizer(ctx)
  if not ctx.client_id or ctx.server then
    error("Use Ctrl+a f no cliente Rex local de origem", 0)
  end
  local query = answer(rex.ui.input{title = "Projetos e sessões (FZF)", placeholder = "Enter para listar tudo"})
  if not query then return end
  local listing = assert(rex.call("session.list"))
  local output = assert(rex.exec({"python3", "-c", discover, query}, {stdin = rex.json.encode(listing)}))
  if not output.ok then error(output.stderr, 0) end
  local rows = assert(rex.json.decode(output.stdout))
  if #rows == 0 then error("Nenhum resultado. Tente outra busca.", 0) end
  if #rows > 2000 then error("Mais de 2000 resultados. Refine a busca.", 0) end
  local items = {}
  for i, row in ipairs(rows) do
    items[i] = {id = tostring(i), title = row.title, subtitle = row.subtitle}
  end
  local id = answer(rex.ui.pick{title = "Abrir ou retomar", items = items})
  if not id then return end
  local row = rows[tonumber(id)]
  local target = row.session
  if not target then
    for _, session in ipairs(assert(rex.call("session.list")).sessions or {}) do
      if session.label == row.label then target = session.session_id end
    end
  end
  if not target then
    local layout = rex.layout.block{
      flavor = "com.superlogical.terminal.shell", options = {cwd = row.path},
    }
    target = assert(rex.call("session.create", {
      label = row.label, initial_windows = {{layout = layout}},
    })).session_id
  end
  rex.client.queue("session.select", {session_id = target})
end

rex.action{name = "sessionizer", title = "Buscar projetos e sessões", run = sessionizer}
rex.bind(prefix .. "f", "sessionizer")

-- A CLI action cannot switch the invoking app without Remote Control.
-- Handle the key on that app and pass it straight through to other programs.
local function zsh_sessionizer(ctx)
  local terminal = "com.superlogical.terminal"
  if not ctx.server then
    local ok, process = pcall(rex.block.call, terminal, "process", {})
    if ok and process and process.foreground and process.foreground.name == "zsh" then
      local mode = rex.block.call(terminal, "input_mode", {})
      if mode and mode.canonical == false and mode.echo == false then
        return sessionizer(ctx)
      end
    end
  end
  rex.client.queue("pane.send_key", {key = "ctrl+f"})
end

rex.action{name = "zsh_sessionizer", title = "Buscar no Zsh", run = zsh_sessionizer}
rex.bind("ctrl+f", "zsh_sessionizer")

-- Snapshot the invoking pane before the dialog can change focus.
local function agent(ctx, program, label, ask)
  if ctx.server or not ctx.session_id or not ctx.block_id then
    error("Selecione um painel local do Rex", 0)
  end
  local process = assert(rex.block.call("com.superlogical.terminal", "process", {}))
  local cwd = process.foreground and process.foreground.cwd
  if not cwd or cwd:sub(1, 1) ~= "/" then error("Diretório do painel desconhecido", 0) end
  if ask then
    local name, reason, detail = rex.ui.input{title = "Nome da aba do Pi"}
    if not name and reason == "cancelled" then return end
    label = assert(name, detail or reason)
    if not label:match("%S") then return end
  end
  -- Rex silently falls back to HOME for an invalid cwd. Check before creating
  -- the tab and resolve the program on the server, including local installs.
  local probe = assert(rex.exec({"/bin/sh", "-c", [[
    test -d "$1" && test -x "$1" || exit 2
    PATH="$HOME/.local/bin:$PATH"
    command -v "$2"
  ]], "agent", cwd, program}))
  if probe.code == 2 then error("Diretório indisponível: " .. cwd, 0) end
  local path = probe.stdout:gsub("\n$", "")
  if not probe.ok or path:sub(1, 1) ~= "/" then
    error("Instale " .. program .. " em ~/.local/bin ou no PATH do Rex", 0)
  end
  local layout = rex.layout.block{
    flavor = "com.superlogical.terminal.shell",
    options = {cwd = cwd, command = {path}},
  }
  assert(rex.call("session.new_window", {
    session_id = ctx.session_id, window_label = label, layout = layout,
  }))
end

rex.action{name = "pi", title = "Abrir Pi", run = function(ctx) agent(ctx, "pi", "Pi") end}
rex.action{name = "pi_named", title = "Nomear e abrir Pi", run = function(ctx) agent(ctx, "pi", "Pi", true) end}
rex.action{name = "codex", title = "Abrir Codex", run = function(ctx) agent(ctx, "codex", "Codex") end}
rex.bind(prefix .. "shift+a", "pi")
rex.bind(prefix .. "shift+p", "pi_named")
rex.bind(prefix .. "shift+c", "codex")
