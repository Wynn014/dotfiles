#!/usr/bin/env bash
# Screen recording for Hyprland with Caelestia-styled toasts
#   Super + Page_Up   -> screen-record-toggle.sh start
#   Super + Page_Down -> screen-record-toggle.sh stop
#   (no argument)     -> toggle
#
# Recorder: grim (wlr-screencopy, no prompts) piping PPM frames into ffmpeg
# (libx264 + AAC desktop audio from the default sink monitor).
# gpu-screen-recorder is installed but unusable unattended here: monitor capture
# needs gsr-kms-server with CAP_SYS_ADMIN (root/polkit), and portal mode pops a
# "Select what to share" dialog each time. wf-recorder / wl-screenrec are not
# installed and there is no passwordless sudo.

set -u
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:$PATH"

STATE_DIR="$HOME/.local/state/screen-record"
OUT_DIR="$HOME/Videos/Recordings"
PID_FILE="$STATE_DIR/recorder.pid"
FF_PID_FILE="$STATE_DIR/ffmpeg.pid"
OUT_FILE="$STATE_DIR/current_output"
LOG_FILE="$STATE_DIR/recorder.log"
FIFO="$STATE_DIR/frames.fifo"
FPS=30

mkdir -p "$STATE_DIR"

toast() { # kind title body
  if ! timeout 5 caelestia shell toaster "$1" "$2" "$3" videocam >/dev/null 2>&1; then
    notify-send -a "Screen Recorder" "$2" "$3" 2>/dev/null || true
  fi
}

recorder_pid() { # prints pid if our recorder worker is alive
  local pid
  [ -f "$PID_FILE" ] || return 1
  pid=$(cat "$PID_FILE" 2>/dev/null) || return 1
  [[ "$pid" =~ ^[0-9]+$ ]] || return 1
  kill -0 "$pid" 2>/dev/null || return 1
  tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null | grep -q 'screen-record-toggle.sh _worker' || return 1
  echo "$pid"
}

focused_monitor() {
  hyprctl monitors -j 2>/dev/null | jq -r '[.[] | select(.focused) | .name][0] // empty'
}

# ---------------------------------------------------------------- worker ----
if [ "${1:-}" = "_worker" ]; then
  OUT="$2"; MON="${3:-}"
  STOP=0
  GRIM_PID=""
  trap 'STOP=1' INT TERM

  AUDIO_IN=()
  AUDIO_MAP=(-map 0:v)
  SINK=$(timeout 3 pactl get-default-sink 2>/dev/null || true)
  if [ -n "$SINK" ] && pactl list short sources 2>/dev/null | awk '{print $2}' | grep -qx "$SINK.monitor"; then
    AUDIO_IN=(-f pulse -i "$SINK.monitor")
    AUDIO_MAP=(-map 0:v -map 1:a -c:a aac -b:a 160k)
  fi
  MON_ARGS=()
  [ -n "$MON" ] && MON_ARGS=(-o "$MON")

  rm -f "$FIFO"; mkfifo "$FIFO"
  ffmpeg -hide_banner -loglevel warning -nostdin -y \
    -use_wallclock_as_timestamps 1 -f image2pipe -framerate "$FPS" -c:v ppm -i "$FIFO" \
    "${AUDIO_IN[@]}" "${AUDIO_MAP[@]}" \
    -vf "fps=$FPS,scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p" \
    -c:v libx264 -preset veryfast -crf 23 -shortest \
    -movflags +faststart "$OUT" >>"$LOG_FILE" 2>&1 &
  FFMPEG_PID=$!
  echo "$FFMPEG_PID" > "$FF_PID_FILE"

  exec 3>"$FIFO"   # blocks until ffmpeg opens the fifo for reading

  INTERVAL_NS=$(( 1000000000 / FPS ))
  FRAMES=0
  while [ "$STOP" -eq 0 ]; do
    kill -0 "$FFMPEG_PID" 2>/dev/null || break
    t0=$(date +%s%N)
    grim -c -t ppm "${MON_ARGS[@]}" - >&3 2>>"$LOG_FILE" &
    GRIM_PID=$!
    wait "$GRIM_PID" 2>/dev/null
    GRIM_PID=""
    FRAMES=$((FRAMES + 1))
    t1=$(date +%s%N)
    left=$(( INTERVAL_NS - (t1 - t0) ))
    if [ "$left" -gt 1000000 ] && [ "$STOP" -eq 0 ]; then
      sleep "$(printf '0.%09d' "$left")" &
      wait $! 2>/dev/null
    fi
  done

  [ -n "$GRIM_PID" ] && kill "$GRIM_PID" 2>/dev/null
  exec 3>&-   # EOF on video -> ffmpeg (-shortest) finishes and writes the moov atom
  for _ in $(seq 1 50); do kill -0 "$FFMPEG_PID" 2>/dev/null || break; sleep 0.1; done
  if kill -0 "$FFMPEG_PID" 2>/dev/null; then
    kill -INT "$FFMPEG_PID" 2>/dev/null
    for _ in $(seq 1 80); do kill -0 "$FFMPEG_PID" 2>/dev/null || break; sleep 0.1; done
  fi
  wait "$FFMPEG_PID" 2>/dev/null
  echo "worker: captured $FRAMES frames" >> "$LOG_FILE"
  rm -f "$FIFO" "$FF_PID_FILE"
  exit 0
