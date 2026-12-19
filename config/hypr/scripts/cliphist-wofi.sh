#!/usr/bin/env bash
choice=$(cliphist list | wofi --dmenu --prompt "Clipboard history..." --width 600 --height 400)
if [ -n "$choice" ]; then
  printf "%s" "$choice" | cliphist decode | wl-copy
fi
