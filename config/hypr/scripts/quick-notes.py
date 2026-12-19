#!/usr/bin/env python3
"""Quick-note scratchpad (GTK3) for Hyprland + Caelestia.
Toggle: quick-notes.py   (opens; if already open, saves and closes)
Notes: ~/Documents/notes/YYYY-MM-DD.md, auto-saved ~500 ms after typing, on focus-out and on close.
Keys: Esc = save & close, Ctrl+S = save now, Ctrl+O = open notes folder.
      Ctrl+Z = undo, Ctrl+Y / Ctrl+Shift+Z = redo.
"""
import datetime, os, subprocess, sys, signal, time

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gtk, Gdk, GLib, Gio

HOME = os.path.expanduser("~")
NOTES_DIR = os.path.join(HOME, "Documents", "notes")
RUNTIME = os.environ.get("XDG_RUNTIME_DIR", "/tmp")
PIDFILE = os.path.join(RUNTIME, "quick-notes.pid")
DEBOUNCE_MS = 500
UNDO_GROUP_SEC = 0.4     # typing pause that starts a new undo step
UNDO_LIMIT = 500
APP_ID = "quick-notes"

CSS = b"""
window { background-color: rgba(11, 14, 17, 0.84); color: #e0e6ee; }
#root { border: 2px solid rgba(245, 169, 184, 0.78); border-radius: 16px; background-color: transparent; }
#header { padding: 10px 14px 6px 16px; }
#title { font-family: "JetBrainsMono Nerd Font", "Inter", sans-serif; font-size: 15px; font-weight: 700; color: #f5a9b8; }
#status { font-family: "JetBrainsMono Nerd Font", sans-serif; font-size: 12px; color: #a6e3a1; }
#status.pending { color: #f5a9b8; }
#hint { font-family: "JetBrainsMono Nerd Font", sans-serif; font-size: 11px; color: rgba(201, 209, 220, 0.55); padding: 4px 16px 9px 16px; }
button.flat-btn {
    background: rgba(245, 169, 184, 0.10); border: 1px solid rgba(245, 169, 184, 0.45);
    border-radius: 10px; color: #f5a9b8; padding: 2px 10px; min-height: 0;
    font-family: "JetBrainsMono Nerd Font", sans-serif; font-size: 12px; box-shadow: none;
}
button.flat-btn:hover { background: rgba(245, 169, 184, 0.22); }
scrolledwindow { background-color: transparent; border-top: 1px solid rgba(245, 169, 184, 0.25); }
textview, textview text {
    background-color: transparent; color: #e6ebf2;
    font-family: "JetBrainsMono Nerd Font", "JetBrainsMono Nerd Font Mono", monospace; font-size: 14px;
    caret-color: #f5a9b8;
}
textview text selection { background-color: rgba(245, 169, 184, 0.35); }
scrollbar { background: transparent; }
scrollbar slider { background-color: rgba(245, 169, 184, 0.35); border-radius: 6px; min-width: 6px; }
"""

def today_path():
    return os.path.join(NOTES_DIR, datetime.date.today().strftime("%Y-%m-%d") + ".md")

def running_pid():
    try:
        pid = int(open(PIDFILE).read().strip())
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            if b"quick-notes.py" in f.read():
                return pid
    except Exception:
        pass
    return None

