#!/usr/bin/env bash
# Power profile cycler: power-saver -> balanced -> performance -> power-saver
# Backend: power-profiles-daemon (powerprofilesctl) if reachable, otherwise TLP
# (tlp power-saver|balanced|performance), which is what actually manages power on
# this laptop (power-profiles-daemon is masked).
# Usage: power-profile-cycle.sh [cycle|status]

STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/power-profile-cycle"
mkdir -p "$STATE_DIR"
LOG="$STATE_DIR/last.log"
exec 9>"$STATE_DIR/lock"
flock -w 5 9 || exit 1

toast() { # kind title body
  if ! timeout 5 caelestia shell toaster "$1" "$2" "$3" bolt >/dev/null 2>&1; then
    notify-send -a "Power Profile" "$2" "$3" 2>/dev/null || true
  fi
  printf '%s [%s] %s: %s\n' "$(date '+%F %T')" "$1" "$2" "$3" >>"$LOG"
}

label() {
  case "$1" in
    power-saver) echo "Power Saver" ;;
    balanced)    echo "Balanced" ;;
    performance) echo "Performance" ;;
    *)           echo "$1" ;;
  esac
}

# ---- backend detection -------------------------------------------------
BACKEND=""
if command -v powerprofilesctl >/dev/null && powerprofilesctl get >/dev/null 2>&1; then
  BACKEND="ppd"
elif command -v tlp >/dev/null && command -v tlp-stat >/dev/null; then
  BACKEND="tlp"
fi

get_current() {
  case "$BACKEND" in
    ppd) powerprofilesctl get 2>/dev/null | tr -d '[:space:]' ;;
    tlp) tlp-stat -s 2>/dev/null | awk -F= '/TLP profile/ {gsub(/ /,"",$2); split($2,a,"/"); print a[1]}' ;;
  esac
}

available() {
  local found=""
  case "$BACKEND" in
    ppd) found="$(powerprofilesctl list 2>/dev/null | sed -n 's/^[ *]*\([a-z-]*\):$/\1/p')" ;;
    tlp) found="$(printf "power-saver\nbalanced\nperformance\n")" ;;
  esac
  local p
  for p in power-saver balanced performance; do
    grep -qx "$p" <<<"$found" && echo "$p"
  done
}

set_profile() { # profile -> prints error text on failure
  local p="$1" out rc
  case "$BACKEND" in
    ppd)
      out="$(powerprofilesctl set "$p" 2>&1)"; rc=$?
      (( rc == 0 )) && return 0
      echo "$out"; return 1 ;;
    tlp)
      out="$(tlp "$p" 2>&1)"; rc=$?
      if (( rc != 0 )) && grep -qi "root privilege" <<<"$out" && sudo -n true 2>/dev/null; then
        out="$(sudo -n tlp "$p" 2>&1)"; rc=$?
      fi
      (( rc == 0 )) && return 0
      echo "$out"; return 1 ;;
  esac
  echo "no backend"; return 1
}

if [[ -z "$BACKEND" ]]; then
  toast error "Power Profile" "No power manager found (power-profiles-daemon / TLP)."
  exit 1
fi

mapfile -t PROFILES < <(available)
CUR="$(get_current)"

if [[ "${1:-cycle}" == "status" ]]; then
  echo "backend=$BACKEND current=$CUR available=${PROFILES[*]}"
  exit 0
fi

if (( ${#PROFILES[@]} < 2 )); then
  toast warn "Power Profile" "Only one profile available (${PROFILES[*]:-none}); nothing to cycle."
  exit 0
fi

# next profile in order; if current is unknown, start at the first
NEXT="${PROFILES[0]}"
for i in "${!PROFILES[@]}"; do
  if [[ "${PROFILES[$i]}" == "$CUR" ]]; then
    NEXT="${PROFILES[$(( (i + 1) % ${#PROFILES[@]} ))]}"
    break
  fi
done

if ERR="$(set_profile "$NEXT")"; then
  sleep 0.3
  NOW="$(get_current)"
  if [[ "$NOW" == "$NEXT" ]]; then
    toast info "Power Profile" "$(label "$NEXT")"
  else
    toast warn "Power Profile" "Requested $(label "$NEXT"), but current is $(label "$NOW")."
  fi
  echo "$(label "$CUR") -> $(label "$NOW")"
else
  if grep -qi "root privilege\|password\|authenticat\|not authorized" <<<"$ERR"; then
    toast error "Power Profile" "Can't switch to $(label "$NEXT"): needs root (no passwordless sudo)."
  else
    toast error "Power Profile" "Failed to switch to $(label "$NEXT"): ${ERR:0:120}"
  fi
  echo "failed: $ERR" >&2
  exit 1
fi
