#!/usr/bin/env python3
"""Hotkey cheat-sheet overlay (GTK3) for Hyprland (Lua config) + Caelestia.
Toggle: hotkey-cheatsheet.py   (opens; if already open, closes)
Parses ~/.config/hypr/hyprland.lua live on every open.
Keys: type to filter, Up/Down or PgUp/PgDn to scroll, Esc = close, Super+Home = toggle.
"""
import json, os, re, signal, subprocess, sys

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gtk, Gdk, GLib, Pango
from gi.repository import GLibUnix

HOME = os.path.expanduser("~")
CONFIG = os.path.join(HOME, ".config", "hypr", "hyprland.lua")
RUNTIME = os.environ.get("XDG_RUNTIME_DIR", "/tmp")
PIDFILE = os.path.join(RUNTIME, "hotkey-cheatsheet.pid")
APP_ID = "hotkey-cheatsheet"

CSS = b"""
window { background-color: rgba(11, 14, 17, 0.86); color: #e0e6ee; }
#root { border: 2px solid rgba(245, 169, 184, 0.78); border-radius: 16px; background-color: transparent; }
#header { padding: 12px 16px 4px 18px; }
#title { font-family: "JetBrainsMono Nerd Font", "Inter", sans-serif; font-size: 15px; font-weight: 700; color: #f5a9b8; }
#count { font-family: "JetBrainsMono Nerd Font", sans-serif; font-size: 11px; color: rgba(201, 209, 220, 0.6); }
entry, entry.search {
    background-color: rgba(255, 255, 255, 0.05); background-image: none;
    border: 1px solid rgba(245, 169, 184, 0.45); border-radius: 10px;
    color: #e6ebf2; caret-color: #f5a9b8; padding: 6px 10px; margin: 4px 16px 8px 16px;
    font-family: "JetBrainsMono Nerd Font", sans-serif; font-size: 13px; box-shadow: none;
}
entry:focus { border-color: #f5a9b8; }
scrolledwindow { background-color: transparent; border-top: 1px solid rgba(245, 169, 184, 0.25); }
#cat {
    font-family: "JetBrainsMono Nerd Font", sans-serif; font-size: 12px; font-weight: 700;
    color: #f5a9b8; padding: 8px 0 3px 2px; border-bottom: 1px solid rgba(245, 169, 184, 0.22);
}
#key {
    font-family: "JetBrainsMono Nerd Font", monospace; font-size: 12px; font-weight: 700;
    color: #f5a9b8; background-color: rgba(245, 169, 184, 0.12);
    border: 1px solid rgba(245, 169, 184, 0.45); border-radius: 7px; padding: 1px 8px;
}
#desc { font-family: "JetBrainsMono Nerd Font", sans-serif; font-size: 12px; color: #e0e6ee; }
#empty { font-family: "JetBrainsMono Nerd Font", sans-serif; font-size: 13px; color: rgba(201, 209, 220, 0.6); padding: 30px; }
#hint { font-family: "JetBrainsMono Nerd Font", sans-serif; font-size: 11px; color: rgba(201, 209, 220, 0.55); padding: 5px 16px 9px 16px; }
button.flat-btn {
    background: rgba(245, 169, 184, 0.10); border: 1px solid rgba(245, 169, 184, 0.45);
    border-radius: 10px; color: #f5a9b8; padding: 2px 10px; min-height: 0;
    font-family: "JetBrainsMono Nerd Font", sans-serif; font-size: 12px; box-shadow: none;
}
button.flat-btn:hover { background: rgba(245, 169, 184, 0.22); }
scrollbar { background: transparent; }
scrollbar slider { background-color: rgba(245, 169, 184, 0.35); border-radius: 6px; min-width: 6px; }
"""

CATEGORIES = ["Apps & Tools", "Productivity & Utilities", "Media & Power",
              "Windows & Layout", "Workspaces", "System & Other"]

SCRIPT_LABELS = [
    ("arch-noc-bay", "Homelab & Arch Command Center (workspace 2)"),
    ("hotkey-cheatsheet", "Hotkey cheat-sheet"),
    ("quick-notes", "Quick-note scratchpad"),
    ("pomodoro", "Pomodoro focus timer"),
    ("workspace-manager", "Smart workspace switcher"),
    ("cliphist", "Clipboard history"),
    ("power-profile-cycle", "Cycle power profile"),
    ("homelab-launcher", "SSH / Home-Lab & Tailscale launcher"),
    ("net-speed-widget", "Live network speed widget"),
    ("cycle-wallpaper", "Cycle wallpaper"),
    ("wallpaper", "Wallpaper"),
    ("dropdown-terminal", "Dropdown terminal"),
    ("screen-record-toggle.sh start", "Start screen recording"),
    ("screen-record-toggle.sh stop", "Stop screen recording"),
    ("screen-record-toggle", "Screen recording"),
    ("caelestia shell lock lock", "Lock screen"),
]

