#!/usr/bin/env python3
"""Pomodoro focus timer for Hyprland (Lua config) + Caelestia.
Usage: pomodoro.py menu | start [MIN|SEC] | break [MIN] | status | stop | daemon
       pomodoro.py test        (2-second focus block, checks dim + restore)
"""
import json, os, re, subprocess, sys, time, signal, shutil

HOME = os.path.expanduser("~")
STATE_DIR = os.path.join(os.environ.get("XDG_STATE_HOME", HOME + "/.local/state"), "pomodoro")
STATE = os.path.join(STATE_DIR, "state.json")
SAVED = os.path.join(STATE_DIR, "saved.json")      # pre-focus settings to restore
LOG = os.path.join(STATE_DIR, "pomodoro.log")
HIDE_WS = "special:pomo-hidden"
DISTRACT = re.compile(r"(discord|vesktop|tiktok|steam|minecraft|prismlauncher|lunar)", re.I)
FOCUS_BRIGHTNESS_FACTOR = 0.80   # dim screen to 80% of current during focus

os.makedirs(STATE_DIR, exist_ok=True)

def log(msg):
    with open(LOG, "a") as f:
        f.write(time.strftime("%F %T ") + msg + "\n")

def run(cmd, **kw):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10, **kw)
    except Exception as e:
        log(f"run {cmd} failed: {e}")
        return None

def notify(title, body, urgency="normal"):
    if shutil.which("notify-send"):
        run(["notify-send", "-a", "Pomodoro", "-u", urgency, title, body])

def toast(kind, title, body):
    # Caelestia toaster (falls back to notify-send)
    r = run(["caelestia", "shell", "toaster", kind, title, body, "timer"])
    if r is None or r.returncode != 0:
        notify(title, body)

def hypr_json(what):
    r = run(["hyprctl", "-j", what])
    try:
        return json.loads(r.stdout)
    except Exception:
        return []

def get_opt(name):
    r = run(["hyprctl", "getoption", name])
    out = r.stdout if r else ""
    m = re.search(r"^(bool|int|float):\s*(\S+)", out, re.M)
    if not m:
        return None
    return m.group(2) == "true" if m.group(1) == "bool" else float(m.group(2))

def set_dim(enabled, strength):
    run(["hyprctl", "eval",
         "hl.config({ decoration = { dim_inactive = %s, dim_strength = %.3f } })"
         % ("true" if enabled else "false", float(strength))])

def get_brightness():
    if not shutil.which("brightnessctl"):
        return None
    r = run(["brightnessctl", "-m"])
    try:
        return int(r.stdout.strip().split(",")[2])
    except Exception:
        return None

def set_brightness(raw):
    if raw is not None and shutil.which("brightnessctl"):
        run(["brightnessctl", "-q", "set", str(int(raw))])

def get_dnd():
    r = run(["caelestia", "shell", "notifs", "isDndEnabled"])
    if r and r.returncode == 0:
        return r.stdout.strip().lower() == "true"
    return None

def set_dnd(on):
    run(["caelestia", "shell", "notifs", "enableDnd" if on else "disableDnd"])

def read_json(p, default=None):
    try:
        with open(p) as f:
            return json.load(f)
    except Exception:
        return default

def write_json(p, data):
    tmp = p + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, p)

def pid_alive(pid):
    try:
        os.kill(pid, 0)
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return b"pomodoro.py" in f.read()
    except Exception:
        return False

def active_state():
    st = read_json(STATE)
    if st and pid_alive(st.get("pid", -1)):
        return st
    return None

# ---------- focus environment ----------
def enter_focus():
    saved = {
        "dim_inactive": get_opt("decoration:dim_inactive"),
        "dim_strength": get_opt("decoration:dim_strength"),
        "brightness": get_brightness(),
        "dnd": get_dnd(),
        "hidden": [],
    }
    write_json(SAVED, saved)
    set_dim(True, 0.35)
    if saved["brightness"]:
        set_brightness(max(1, int(saved["brightness"] * FOCUS_BRIGHTNESS_FACTOR)))
    if saved["dnd"] is False:
        set_dnd(True)
    log(f"enter_focus saved={saved}")

