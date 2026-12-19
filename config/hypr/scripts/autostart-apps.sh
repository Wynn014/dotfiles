#!/usr/bin/env bash
# Auto-launch core workspace apps on Hyprland session start
pgrep -f "wl-paste --type text --watch cliphist" >/dev/null || wl-paste --type text --watch cliphist store &
pgrep -f "wl-paste --type image --watch cliphist" >/dev/null || wl-paste --type image --watch cliphist store &
sleep 1.5
kitty &
sleep 0.4
nautilus --new-window &
sleep 0.4
grokbot &
# Workspace crash-restorer watchdog daemon (only relaunches apps if a saved layout exists AND watchdog is enabled)
"$HOME/.config/hypr/scripts/workspace-manager.py" autostart &

# Live network speed pill (bottom-right, single instance)

# Per-workspace automatic wallpaper switcher (Hyprland event socket, single instance)
"$HOME/.config/hypr/scripts/workspace-wallpaper.py" start >/dev/null 2>&1 &

# Smart idle dimmer: dims screen to 20% after 3 min idle, restores on activity (single instance)
"$HOME/.config/hypr/scripts/idle-dim.sh" start >/dev/null 2>&1 &