APP_NAMES = {
    "kitty": "Terminal (kitty)", "nautilus": "File manager (Nautilus)",
    "wofi": "App launcher (wofi)", "google-chrome-stable": "Google Chrome",
    "google-chrome": "Google Chrome", "grokbot": "Grok Bot", "firefox": "Firefox",
    "spotify": "Spotify", "caelestia shell drawers toggle launcher": "Caelestia launcher",
}

KEY_NAMES = {
    "slash": "/", "period": ".", "comma": ",", "SPACE": "Space", "PRINT": "Print",
    "left": "\u2190", "right": "\u2192", "up": "\u2191", "down": "\u2193",
    "mouse:272": "Left click (drag)", "mouse:273": "Right click (drag)",
    "mouse_down": "Scroll down", "mouse_up": "Scroll up",
    "XF86AudioRaiseVolume": "Volume Up", "XF86AudioLowerVolume": "Volume Down",
    "XF86AudioMute": "Mute", "XF86AudioMicMute": "Mic Mute",
    "XF86MonBrightnessUp": "Brightness Up", "XF86MonBrightnessDown": "Brightness Down",
    "XF86AudioNext": "Media Next", "XF86AudioPause": "Media Play/Pause",
    "XF86AudioPlay": "Media Play", "XF86AudioPrev": "Media Previous",
}


def strip_comment(line):
    out, q, i = [], None, 0
    while i < len(line):
        c = line[i]
        if q:
            out.append(c)
            if c == "\\" and i + 1 < len(line):
                out.append(line[i + 1]); i += 2; continue
            if c == q:
                q = None
        elif c in "\"'":
            q = c; out.append(c)
        elif c == "-" and line[i:i + 2] == "--":
            break
        else:
            out.append(c)
        i += 1
    return "".join(out)


def split_top(s):
    parts, depth, q, cur, i = [], 0, None, "", 0
    while i < len(s):
        c = s[i]
        if q:
            cur += c
            if c == "\\":
                cur += s[i + 1:i + 2]; i += 2; continue
            if c == q:
                q = None
        elif c in "\"'":
            q = c; cur += c
        elif c in "({[":
            depth += 1; cur += c
        elif c in ")}]":
            depth -= 1; cur += c
        elif c == "," and depth == 0:
            parts.append(cur.strip()); cur = ""
        else:
            cur += c
        i += 1
    if cur.strip():
        parts.append(cur.strip())
    return parts


def balanced_call(text, start):
    """Return content inside the parentheses starting at text[start] == '('."""
    depth, q, i = 0, None, start
    while i < len(text):
        c = text[i]
        if q:
            if c == "\\":
                i += 2; continue
            if c == q:
                q = None
        elif c in "\"'":
            q = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return text[start + 1:i]
        i += 1
    return text[start + 1:]


def eval_key_expr(expr, vars_):
    out = []
    for part in re.split(r"\.\.(?![^(]*\))", expr):
        part = part.strip()
        m = re.fullmatch(r"""(["'])(.*)\1""", part)
        if m:
            out.append(m.group(2))
        elif part in vars_:
            out.append(str(vars_[part]))
        else:
            out.append(part)
    return "".join(out)


def format_keys(combo):
    toks = [t.strip() for t in combo.split("+") if t.strip()]
    pretty = []
    for t in toks:
        u = t.upper()
        if u in ("SUPER", "MOD4", "MAINMOD"):
            pretty.append("Super")
        elif u in ("SHIFT",):
            pretty.append("Shift")
        elif u in ("ALT", "MOD1"):
            pretty.append("Alt")
        elif u in ("CTRL", "CONTROL"):
            pretty.append("Ctrl")
        else:
            pretty.append(KEY_NAMES.get(t, t.upper() if len(t) == 1 else t))
    return " + ".join(pretty)


