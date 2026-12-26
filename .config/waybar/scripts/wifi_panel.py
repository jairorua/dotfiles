"""Waybar Wi-Fi popover. Use NetworkManager's API to keep secrets out of argv."""
import subprocess

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk, GtkLayerShell as Layer, Pango
from wifi_status import NM, State, check_once, name, wifi_device, wifi_state

Flags = getattr(NM, "80211ApSecurityFlags")
Privacy = getattr(NM, "80211ApFlags").PRIVACY
SECURITY = NM.SETTING_WIRELESS_SECURITY_SETTING_NAME


def security(ap):
    flags = ap.get_rsn_flags() | ap.get_wpa_flags()
    if flags & Flags.KEY_MGMT_SAE:
        return "sae"
    if flags & Flags.KEY_MGMT_PSK:
        return "wpa-psk"
    if flags & (Flags.KEY_MGMT_OWE | Flags.KEY_MGMT_OWE_TM):
        return "owe"
    if flags or ap.get_flags() & Privacy:
        return "advanced"
    return "open"


def new_profile(ap, password):
    mode = security(ap)
    profile = NM.SimpleConnection.new()
    settings = NM.SettingConnection(type="802-11-wireless", id=name(ap),
                                    uuid=NM.utils_uuid_generate())
    settings.add_permission("user", GLib.get_user_name(), None)
    profile.add_setting(settings)
    profile.add_setting(NM.SettingWireless(ssid=ap.get_ssid()))
    if mode != "open":
        wifi_sec = NM.SettingWirelessSecurity(key_mgmt=mode)
        if password:
            wifi_sec.props.psk = password
        profile.add_setting(wifi_sec)
    return profile


def button(text, action, style=None):
    widget = Gtk.Button(label=text)
    widget.connect("clicked", lambda _: action())
    if style:
        widget.get_style_context().add_class(style)
    return widget


def label(text, style=""):
    widget = Gtk.Label(label=text, xalign=0)
    widget.set_ellipsize(Pango.EllipsizeMode.END)
    if style:
        widget.get_style_context().add_class(style)
    return widget


def line(*children):
    row = Gtk.Box(spacing=8)
    for i, child in enumerate(children):
        row.pack_start(child, i == 0, i == 0, 0)
    return row


