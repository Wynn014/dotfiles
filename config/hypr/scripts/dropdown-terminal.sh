#!/usr/bin/env bash
# Quake-style dropdown terminal (Super + grave)
# kitty --class kitty-dropdown lives on special:dropdown; the key toggles that special workspace.
# The shell session stays alive while hidden and follows you across workspaces.

CLASS="kitty-dropdown"
SPECIAL="dropdown"

exec 9>"${XDG_RUNTIME_DIR:-/tmp}/dropdown-terminal.lock"
flock -n 9 || exit 0

running() {
    hyprctl -j clients | jq -e --arg c "$CLASS" 'any(.[]; .class == $c)' >/dev/null 2>&1
}

visible() {
    hyprctl -j monitors | jq -e --arg s "special:$SPECIAL" 'any(.[]; .specialWorkspace.name == $s)' >/dev/null 2>&1
}

toggle() {
    hyprctl dispatch "hl.dsp.workspace.toggle_special(\"$SPECIAL\")" >/dev/null
}

focus_dropdown() {
    # Give keyboard focus to the dropdown once it is visible
    for _ in $(seq 1 20); do
        visible && break
        sleep 0.05
    done
    hyprctl dispatch "hl.dsp.focus({ window = \"class:^($CLASS)$\" })" >/dev/null
}

if running; then
    toggle
    visible && focus_dropdown
else
    kitty --class "$CLASS" --title "Dropdown Terminal" >/dev/null 2>&1 9>&- &
    for _ in $(seq 1 50); do
        running && break
        sleep 0.1
    done
    running || exit 1
    visible || toggle
    focus_dropdown
fi