def describe(action, vars_):
    a = action.strip()
    m = re.match(r"hl\.dsp\.exec_cmd\((.*)\)$", a, re.S)
    if m:
        inner = m.group(1).strip()
        sm = re.fullmatch(r"""(["'])(.*)\1""", inner, re.S)
        cmd = sm.group(2) if sm else str(vars_.get(inner, inner))
        for key, label in SCRIPT_LABELS:
            if key in cmd:
                if "pomodoro" in key and " menu" in cmd:
                    return label + " (menu)", "Productivity & Utilities"
                if key == "power-profile-cycle" or "screen-record-toggle" in key or "caelestia shell lock" in key:
                    return label, "Media & Power"
                return label, ("Productivity & Utilities" if key != "homelab-launcher" else "Apps & Tools")
        if "playerctl" in cmd:
            what = cmd.split("playerctl", 1)[1].strip()
            lab = {"play-pause": "Play / pause", "next": "Next track", "previous": "Previous track"}.get(what, "Media: " + what)
            return lab, "Media & Power"
        if "wpctl" in cmd:
            if "SOURCE" in cmd:
                return "Toggle microphone mute", "Media & Power"
            return ("Toggle mute" if "set-mute" in cmd else ("Volume up" if "5%+" in cmd else "Volume down")), "Media & Power"
        if "brightnessctl" in cmd:
            return ("Brightness up" if "set 5%+" in cmd else "Brightness down"), "Media & Power"
        if "grim" in cmd:
            return ("Screenshot: select a region" if "slurp" in cmd else "Screenshot: full screen"), "Productivity & Utilities"
        if "hyprshutdown" in cmd or "exit" in cmd:
            return "Exit Hyprland", "System & Other"
        base = cmd.replace("$HOME", "~")
        if base in APP_NAMES:
            return APP_NAMES[base], "Apps & Tools"
        first = base.split()[0] if base else base
        if first in APP_NAMES:
            return APP_NAMES[first], "Apps & Tools"
        return "Run: " + base[:60], "Apps & Tools"
    rules = [
        (r"window\.close", "Close active window", "Windows & Layout"),
        (r"window\.float", "Toggle floating", "Windows & Layout"),
        (r"window\.fullscreen", "Toggle maximized" if "maximized" in a else "Toggle fullscreen", "Windows & Layout"),
        (r"window\.pseudo", "Toggle pseudo-tiling", "Windows & Layout"),
        (r"layout\(.*togglesplit", "Toggle split direction", "Windows & Layout"),
        (r"focus\(\{\s*direction\s*=\s*\"(\w+)\"", None, "Windows & Layout"),
        (r"window\.move\(\{\s*direction", "Move window", "Windows & Layout"),
        (r"window\.drag", "Move window with mouse", "Windows & Layout"),
        (r"window\.resize", "Resize window with mouse", "Windows & Layout"),
        (r"toggle_special", "Toggle special workspace (scratchpad)", "Workspaces"),
        (r"window\.move\(\{\s*workspace\s*=\s*\"special", "Move window to special workspace", "Workspaces"),
        (r"window\.move\(\{\s*workspace", "Move window to workspace", "Workspaces"),
        (r"focus\(\{\s*workspace\s*=\s*\"r-1\"", "Previous workspace (keeps Super + 1-9)", "Workspaces"),
        (r"focus\(\{\s*workspace\s*=\s*\"r\+1\"", "Next workspace (keeps Super + 1-9)", "Workspaces"),
        (r"focus\(\{\s*workspace", "Switch workspace", "Workspaces"),
    ]
    for pat, label, cat in rules:
        mm = re.search(pat, a)
        if mm:
            if label is None:
                label = "Focus " + mm.group(1)
            return label, cat
    disp = re.sub(r"^hl\.dsp\.", "", a)
    return disp[:60], "System & Other"


