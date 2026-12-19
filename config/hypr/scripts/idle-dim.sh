#!/usr/bin/env bash
# Smart Idle Dimmer helper. Usage: idle-dim.sh {dim [--force]|restore|status|start|stop}
# dim:     save current brightness, smoothly fade to 20% (never darker), unless media is
#          playing or the active window is fullscreen (skipped unless --force).
# restore: smoothly fade back to the exact saved brightness (only if we dimmed).
set -u
STATE="$HOME/.local/state/idle-dim"
SAVED="$STATE/saved_brightness"
FLAG="$STATE/dimmed"
LOG="$STATE/idle-dim.log"
WATCH="$HOME/.local/bin/idle-dim-watch"
DIM_PCT=20
mkdir -p "$STATE"

log() { printf '[%s] %s\n' "$(date '+%F %T')" "$*" >> "$LOG"; }

cur()  { brightnessctl -q g; }
maxb() { brightnessctl -q m; }

# Smooth fade from current raw value to target raw value in small steps.
fade_to() {
    local from to steps i v
    from=$(cur); to=$1; steps=15
    [ "$from" -eq "$to" ] && return 0
    for ((i = 1; i <= steps; i++)); do
        v=$(( from + (to - from) * i / steps ))
        [ "$v" -lt 1 ] && v=1
        brightnessctl -q set "$v" >/dev/null
        sleep 0.03
    done
    brightnessctl -q set "$to" >/dev/null
}

is_playing() {
    playerctl -a status 2>/dev/null | grep -qx 'Playing'
}

is_fullscreen() {
    hyprctl activewindow -j 2>/dev/null | python3 -c '
import json, sys
try:
    d = json.load(sys.stdin)
except Exception:
    sys.exit(1)
fs = max(int(d.get("fullscreen", 0) or 0), int(d.get("fullscreenClient", 0) or 0))
sys.exit(0 if fs >= 2 else 1)
'
}

do_dim() {
    local force=${2:-}
    exec 9>"$STATE/action.lock"; flock 9
    if [ -f "$FLAG" ]; then log "dim: already dimmed"; return 0; fi
    if [ "$force" != "--force" ]; then
        if is_playing; then log "dim: skipped (media playing)"; return 0; fi
        if is_fullscreen; then log "dim: skipped (active window fullscreen)"; return 0; fi
    fi
    local c m target
    c=$(cur); m=$(maxb)
    target=$(( m * DIM_PCT / 100 ))
    [ "$target" -lt 1 ] && target=1
    if [ "$c" -le "$target" ]; then log "dim: skipped (brightness $c already <= $target)"; return 0; fi
    echo "$c" > "$SAVED"
    brightnessctl -q -s >/dev/null 2>&1 || true
    touch "$FLAG"
    fade_to "$target"
    log "dim: $c -> $(cur) (saved $c)"
}

do_restore() {
    exec 9>"$STATE/action.lock"; flock 9
    [ -f "$FLAG" ] || return 0
    local s c
    s=$(cat "$SAVED" 2>/dev/null || echo "")
    c=$(cur)
    rm -f "$FLAG"
    if ! [[ "$s" =~ ^[0-9]+$ ]]; then log "restore: no saved value"; return 0; fi
    fade_to "$s"
    log "restore: $c -> $(cur) (target $s)"
}

case "${1:-status}" in
    dim)     do_dim "${2:-}" ;;
    restore) do_restore ;;
    start)
        if [ -f "$STATE/watch.pid" ] && kill -0 "$(cat "$STATE/watch.pid")" 2>/dev/null; then
            echo "idle-dim-watch already running (pid $(cat "$STATE/watch.pid"))"; exit 0
        fi
        setsid -f "$WATCH" "${2:-180000}" >>"$LOG" 2>&1 < /dev/null
        sleep 0.3; echo "started idle-dim-watch (pid $(cat "$STATE/watch.pid" 2>/dev/null))" ;;
    stop)
        if [ -f "$STATE/watch.pid" ]; then kill "$(cat "$STATE/watch.pid")" 2>/dev/null; fi
        sleep 1; do_restore; echo stopped ;;
    status)
        echo "brightness: $(cur) / $(maxb)"
        if [ -f "$FLAG" ]; then echo "state: dimmed (saved $(cat "$SAVED"))"; else echo "state: normal"; fi
        if [ -f "$STATE/watch.pid" ] && kill -0 "$(cat "$STATE/watch.pid")" 2>/dev/null; then
            echo "watcher: running (pid $(cat "$STATE/watch.pid"))"; else echo "watcher: not running"; fi ;;
    *) echo "usage: $0 {dim [--force]|restore|status|start|stop}" >&2; exit 2 ;;
esac
