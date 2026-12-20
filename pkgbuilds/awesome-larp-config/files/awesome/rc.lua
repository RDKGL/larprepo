-- Larp Linux — AwesomeWM Configuration (Dark Noir + Crisp White Border)
pcall(require, "luarocks.loader")

local gears = require("gears")
local awful = require("awful")
require("awful.autofocus")
local wibox = require("wibox")
local beautiful = require("beautiful")
local naughty = require("naughty")

-- Error handling
if awesome.startup_errors then
    naughty.notify({ preset = naughty.config.presets.critical, title = "AwesomeWM Startup Error", text = awesome.startup_errors })
end
do
    local in_error = false
    awesome.connect_signal("debug::error", function(err)
        if in_error then return end
        in_error = true
        naughty.notify({ preset = naughty.config.presets.critical, title = "AwesomeWM Error", text = tostring(err) })
        in_error = false
    end)
end

-- Dark Noir Theme
beautiful.init(gears.filesystem.get_themes_dir() .. "default/theme.lua")
beautiful.font          = "JetBrainsMono Nerd Font 9"
beautiful.bg_normal     = "#0a0a0c"
beautiful.bg_focus      = "#ffffff"
beautiful.bg_urgent     = "#e03c4a"
beautiful.bg_minimize   = "#141418"
beautiful.bg_systray    = "#0a0a0c"
beautiful.fg_normal     = "#a0a0ab"
beautiful.fg_focus      = "#0a0a0c"
beautiful.fg_urgent     = "#ffffff"
beautiful.fg_minimize   = "#6a6a75"
beautiful.useless_gap   = 6
beautiful.border_width  = 2
beautiful.border_normal = "#1e1e24"
beautiful.border_focus  = "#ffffff"
beautiful.border_marked = "#e03c4a"

-- Notifications styling
naughty.config.defaults.border_width = 2
naughty.config.defaults.border_color = "#ffffff"
naughty.config.defaults.bg = "#0a0a0c"
naughty.config.defaults.fg = "#ffffff"

local terminal = "kitty"
local modkey = "Mod4"
local home = os.getenv("HOME")
local scripts = home .. "/.config/larplinux/scripts"

awful.layout.layouts = {
    awful.layout.suit.tile,
    awful.layout.suit.tile.bottom,
    awful.layout.suit.max,
    awful.layout.suit.floating,
}

-- Top Dark Noir Wibar
local mytextclock = wibox.widget.textclock(" %H:%M  •  %d.%m.%Y ")

awful.screen.connect_for_each_screen(function(s)
    awful.tag({ "1", "2", "3", "4", "5", "6", "7", "8", "9" }, s, awful.layout.layouts[1])

    s.mytaglist = awful.widget.taglist {
        screen  = s,
        filter  = awful.widget.taglist.filter.all,
        buttons = gears.table.join(
            awful.button({}, 1, function(t) t:view_only() end)
        ),
    }

    s.mytasklist = awful.widget.tasklist {
        screen  = s,
        filter  = awful.widget.tasklist.filter.currenttags,
        buttons = gears.table.join(
            awful.button({}, 1, function(c) c:activate { context = "tasklist", action = "toggle_minimization" } end)
        ),
    }

    s.mywibox = awful.wibar({
        position = "top",
        screen = s,
        height = 28,
        bg = "#0a0a0c",
        fg = "#ffffff",
        border_width = 0,
    })

    s.mywibox:setup {
        layout = wibox.layout.align.horizontal,
        { layout = wibox.layout.fixed.horizontal, s.mytaglist },
        s.mytasklist,
        {
            layout = wibox.layout.fixed.horizontal,
            wibox.widget.systray(),
            mytextclock,
        },
    }
end)