def parse_config(path=CONFIG):
    try:
        raw = open(path, encoding="utf-8").read()
    except OSError as e:
        return [], str(e)
    lines = [strip_comment(l) for l in raw.splitlines()]
    text = "\n".join(lines)
    vars_ = {}
    for l in lines:
        m = re.match(r"\s*local\s+(\w+)\s*=\s*(.+?)\s*$", l)
        if m:
            v = m.group(2)
            sm = re.fullmatch(r"""(["'])(.*)\1""", v)
            vars_[m.group(1)] = sm.group(2) if sm else v
    binds = []
    # workspace loop expansion
    loop_spans = []
    for lm in re.finditer(r"for\s+(\w+)\s*=\s*(\d+)\s*,\s*(\d+)\s+do(.*?)\n\s*end", text, re.S):
        var, a, b, body = lm.group(1), int(lm.group(2)), int(lm.group(3)), lm.group(4)
        loop_spans.append((lm.start(), lm.end()))
        local_defs = dict(re.findall(r"local\s+(\w+)\s*=\s*([^\n]+)", body))
        for bm in re.finditer(r"hl\.bind\s*\(", body):
            args = split_top(balanced_call(body, bm.end() - 1))
            if len(args) < 2:
                continue
            for i in range(a, b + 1):
                lv = dict(vars_); lv[var] = i
                for name, expr in local_defs.items():
                    e = expr.strip()
                    mm = re.fullmatch(r"(\w+)\s*%\s*(\d+)", e)
                    if mm and mm.group(1) == var:
                        lv[name] = i % int(mm.group(2))
                    else:
                        try:
                            lv[name] = eval_key_expr(e, lv)
                        except Exception:
                            pass
                binds.append((eval_key_expr(args[0], lv), args[1]))
    # everything else
    pos = 0
    for bm in re.finditer(r"hl\.bind\s*\(", text):
        if any(s <= bm.start() < e for s, e in loop_spans):
            continue
        args = split_top(balanced_call(text, bm.end() - 1))
        if len(args) < 2:
            continue
        binds.append((eval_key_expr(args[0], vars_), args[1]))
    out = []
    for combo, action in binds:
        keys = format_keys(combo)
        label, cat = describe(action, vars_)
        if keys.startswith(("Volume", "Mute", "Mic", "Brightness")) and cat != "Media & Power":
            cat = "Media & Power"
        if keys.startswith("Media ") :
            cat = "Media & Power"
        out.append({"keys": keys, "label": label, "cat": cat, "raw": action})
    # collapse Super+[Shift+]1..0 workspace binds into one range row
    collapsed, seen = [], {}
    for b in out:
        mm = re.fullmatch(r"(Super \+ (?:Shift \+ )?)([0-9])", b["keys"])
        if mm and b["cat"] == "Workspaces":
            pre = mm.group(1)
            if pre in seen:
                seen[pre]["n"] += 1
                continue
            nb = dict(b); nb["keys"] = pre + "1 \u2026 0"; nb["n"] = 1
            seen[pre] = nb
            collapsed.append(nb)
            continue
        collapsed.append(b)
    for pre, nb in seen.items():
        if nb["n"] < 2:
            nb["keys"] = pre + nb["keys"][-5]
        nb.pop("n", None)
        nb["label"] += " (1\u201310)" if "1 \u2026 0" in nb["keys"] else ""
    return collapsed, None


def running_pid():
    try:
        pid = int(open(PIDFILE).read().strip())
        if pid == os.getpid():
            return None
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            if b"hotkey-cheatsheet.py" in f.read():
                return pid
    except Exception:
        pass
    return None


