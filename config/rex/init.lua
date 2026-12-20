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
    session_id = ctx.session_id, window_label = label, layout = layout, focus = false,
  }))
end

rex.action{name = "pi", title = "Abrir Pi", run = function(ctx) agent(ctx, "pi", "Pi") end}
rex.action{name = "pi_named", title = "Nomear e abrir Pi", run = function(ctx) agent(ctx, "pi", "Pi", true) end}
rex.action{name = "codex", title = "Abrir Codex", run = function(ctx) agent(ctx, "codex", "Codex") end}
rex.bind(prefix .. "shift+a", "pi")
rex.bind(prefix .. "shift+p", "pi_named")
rex.bind(prefix .. "shift+c", "codex")

local function floating(ctx, command)
  if ctx.server or not ctx.session_id or not ctx.block_id then
    error("Selecione um painel local do Rex", 0)
  end
  local source = assert(rex.call("session.describe_block", {session_id = ctx.session_id, block_id = ctx.block_id}))
  local layout = rex.layout.block{
    flavor = "com.superlogical.terminal.shell", options = {command = command},
  }
  assert(rex.call("session.new_layer", {
    session_id = ctx.session_id, window_id = assert(source.block.window_id), layout = layout,
    bounds = {0.1, 0.1, 0.8, 0.8}, focus = true,
  }))
end

rex.action{name = "scratch", title = "Terminal flutuante", run = function(ctx) floating(ctx) end}
rex.bind(prefix .. "space", "scratch")

local function prompt(value, reason, detail)
  if not value and reason ~= "cancelled" then error(detail or reason, 0) end
  return value
end

-- Keep the whole interaction in the layer. Closing a native prompt in
-- Rex 1.0.1 can restore keyboard focus to the source after the layer opens.
local lookup = [=[
import os, subprocess, sys
from urllib.parse import quote

languages = """golang solidity vlang v nodejs javascript tmux typescript zsh cpp c lua
    rust python bash php haskell ArnoldC css html gdb""".split()
commands = """find man tldr sed awk tr cp ls grep xargs rg ps mv kill lsof less head tail
    tar rm rename jq cat ssh cargo git git-worktree git-status git-commit git-rebase docker
    docker-compose stow chmod chown make""".split()
topics = [word + "  Linguagem" for word in languages] + [word + "  Comando" for word in commands]

os.environ["PATH"] += ":/opt/homebrew/bin:/usr/local/bin"
for var in ("FZF_DEFAULT_OPTS", "FZF_DEFAULT_OPTS_FILE"):
    os.environ.pop(var, None)

def ask(title, choices, *options):
    try:
        result = subprocess.run(["fzf", "--prompt", title + "> ", *options],
                                input=choices, stdout=subprocess.PIPE, text=True)
    except OSError:
        input("Instale o FZF e confira o PATH do Rex. Enter para fechar")
        sys.exit()
    if result.returncode != 0:
        if result.returncode != 130:
            input("Falha no FZF. Enter para fechar")
        sys.exit()
    return result.stdout.rstrip("\n")

word = ask("cht.sh", "\n".join(topics), "--nth=1").split()[0]
topic = word + ("/" if word in languages else "~")
query = ask("Consulta ao cht.sh", "", "--bind=enter:print-query", "--no-info")
curl = sys.argv[1]
url = "https://cht.sh/" + topic + quote(query, safe="")
try:
    reply = subprocess.check_output([curl, "-q", "-fsS", "-G", "-d", "T", "--max-time", "15", url])
    text = reply.decode(errors="replace")
    print("".join(c for c in text if c.isprintable() or c in "\n\t"))
except (OSError, subprocess.CalledProcessError):
    print("Falha ao consultar cht.sh")
input("Enter para fechar")
]=]

local function cheat(ctx)
  floating(ctx, {"/usr/bin/python3", "-c", lookup, "/usr/bin/curl"})
end

rex.action{name = "cheat", title = "Consultar cht.sh", run = cheat}
rex.bind(prefix .. "i", "cheat")

local extract_urls = [=[
import json, re, sys
from urllib.parse import urlsplit

urls = {}
for match in re.finditer(r"""(?i)(?:^|[\s<("'\[=`])(https?://[^\s<>"`]+)""", sys.stdin.read()):
    url = match[1]
    if match[0].startswith("'") and url.endswith("'"):
        url = url[:-1]
    for left, right in ("()", "[]"):
        if match[0].startswith(left):
            enclosed = url.rstrip(".,;:!?")
            if enclosed.endswith(right) and enclosed.count(right) > enclosed.count(left):
                url = enclosed[:-1]
    try:
        parts = urlsplit(url)
        if parts.hostname and parts.port != 0 and "\\" not in url and url.isprintable():
            urls[url] = None
    except ValueError:
        pass
print(json.dumps(list(urls)))
]=]

local function links(ctx)
  if ctx.server or not ctx.block_id then error("Selecione um painel local do Rex", 0) end
  local history = assert(rex.block.call("com.superlogical.terminal", "format", {trim = true, unwrap = true}))
  local result = assert(rex.exec({"/usr/bin/python3", "-c", extract_urls}, {stdin = history.content}))
  if not result.ok then error(result.stderr, 0) end
  local urls = assert(rex.json.decode(result.stdout))
  if #urls == 0 then error("Nenhuma URL HTTP ou HTTPS no painel", 0) end
  local items = {}
  for i = #urls, math.max(1, #urls - 1999), -1 do
    table.insert(items, {id = tostring(i), title = urls[i]})
  end
  local id = prompt(rex.ui.pick{title = "Abrir URL", items = items})
  if not id then return end
  local opened = assert(rex.exec({"/usr/bin/open", assert(urls[tonumber(id)])}))
  if not opened.ok then error("Falha ao abrir URL: " .. opened.stderr, 0) end
end

rex.action{name = "links", title = "Abrir URL do painel", run = links}
rex.bind(prefix .. "u", "links")