def hide_distractions(saved):
    moved = 0
    for c in hypr_json("clients"):
        cls = (c.get("class") or "") + " " + (c.get("initialClass") or "")
        ws = c.get("workspace", {}).get("name", "")
        if DISTRACT.search(cls) and not ws.startswith("special:pomo-hidden"):
            addr = c["address"]
            run(["hyprctl", "dispatch",
                 f'hl.dsp.window.move({{ workspace = "{HIDE_WS}", window = "address:{addr}", follow = false }})'])
            saved["hidden"].append({"address": addr, "workspace": ws, "class": c.get("class")})
            moved += 1
            log(f"hid {c.get('class')} ({addr}) from ws {ws}")
    if moved:
        write_json(SAVED, saved)
        toast("warn", "Pomodoro focus", f"Moved {moved} distracting app(s) aside. They come back after the block.")
    return moved

def leave_focus():
    saved = read_json(SAVED)
    if not saved:
        return
    set_dim(bool(saved.get("dim_inactive")), saved.get("dim_strength") if saved.get("dim_strength") is not None else 0.5)
    set_brightness(saved.get("brightness"))
    if saved.get("dnd") is False:
        set_dnd(False)
    live = {c["address"] for c in hypr_json("clients")}
    for h in saved.get("hidden", []):
        if h["address"] in live:
            run(["hyprctl", "dispatch",
                 f'hl.dsp.window.move({{ workspace = "{h["workspace"]}", window = "address:{h["address"]}", follow = false }})'])
    log(f"leave_focus restored={saved}")
    try:
        os.remove(SAVED)
    except OSError:
        pass


# ---------- countdown overlay ----------
OVERLAY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pomodoro-overlay.py")
OVERLAY_PID = os.path.join(STATE_DIR, "overlay.pid")

def overlay_pids():
    pids = []
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            with open(f"/proc/{d}/cmdline", "rb") as f:
                cl = f.read().split(b"\0")
            if any(c.endswith(b"pomodoro-overlay.py") for c in cl):
                pids.append(int(d))
        except Exception:
            pass
    return pids

def start_overlay():
    kill_overlay()
    if not os.path.exists(OVERLAY):
        return
    try:
        p = subprocess.Popen([sys.executable, OVERLAY], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=open(os.path.join(STATE_DIR, "overlay.err"), "w"),
                             start_new_session=True)
        with open(OVERLAY_PID, "w") as f:
            f.write(str(p.pid))
    except Exception as e:
        log(f"overlay start failed: {e}")

def kill_overlay():
    for pid in overlay_pids():
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    for _ in range(20):
        if not overlay_pids():
            break
        time.sleep(0.05)
    for pid in overlay_pids():
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    try:
        os.remove(OVERLAY_PID)
    except OSError:
        pass

# ---------- daemon ----------
def daemon(mode, seconds):
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
    end = time.time() + seconds
    write_json(STATE, {"pid": os.getpid(), "mode": mode, "end": end, "seconds": seconds})
    start_overlay()
    finished = False
    try:
        if mode == "focus":
            enter_focus()
        while time.time() < end:
            if mode == "focus":
                saved = read_json(SAVED)
                if saved is not None:
                    hide_distractions(saved)
            time.sleep(min(2, max(0.1, end - time.time())))
        finished = True
    finally:
        if mode == "focus":
            leave_focus()
        st = read_json(STATE)
        if st and st.get("pid") == os.getpid():
            try:
                os.remove(STATE)
            except OSError:
                pass
        kill_overlay()
    if finished:
        if mode == "focus":
            toast("success", "Focus block done", "Break time! Normal settings restored.")
        else:
            toast("info", "Break over", "Ready for the next focus block?")

def stop(quiet=False):
    st = active_state()
    if st:
        try:
            os.kill(st["pid"], signal.SIGTERM)
        except OSError:
            pass
        for _ in range(30):
            if not pid_alive(st["pid"]):
                break
            time.sleep(0.1)
    if os.path.exists(SAVED):   # daemon died uncleanly
        leave_focus()
    if os.path.exists(STATE) and not active_state():
        os.remove(STATE)
    kill_overlay()
    if not quiet:
        notify("Pomodoro", "Stopped. Normal settings restored." if st else "No timer running.")

