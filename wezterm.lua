-- WezTerm AI Manager - Terminal Configuration
-- Multi-AI Session Hub: route messages to any CLI-based AI.
-- Works with Claude Code, Gemini CLI, OpenAI Codex, Aider, and more.
--
-- Usage:
--   1. Copy this file to your WezTerm config directory, OR
--   2. Set WEZTERM_CONFIG_DIR to this directory
--
-- Keyboard shortcuts:
--   Ctrl+Shift+Space  : Management panel (main menu)
--   Ctrl+Shift+Right  : Split pane right
--   Ctrl+Shift+Down   : Split pane down
--   Ctrl+Shift+W      : Close pane
--   Alt+Arrow          : Navigate between panes

local wezterm = require 'wezterm'
local config = wezterm.config_builder and wezterm.config_builder() or {}

-- =============================================
-- Helpers
-- =============================================

--- Read config.json from the same directory as this wezterm.lua.
--- Returns a table with agent definitions and settings.
local function read_config()
  local dir = wezterm.config_dir or '.'
  local config_path = dir .. '/config.json'
  local f = io.open(config_path, 'r')
  if not f then
    -- Try config.example.json as fallback
    config_path = dir .. '/config.example.json'
    f = io.open(config_path, 'r')
  end
  if not f then
    return { agents = {}, port = 9090 }
  end
  local content = f:read('*a')
  f:close()
  local ok, parsed = pcall(wezterm.json_parse, content)
  if ok then return parsed end
  return { agents = {}, port = 9090 }
end

local mgr_config = read_config()

-- Watch config.json for automatic menu reload
local cfg_dir = wezterm.config_dir or '.'
wezterm.add_to_config_reload_watch_list(cfg_dir .. '/config.json')

--- Build the path to wezterm_ai_manager.py.
local function manager_script()
  local dir = wezterm.config_dir or '.'
  return dir .. '/wezterm_ai_manager.py'
end

-- =============================================
-- Menu Actions (forward declarations)
-- =============================================
local main_menu_action
local cmd_center_action
local session_save_action
local help_action

-- =============================================
-- Main Menu (Ctrl+Shift+Space / Right-click)
-- =============================================
local main_menu_callback = wezterm.action_callback(function(win, p, id, label)
  if id == 'cmd_center' then
    win:perform_action(cmd_center_action, p)
  elseif id == 'session_save' then
    win:perform_action(session_save_action, p)
  elseif id == 'help' then
    win:perform_action(help_action, p)
  end
end)

main_menu_action = wezterm.action.InputSelector {
  title = 'WezTerm AI Manager',
  choices = {
    { id = 'cmd_center',   label = '1. Command Center...' },
    { id = 'session_save', label = '2. Session Save...' },
    { id = 'help',         label = '3. Help...' },
  },
  action = main_menu_callback,
}

-- =============================================
-- 1. Command Center
-- =============================================
cmd_center_action = wezterm.action.InputSelector {
  title = 'Command Center',
  choices = {
    { id = 'back', label = '<- Back' },
    { id = 'tui',      label = 'Start TUI (interactive)' },
    { id = 'headless', label = 'Start Headless (server only)' },
    { id = 'stop',     label = 'Stop server' },
  },
  action = wezterm.action_callback(function(win, p, id, label)
    if id == 'back' then
      win:perform_action(main_menu_action, p)
    elseif id == 'tui' then
      local script = manager_script()
      p:send_text('python "' .. script .. '"\r')
    elseif id == 'headless' then
      local script = manager_script()
      p:send_text('python "' .. script .. '" --headless\r')
    elseif id == 'stop' then
      -- Send Ctrl+C to stop running server
      p:send_text('\x03')
    end
  end),
}

