local source = "config/rex/nvim.lua"
local block = "block:01a29131-1ecc-78b6-9d94-fbddbc79d0be"
local function press(key)
  vim.api.nvim_feedkeys(vim.keycode("<C-w>" .. key), "xt", false)
end

vim.env.REX_BLOCK, vim.env.TMUX = block, nil
local calls = {}
local focused = block
vim.system = function(args)
  table.insert(calls, args)
  local state = { active_window_id = "win", windows = {
    { window_id = "win", focused_block_id = focused },
  } }
  return { wait = function() return { code = 0, stdout = vim.json.encode(state) } end }
end

dofile(source)
vim.cmd.vsplit()
local left = vim.api.nvim_get_current_win()
press("l")
assert(left ~= vim.api.nvim_get_current_win() and #calls == 0)
press("l")
assert(#calls > 0, "right edge must request Rex focus")
local function check(direction)
  assert(vim.deep_equal(calls[#calls], {
    "rex", "--autostart=false", "--timeout", "500ms", "focus", "-s", block, direction,
  }))
  calls = {}
end
check("right")
press("h")
assert(left == vim.api.nvim_get_current_win() and #calls == 0)
press("h")
check("left")
vim.cmd.split()
local top = vim.api.nvim_get_current_win()
press("k")
check("up")
press("j")
assert(top ~= vim.api.nvim_get_current_win() and #calls == 0)
press("j")
check("down")
press("k")
assert(top == vim.api.nvim_get_current_win() and #calls == 0)

focused = "other"
press("h")
assert(#calls == 1 and calls[1][5] == "session")
assert(vim.api.nvim_get_current_win() == top)
local warning
vim.notify = function(message) warning = message end
vim.system = function() error("CLI unavailable") end
press("h")
assert(warning == "Rex unavailable" and vim.api.nvim_get_current_win() == top)
vim.api.nvim_feedkeys(vim.keycode("ihjkl<Esc>"), "xt", false)
assert(vim.api.nvim_get_current_line() == "hjkl")
for _, env in ipairs({ { block, "test" }, { "", "" }, { "bad", "" } }) do
  vim.env.REX_BLOCK, vim.env.TMUX = unpack(env)
  vim.keymap.set("n", "<C-w>h", "existing")
  dofile(source)
  assert(vim.fn.maparg("<C-w>h", "n") == "existing")
end