def start(mode, seconds):
    stop(quiet=True)
    subprocess.Popen([sys.executable, os.path.abspath(__file__), "daemon", mode, str(seconds)],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    time.sleep(0.6)
    label = "Focus" if mode == "focus" else "Break"
    notify(f"{label} started", f"{fmt_dur(seconds)}" + (" - distractions blocked, DND on" if mode == "focus" else ""))

def fmt_dur(s):
    s = int(round(s))
    return f"{s // 60} min" if s >= 60 and s % 60 == 0 else (f"{s // 60}m {s % 60}s" if s >= 60 else f"{s}s")

def status_text():
    st = active_state()
    if not st:
        return "Pomodoro: idle"
    left = max(0, int(st["end"] - time.time()))
    return f"Pomodoro: {st['mode']} - {left // 60:02d}:{left % 60:02d} left"

def parse_duration(s, default_minutes):
    s = (s or "").strip().lower()
    if not s:
        return default_minutes * 60
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(s|sec|secs|m|min|mins)?", s)
    if not m:
        return None
    v = float(m.group(1))
    return v if (m.group(2) or "").startswith("s") else v * 60

def wofi(prompt, lines):
    r = subprocess.run(["wofi", "--dmenu", "--prompt", prompt, "-i"], input="\n".join(lines),
                       capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""

def menu():
    opts = ["Start Focus (25 min)", "Start Focus (50 min)", "Start Focus (custom)",
            "Start Break (5 min)", "Status", "Stop"]
    choice = wofi("Pomodoro", [status_text()] + opts)
    if choice not in opts:
        return
    if choice == "Start Focus (25 min)":
        start("focus", 25 * 60)
    elif choice == "Start Focus (50 min)":
        start("focus", 50 * 60)
    elif choice == "Start Focus (custom)":
        v = wofi("Minutes (or e.g. 90s)", [])
        secs = parse_duration(v, 25) if v else None
        if secs:
            start("focus", secs)
    elif choice == "Start Break (5 min)":
        start("break", 5 * 60)
    elif choice == "Status":
        notify("Pomodoro status", status_text())
        print(status_text())
    elif choice == "Stop":
        stop()

def snapshot():
    return {"dim_inactive": get_opt("decoration:dim_inactive"), "dim_strength": get_opt("decoration:dim_strength"),
            "brightness": get_brightness(), "dnd": get_dnd()}

def test():
    stop(quiet=True)
    before = snapshot()
    subprocess.Popen([sys.executable, os.path.abspath(__file__), "daemon", "focus", "2"],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    time.sleep(1.0)
    during = snapshot()
    time.sleep(3.0)
    after = snapshot()
    print("before:", before)
    print("during:", during)
    print("after: ", after)
    ok_dim = during["dim_inactive"] is True and abs((during["dim_strength"] or 0) - 0.35) < 0.01
    ok_restore = all(before[k] == after[k] for k in before)
    print("dim activated during focus:", ok_dim)
    print("restored to original state:", ok_restore)
    print("TEST", "PASS" if ok_dim and ok_restore else "FAIL")
    return 0 if ok_dim and ok_restore else 1

def main():
    a = sys.argv[1:] or ["menu"]
    cmd = a[0]
    if cmd == "menu":
        menu()
    elif cmd == "start":
        secs = parse_duration(a[1] if len(a) > 1 else "", 25)
        if not secs:
            print("bad duration"); return 2
        start("focus", secs)
    elif cmd == "break":
        start("break", parse_duration(a[1] if len(a) > 1 else "", 5) or 300)
    elif cmd == "daemon":
        daemon(a[1], float(a[2]))
    elif cmd == "status":
        print(status_text())
    elif cmd == "stop":
        stop()
    elif cmd == "test":
        return test()
    else:
        print(__doc__); return 2
    return 0

if __name__ == "__main__":
    sys.exit(main())

