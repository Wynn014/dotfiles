#!/usr/bin/env python3
"""Quick SSH / Home-Lab / Tailscale launcher for Hyprland (wofi dmenu).

Sources, in menu order:
  1. Live Tailscale peers   (tailscale status --json, graceful if stopped/absent)
  2. SSH hosts              (~/.ssh/config, wildcards skipped)
  3. Bookmarks              (~/.config/hypr/homelab-bookmarks.json, editable)
  4. Quick actions          (edit bookmarks, copy Tailscale IP, quick SSH)

Usage:
  homelab-launcher.py            open the wofi menu
  homelab-launcher.py --list     print the menu entries and exit (no wofi)
  homelab-launcher.py --dry-run  same as --list, plus the action each entry would run
"""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HOME = Path.home()
BOOKMARKS = HOME / ".config/hypr/homelab-bookmarks.json"
SSH_CONFIG = HOME / ".ssh/config"
LOG = HOME / ".cache/homelab-launcher.log"

DEFAULT_BOOKMARKS = [
    {"name": "NAS Web UI", "target": "http://192.168.1.100", "type": "url",
     "note": "home LAN only"},
    {"name": "NAS SSH", "target": "192.168.1.100", "type": "ssh", "note": "home LAN only"},
    {"name": "Router", "target": "http://192.168.1.1", "type": "url"},
    {"name": "GitHub: dotfiles", "target": "https://github.com/your-username/dotfiles", "type": "url"},
]

WOFI = ["wofi", "--dmenu", "--insensitive", "--prompt", "Lab / SSH", "--width", "620", "--height", "440"]


def log(msg):
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG, "a") as f:
            f.write(str(msg).rstrip() + "\n")
    except Exception:
        pass


def notify(title, body=""):
    if shutil.which("notify-send"):
        subprocess.Popen(["notify-send", "-a", "Home-Lab Launcher", title, body],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def spawn(argv):
    subprocess.Popen(argv, start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ---------------------------------------------------------------- tailscale
def tailscale_info():
    """Return (state, self_ip, peers). Never raises."""
    if not shutil.which("tailscale"):
        return "not-installed", None, []
    try:
        p = subprocess.run(["tailscale", "status", "--json"], capture_output=True,
                           text=True, timeout=5)
        data = json.loads(p.stdout or "{}")
    except Exception as e:
        log(f"tailscale status failed: {e}")
        return "unavailable", None, []
    state = data.get("BackendState") or "Unknown"
    self_ips = data.get("TailscaleIPs") or (data.get("Self") or {}).get("TailscaleIPs") or []
    self_ip = next((ip for ip in self_ips if ":" not in ip), self_ips[0] if self_ips else None)
    peers = []
    for peer in (data.get("Peer") or {}).values():
        ips = peer.get("TailscaleIPs") or []
        ip4 = next((ip for ip in ips if ":" not in ip), ips[0] if ips else "")
        name = peer.get("HostName") or (peer.get("DNSName") or "").split(".")[0] or ip4
        dns = (peer.get("DNSName") or "").rstrip(".")
        online = bool(peer.get("Online")) and state == "Running"
        peers.append({"name": name, "dns": dns, "ip": ip4, "online": online, "os": peer.get("OS", "")})
    peers.sort(key=lambda x: (not x["online"], x["name"].lower()))
    return state, self_ip, peers


# ---------------------------------------------------------------- ssh config
def ssh_config_hosts(path=SSH_CONFIG, seen=None):
    hosts = []
    seen = seen if seen is not None else set()
    try:
        path = Path(path).expanduser()
        if path in seen or not path.is_file():
            return hosts
        seen.add(path)
        lines = path.read_text(errors="replace").splitlines()
    except Exception as e:
        log(f"ssh config read failed: {e}")
        return hosts
    current = []
    meta = {}
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"(?i)^\s*([a-z]+)\s*(?:=|\s)\s*(.*)$", line)
        if not m:
            continue
        key, val = m.group(1).lower(), m.group(2).strip()
        if key == "include":
            for inc in val.split():
                inc_path = Path(os.path.expanduser(inc))
                if not inc_path.is_absolute():
                    inc_path = HOME / ".ssh" / inc
                for g in sorted(inc_path.parent.glob(inc_path.name)):
                    hosts.extend(ssh_config_hosts(g, seen))
            continue
        if key == "host":
            current = []
            for h in val.split():
                h = h.strip('"')
                if any(c in h for c in "*?!"):
                    continue
                current.append(h)
                meta.setdefault(h, {})
            continue
        if key == "match":
            current = []
            continue
        for h in current:
            if key in ("hostname", "user") and key not in meta[h]:
                meta[h][key] = val
    for h, info in meta.items():
        hosts.append({"alias": h, "hostname": info.get("hostname", ""), "user": info.get("user", "")})
    # de-dup, keep order
    out, done = [], set()
    for h in hosts:
        if h["alias"] not in done:
            done.add(h["alias"])
            out.append(h)
    return out


# ---------------------------------------------------------------- bookmarks
def ensure_bookmarks():
    if not BOOKMARKS.exists():
        try:
            BOOKMARKS.parent.mkdir(parents=True, exist_ok=True)
            tmp = BOOKMARKS.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(DEFAULT_BOOKMARKS, indent=2) + "\n")
            os.replace(tmp, BOOKMARKS)
        except Exception as e:
            log(f"could not create bookmarks: {e}")