-- Global Keybindings (matching i3-larp-config)
local globalkeys = gears.table.join(
    -- Terminal & App Launcher
    awful.key({ modkey }, "Return", function() awful.spawn(terminal) end),
    awful.key({ modkey }, "d", function() awful.spawn("rofi -show drun") end),

    -- Alt+Tab Window Switcher
    awful.key({ "Mod1" }, "Tab", function() awful.spawn(scripts .. "/alttab-x11.sh") end),

    -- Power Menu (Win+Shift+X)
    awful.key({ modkey, "Shift" }, "x", function() awful.spawn(scripts .. "/powermenu-x11.sh") end),

    -- Lock Screen (Win+L)
    awful.key({ modkey }, "l", function()
        awful.spawn.with_shell('WALL="$HOME/.config/larplinux/wallpaperi3.png"; [ -f "$WALL" ] || WALL="/usr/share/larplinux/wallpapers/wallpaperi3.png"; i3lock -f -t -i "$WALL"')
    end),

    -- Focus by direction
    awful.key({ modkey }, "Left",  function() awful.client.focus.bydirection("left") end),
    awful.key({ modkey }, "Down",  function() awful.client.focus.bydirection("down") end),
    awful.key({ modkey }, "Up",    function() awful.client.focus.bydirection("up") end),
    awful.key({ modkey }, "Right", function() awful.client.focus.bydirection("right") end),

    -- Move / Swap windows
    awful.key({ modkey, "Shift" }, "Left",  function() awful.client.swap.bydirection("left") end),
    awful.key({ modkey, "Shift" }, "Down",  function() awful.client.swap.bydirection("down") end),
    awful.key({ modkey, "Shift" }, "Up",    function() awful.client.swap.bydirection("up") end),
    awful.key({ modkey, "Shift" }, "Right", function() awful.client.swap.bydirection("right") end),

    -- Layout cycling & resize
    awful.key({ modkey }, "w", function() awful.layout.inc(1) end),
    awful.key({ modkey, "Mod1" }, "Right", function() awful.tag.incmwfact(0.05) end),
    awful.key({ modkey, "Mod1" }, "Left",  function() awful.tag.incmwfact(-0.05) end),

    -- Restart AwesomeWM
    awful.key({ modkey, "Shift" }, "r", awesome.restart),

    -- Screenshots (maim -> clipboard)
    awful.key({}, "Print", function() awful.spawn.with_shell("maim | xclip -selection clipboard -t image/png") end),
    awful.key({ modkey, "Shift" }, "s", function() awful.spawn.with_shell("maim -s | xclip -selection clipboard -t image/png") end),

    -- Volume & Brightness
    awful.key({}, "XF86AudioRaiseVolume", function() awful.spawn("pactl set-sink-volume @DEFAULT_SINK@ +10%") end),
    awful.key({}, "XF86AudioLowerVolume", function() awful.spawn("pactl set-sink-volume @DEFAULT_SINK@ -10%") end),
    awful.key({}, "XF86AudioMute",        function() awful.spawn("pactl set-sink-mute @DEFAULT_SINK@ toggle") end),
    awful.key({}, "XF86AudioMicMute",     function() awful.spawn("pactl set-source-mute @DEFAULT_SOURCE@ toggle") end),
    awful.key({}, "XF86MonBrightnessUp",  function() awful.spawn("brightnessctl set +5%") end),
    awful.key({}, "XF86MonBrightnessDown", function() awful.spawn("brightnessctl set 5%-") end)
)

-- Workspaces 1..9
for i = 1, 9 do
    globalkeys = gears.table.join(globalkeys,
        awful.key({ modkey }, "#" .. i + 9, function()
            local screen = awful.screen.focused()
            local tag = screen.tags[i]
            if tag then tag:view_only() end
        end),
        awful.key({ modkey, "Shift" }, "#" .. i + 9, function()
            if client.focus then
                local tag = client.focus.screen.tags[i]
                if tag then client.focus:move_to_tag(tag) end
            end
        end)
    )
end

local clientkeys = gears.table.join(
    awful.key({ modkey }, "q", function(c) c:kill() end),
    awful.key({ modkey }, "f", function(c) c.fullscreen = not c.fullscreen; c:raise() end),
    awful.key({ modkey, "Shift" }, "space", awful.client.floating.toggle)
)

local clientbuttons = gears.table.join(
    awful.button({}, 1, function(c) c:emit_signal("request::activate", "mouse_click", { raise = true }) end),
    awful.button({ modkey }, 1, function(c) c:emit_signal("request::activate", "mouse_click", { raise = true }); awful.mouse.client.move(c) end),
    awful.button({ modkey }, 3, function(c) c:emit_signal("request::activate", "mouse_click", { raise = true }); awful.mouse.client.resize(c) end)
)

root.keys(globalkeys)

awful.rules.rules = {
    {
        rule = {},
        properties = {
            border_width = beautiful.border_width,
            border_color = beautiful.border_normal,
            focus = awful.client.focus.filter,
            raise = true,
            keys = clientkeys,
            buttons = clientbuttons,
            screen = awful.screen.preferred,
            placement = awful.placement.no_overlap + awful.placement.no_offscreen,
        },
    },
}

client.connect_signal("manage", function(c)
    if awesome.startup and not c.size_hints.user_position and not c.size_hints.program_position then
        awful.placement.no_offscreen(c)
    end
end)
client.connect_signal("focus",   function(c) c.border_color = beautiful.border_focus end)
client.connect_signal("unfocus", function(c) c.border_color = beautiful.border_normal end)

-- Autostart (Dark Noir wallpaper, picom, nm-applet, polkit, xss-lock)
awful.spawn.with_shell([[
WALL="$HOME/.config/larplinux/wallpaperi3.png"
[ -f "$WALL" ] || WALL="/usr/share/larplinux/wallpapers/wallpaperi3.png"
feh --bg-fill "$WALL" &
pgrep -x picom >/dev/null || picom -b --config "$HOME/.config/picom/picom.conf" &
pgrep -x nm-applet >/dev/null || nm-applet &
pgrep -f polkit-gnome >/dev/null || /usr/lib/polkit-gnome/polkit-gnome-authentication-agent-1 &
pgrep -x xss-lock >/dev/null || xss-lock --transfer-sleep-lock -- i3lock -f -t -i "$WALL" &
]])
