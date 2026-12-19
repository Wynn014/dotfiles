#!/usr/bin/env python3
"""Smart workspace switcher & crash-restorer for Hyprland.
Usage: workspace-manager.py menu | save | status | check [--dry-run] [WS|all]
       workspace-manager.py restore [WS|all] | watchdog-toggle | daemon | autostart
Layout: ~/.config/hypr/workspace-layout.json
Watchdog only relaunches apps when a saved layout exists AND the watchdog is enabled.
"""
import json, os, re, shlex, subprocess, sys, time, glob

HOME = os.path.expanduser("~")
LAYOUT = os.path.join(HOME, ".config/hypr/workspace-layout.json")
STATE_DIR = os.path.join(os.environ.get("XDG_STATE_HOME", HOME + "/.local/state"), "workspace-manager")
LOG = os.path.join(STATE_DIR, "watchdog.log")
PIDF = os.path.join(STATE_DIR, "daemon.pid")
INTERVAL = 15
GRACE = 30          # seconds an app must be missing before relaunch (avoids relaunch during restarts)
MAX_TRIES = 3       # give up on an app that keeps disappearing (e.g. user keeps closing it)
DESKTOP_DIRS = [os.path.join(HOME, ".local/share/applications"), "/usr/share/applications",
                "/usr/local/share/applications", "/var/lib/flatpak/exports/share/applications",
                os.path.join(HOME, ".local/share/flatpak/exports/share/applications")]
KNOWN = {  # class (lowercase) -> launch command
    "kitty": "kitty", "spotify": "flatpak run com.spotify.Client",
    "google-chrome": "google-chrome-stable", "org.gnome.nautilus": "nautilus --new-window",
    "grok-bot": "grokbot", "discord": "discord", "code": "code",
}
IGNORE_CLASSES = set()

os.makedirs(STATE_DIR, exist_ok=True)

def log(msg):
    with open(LOG, "a") as f:
        f.write(time.strftime("%F %T ") + msg + "\n")

def run(cmd, timeout=10):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except Exception as e:
        log(f"run {cmd} failed: {e}")
        return None

def notify(title, body):
    run(["notify-send", "-a", "Workspace Manager", title, body])

def clients():
    r = run(["hyprctl", "-j", "clients"])
    try:
        return json.loads(r.stdout)
    except Exception:
        return None

def load_layout():
    try:
        with open(LAYOUT) as f:
            d = json.load(f)
        return d if isinstance(d, dict) and isinstance(d.get("workspaces"), dict) else None
    except Exception:
        return None

def save_layout_file(d):
    tmp = LAYOUT + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f, indent=2)
    os.replace(tmp, LAYOUT)

# ---------- launch command discovery ----------
_desktop_cache = None
def desktop_index():
    global _desktop_cache
    if _desktop_cache is not None:
        return _desktop_cache
    idx = {}
    for d in DESKTOP_DIRS:
        for p in glob.glob(os.path.join(d, "*.desktop")):
            try:
                txt = open(p, errors="ignore").read()
            except Exception:
                continue
            ex = re.search(r"^Exec=(.+)$", txt, re.M)
            if not ex:
                continue
            cmd = re.sub(r"\s*%[fFuUdDnNickvm]", "", ex.group(1)).strip()
            keys = {os.path.basename(p)[:-8].lower()}
            for k in ("StartupWMClass",):
                m = re.search(rf"^{k}=(.+)$", txt, re.M)
                if m:
                    keys.add(m.group(1).strip().lower())
            for k in keys:
                idx.setdefault(k, cmd)
    _desktop_cache = idx
    return idx

def proc_cmd(pid):
    try:
        raw = open(f"/proc/{pid}/cmdline", "rb").read().split(b"\0")
        args = [a.decode(errors="ignore") for a in raw if a]
        if not args:
            return None
        exe = os.path.basename(args[0])
        if exe.startswith(("python", "bash", "sh", "node", "electron")) and len(args) > 1:
            return None  # ambiguous interpreter launch; fall through to desktop file
        return " ".join(shlex.quote(a) for a in [exe] + args[1:] if not a.startswith("--type="))
    except Exception:
        return None

