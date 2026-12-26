"""Waybar network indicator and captive-portal handling."""
import fcntl
import json
import socket
import subprocess
import time
from pathlib import Path

import gi
gi.require_version("NM", "1.0")
from gi.repository import GLib, NM

State = NM.ConnectivityState
# Use plain HTTP so the hotspot can redirect the browser to its own login.
LOGIN_URL = "http://neverssl.com/"
HINT = "\nLeft click: Wi-Fi networks\nRight click: Connection settings"


def open_login():
    subprocess.Popen(["xdg-open", LOGIN_URL], stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


def wifi_device(client):
    devices = [d for d in client.get_devices() if isinstance(d, NM.DeviceWifi)]
    return next((d for d in devices if d.get_active_access_point()), next(iter(devices), None))


def name(ap):
    return NM.utils_ssid_to_utf8(ap.get_ssid().get_data()) if ap.get_ssid() else "Hidden network"


def wifi_state(client, device):
    states = [device.get_connectivity(f) for f in (socket.AF_INET, socket.AF_INET6)]
    for state in (State.PORTAL, State.FULL, State.LIMITED):
        if state in states:
            return state
    return client.get_connectivity()


def portal_check(client, device, cache, launch=open_login, manual=False):
    # A connection's D-Bus path changes even on reconnect to the same SSID.
    active = device.get_active_connection() if device else None
    if not active or device.get_state() != NM.DeviceState.ACTIVATED:
        cache.clear()
        return None
    key = active.get_path()
    now = time.monotonic()
    if cache.get("connection") != key:
        cache.clear()
        cache["connection"] = key
    state = wifi_state(client, device)
    if manual:
        launch()
        cache["opened"] = True
        return state
    # NetworkManager also checks periodically. Recheck promptly after a join
    # or while waiting for the user to finish signing in.
    if "checked" not in cache or (state != State.FULL and now - cache["checked"] >= 15):
        try:
            checked = client.check_connectivity(None)
            cache["checked"] = now
            # Synchronous D-Bus calls may return before the device properties update.
            if (active.get_default() or active.get_default6()) and checked == State.PORTAL:
                state = checked
        except GLib.Error:
            pass
    if state == State.FULL:
        cache.pop("opened", None)
    if state == State.PORTAL and not cache.get("opened") and (
            active.get_default() or active.get_default6()):
        launch()
        cache["opened"] = True
    return state


def check_once(client, device, manual=False):
    # Multiple bars can poll simultaneously. Keep only the activation path,
    # last check time and launch flag in the private per-login runtime dir.
    path = Path(GLib.get_user_runtime_dir()) / "waybar-wifi-state.json"
    with path.open("a+") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        stream.seek(0)
        try:
            cache = json.load(stream)
        except ValueError:
            cache = {}
        state = portal_check(client, device, cache, manual=manual)
        stream.seek(0)
        stream.truncate()
        json.dump(cache, stream)
        return state


def indicator(client):
    device = wifi_device(client)
    state = check_once(client, device)
    ap = device.get_active_access_point() if device else None
    vpn = any(c.get_connection_type() in ("vpn", "wireguard")
              for c in client.get_active_connections())
    if ap and state is not None:
        strength = ap.get_strength()
        icon = ["󰤟", "󰤢", "󰤥", "󰤨"][min(3, strength // 25)]
        tip = f"{name(ap)} • {strength}% signal"
    else:
        state = client.get_connectivity()
        if not client.get_primary_connection():
            return "󰤭", "Wi-Fi off" if not client.wireless_get_enabled() else "Disconnected", "issue"
        icon, tip = "󰈀", "Network connected"
    if vpn:
        tip += " • VPN active"
    if state == State.PORTAL:
        return "", tip + "\nSign-in required • Click to open the Wi-Fi panel", "issue"
    if state in (State.LIMITED, State.NONE):
        return "", tip + "\nLimited access • Try Open sign-in page", "issue"
    return icon, tip, "vpn" if vpn else "online"


if __name__ == "__main__":
    try:
        icon, tip, css = indicator(NM.Client.new(None))
    except (GLib.Error, OSError):
        icon, tip, css = "", "Unable to check network status", "issue"
    print(json.dumps({"text": icon, "tooltip": GLib.markup_escape_text(tip + HINT), "class": css}))
