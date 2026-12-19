#!/usr/bin/env python3
"""Per-workspace automatic wallpaper switcher for Hyprland + Caelestia.

Listens on Hyprland's IPC event socket (.socket2.sock) for workspace changes and
points Caelestia's wallpaper state (~/.local/state/caelestia/wallpaper/path.txt,
which Caelestia Shell watches) at the wallpaper assigned to that workspace.

Backend: writes Caelestia's wallpaper state directly instead of calling
"caelestia wallpaper -f", because that command also regenerates the whole
dynamic colour scheme (recolouring the bar, borders, terminals...) on every
switch. Direct state writes change only the image. Set "update_colors": true
in the config to use "caelestia wallpaper -f" instead.

CLI: start | stop | restart | status | apply <ws> | daemon | list
"""
import hashlib
import json
import os
import re
import selectors
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

HOME = Path.home()
CONFIG = HOME / ".config/hypr/workspace-wallpapers.json"
STATE_DIR = HOME / ".local/state/workspace-wallpaper"
PID_FILE = STATE_DIR / "daemon.pid"
LOG_FILE = STATE_DIR / "daemon.log"
CAEL_WP_DIR = Path(os.environ.get("XDG_STATE_HOME", HOME / ".local/state")) / "caelestia/wallpaper"
CAEL_PATH_TXT = CAEL_WP_DIR / "path.txt"
CAEL_LINK = CAEL_WP_DIR / "current"
CAEL_THUMB = CAEL_WP_DIR / "thumbnail.jpg"
CAEL_CACHE = Path(os.environ.get("XDG_CACHE_HOME", HOME / ".cache")) / "caelestia/wallpapers"
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".gif", ".bmp"}
DEBOUNCE = 0.15
LOG_MAX = 512 * 1024


def log(msg: str) -> None:
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > LOG_MAX:
            LOG_FILE.replace(LOG_FILE.with_suffix(".log.1"))
        with LOG_FILE.open("a") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def expand(p: str) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(str(p))))


def list_wallpapers(directory: Path) -> list[Path]:
    try:
        return sorted(
            (p for p in directory.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS),
            key=lambda p: p.name.lower(),
        )
    except OSError:
        return []


def current_wallpaper() -> str:
    try:
        return CAEL_PATH_TXT.read_text().strip()
    except OSError:
        try:
            return str(CAEL_LINK.resolve())
        except OSError:
            return ""


def default_config() -> dict:
    wdir = HOME / "Pictures/Wallpapers"
    walls = list_wallpapers(wdir)
    cur = current_wallpaper()
    cur_p = Path(cur) if cur else None
    # Order for fallback cycling: current (Workspace 1) wallpaper first, then the rest.
    ordered = []
    if cur_p and cur_p.is_file():
        ordered.append(cur_p)
    ordered += [w for w in walls if w.resolve() != (cur_p.resolve() if cur_p and cur_p.exists() else None)]
    mapping = {}
    for i, w in enumerate(ordered, start=1):
        mapping[str(i)] = str(w)
    return {
        "_comment": "Per-workspace wallpapers. Keys are workspace ids; values are image paths. "
                    "Unmapped workspaces cycle through 'fallback_order' deterministically: "
                    "fallback_order[(ws - 1) % len]. Set update_colors true to also regenerate "
                    "Caelestia's colour scheme on each switch.",
        "wallpaper_dir": str(wdir),
        "update_colors": False,
        "workspaces": mapping,
        "fallback_order": [str(w) for w in ordered],
    }


def load_config() -> dict:
    if not CONFIG.exists():
        cfg = default_config()
        CONFIG.parent.mkdir(parents=True, exist_ok=True)
        CONFIG.write_text(json.dumps(cfg, indent=2) + "\n")
        log(f"created default config {CONFIG}")
        return cfg
    try:
        return json.loads(CONFIG.read_text())
    except (OSError, json.JSONDecodeError) as e:
        log(f"config error ({e}); using defaults in memory")
        return default_config()


def wallpaper_for(ws: int, cfg: dict) -> Path | None:
    mapping = cfg.get("workspaces", {}) or {}
    val = mapping.get(str(ws))
    if val:
        p = expand(val)
        if p.is_file():
            return p
        log(f"mapped wallpaper for ws {ws} missing: {p}")
    order = [expand(x) for x in (cfg.get("fallback_order") or [])]
    order = [p for p in order if p.is_file()]
    if not order:
        wdir = expand(cfg.get("wallpaper_dir") or (HOME / "Pictures/Wallpapers"))
        order = list_wallpapers(wdir)
        cur = current_wallpaper()
        if cur and Path(cur).is_file():
            cp = Path(cur).resolve()
            order = [Path(cur)] + [p for p in order if p.resolve() != cp]
    if not order:
        return None
    idx = ws - 1 if ws >= 1 else abs(ws)
    return order[idx % len(order)]