def launch_command(cls, pid):
    k = cls.lower()
    if k in KNOWN:
        return KNOWN[k]
    idx = desktop_index()
    if k in idx:
        return idx[k]
    for dk, cmd in idx.items():
        if dk.endswith("." + k) or dk == k.replace(" ", "-"):
            return cmd
    return proc_cmd(pid) or cls

# ---------- operations ----------
def save_current():
    cl = clients()
    if cl is None:
        notify("Workspace Manager", "Could not read windows from Hyprland.")
        return None
    old = load_layout() or {}
    wss = {}
    for c in cl:
        ws = str(c.get("workspace", {}).get("name", ""))
        cls = c.get("class") or c.get("initialClass") or ""
        if not cls or not ws or ws.startswith("special:") or cls in IGNORE_CLASSES or not c.get("mapped", True):
            continue
        entry = wss.setdefault(ws, {})
        if cls not in entry:
            entry[cls] = {"class": cls, "command": launch_command(cls, c.get("pid")), "count": 0,
                          "title": c.get("title", "")[:60]}
        entry[cls]["count"] += 1
    d = {"version": 1, "saved_at": time.strftime("%F %T"),
         "watchdog_enabled": bool(old.get("watchdog_enabled", False)),
         "workspaces": {ws: list(v.values()) for ws, v in sorted(wss.items())}}
    save_layout_file(d)
    n = sum(len(v) for v in d["workspaces"].values())
    notify("Layout saved", f"{n} app group(s) across {len(d['workspaces'])} workspace(s).")
    return d

def missing_apps(which="all"):
    """Return list of (workspace, app, missing_count)."""
    d = load_layout()
    cl = clients()
    if not d or cl is None:
        return []
    live = {}
    for c in cl:
        live[(c.get("class") or "").lower()] = live.get((c.get("class") or "").lower(), 0) + 1
        ic = (c.get("initialClass") or "").lower()
        if ic and ic != (c.get("class") or "").lower():
            live[ic] = live.get(ic, 0) + 1
    out = []
    for ws, apps in d["workspaces"].items():
        if which not in ("all", ws):
            continue
        for app in apps:
            have = live.get(app["class"].lower(), 0)
            if have < app.get("count", 1):
                out.append((ws, app, app.get("count", 1) - have))
    return out

def launch(ws, app):
    cmd = app["command"]
    r = run(["hyprctl", "dispatch",
             'hl.dsp.exec_cmd(%s, { workspace = "%s silent" })' % (json.dumps(cmd), ws)])
    log(f"relaunched {app['class']} on ws {ws}: {cmd} -> {r.stdout.strip() if r else 'error'}")

def restore(which="all", dry=False):
    d = load_layout()
    if not d:
        msg = "No saved layout yet. Use 'Save current workspace layout' first."
        if not dry:
            notify("Workspace Manager", msg)
        return msg
    miss = missing_apps(which)
    lines = [f"ws {ws}: {app['class']} x{n} -> {app['command']}" for ws, app, n in miss]
    if not dry:
        for ws, app, n in miss:
            for _ in range(n):
                launch(ws, app)
        notify("Restore complete", "\n".join(lines) if lines else "Nothing missing.")
    return ("DRY-RUN " if dry else "") + ("missing:\n  " + "\n  ".join(lines) if lines else "nothing missing; all saved apps are running")

def watchdog_enabled():
    d = load_layout()
    return bool(d and d.get("watchdog_enabled"))

def daemon_pid():
    try:
        pid = int(open(PIDF).read().strip())
        if b"workspace-manager.py" in open(f"/proc/{pid}/cmdline", "rb").read():
            return pid
    except Exception:
        pass
    return None

