#!/usr/bin/env python3
"""Live Pomodoro countdown pill overlay (GTK3 + gtk-layer-shell).
Launched by pomodoro.py's daemon; exits by itself when the timer state is gone,
the daemon dies, or the end time passes. Click-through, never takes focus.
"""
import json, math, os, sys, time

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
gi.require_version("Gdk", "3.0")
from gi.repository import Gtk, GtkLayerShell, Gdk, GLib
try:
    import cairo
except ImportError:
    cairo = None

HOME = os.path.expanduser("~")
STATE_DIR = os.path.join(os.environ.get("XDG_STATE_HOME", HOME + "/.local/state"), "pomodoro")
STATE = os.path.join(STATE_DIR, "state.json")
NAMESPACE = "pomodoro-overlay"

CSS = b"""
window { background-color: transparent; }
#pill {
    background-color: rgba(11, 14, 17, 0.84);
    border-radius: 22px;
    padding: 6px 18px 6px 14px;
    border: 2px solid #f5a9b8;
}
#pill.break { border-color: #a6e3a1; }
#dot { font-family: "JetBrainsMono Nerd Font"; font-size: 13px; color: #f5a9b8; }
#dot.break { color: #a6e3a1; }
#mode {
    font-family: "JetBrainsMono Nerd Font", "Inter", sans-serif;
    font-size: 13px; font-weight: 600; color: #c9d1dc; letter-spacing: 1px;
}
#time {
    font-family: "JetBrainsMono Nerd Font Mono", "JetBrainsMono Nerd Font", monospace;
    font-size: 20px; font-weight: 700; color: #f2f5f9;
}
"""

def read_state():
    try:
        with open(STATE) as f:
            return json.load(f)
    except Exception:
        return None

def pid_alive(pid):
    try:
        os.kill(pid, 0)
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return b"pomodoro.py" in f.read()
    except Exception:
        return False

class Overlay(Gtk.Window):
    def __init__(self):
        super().__init__()
        self.set_decorated(False)
        self.set_app_paintable(True)
        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual:
            self.set_visual(visual)

        GtkLayerShell.init_for_window(self)
        GtkLayerShell.set_namespace(self, NAMESPACE)
        GtkLayerShell.set_layer(self, GtkLayerShell.Layer.OVERLAY)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.TOP, True)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.RIGHT, True)
        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.TOP, 52)
        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.RIGHT, 14)
        GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.NONE)
        GtkLayerShell.set_exclusive_zone(self, -1)

        prov = Gtk.CssProvider()
        prov.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(screen, prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self.pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.pill.set_name("pill")
        self.dot = Gtk.Label(label="\u25cf"); self.dot.set_name("dot")
        self.mode = Gtk.Label(label="FOCUS"); self.mode.set_name("mode")
        self.time = Gtk.Label(label="00:00"); self.time.set_name("time")
        for w in (self.dot, self.mode, self.time):
            self.pill.pack_start(w, False, False, 0)
        self.add(self.pill)
        self.cur_mode = None
        self.connect("realize", self.on_realize)

    def on_realize(self, *_):
        # click-through: empty input region
        win = self.get_window()
        if win and cairo:
            win.input_shape_combine_region(cairo.Region(), 0, 0)
        elif win:
            win.set_pass_through(True)

    def on_draw(self, widget, cr):
        cr.set_source_rgba(0, 0, 0, 0)
        cr.set_operator(1)  # cairo OPERATOR_SOURCE
        cr.paint()
        return False

    def tick(self):
        st = read_state()
        if not st or not pid_alive(st.get("pid", -1)) or time.time() >= float(st.get("end", 0)):
            Gtk.main_quit()
            return False
        mode = st.get("mode", "focus")
        if mode != self.cur_mode:
            self.cur_mode = mode
            is_break = mode == "break"
            for w in (self.pill, self.dot):
                ctx = w.get_style_context()
                (ctx.add_class if is_break else ctx.remove_class)("break")
            self.mode.set_text("BREAK" if is_break else "FOCUS")
        left = max(0, math.ceil(float(st["end"]) - time.time()))
        h, rem = divmod(left, 3600)
        m, s = divmod(rem, 60)
        self.time.set_text(f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}")
        return True

def main():
    st = read_state()
    if not st:
        return 0
    ov = Overlay()
    ov.show_all()
    ov.tick()
    GLib.timeout_add(250, ov.tick)
    Gtk.main()
    return 0

if __name__ == "__main__":
    sys.exit(main())