def set_wallpaper_state(target: Path) -> None:
    """Point Caelestia's watched wallpaper state at target without touching colours."""
    target = target.resolve()
    CAEL_WP_DIR.mkdir(parents=True, exist_ok=True)
    # Thumbnail link (used by the Caelestia wallpaper picker); best effort.
    try:
        h = hashlib.sha256(target.read_bytes()).hexdigest()
        thumb = CAEL_CACHE / h / "thumbnail.jpg"
        if not thumb.exists():
            thumb.parent.mkdir(parents=True, exist_ok=True)
            from PIL import Image  # optional
            with Image.open(target) as img:
                img = img.convert("RGB")
                img.thumbnail((128, 128), Image.Resampling.NEAREST)
                img.save(thumb, "JPEG")
        if thumb.exists():
            tmp = CAEL_THUMB.with_name(".thumbnail.jpg.wsw")
            tmp.unlink(missing_ok=True)
            tmp.symlink_to(thumb)
            os.replace(tmp, CAEL_THUMB)
    except Exception as e:  # noqa: BLE001
        log(f"thumbnail update skipped: {e}")
    tmp = CAEL_LINK.with_name(".current.wsw")
    tmp.unlink(missing_ok=True)
    tmp.symlink_to(target)
    os.replace(tmp, CAEL_LINK)
    # path.txt is written in place (same inode) so Caelestia's FileView watcher keeps working.
    with open(CAEL_PATH_TXT, "r+" if CAEL_PATH_TXT.exists() else "w") as f:
        f.seek(0)
        f.write(str(target))
        f.truncate()
        f.flush()