def load_bookmarks():
    ensure_bookmarks()
    try:
        data = json.loads(BOOKMARKS.read_text())
        if isinstance(data, dict):
            data = data.get("bookmarks", [])
        out = []
        for b in data:
            if isinstance(b, dict) and b.get("target"):
                out.append({"name": str(b.get("name") or b["target"]),
                            "target": str(b["target"]),
                            "type": str(b.get("type") or ("url" if "://" in str(b["target"]) else "ssh")).lower(),
                            "user": b.get("user")})
        return out, None
    except Exception as e:
        return [], f"bookmarks JSON error: {e}"


# ---------------------------------------------------------------- actions
def open_ssh(target):
    target = target.strip()
    if not target or target.startswith("-") or re.search(r"\s", target):
        notify("Invalid SSH target", target)
        return
    # keep the window open after disconnect so errors stay readable
    spawn(["kitty", "--title", f"ssh {target}", "sh", "-c",
           'ssh "$@"; rc=$?; if [ $rc -ne 0 ]; then printf "\\n[ssh exited with %s - press Enter to close] " "$rc"; read -r _; fi',
           "sh", target])


def open_url(url):
    url = url.strip()
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url):
        url = "http://" + url
    browser = "google-chrome-stable" if shutil.which("google-chrome-stable") else "xdg-open"
    spawn([browser, url])


def edit_bookmarks():
    ensure_bookmarks()
    editor = next((e for e in ("micro", "nano", "nvim", "vim") if shutil.which(e)), None)
    if editor:
        spawn(["kitty", "--title", "Home-Lab bookmarks", editor, str(BOOKMARKS)])
    else:
        spawn(["xdg-open", str(BOOKMARKS)])


def copy_tailscale_ip(self_ip, state):
    if not self_ip:
        notify("No Tailscale IP found", "Tailscale is not installed or not logged in.")
        return
    if shutil.which("wl-copy"):
        subprocess.run(["wl-copy"], input=self_ip, text=True)
        extra = "" if state == "Running" else f" (Tailscale is {state.lower()})"
        notify("Tailscale IP copied", self_ip + extra)
    else:
        notify("wl-copy not found", self_ip)


def wofi_prompt(prompt):
    try:
        p = subprocess.run(["wofi", "--dmenu", "--prompt", prompt, "--width", "520", "--height", "120"],
                           input="", capture_output=True, text=True)
        return (p.stdout or "").strip()
    except Exception as e:
        log(f"wofi prompt failed: {e}")
        return ""


def quick_ssh():
    target = wofi_prompt("ssh user@host")
    if target:
        if target.lower().startswith("ssh "):
            target = target[4:].strip()
        open_ssh(target)


