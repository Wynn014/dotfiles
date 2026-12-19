#!/usr/bin/env bash
# Builds the Smart Idle Dimmer watcher (idle-dim-watch) into ~/.local/bin.
# Needs: gcc, wayland, wayland-protocols, wayland-scanner
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p "$HOME/.local/bin"
if [ ! -f ext-idle-notify-v1-protocol.c ] && [ -f /usr/share/wayland-protocols/staging/ext-idle-notify/ext-idle-notify-v1.xml ]; then
  XML=/usr/share/wayland-protocols/staging/ext-idle-notify/ext-idle-notify-v1.xml
  wayland-scanner client-header "$XML" ext-idle-notify-v1-client-protocol.h
  wayland-scanner private-code  "$XML" ext-idle-notify-v1-protocol.c
fi
gcc -O2 -Wall -o "$HOME/.local/bin/idle-dim-watch" idle-dim-watch.c ext-idle-notify-v1-protocol.c -lwayland-client
echo "Built $HOME/.local/bin/idle-dim-watch"