fi

# ------------------------------------------------------------- commands ----
do_start() {
  if recorder_pid >/dev/null; then
    toast info "Screen recording" "Already recording"
    return 0
  fi
  # stale state: worker gone but ffmpeg somehow left over
  if [ -f "$FF_PID_FILE" ]; then
    fp=$(cat "$FF_PID_FILE" 2>/dev/null)
    if [[ "$fp" =~ ^[0-9]+$ ]] && tr '\0' ' ' < "/proc/$fp/cmdline" 2>/dev/null | grep -q "$FIFO"; then
      kill -INT "$fp" 2>/dev/null
    fi
    rm -f "$FF_PID_FILE"
  fi
  rm -f "$PID_FILE"
  for c in grim ffmpeg; do
    command -v "$c" >/dev/null || { toast error "Screen recording" "$c is not installed"; return 1; }
  done
  mkdir -p "$OUT_DIR"
  OUT="$OUT_DIR/recording-$(date +%Y-%m-%d_%H-%M-%S).mp4"
  MON=$(focused_monitor)
  : > "$LOG_FILE"
  setsid "$0" _worker "$OUT" "$MON" >>"$LOG_FILE" 2>&1 < /dev/null 9>&- &
  WPID=$!
  echo "$WPID" > "$PID_FILE"
  echo "$OUT" > "$OUT_FILE"
  sleep 1.2
  if ! recorder_pid >/dev/null || [ ! -e "$OUT" ]; then
    rm -f "$PID_FILE"
    toast error "Screen recording" "Failed to start (see $LOG_FILE)"
    return 1
  fi
  toast success "Recording started" "$(basename "$OUT")"
}

do_stop() {
  if ! pid=$(recorder_pid); then
    rm -f "$PID_FILE"
    toast info "Screen recording" "Not recording"
    return 0
  fi
  OUT=$(cat "$OUT_FILE" 2>/dev/null)
  kill -TERM "$pid" 2>/dev/null   # graceful stop (worker ignores SIGINT: started async via setsid); worker finalizes the MP4
  for _ in $(seq 1 150); do kill -0 "$pid" 2>/dev/null || break; sleep 0.1; done
  if kill -0 "$pid" 2>/dev/null; then
    toast warn "Screen recording" "Still finalizing $(basename "$OUT"), try again in a moment"
    return 1
  fi
  rm -f "$PID_FILE"
  if [ -s "$OUT" ] && ffprobe -v error -select_streams v:0 -show_entries stream=codec_name -of csv=p=0 "$OUT" >/dev/null 2>&1; then
    SIZE=$(du -h "$OUT" | cut -f1)
    DUR=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$OUT" 2>/dev/null | awk '{printf "%d:%02d", $1/60, $1%60}')
    printf '%s' "$OUT" | wl-copy 9>&- 2>/dev/null || true
    toast success "Recording saved" "$(basename "$OUT") · $SIZE${DUR:+ · $DUR} (path copied)"
  else
    toast error "Screen recording" "Recording failed: no playable video saved (see $LOG_FILE)"
    return 1
  fi
}

exec 9>"$STATE_DIR/lock"
flock -w 25 9 || { toast warn "Screen recording" "Busy, try again"; exit 1; }

case "${1:-toggle}" in
  start)  do_start ;;
  stop)   do_stop ;;
  toggle) if recorder_pid >/dev/null; then do_stop; else do_start; fi ;;
  status) if recorder_pid >/dev/null; then echo "recording: $(cat "$OUT_FILE")"; else echo "not recording"; fi ;;
  *) echo "usage: $0 start|stop|toggle|status" >&2; exit 2 ;;
esac
