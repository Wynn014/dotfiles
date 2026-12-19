#!/usr/bin/env bash
set -euo pipefail

current="$(caelestia shell wallpaper get 2>/dev/null || true)"
mapfile -t files < <(find "$HOME/Pictures/Wallpapers" -maxdepth 1 -type f \( -iname "*.jpg" -o -iname "*.jpeg" -o -iname "*.png" -o -iname "*.webp" \) | sort)

[ "${#files[@]}" -gt 0 ] || exit 0

candidates=()
for f in "${files[@]}"; do
  [ "$f" != "$current" ] && candidates+=("$f")
done
[ "${#candidates[@]}" -eq 0 ] && candidates=("${files[@]}")

pick="${candidates[RANDOM % ${#candidates[@]}]}"
caelestia shell wallpaper set "$pick"
