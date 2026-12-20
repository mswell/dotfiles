local prefix = "ctrl+a>"
rex.bind(prefix .. "ctrl+a", "pane.send_key", { key = "ctrl+a" })
rex.bind(prefix .. "r", "client.config.reload")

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