class CheatSheet(Gtk.Window):
    def __init__(self):
        super().__init__(title="Hotkey Cheat-Sheet")
        GLib.set_prgname(APP_ID)
        self.set_default_size(820, 560)
        self.set_decorated(False)
        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual and screen.is_composited():
            self.set_visual(visual)
        prov = Gtk.CssProvider()
        prov.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(screen, prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self.binds, self.err = parse_config()
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        root.set_name("root")
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        header.set_name("header")
        title = Gtk.Label(label="\u2328  Hotkey Cheat-Sheet")
        title.set_name("title")
        self.count = Gtk.Label(label="")
        self.count.set_name("count")
        close_btn = Gtk.Button(label="\u2715")
        close_btn.get_style_context().add_class("flat-btn")
        close_btn.set_tooltip_text("Close (Esc)")
        close_btn.set_can_focus(False)
        close_btn.connect("clicked", lambda *_: self.close_win())
        header.pack_start(title, False, False, 0)
        header.pack_start(self.count, False, False, 4)
        header.pack_end(close_btn, False, False, 0)

        self.search = Gtk.SearchEntry()
        self.search.set_placeholder_text("Type to filter\u2026  e.g. pomo, note, media, workspace")
        self.search.connect("search-changed", lambda *_: self.render())

        self.scroll = Gtk.ScrolledWindow()
        self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.scroll.add(self.body)
        hint = Gtk.Label(label="Esc  close   \u00b7   Super+Home  toggle   \u00b7   \u2191 \u2193 / PgUp PgDn  scroll   \u00b7   live from ~/.config/hypr/hyprland.lua")
        hint.set_name("hint"); hint.set_xalign(0)

        root.pack_start(header, False, False, 0)
        root.pack_start(self.search, False, False, 0)
        root.pack_start(self.scroll, True, True, 0)
        root.pack_start(hint, False, False, 0)
        self.add(root)
        self.render()
        self.connect("key-press-event", self.on_key)
        self.connect("destroy", lambda *_: self.quit())
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            GLibUnix.signal_add(GLib.PRIORITY_DEFAULT, sig, self.on_signal)

    def render(self):
        for ch in self.body.get_children():
            self.body.remove(ch)
        q = self.search.get_text().strip().lower()
        terms = q.split()
        shown = [b for b in self.binds if all(t in (b["keys"] + " " + b["label"] + " " + b["cat"]).lower() for t in terms)]
        self.count.set_text(f"{len(shown)} / {len(self.binds)} binds" if q else f"{len(self.binds)} binds")
        if self.err:
            lab = Gtk.Label(label=f"Could not read config: {self.err}"); lab.set_name("empty")
            self.body.pack_start(lab, False, False, 0)
        elif not shown:
            lab = Gtk.Label(label="No matching keybinds"); lab.set_name("empty")
            self.body.pack_start(lab, False, False, 0)
        else:
            groups = {}
            for b in shown:
                groups.setdefault(b["cat"], []).append(b)
            cols = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=22)
            cols.set_margin_start(18); cols.set_margin_end(18)
            cols.set_margin_top(4); cols.set_margin_bottom(10)
            left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            cols.pack_start(left, True, True, 0)
            cols.pack_start(right, True, True, 0)
            heights = [0, 0]
            for cat in CATEGORIES:
                items = groups.get(cat)
                if not items:
                    continue
                box = left if heights[0] <= heights[1] else right
                heights[0 if box is left else 1] += len(items) + 2
                h = Gtk.Label(label=cat.upper()); h.set_name("cat"); h.set_xalign(0)
                box.pack_start(h, False, False, 0)
                grid = Gtk.Grid(column_spacing=10, row_spacing=5)
                grid.set_margin_top(5)
                for r, b in enumerate(items):
                    k = Gtk.Label(label=b["keys"]); k.set_name("key"); k.set_xalign(0.5)
                    d = Gtk.Label(label=b["label"]); d.set_name("desc"); d.set_xalign(0)
                    d.set_ellipsize(Pango.EllipsizeMode.END); d.set_max_width_chars(34)
                    d.set_tooltip_text(b["label"])
                    grid.attach(k, 0, r, 1, 1)
                    grid.attach(d, 1, r, 1, 1)
                box.pack_start(grid, False, False, 0)
            self.body.pack_start(cols, True, True, 0)
        self.body.show_all()

    def scroll_by(self, dy):
        adj = self.scroll.get_vadjustment()
        adj.set_value(max(adj.get_lower(), min(adj.get_value() + dy, adj.get_upper() - adj.get_page_size())))

    def on_key(self, _w, ev):
        if ev.keyval == Gdk.KEY_Escape:
            self.close_win(); return True
        step = {Gdk.KEY_Down: 40, Gdk.KEY_Up: -40}.get(ev.keyval)
        if step:
            self.scroll_by(step); return True
        page = {Gdk.KEY_Page_Down: 300, Gdk.KEY_Page_Up: -300}.get(ev.keyval)
        if page:
            self.scroll_by(page); return True
        return False

    def close_win(self):
        self.destroy()

    def on_signal(self):
        self.destroy()
        return False

    def quit(self):
        try:
            if int(open(PIDFILE).read().strip()) == os.getpid():
                os.remove(PIDFILE)
        except Exception:
            pass
        Gtk.main_quit()


def main():
    if "--dump" in sys.argv:
        binds, err = parse_config()
        print(json.dumps({"error": err, "count": len(binds), "binds": binds}, indent=1, ensure_ascii=False))
        return 0
    pid = running_pid()
    if pid:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
        return 0
    with open(PIDFILE, "w") as f:
        f.write(str(os.getpid()))
    w = CheatSheet()
    w.show_all()
    w.search.grab_focus()
    Gtk.main()
    return 0

if __name__ == "__main__":
    sys.exit(main())
