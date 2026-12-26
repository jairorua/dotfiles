"""Display controls for the Waybar monitor launcher."""
import json
import re
import subprocess
import sys
from pathlib import Path

from gi.repository import Gio, GLib

CONTROLLER = Path(__file__).with_name("monitor_switch.sh")
PROFILES = {"laptop-only": "Laptop only", "external-only": "External only",
            "extend-left": "Extend left", "extend": "Extend right", "mirror": "Mirror"}
ROTATIONS = ["Normal", "90°", "180°", "270°", "Flipped", "Flipped 90°",
             "Flipped 180°", "Flipped 270°"]


class Backlight:
    def __init__(self):
        devices = sorted(Path("/sys/class/backlight").iterdir())
        self.path = next((p for p in devices if "-eDP-" in str(p.resolve())),
                         devices[0] if len(devices) == 1 else None)
        if not self.path:
            raise OSError("Laptop backlight unavailable")
        self.maximum = int((self.path / "max_brightness").read_text())
        self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)

    def percent(self):
        raw = int((self.path / "brightness").read_text())
        return round(100 * raw / self.maximum)

    def set(self, percent):
        level = max(1, min(100, round(percent)))
        raw = max(1, round(self.maximum * level / 100))
        self.bus.call_sync("org.freedesktop.login1", "/org/freedesktop/login1/session/auto",
                           "org.freedesktop.login1.Session", "SetBrightness",
                           GLib.Variant("(ssu)", ("backlight", self.path.name, raw)),
                           None, Gio.DBusCallFlags.NONE, 1500, None)


def outputs():
    return json.loads(subprocess.check_output(
        ["hyprctl", "monitors", "all", "-j"], timeout=3, text=True))


def layout(monitors):
    active = [m for m in monitors if not m["disabled"]]
    laptop = next((m for m in active if m["name"].startswith("eDP-")), None)
    if not laptop:
        return "external-only"
    if len(active) == 1:
        return "laptop-only"
    if any(m.get("mirrorOf") not in (None, "", "none") for m in active):
        return "mirror"
    return "extend-left" if any(m["x"] < laptop["x"] for m in active) else "extend"


def mode(m):
    return f'{m["width"]}x{m["height"]}@{m["refreshRate"]:.2f}'


def configure(m, selected, scale, rotation):
    # Use the output's existing position and mirror target. Only accept mode
    # strings advertised by the compositor or captured for a rollback.
    if not re.fullmatch(r"\d+x\d+@\d+(?:\.\d+)?", selected):
        raise ValueError("Invalid mode")
    mirror = m.get("mirrorOf") or ""
    if mirror == "none":
        mirror = ""
    if not all(re.fullmatch(r"[a-zA-Z0-9_.:-]+", s) for s in (m["name"], mirror) if s):
        raise ValueError("Invalid monitor")
    code = (f'hl.monitor({{output="{m["name"]}", mode="{selected}", '
            f'position="{int(m["x"])}x{int(m["y"])}", scale={float(scale)}, '
            f'transform={int(rotation)}, mirror="{mirror}", disabled=false}})')
    result = subprocess.check_output(["hyprctl", "eval", code], text=True, timeout=4)
    if result.strip() != "ok":
        raise ValueError(result)


def adjust(direction):
    try:
        light = Backlight()
        light.set(light.percent() + (5 if direction == "up" else -5))
    except (OSError, GLib.Error, ValueError):
        subprocess.run(["notify-send", "Displays", "Could not adjust laptop brightness."])
        return 1
    return 0


if __name__ == "__main__" and sys.argv[1:] in (["up"], ["down"]):
    sys.exit(adjust(sys.argv[1]))

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gdk, Gtk, GtkLayerShell as Layer, Pango

CSS = b"""
#displays { background: #2b2d2e; border: 1px solid #54636e; border-radius: 12px; }
#displays * { color: #eceff4; font: 13px "Noto Sans"; text-shadow: none; }
#displays .title { font-size: 18px; font-weight: bold; }
#displays .heading { font-weight: bold; color: #8fcebd; }
#displays .sub { font-size: 12px; color: #bac6d5; }
#displays .warning { color: #ebcb8b; }
#displays button { background: #393f46; box-shadow: none; border: none;
                   padding: 5px 10px; min-height: 23px; border-radius: 7px; }
#displays button:hover { background: #495665; }
#displays button.selected { background: #8fbcbb; }
#displays button.selected label { color: #202c33; font-weight: bold; }
#displays button:disabled label { color: #8b97a5; }
#displays scale trough { background: #505963; min-height: 6px; border: none; }
#displays scale highlight { background: #8fbcbb; border: none; }
#displays scale slider { background: #eceff4; min-height: 15px; min-width: 15px; border: none; }
#displays separator { background: #48505a; }
"""