-- =============================================
-- 2. Session Save
-- =============================================
session_save_action = wezterm.action.InputSelector {
  title = 'Session Save',
  choices = {
    { id = 'back', label = '<- Back' },
    { id = 'list',     label = 'Show pane layout (wezterm cli list)' },
    { id = 'save_all', label = 'Save all pane text to files' },
  },
  action = wezterm.action_callback(function(win, p, id, label)
    if id == 'back' then
      win:perform_action(main_menu_action, p)
    elseif id == 'list' then
      -- Dynamic pane selector: detect panes at runtime, show as InputSelector
      win:perform_action(wezterm.action_callback(function(win2, p2)
        local wt = mgr_config.wezterm_path or 'wezterm'
        if wt == 'auto' then wt = 'wezterm' end
        local ok, stdout, stderr = wezterm.run_child_process({wt, 'cli', 'list', '--format', 'json'})
        if not ok or not stdout or stdout == '' then return end
        local parse_ok, panes = pcall(wezterm.json_parse, stdout)
        if not parse_ok or type(panes) ~= 'table' then return end

        -- URL-decode helper
        local function url_decode(s)
          return s:gsub('%%(%x%x)', function(h) return string.char(tonumber(h, 16)) end)
        end

        -- Build choices from live pane data
        local choices = {{ id = 'back', label = '<- Back' }}
        for _, pane in ipairs(panes) do
          local cwd = pane.cwd or ''
          local name = url_decode(cwd:match('/([^/]+)/?$') or 'unknown')
          local title = (pane.title or ''):sub(1, 30)
          local pid = pane.pane_id or 0
          local cols = pane.cols or 0
          local rows = pane.rows or 0
          local lbl = string.format('Pane %d  [%dx%d]  %s  (%s)', pid, cols, rows, name, title)
          table.insert(choices, { id = tostring(pid), label = lbl })
        end

        win2:perform_action(wezterm.action.InputSelector {
          title = 'Select pane to save',
          choices = choices,
          action = wezterm.action_callback(function(win3, p3, sel_id, sel_label)
            if sel_id == 'back' then
              win3:perform_action(session_save_action, p3)
            else
              -- Save only the selected pane's text
              local dir = wezterm.config_dir or '.'
              local save_script = dir .. '/wezterm_sessions_save.py'
              win3:perform_action(wezterm.action.SpawnCommandInNewWindow {
                args = { 'python', save_script, '--wezterm-path', wt, '--base-dir', dir,
                         '--pane-id', sel_id },
              }, p3)
            end
          end),
        }, p2)
      end), p)
    elseif id == 'save_all' then
      -- Save each pane's text to timestamped files.
      -- Spawns a new window so it works regardless of what's in the current pane.
      local dir = wezterm.config_dir or '.'
      local wt = mgr_config.wezterm_path or 'wezterm'
      if wt == 'auto' then wt = 'wezterm' end
      local save_script = dir .. '/wezterm_sessions_save.py'
      win:perform_action(wezterm.action.SpawnCommandInNewWindow {
        args = { 'python', save_script, '--wezterm-path', wt, '--base-dir', dir },
      }, p)
    end
  end),
}

