-- Optional companion to the Rex profile. Leave nested tmux in charge.
local block = vim.env.REX_BLOCK
if not block or not block:match("^block:[%x%-]+$") or (vim.env.TMUX or "") ~= "" then
  return
end

local function rex(...)
  local result = vim.system({ "rex", "--autostart=false", "--timeout", "500ms", ... }):wait(750)
  assert(result.code == 0, "Rex unavailable")
  return result.stdout
end

local function focus(direction)
  -- Directional focus starts at the current pane. Ignore stale/background inputs.
  local session = vim.json.decode(rex("session", "inspect", block, "--json"))
  for _, window in ipairs(session.windows) do
    if window.window_id == session.active_window_id and window.focused_block_id == block then
      rex("focus", "-s", block, direction)
      return
    end
  end
end

for key, direction in pairs({ h = "left", j = "down", k = "up", l = "right" }) do
  vim.keymap.set("n", "<C-w>" .. key, function()
    local before = vim.api.nvim_get_current_win()
    local count = vim.v.count1
    vim.cmd(count .. "wincmd " .. key)
    if count == 1 and before == vim.api.nvim_get_current_win() then
      if not pcall(focus, direction) then
        vim.notify("Rex unavailable", vim.log.levels.WARN)
      end
    end
  end, { desc = "Move " .. direction .. " within Neovim or Rex" })
end