def label(text, style="sub"):
    item = Gtk.Label(label=text, xalign=0, ellipsize=Pango.EllipsizeMode.END)
    item.get_style_context().add_class(style)
    return item


def button(text, action, selected=False):
    item = Gtk.Button(label=text)
    item.connect("clicked", lambda _: action())
    if selected:
        item.get_style_context().add_class("selected")
    return item


def row(*items):
    box = Gtk.Box(spacing=8)
    for i, item in enumerate(items):
        box.pack_start(item, i == 0, i == 0, 0)
    return box


def combo(options, active):
    item = Gtk.ComboBoxText()
    for key, text in options.items():
        item.append(str(key), text)
    item.set_active_id(str(active))
    return item


class Displays(Gtk.Window):
    def __init__(self):
        super().__init__(title="Displays", resizable=False)
        self.set_name("displays")
        if Layer.is_supported():
            Layer.init_for_window(self)
            Layer.set_namespace(self, "waybar-displays")
            Layer.set_layer(self, Layer.Layer.OVERLAY)
            Layer.set_keyboard_mode(self, Layer.KeyboardMode.ON_DEMAND)
            for edge, margin in [(Layer.Edge.TOP, 32), (Layer.Edge.RIGHT, 10)]:
                Layer.set_anchor(self, edge, True)
                Layer.set_margin(self, edge, margin)
        theme = Gtk.CssProvider()
        theme.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(self.get_screen(), theme, 600)
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin=16)
        self.box.set_size_request(378, -1)
        self.add(self.box)
        self.preview = None
        self.timer = None
        self.slider = None
        self.light = None
        self.connect("key-press-event", self.key)
        self.connect("destroy", self.close_panel)
        self.build()
        self.poll = GLib.timeout_add_seconds(2, self.sync)

    def key(self, widget, event):
        if event.keyval != Gdk.KEY_Escape:
            return False
        if self.preview:
            self.finish(False)
        else:
            self.destroy()
        return True

    def close_panel(self, *_):
        GLib.source_remove(self.poll)
        if self.preview:
            self.finish(False, closing=True)

    def brightness(self):
        try:
            self.light = Backlight()
            level = self.light.percent()
        except (OSError, GLib.Error, ValueError):
            self.box.add(label("Laptop backlight unavailable", "warning"))
            return
        self.readout = label(f"{level}%", "heading")
        self.readout.set_width_chars(5)
        self.box.add(row(label("Laptop brightness", "heading"), self.readout))
        self.slider = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 1, 100, 1)
        self.slider.set_draw_value(False)
        self.slider.set_value(level)
        self.handler = self.slider.connect("value-changed", self.change)
        controls = Gtk.Box(spacing=5)
        controls.pack_start(button("−", lambda: self.step(-5)), False, False, 0)
        controls.pack_start(self.slider, True, True, 0)
        controls.pack_start(button("+", lambda: self.step(5)), False, False, 0)
        self.box.add(controls)

    def step(self, delta):
        self.slider.set_value(self.slider.get_value() + delta)

    def change(self, slider):
        level = round(slider.get_value())
        try:
            self.light.set(level)
            self.readout.set_text(f"{level}%")
            self.notice.set_text("")
        except (GLib.Error, OSError):
            self.notice.set_text("Could not change brightness. Check session access.")

    def sync(self):
        if self.preview:
            return True
        try:
            if self.slider:
                level = self.light.percent()
                with self.slider.handler_block(self.handler):
                    self.slider.set_value(level)
                self.readout.set_text(f"{level}%")
            monitors = outputs()
            if self.signature(monitors) != self.signature(self.monitors):
                self.build()
        except (OSError, ValueError, subprocess.SubprocessError):
            self.notice.set_text("Unable to refresh display status.")
        return True

    @staticmethod
    def signature(monitors):
        fields = ("name", "disabled", "width", "height", "x", "y", "refreshRate",
                  "scale", "transform", "mirrorOf")
        return [tuple(m.get(k) for k in fields) for m in monitors]

    def build(self, message=""):
        for child in self.box.get_children():
            child.destroy()
        self.slider = None
        self.notice = label(message, "warning")
        self.box.add(row(label("Displays", "title"), button("×", self.destroy)))
        self.brightness()
        self.box.add(Gtk.Separator())
        self.monitors = outputs()
        current = layout(self.monitors)
        external = any(not m["name"].startswith("eDP-") for m in self.monitors)
        self.box.add(row(label("Layout", "heading"),
                         label("External display disconnected" if not external else PROFILES[current])))
        grid = Gtk.Grid(column_homogeneous=True, column_spacing=6, row_spacing=6)
        for i, (key, title) in enumerate(PROFILES.items()):
            item = button(title, lambda p=key: self.apply_profile(p), key == current)
            item.set_sensitive(external or key == "laptop-only")
            grid.attach(item, i % 2, i // 2, 2 if key == "mirror" else 1, 1)
        self.box.add(grid)
        self.box.add(Gtk.Separator())
        self.active = {m["name"]: m for m in self.monitors if not m["disabled"]}
        if self.active:
            titles = {n: ("Laptop" if n.startswith("eDP-") else m.get("model") or "Display")
                      + " · " + n for n, m in self.active.items()}
            self.output = combo(titles, next(iter(titles)))
            self.box.add(row(label("Display settings", "heading"), self.output))
            self.details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            self.box.add(self.details)
            self.output.connect("changed", self.select)
            self.select(self.output)
        self.box.add(self.notice)
        self.show_all()

    def apply_profile(self, key):
        try:
            subprocess.run([CONTROLLER, key], check=True, timeout=8)
        except (OSError, subprocess.SubprocessError):
            self.notice.set_text("Could not switch layout. Check display connections.")
            return
        self.build()

    def select(self, selector):
        for child in self.details.get_children():
            child.destroy()
        m = self.active[selector.get_active_id()]
        modes = [s.removesuffix("Hz") for s in m["availableModes"]]
        modes = [s for s in modes if re.fullmatch(r"\d+x\d+@\d+(?:\.\d+)?", s)]
        current = mode(m)
        modes.insert(0, current)
        self.modes = combo({s: s.replace("x", " × ").replace("@", " · ") + " Hz"
                            for s in modes}, current)
        self.details.add(row(label("Resolution & refresh"), self.modes))
        self.scales = Gtk.ComboBoxText()
        self.details.add(row(label("Scale"), self.scales))
        self.modes.connect("changed", self.fill_scales)
        self.fill_scales(self.modes)
        self.rotation = combo(dict(enumerate(ROTATIONS)), m["transform"])
        self.details.add(row(label("Rotation"), self.rotation))
        self.details.add(button("Preview changes", self.test_mode))
        self.details.show_all()

    def fill_scales(self, modes):
        width, height = map(int, modes.get_active_id().split("@")[0].split("x"))
        m = self.active[self.output.get_active_id()]
        want = self.scales.get_active_id() or str(float(m["scale"]))
        self.scales.remove_all()
        for scale in sorted({1.0, 1.25, 1.5, 1.75, 2.0, float(m["scale"])}):
            if all(abs(dim / scale - round(dim / scale)) < 0.001 for dim in (width, height)):
                self.scales.append(str(scale), f"{scale * 100:g}%")
        if not self.scales.set_active_id(want):
            self.scales.set_active_id("1.0")

    def test_mode(self):
        m = self.active[self.output.get_active_id()]
        selection = (self.modes.get_active_id(), float(self.scales.get_active_id()),
                     int(self.rotation.get_active_id()))
        if selection == (mode(m), m["scale"], m["transform"]):
            self.notice.set_text("These settings are already active.")
            return
        try:
            if self.signature(outputs()) != self.signature(self.monitors):
                self.build("Displays changed. Select settings again.")
                return
            configure(m, *selection)
        except (OSError, ValueError, subprocess.SubprocessError):
            self.notice.set_text("Hyprland could not apply these settings.")
            return
        self.preview = m
        self.remaining = 15
        for child in self.box.get_children():
            child.destroy()
        self.box.add(label("Keep these display settings?", "title"))
        self.countdown = label("Reverting in 15 seconds", "warning")
        self.box.add(self.countdown)
        self.box.add(row(button("Revert", lambda: self.finish(False)),
                         button("Keep settings", lambda: self.finish(True), True)))
        self.timer = GLib.timeout_add_seconds(1, self.tick)
        self.show_all()

    def tick(self):
        self.remaining -= 1
        if self.remaining == 0:
            self.timer = None
            self.finish(False)
            return False
        self.countdown.set_text(f"Reverting in {self.remaining} seconds")
        return True

    def finish(self, keep, closing=False):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = None
        m, self.preview = self.preview, None
        message = ""
        if not keep:
            try:
                configure(m, mode(m), m["scale"], m["transform"])
            except (OSError, ValueError, subprocess.SubprocessError):
                message = "Restore failed. Reapply a layout above."
        if not closing:
            self.build(message)


def toggle(app):
    if app.get_windows():
        app.get_windows()[0].destroy()
    else:
        app.add_window(Displays())


if __name__ == "__main__":
    app = Gtk.Application(application_id="local.waybar.Displays")
    app.connect("activate", toggle)
    sys.exit(app.run(None))