# ---------------------------------------------------------------- menu
def build_menu():
    entries = []  # (label, kind, payload)
    state, self_ip, peers = tailscale_info()
    if peers:
        for p in peers:
            dot = "●" if p["online"] else "○"
            status = "" if p["online"] else "  (offline)"
            label = f"{dot}  Tailscale · {p['name']}   {p['ip']}{status}"
            entries.append((label, "ssh", p["ip"] or p["dns"]))
    else:
        reason = {"not-installed": "not installed", "unavailable": "unavailable"}.get(state, state.lower())
        entries.append((f"○  Tailscale · no peers ({reason})", "noop", None))
    if state not in ("Running",) and peers:
        entries.append((f"   Tailscale is {state.lower()} - run: sudo tailscale up", "noop", None))

    ssh_hosts = ssh_config_hosts()
    for h in ssh_hosts:
        detail = ""
        if h["hostname"]:
            detail = "   " + ((h["user"] + "@") if h["user"] else "") + h["hostname"]
        entries.append((f"▸  SSH · {h['alias']}{detail}", "ssh", h["alias"]))

    bookmarks, err = load_bookmarks()
    for b in bookmarks:
        icon = "↗" if b["type"] == "url" else "▸"
        kind = "url" if b["type"] == "url" else "ssh"
        target = b["target"]
        if kind == "ssh" and b.get("user") and "@" not in target:
            target = f"{b['user']}@{target}"
        entries.append((f"{icon}  Bookmark · {b['name']}   {b['target']}", kind, target))
    if err:
        entries.append((f"⚠  {err}", "noop", None))

    entries.append(("✎  Action · Edit bookmarks JSON", "edit", None))
    ip_txt = f"   {self_ip}" if self_ip else ""
    entries.append((f"⧉  Action · Copy my Tailscale IP{ip_txt}", "copyip", (self_ip, state)))
    entries.append(("⌨  Action · Quick SSH (type user@host)", "quickssh", None))
    return entries, {"tailscale_state": state, "self_ip": self_ip, "peers": len(peers),
                     "ssh_hosts": len(ssh_hosts), "bookmarks": len(bookmarks)}


def run_action(kind, payload):
    if kind == "ssh":
        open_ssh(payload)
    elif kind == "url":
        open_url(payload)
    elif kind == "edit":
        edit_bookmarks()
    elif kind == "copyip":
        copy_tailscale_ip(*payload)
    elif kind == "quickssh":
        quick_ssh()


def describe(kind, payload):
    return {"ssh": f"kitty -e ssh {payload}", "url": f"browser {payload}",
            "edit": f"kitty micro {BOOKMARKS}", "copyip": f"wl-copy {payload[0] if payload else None}",
            "quickssh": "wofi prompt -> kitty -e ssh", "noop": "(info only)"}.get(kind, kind)


def main():
    args = sys.argv[1:]
    entries, info = build_menu()
    if "--list" in args or "--dry-run" in args:
        for label, kind, payload in entries:
            if "--dry-run" in args:
                print(f"{label}    ->  {describe(kind, payload)}")
            else:
                print(label)
        print(f"# sources: tailscale={info['tailscale_state']} peers={info['peers']} "
              f"ssh_config_hosts={info['ssh_hosts']} bookmarks={info['bookmarks']} "
              f"self_ip={info['self_ip']}", file=sys.stderr)
        return 0
    labels = [e[0] for e in entries]
    try:
        p = subprocess.run(WOFI, input="\n".join(labels) + "\n", capture_output=True, text=True)
    except Exception as e:
        log(f"wofi failed: {e}")
        notify("wofi failed", str(e))
        return 1
    choice = (p.stdout or "").rstrip("\n")
    if not choice:
        return 0
    for label, kind, payload in entries:
        if label == choice:
            run_action(kind, payload)
            return 0
    # typed-in text that matches nothing: treat as an SSH target if it looks like one
    if re.match(r"^[\w.-]+@[\w.-]+$|^[\w-]+(\.[\w-]+)+$|^\d+\.\d+\.\d+\.\d+$", choice.strip()):
        open_ssh(choice.strip())
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        log(f"crash: {e!r}")
        notify("Home-Lab launcher error", str(e))
        sys.exit(1)
