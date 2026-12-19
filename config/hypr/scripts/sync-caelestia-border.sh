#!/usr/bin/env bash
set -euo pipefail
SCHEME_FILE="$HOME/.local/state/caelestia/scheme.json"
[ -f "$SCHEME_FILE" ] || exit 0

HYPR_SIG="$(ls -1 "/run/user/$(id -u)/hypr/" 2>/dev/null | head -n 1 || true)"
[ -n "$HYPR_SIG" ] || exit 0
export HYPRLAND_INSTANCE_SIGNATURE="$HYPR_SIG"

read -r PRIMARY TERTIARY INACTIVE < <(python3 -c '
import json, sys
d = json.load(open(sys.argv[1]))
c = d.get("colours", {})
print(c.get("primary", "accbd8"), c.get("tertiary", "cfc1e0"), c.get("outlineVariant", "42484a"))
' "$SCHEME_FILE")

hyprctl keyword general:col.active_border "rgba(${PRIMARY}ee) rgba(${TERTIARY}ee) 45deg" >/dev/null
hyprctl keyword general:col.inactive_border "rgba(${INACTIVE}aa)" >/dev/null