class Panel(Gtk.Window):
    def __init__(self, client):
        super().__init__(title="Wi-Fi", resizable=False)
        self.client = client
        self.device = wifi_device(client)
        self.pending = None
        self.password = None
        if Layer.is_supported():
            Layer.init_for_window(self)
            Layer.set_namespace(self, "waybar-wifi")
            Layer.set_layer(self, Layer.Layer.OVERLAY)
            Layer.set_keyboard_mode(self, Layer.KeyboardMode.ON_DEMAND)
            for edge, margin in [(Layer.Edge.TOP, 32), (Layer.Edge.RIGHT, 10)]:
                Layer.set_anchor(self, edge, True)
                Layer.set_margin(self, edge, margin)
        self.set_name("wifi")
        theme = Gtk.CssProvider()
        theme.load_from_data(b"""
            #wifi { background: #2b2d2e; border: 1px solid #54636e; border-radius: 12px; }
            #wifi * { font-family: "Noto Sans"; font-size: 13px; color: #eceff4; }
            #wifi .title { font-size: 18px; font-weight: bold; }
            #wifi .muted { color: #b7c2d2; font-size: 12px; }
            #wifi .accent { color: #8fcebd; font-weight: bold; }
            #wifi .warning { color: #ebcb8b; }
            #wifi button, #wifi entry { background: #393f46; border: none; border-radius: 7px;
                box-shadow: none; text-shadow: none; padding: 5px 10px; min-height: 23px; }
            #wifi button:hover { background: #495665; }
            #wifi button.primary { background: #8fbcbb; }
            #wifi button.primary label { color: #202c33; font-weight: bold; }
            #wifi button.primary:hover { background: #a4d6d4; }
            #wifi button.network { background: transparent; padding: 9px 5px; }
            #wifi button.network:hover, #wifi button.network:focus { background: #383f46; }
            #wifi button:disabled label { color: #909aa6; }
            #wifi entry:focus { box-shadow: inset 0 0 0 1px #8fbcbb; }
        """)
        Gtk.StyleContext.add_provider_for_screen(self.get_screen(), theme, 600)
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=16)
        self.box.set_size_request(370, -1)
        self.add(self.box)
        self.connect("key-press-event", self.key)
        self.connect("focus-out-event", self.focus_out)
        self.browse()
        if self.device:
            self.device.connect("notify::last-scan", self.refresh)
            self.device.connect("notify::active-access-point", self.refresh)
            self.device.connect("notify::ip4-connectivity", self.refresh)
            self.device.connect("notify::ip6-connectivity", self.refresh)
        client.connect("notify::wireless-enabled", self.refresh)
        self.scan()

    def key(self, widget, event):
        if event.keyval == Gdk.KEY_Escape:
            if self.password:
                self.browse()
            else:
                self.destroy()
            return True
        return False

    def clear(self):
        if self.password:
            self.password.set_text("")
            self.password = None
        for child in self.box.get_children():
            child.destroy()

    def focus_out(self, *_):
        # Hyprland can move focus to the window in the gap below Waybar.
        # Conceal secrets on focus loss, but leave the panel open.
        if self.password:
            if self.password.get_editable():
                self.password.set_visibility(False)
                self.show_password.set_active(False)
            else:
                self.browse()
        return False

    def refresh(self, *_):
        if not self.pending and not self.password:
            self.browse()

    def scan(self):
        if self.device and self.client.wireless_get_enabled():
            self.device.request_scan_async(None, self.scan_done)

    def scan_done(self, device, result):
        try:
            device.request_scan_finish(result)
        except GLib.Error:
            pass  # The cached list remains useful when scans are rate-limited.

    def settings(self, profile=None):
        args = ["nm-connection-editor"]
        if profile:
            args.append("--edit=" + profile.get_uuid())
        subprocess.Popen(args)
        self.destroy()

    def login(self):
        check_once(self.client, self.device, manual=True)
        self.destroy()

    def radio(self):
        self.client.wireless_set_enabled(not self.client.wireless_get_enabled())

    def browse(self, message=""):
        self.clear()
        on = self.client.wireless_get_enabled()
        self.box.add(line(label("Wi-Fi", "title"), button("Turn off" if on else "Turn on", self.radio),
                          button("×", self.destroy)))
        device = self.device
        active = device.get_active_access_point() if device and on else None
        if active and device.get_state() == NM.DeviceState.ACTIVATED and device.get_active_connection():
            active_profile = device.get_active_connection().get_connection()
            state = wifi_state(self.client, device)
            status = {State.PORTAL: "Sign-in required", State.LIMITED: "Limited access",
                      State.NONE: "No internet"}.get(state, "Connected")
            self.box.add(line(label(name(active), "accent"), label(f"{active.get_strength()}%", "muted")))
            self.box.add(label(status, "warning" if status != "Connected" else "muted"))
            actions = [button("Open sign-in page", self.login, "primary")]
            sec = active_profile.get_setting_wireless_security() if active_profile else None
            if sec and sec.get_key_mgmt() in ("wpa-psk", "sae"):
                actions.append(button("Show password", lambda: self.reveal(active_profile, active)))
            self.box.add(line(*actions))
        if message:
            self.box.add(label(message, "warning"))
        if device and on:
            self.box.add(line(label("Available networks", "muted"), button("Refresh", self.scan)))
            networks = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            scroll = Gtk.ScrolledWindow()
            scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            scroll.set_min_content_height(244)
            scroll.add(networks)
            self.box.add(scroll)
            seen = set()
            if active and active.get_ssid():
                seen.add((active.get_ssid().get_data(), security(active)))
            saved = sorted(device.get_available_connections(),
                           key=lambda p: p.get_setting_connection().get_timestamp(), reverse=True)
            for ap in sorted(device.get_access_points(), key=lambda a: -a.get_strength()):
                if not ap.get_ssid():
                    continue
                mode = security(ap)
                key = (ap.get_ssid().get_data(), mode)
                if key in seen:
                    continue
                seen.add(key)
                profile = next((p for p in saved if ap.connection_valid(p)), None)
                kind = {"open": "Open", "owe": "Enhanced open", "advanced": "Advanced",
                        "sae": "WPA3", "wpa-psk": "Secured"}[mode]
                if profile:
                    kind = "Saved · " + kind
                row = Gtk.Button()
                row.get_style_context().add_class("network")
                row.add(line(label(name(ap)), label(kind, "muted"), label(f"{ap.get_strength()}%")))
                row.connect("clicked", lambda _, a=ap, p=profile: self.select(a, p))
                networks.add(row)
            if not networks.get_children():
                networks.add(label("No other networks found", "muted"))
        else:
            self.box.add(label("Wi-Fi is off" if not on else "No Wi-Fi adapter found", "muted"))
        self.box.add(button("Connection settings", self.settings))
        self.show_all()

    def reveal(self, profile, ap):
        # Only request the current profile's PSK after an explicit button press.
        def still_connected():
            connection = self.device.get_active_connection()
            return (connection is not None and connection.get_connection() == profile
                    and self.device.get_active_access_point() == ap)

        def received(source, result):
            try:
                data = source.get_secrets_finish(result)
                secret = data.unpack().get(SECURITY, {}).get("psk") if data else None
            except GLib.Error:
                secret = None
            if self.password or self.pending or not still_connected():
                return
            if not secret:
                self.browse("Password unavailable. Check connection settings.")
                return
            self.password_page(ap, secret)

        if still_connected():
            profile.get_secrets_async(SECURITY, None, received)
        else:
            self.browse("Wi-Fi connection changed. Try again.")

    def password_page(self, ap, saved=None):
        self.clear()
        self.box.add(line(label(name(ap), "title"), button("×", self.destroy)))
        self.box.add(label("Saved password" if saved else "Wi-Fi password", "muted"))
        self.password = entry = Gtk.Entry(visibility=saved is not None, editable=saved is None)
        entry.set_input_purpose(Gtk.InputPurpose.PASSWORD)
        entry.set_invisible_char("•")
        self.box.add(entry)
        if saved is not None:
            entry.set_text(saved)
            self.box.add(button("Hide password", self.browse))
            GLib.timeout_add_seconds(20, self.hide_secret, entry)
        else:
            self.show_password = toggle = Gtk.CheckButton(label="Show password")
            toggle.connect("toggled", lambda t: entry.set_visibility(t.get_active()))
            self.box.add(toggle)
            error = label("", "warning")
            self.box.add(error)

            def submit():
                text = entry.get_text()
                if not text or (security(ap) == "wpa-psk" and not NM.utils_wpa_psk_valid(text)):
                    error.set_text("Enter a valid password for this network.")
                    return
                self.join(ap, None, text)

            entry.connect("activate", lambda _: submit())
            self.box.add(line(button("Cancel", self.browse), button("Connect", submit, "primary")))
        self.show_all()
        entry.grab_focus()

    def hide_secret(self, entry):
        if self.password is entry:
            self.browse()
        return False

    def select(self, ap, profile):
        if profile:
            self.join(ap, profile)
        elif security(ap) == "advanced":
            self.settings()
        elif security(ap) in ("open", "owe"):
            self.join(ap, None)
        else:
            self.password_page(ap)

    def join(self, ap, profile, password=None):
        self.clear()
        self.pending = ap
        self.box.add(line(label("Connecting…", "title"), button("×", self.destroy)))
        self.box.add(label(name(ap), "accent"))
        self.show_all()

        def failed():
            self.pending = None
            self.browse("Connection failed. Check the network or password.")
            if profile:
                self.box.add(button("Edit saved connection", lambda: self.settings(profile)))
                self.show_all()

        def changed(connection, *_):
            if self.pending != ap:
                return
            state = connection.get_state()
            if state == NM.ActiveConnectionState.ACTIVATED:
                self.pending = None
                self.destroy()
            elif state in (NM.ActiveConnectionState.DEACTIVATING, NM.ActiveConnectionState.DEACTIVATED):
                failed()

        def started(client, result):
            try:
                finish = (client.activate_connection_finish if profile
                          else client.add_and_activate_connection_finish)
                connection = finish(result)
            except GLib.Error:
                failed()
                return
            connection.connect("notify::state", changed)
            changed(connection)

        if profile:
            self.client.activate_connection_async(profile, self.device, ap.get_path(), None, started)
        else:
            self.client.add_and_activate_connection_async(
                new_profile(ap, password), self.device, ap.get_path(), None, started)


def toggle_panel(app):
    windows = app.get_windows()
    if windows:
        windows[0].destroy()
    else:
        app.add_window(Panel(NM.Client.new(None)))


if __name__ == "__main__":
    app = Gtk.Application(application_id="local.waybar.WifiPanel")
    app.connect("activate", toggle_panel)
    app.run(None)