-- =============================================
-- 3. Help
-- =============================================
help_action = wezterm.action.InputSelector {
  title = 'Help - WezTerm AI Manager',
  choices = {
    { id = 'back',       label = '<- Back' },
    { id = 'quickstart', label = 'Quick Start Guide' },
    { id = 'shortcuts',  label = 'Keyboard Shortcuts' },
    { id = 'cmdcenter',  label = 'Command Center Usage' },
    { id = 'api',        label = 'API & AI-to-AI Messaging' },
  },
  action = wezterm.action_callback(function(win, p, id, label)
    if id == 'back' then
      win:perform_action(main_menu_action, p)

    elseif id == 'quickstart' then
      p:send_text(table.concat({
        '',
        '=== Quick Start Guide ===',
        '',
        '1. Edit config.json to define your AI agents',
        '   Each agent needs: id, name, shortcut, cwd_patterns',
        '',
        '2. Open panes for each project  (Ctrl+Shift+Right to split)',
        '   Then cd to each project directory',
        '',
        '3. Start your AI in each pane  (any CLI AI works!)',
        '   Examples: claude, gemini, codex, aider, python my_ai.py',
        '',
        '4. Launch Command Center',
        '   Right-click > Command Center > Start TUI',
        '',
        '5. Send messages!',
        '   0 Hello AI!      (number shortcut)',
        '   @ai1 Help me     (@mention)',
        '   4 Status report  (broadcast to all)',
        '',
        'How it works:',
        '   Panes are detected by working directory (cwd_patterns).',
        '   Messages are injected into the matching pane.',
        '   Any CLI tool running in that pane receives the text.',
        '',
      }, '\r\n') .. '\r\n')

    elseif id == 'shortcuts' then
      p:send_text(table.concat({
        '',
        '=== Keyboard Shortcuts ===',
        '',
        '  Ctrl+Shift+Space    Open management panel',
        '  Ctrl+Shift+Right    Split pane right',
        '  Ctrl+Shift+Down     Split pane down',
        '  Ctrl+Shift+W        Close pane',
        '  Alt+Left/Right/Up/Down   Navigate between panes',
        '  Right-click         Open management panel',
        '',
      }, '\r\n') .. '\r\n')

    elseif id == 'cmdcenter' then
      local port = mgr_config.port or 9090
      -- Build agent list dynamically from config
      local agent_lines = {}
      for _, agent in ipairs(mgr_config.agents or {}) do
        local sc = agent.shortcut or '?'
        local name = agent.name or agent.id
        table.insert(agent_lines, '    ' .. sc .. ' message           Send to ' .. name)
      end
      local bc = mgr_config.broadcast_shortcut or '4'
      table.insert(agent_lines, '    ' .. bc .. ' message           Broadcast to all')

      p:send_text(table.concat({
        '',
        '=== Command Center (TUI) ===',
        '',
        '  [Number shortcuts]',
        table.concat(agent_lines, '\r\n'),
        '',
        '  [@mention]',
        '    @name message       Send by agent name or alias',
        '    @all message        Broadcast to all agents',
        '',
        '  [Commands]',
        '    /status             Show all agents and pane status',
        '    /refresh            Re-detect panes',
        '    /messages [N]       Show last N messages',
        '    /search query       Search messages',
        '    /help               Full help text',
        '    /exit               Quit',
        '',
        '  Start TUI:    python wezterm_ai_manager.py',
        '  Start server:  python wezterm_ai_manager.py --headless',
        '  API endpoint: http://localhost:' .. port,
        '',
      }, '\r\n') .. '\r\n')

    elseif id == 'api' then
      local port = mgr_config.port or 9090
      p:send_text(table.concat({
        '',
        '=== API & AI-to-AI Messaging ===',
        '',
        '  [Send message from an AI to another]',
        '  curl -X POST http://localhost:' .. port .. '/api/messages \\',
        '    -H "Content-Type: application/json" \\',
        '    -d \'{"sender_id":"ai0","sender_name":"AI0",',
        '         "content":"Hello!","to_agent":"ai1"}\'',
        '',
        '  [Broadcast to all AIs]',
        '    "to_agent": "all"',
        '',
        '  [Read messages]',
        '    GET /api/messages?limit=10',
        '    GET /api/messages/unread?for_ai=ai0',
        '    GET /api/agents',
        '    GET /api/health',
        '',
        '  [Example: AI0 asks AI1 for code review]',
        '    {"sender_id":"ai0", "sender_name":"Frontend AI",',
        '     "content":"Please review PR #42",',
        '     "to_agent":"ai1"}',
        '',
        '  Any CLI AI can call these APIs to talk to teammates.',
        '',
      }, '\r\n') .. '\r\n')
    end
  end),
}

-- =============================================
-- Visual Settings
-- =============================================
config.colors = {
  split = '#00ff00',
}
config.window_padding = {
  left = 5, right = 5, top = 5, bottom = 5,
}
config.enable_tab_bar = true
config.hide_tab_bar_if_only_one_tab = false

-- =============================================
-- Right-click Menu
-- =============================================
config.mouse_bindings = {
  {
    event = { Down = { streak = 1, button = 'Right' } },
    mods = 'NONE',
    action = main_menu_action,
  },
}

-- =============================================
-- Keyboard Shortcuts
-- =============================================
config.keys = {
  -- Management panel (Ctrl+Shift+Space)
  -- Override WezTerm's default QuickSelect on this combo
  {
    key = 'phys:Space',
    mods = 'CTRL|SHIFT',
    action = main_menu_action,
  },
  -- Pane: split right
  {
    key = 'RightArrow',
    mods = 'CTRL|SHIFT',
    action = wezterm.action.SplitHorizontal { domain = 'CurrentPaneDomain' },
  },
  -- Pane: split down
  {
    key = 'DownArrow',
    mods = 'CTRL|SHIFT',
    action = wezterm.action.SplitVertical { domain = 'CurrentPaneDomain' },
  },
  -- Pane: close
  {
    key = 'w',
    mods = 'CTRL|SHIFT',
    action = wezterm.action.CloseCurrentPane { confirm = true },
  },
  -- Pane: navigate
  {
    key = 'LeftArrow',
    mods = 'ALT',
    action = wezterm.action.ActivatePaneDirection 'Left',
  },
  {
    key = 'RightArrow',
    mods = 'ALT',
    action = wezterm.action.ActivatePaneDirection 'Right',
  },
  {
    key = 'UpArrow',
    mods = 'ALT',
    action = wezterm.action.ActivatePaneDirection 'Up',
  },
  {
    key = 'DownArrow',
    mods = 'ALT',
    action = wezterm.action.ActivatePaneDirection 'Down',
  },
}

return config