def start_daemon():
    if daemon_pid():
        return
    subprocess.Popen([sys.executable, os.path.abspath(__file__), "daemon"], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

def daemon():
    if daemon_pid() and daemon_pid() != os.getpid():
        return
    with open(PIDF, "w") as f:
        f.write(str(os.getpid()))
    log("daemon started")
    missing_since, tries = {}, {}
    while True:
        try:
            if watchdog_enabled():
                now = time.time()
                cur = {}
                for ws, app, n in missing_apps("all"):
                    key = (ws, app["class"])
                    cur[key] = (app, n)
                    missing_since.setdefault(key, now)
                    if now - missing_since[key] >= GRACE and tries.get(key, 0) < MAX_TRIES:
                        for _ in range(n):
                            launch(ws, app)
                        tries[key] = tries.get(key, 0) + 1
                        missing_since[key] = now
                for key in list(missing_since):
                    if key not in cur:   # app is back
                        missing_since.pop(key, None)
                        tries.pop(key, None)
            else:
                missing_since.clear(); tries.clear()
        except Exception as e:
            log(f"daemon error: {e}")
        time.sleep(INTERVAL)

def toggle_watchdog():
    d = load_layout()
    if not d:
        notify("Workspace Manager", "Save a layout first, then enable the watchdog.")
        return
    d["watchdog_enabled"] = not d.get("watchdog_enabled", False)
    save_layout_file(d)
    start_daemon()
    notify("Auto-restore watchdog", "Enabled" if d["watchdog_enabled"] else "Paused")

def status_text():
    d = load_layout()
    if not d:
        return "No saved layout"
    n = sum(len(v) for v in d["workspaces"].values())
    return (f"Saved {d.get('saved_at')}: {n} app group(s) on ws {', '.join(d['workspaces'])} | "
            f"watchdog {'ON' if d.get('watchdog_enabled') else 'off'} | daemon {'running' if daemon_pid() else 'stopped'}")

def wofi(prompt, lines):
    r = subprocess.run(["wofi", "--dmenu", "--prompt", prompt, "-i"], input="\n".join(lines),
                       capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""

def menu():
    d = load_layout()
    wd = "on" if d and d.get("watchdog_enabled") else "off"
    opts = ["Save current workspace layout", "Jump to saved workspace / app",
            "Restore missing apps (choose workspace)", "Restore missing apps (all workspaces)",
            f"Toggle auto-restore watchdog (currently {wd})", "Check missing apps (dry run)", "Status"]
    c = wofi("Workspaces", opts)
    if c == opts[0]:
        save_current()
    elif c == opts[1]:
        if not d:
            notify("Workspace Manager", "No saved layout yet."); return
        items = []
        live = clients() or []
        for ws, apps in d["workspaces"].items():
            items.append(f"Workspace {ws}")
            for a in apps:
                items.append(f"  {a['class']}  (ws {ws})")
        pick = wofi("Jump to", items)
        if not pick:
            return
        m = re.search(r"\(ws (.+)\)$", pick) or re.match(r"Workspace (.+)$", pick)
        ws = m.group(1)
        run(["hyprctl", "dispatch", f'hl.dsp.focus({{ workspace = "{ws}" }})'])
        if pick.startswith("  "):
            cls = pick.strip().split("  (ws ")[0]
            for w in live:
                if w.get("class") == cls:
                    run(["hyprctl", "dispatch", f'hl.dsp.focus({{ window = "address:{w["address"]}" }})'])
                    break
    elif c == opts[2]:
        if not d:
            notify("Workspace Manager", "No saved layout yet."); return
        pick = wofi("Restore workspace", list(d["workspaces"]))
        if pick:
            restore(pick)
    elif c == opts[3]:
        restore("all")
    elif c == opts[4]:
        toggle_watchdog()
    elif c == opts[5]:
        notify("Dry-run restore check", restore("all", dry=True))
    elif c == opts[6]:
        notify("Workspace Manager", status_text()); print(status_text())

def main():
    a = sys.argv[1:] or ["menu"]
    cmd = a[0]
    rest = [x for x in a[1:] if x != "--dry-run"]
    which = rest[0] if rest else "all"
    if cmd == "menu": menu()
    elif cmd == "save":
        d = save_current(); print(json.dumps(d, indent=2))
    elif cmd == "status": print(status_text())
    elif cmd in ("check", "restore"): print(restore(which, dry=(cmd == "check" or "--dry-run" in a)))
    elif cmd == "watchdog-toggle": toggle_watchdog()
    elif cmd == "daemon": daemon()
    elif cmd == "autostart": start_daemon()
    else:
        print(__doc__); return 2
    return 0

if __name__ == "__main__":
    sys.exit(main())