class Scratchpad(Gtk.Window):
    def __init__(self):
        super().__init__(title="Quick Notes")
        GLib.set_prgname(APP_ID)
        self.set_default_size(680, 460)
        self.set_decorated(False)
        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        if visual and screen.is_composited():
            self.set_visual(visual)
        prov = Gtk.CssProvider()
        prov.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(screen, prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        os.makedirs(NOTES_DIR, exist_ok=True)
        self.path = today_path()
        self.timer = None
        self.dirty = False
        self.last_written = None
        # undo/redo: stacks of (text, cursor_offset, selection_bound_offset)
        self.undo_stack = []
        self.redo_stack = []
        self.undo_ready = False      # baseline snapshot of the last committed state
        self.base_state = None
        self.group_open = False
        self.group_kind = None
        self.group_time = 0.0
        self.applying_history = False
        self.loading = True

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        root.set_name("root")
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        header.set_name("header")
        title = Gtk.Label(label=f"\u270e  Notes \u00b7 {datetime.date.today().strftime('%a, %b %d %Y')}")
        title.set_name("title")
        self.status = Gtk.Label(label="")
        self.status.set_name("status")
        folder_btn = Gtk.Button(label="\U0001f4c1 Folder")
        folder_btn.get_style_context().add_class("flat-btn")
        folder_btn.set_tooltip_text("Open ~/Documents/notes (Ctrl+O)")
        folder_btn.connect("clicked", lambda *_: self.open_folder())
        close_btn = Gtk.Button(label="\u2715")
        close_btn.get_style_context().add_class("flat-btn")
        close_btn.set_tooltip_text("Save & close (Esc)")
        close_btn.connect("clicked", lambda *_: self.close_and_save())
        header.pack_start(title, False, False, 0)
        header.pack_start(self.status, False, False, 6)
        header.pack_end(close_btn, False, False, 0)
        header.pack_end(folder_btn, False, False, 0)

        self.buf = Gtk.TextBuffer()
        self.view = Gtk.TextView(buffer=self.buf)
        self.view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.view.set_left_margin(16); self.view.set_right_margin(16)
        self.view.set_top_margin(12); self.view.set_bottom_margin(12)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroll.add(self.view)
        hint = Gtk.Label(label="Esc  save & close   \u00b7   Ctrl+S  save   \u00b7   Ctrl+Z  undo   \u00b7   Ctrl+Y  redo   \u00b7   Ctrl+O  folder   \u00b7   Super+N  toggle")
        hint.set_name("hint"); hint.set_xalign(0)

        root.pack_start(header, False, False, 0)
        root.pack_start(scroll, True, True, 0)
        root.pack_start(hint, False, False, 0)
        self.add(root)

        self.load()
        self.loading = False
        self.base_state = self.snapshot()
        self.undo_ready = True
        self.buf.connect("changed", self.on_changed)
        self.connect("key-press-event", self.on_key)
        self.view.connect("key-press-event", self.on_key)
        self.connect("focus-out-event", lambda *_: self.save())
        self.connect("delete-event", self.on_delete)
        self.connect("destroy", lambda *_: self.quit())
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, self.on_signal)

    # ---- storage ----
    def load(self):
        if not os.path.exists(self.path):
            text = f"# Notes - {datetime.date.today().strftime('%Y-%m-%d')}\n\n"
            self.write(text)
        else:
            try:
                text = open(self.path, encoding="utf-8").read()
            except Exception:
                text = ""
        self.last_written = text
        self.buf.set_text(text)
        self.buf.place_cursor(self.buf.get_end_iter())
        self.set_status("Saved", False)
        self.view.scroll_to_iter(self.buf.get_end_iter(), 0, False, 0, 0)

    def text(self):
        return self.buf.get_text(self.buf.get_start_iter(), self.buf.get_end_iter(), True)

    def write(self, text):
        os.makedirs(NOTES_DIR, exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, self.path)
        self.last_written = text

    def save(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = None
        t = self.text()
        if t != self.last_written:
            try:
                self.write(t)
            except Exception as e:
                self.set_status(f"Save failed: {e}", True)
                return False
        self.dirty = False
        self.set_status("Saved \u2713", False)
        return False

    def set_status(self, s, pending):
        self.status.set_text(s)
        ctx = self.status.get_style_context()
        (ctx.add_class if pending else ctx.remove_class)("pending")

    # ---- undo / redo ----
    def snapshot(self):
        b = self.buf
        return (self.text(), b.get_property("cursor-position"),
                b.get_iter_at_mark(b.get_selection_bound()).get_offset())

    def restore(self, state):
        text, cursor, bound = state
        self.applying_history = True
        try:
            self.buf.set_text(text)
            self.buf.select_range(self.buf.get_iter_at_offset(cursor), self.buf.get_iter_at_offset(bound))
        finally:
            self.applying_history = False
        self.base_state = self.snapshot()
        self.group_open = False
        self.group_kind = None
        ins = self.buf.get_iter_at_mark(self.buf.get_insert())
        self.view.scroll_to_iter(ins, 0.1, False, 0, 0)
        self.on_changed(history=True)

    def record_change(self):
        """Called after every buffer change; groups edits into Windows-style undo steps."""
        if self.loading or not self.undo_ready:
            return
        if self.applying_history:
            self.base_state = self.snapshot()
            return
        new = self.snapshot()
        old_text = self.base_state[0]
        if new[0] == old_text:
            return
        # classify edit
        a, b_ = old_text, new[0]
        if len(b_) > len(a):
            kind = "insert"
            i = 0
            while i < len(a) and a[i] == b_[i]:
                i += 1
            chunk = b_[i:i + (len(b_) - len(a))]
        elif len(b_) < len(a):
            kind = "delete"
            chunk = ""
        else:
            kind = "replace"
            chunk = ""
        now = time.monotonic()
        boundary = kind == "insert" and (len(chunk) > 1 or any(c.isspace() for c in chunk))
        new_group = (not self.group_open or kind != self.group_kind or kind == "replace"
                     or now - self.group_time > UNDO_GROUP_SEC)
        if new_group:
            self.undo_stack.append(self.base_state)
            if len(self.undo_stack) > UNDO_LIMIT:
                del self.undo_stack[0]
            self.redo_stack.clear()
        self.group_open = not boundary or len(chunk) > 1 and False
        if kind == "insert" and len(chunk) > 1:
            self.group_open = False      # paste = its own step
        if kind == "replace":
            self.group_open = False
        self.group_kind = kind
        self.group_time = now
        self.base_state = new

    def undo(self):
        if not self.undo_stack:
            self.set_status("Nothing to undo", False)
            return
        self.redo_stack.append(self.snapshot())
        self.restore(self.undo_stack.pop())

    def redo(self):
        if not self.redo_stack:
            self.set_status("Nothing to redo", False)
            return
        self.undo_stack.append(self.snapshot())
        self.restore(self.redo_stack.pop())

    def on_changed(self, *_, history=False):
        if not history:
            self.record_change()
        self.dirty = True
        self.set_status("Editing\u2026", True)
        if self.timer:
            GLib.source_remove(self.timer)
        self.timer = GLib.timeout_add(DEBOUNCE_MS, self.save)

    # ---- actions ----
    def open_folder(self):
        os.makedirs(NOTES_DIR, exist_ok=True)
        subprocess.Popen(["nautilus", "--new-window", NOTES_DIR], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def close_and_save(self):
        self.save()
        self.destroy()

    def on_delete(self, *_):
        self.save()
        return False

    def on_signal(self):
        self.save()
        self.destroy()
        return False

    def quit(self):
        self.save()
        try:
            if running_pid() == os.getpid():
                os.remove(PIDFILE)
        except OSError:
            pass
        Gtk.main_quit()

    def on_key(self, _w, ev):
        ctrl = ev.state & Gdk.ModifierType.CONTROL_MASK
        if ev.keyval == Gdk.KEY_Escape:
            self.close_and_save(); return True
        if ctrl and ev.keyval in (Gdk.KEY_s, Gdk.KEY_S):
            self.save(); return True
        if ctrl and ev.keyval in (Gdk.KEY_o, Gdk.KEY_O):
            self.open_folder(); return True
        if ctrl and ev.keyval in (Gdk.KEY_z, Gdk.KEY_Z):
            if ev.state & Gdk.ModifierType.SHIFT_MASK:
                self.redo()
            else:
                self.undo()
            return True
        if ctrl and ev.keyval in (Gdk.KEY_y, Gdk.KEY_Y):
            self.redo(); return True
        return False

def main():
    pid = running_pid()
    if pid and "--no-toggle" not in sys.argv:
        try:
            os.kill(pid, signal.SIGTERM)   # handler saves, then closes
        except OSError:
            pass
        return 0
    if pid:
        return 0
    with open(PIDFILE, "w") as f:
        f.write(str(os.getpid()))
    w = Scratchpad()
    w.show_all()
    w.view.grab_focus()
    Gtk.main()
    return 0

if __name__ == "__main__":
    sys.exit(main())