def apply(ws: int, reason: str = "apply") -> bool:
    cfg = load_config()
    target = wallpaper_for(ws, cfg)
    if target is None:
        log(f"ws {ws}: no wallpapers available; nothing to do")
        return False
    cur = current_wallpaper()
    try:
        same = cur and Path(cur).resolve() == target.resolve()
    except OSError:
        same = False
    if same:
        log(f"ws {ws}: already showing {target.name} ({reason}); skip")
        return False
    t0 = time.monotonic()
    if cfg.get("update_colors"):
        subprocess.run(["caelestia", "wallpaper", "-f", str(target)], check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
    else:
        set_wallpaper_state(target)
    log(f"ws {ws}: {Path(cur).name if cur else '?'} -> {target.name} ({reason}, "
        f"{(time.monotonic() - t0) * 1000:.0f} ms)")
    return True


def active_workspace() -> int | None:
    try:
        out = subprocess.check_output(["hyprctl", "-j", "activeworkspace"], text=True, timeout=5)
        return int(json.loads(out)["id"])
    except Exception as e:  # noqa: BLE001
        log(f"could not read active workspace: {e}")
        return None


def socket_path() -> Path:
    rt = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    base = Path(rt) / "hypr"
    if not sig or not (base / sig / ".socket2.sock").exists():
        cands = sorted(base.glob("*/.socket2.sock"), key=lambda p: p.stat().st_mtime, reverse=True)
        if cands:
            return cands[0]
    return base / (sig or "") / ".socket2.sock"


def read_pid() -> int | None:
    try:
        pid = int(PID_FILE.read_text().strip())
    except (OSError, ValueError):
        return None
    try:
        cmd = Path(f"/proc/{pid}/cmdline").read_bytes().decode(errors="ignore")
    except OSError:
        return None
    return pid if "workspace-wallpaper.py" in cmd else None


RUNNING = True


def _stop(signum, frame):  # noqa: ARG001
    global RUNNING
    RUNNING = False


def daemon() -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    other = read_pid()
    if other and other != os.getpid():
        log(f"another instance already running (pid {other}); exiting")
        return
    PID_FILE.write_text(str(os.getpid()))
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    log(f"daemon started (pid {os.getpid()})")
    load_config()

    pending_ws: int | None = None
    pending_at = 0.0
    ws = active_workspace()
    if ws is not None and ws > 0:
        apply(ws, "startup")

    sel = selectors.DefaultSelector()
    sock = None
    buf = b""
    last_connect_try = 0.0
    try:
        while RUNNING:
            if sock is None and time.monotonic() - last_connect_try > 2:
                last_connect_try = time.monotonic()
                try:
                    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    sock.connect(str(socket_path()))
                    sock.setblocking(False)
                    sel.register(sock, selectors.EVENT_READ)
                    buf = b""
                    log(f"connected to Hyprland event socket {socket_path()}")
                except OSError as e:
                    if sock:
                        sock.close()
                    sock = None
                    log(f"event socket not available yet: {e}")
            timeout = 1.0
            if pending_ws is not None:
                timeout = max(0.0, min(timeout, pending_at + DEBOUNCE - time.monotonic()))
            events = sel.select(timeout) if sock is not None else []
            if sock is None:
                time.sleep(0.5)
            for key, _ in events:
                try:
                    data = sock.recv(65536)
                except BlockingIOError:
                    continue
                if not data:
                    sel.unregister(sock)
                    sock.close()
                    sock = None
                    log("event socket closed; will reconnect")
                    break
                buf += data
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    line = line.decode(errors="ignore")
                    if line.startswith("workspacev2>>"):
                        wid = line[len("workspacev2>>"):].split(",", 1)[0]
                    elif line.startswith("workspace>>"):
                        continue  # handled via workspacev2 (carries the numeric id)
                    else:
                        continue
                    try:
                        wid_i = int(wid)
                    except ValueError:
                        continue
                    if wid_i <= 0:
                        continue  # special workspaces keep the current wallpaper
                    pending_ws = wid_i
                    pending_at = time.monotonic()
            if pending_ws is not None and time.monotonic() - pending_at >= DEBOUNCE:
                ws_to_apply, pending_ws = pending_ws, None
                try:
                    apply(ws_to_apply, "event")
                except Exception as e:  # noqa: BLE001
                    log(f"apply failed for ws {ws_to_apply}: {e}")
    finally:
        log("daemon stopping")
        try:
            if read_pid() == os.getpid():
                PID_FILE.unlink(missing_ok=True)
        except OSError:
            pass
        if sock:
            sock.close()


def cmd_start() -> None:
    pid = read_pid()
    if pid:
        print(f"already running (pid {pid})")
        return
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    if not env.get("HYPRLAND_INSTANCE_SIGNATURE"):
        sp = socket_path()
        if sp.parent.name:
            env["HYPRLAND_INSTANCE_SIGNATURE"] = sp.parent.name
    with open(LOG_FILE, "a") as lf:
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "daemon"],
                         stdin=subprocess.DEVNULL, stdout=lf, stderr=lf,
                         start_new_session=True, env=env)
    for _ in range(30):
        time.sleep(0.1)
        pid = read_pid()
        if pid:
            print(f"started (pid {pid})")
            return
    print("start requested; pid not confirmed yet (see log)")


def cmd_stop() -> None:
    pid = read_pid()
    if not pid:
        print("not running")
        PID_FILE.unlink(missing_ok=True)
        return
    os.kill(pid, signal.SIGTERM)
    for _ in range(30):
        time.sleep(0.1)
        if read_pid() is None:
            print(f"stopped (pid {pid})")
            return
    print(f"stop signal sent to pid {pid}")


def cmd_status() -> None:
    pid = read_pid()
    print(f"daemon: {'running (pid ' + str(pid) + ')' if pid else 'not running'}")
    print(f"active workspace: {active_workspace()}")
    print(f"current wallpaper: {current_wallpaper()}")
    cfg = load_config()
    print(f"config: {CONFIG}")
    for k in sorted((cfg.get("workspaces") or {}), key=lambda x: (len(x), x)):
        print(f"  ws {k}: {cfg['workspaces'][k]}")
    print(f"update_colors: {bool(cfg.get('update_colors'))}")


def main() -> None:
    args = sys.argv[1:]
    cmd = args[0] if args else "status"
    if cmd == "start":
        cmd_start()
    elif cmd == "stop":
        cmd_stop()
    elif cmd == "restart":
        cmd_stop()
        cmd_start()
    elif cmd == "daemon":
        daemon()
    elif cmd == "status":
        cmd_status()
    elif cmd == "apply" and len(args) > 1:
        try:
            ws = int(args[1])
        except ValueError:
            print("usage: apply <workspace-id>")
            sys.exit(2)
        changed = apply(ws, "cli")
        print(("applied " if changed else "no change for ") + f"ws {ws}: {current_wallpaper()}")
    elif cmd == "list":
        for p in list_wallpapers(HOME / "Pictures/Wallpapers"):
            print(p)
    else:
        print(__doc__)
        sys.exit(1)


if __name__ == "__main__":
    main()

