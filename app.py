#!/usr/bin/env python3
"""GTK controller for the connected model 518 mouse."""

from __future__ import annotations

import os
from pathlib import Path
import pwd
import subprocess
import threading

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

from mouseio import (AccessDenied, KEY_CHOICES, MouseError, Status, action_name,
                     discover_devices, read_buttons, read_status, set_518_light_mode,
                     set_518_side_buttons)

from device_profile import target_devices


CSS = b"""
window, .app-root { background: #101b20; color: #f1f5f3; }
label { color: #f1f5f3; }
.muted { color: #a9bcc0; }
.section-title { font-size: 14px; font-weight: 700; color: #b8c9c8; }
.big-number { font-size: 64px; font-weight: 700; letter-spacing: -2px; }
.battery-panel { background: #1d2d31; border-radius: 16px; padding: 16px; }
.light-panel { background: #1d2d31; border-radius: 16px; padding: 16px; }
.buttons-panel { background: #1d2d31; border-radius: 16px; padding: 16px; }
.test-panel { background: #23383b; border-radius: 12px; padding: 16px; }
.status-line { color: #c0d1d0; font-size: 12px; }
.status-error { color: #ffccaa; }
button { background: #2b4144; color: #f1f5f3; border: 0; border-radius: 9px;
         padding: 8px 14px; font-weight: 600; box-shadow: none; }
button:hover { background: #375357; }
button:disabled { background: #263337; color: #8ca2a5; }
.primary { background: #89e5cc; color: #11241f; }
.primary:hover { background: #a6f4de; }
combobox button { background: #233439; color: #f1f5f3; }
.key-picker { background: #233439; border: 1px solid #63878b; border-radius: 8px; }
.key-picker:hover { background: #315055; }
popover.key-popover, .key-popover box { background: #233439; color: #f1f5f3; }
.key-option { border-bottom: 1px solid #385257; }
.key-option:hover, .key-option:selected { background: #375c61; }
entry { background: #233439; color: #f1f5f3; border: 1px solid #446064;
        border-radius: 8px; padding: 8px; }
progressbar trough { min-height: 9px; background: #35494b; border-radius: 8px; }
progressbar progress { min-height: 9px; background: #89e5cc; border-radius: 8px; }
checkbutton label { color: #bfd0cd; }
"""


def label(text: str, css_class: str = "", xalign: float = 0) -> Gtk.Label:
    item = Gtk.Label(label=text, xalign=xalign)
    if css_class:
        item.get_style_context().add_class(css_class)
    item.set_line_wrap(True)
    return item


class KeyPicker(Gtk.MenuButton):
    """A searchable key list with a fixed-height, bordered popover."""

    def __init__(self):
        super().__init__()
        self.items = ("Factory", "Disabled", "Mouse 4", "Mouse 5", *KEY_CHOICES,
                      "Keep current")
        self.active_id = None
        self.set_hexpand(True)
        self.set_label("Choose input ▾")
        self.get_style_context().add_class("key-picker")

        popover = Gtk.Popover.new(self)
        popover.get_style_context().add_class("key-popover")
        popover.set_position(Gtk.PositionType.BOTTOM)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        content.set_border_width(6)
        popover.add(content)
        search = Gtk.SearchEntry()
        search.set_placeholder_text("Find an input")
        content.pack_start(search, False, False, 0)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_size_request(220, 220)
        content.pack_start(scroller, True, True, 0)
        choices = Gtk.ListBox()
        choices.set_activate_on_single_click(True)
        choices.set_selection_mode(Gtk.SelectionMode.SINGLE)
        scroller.add(choices)
        self.row_keys = {}
        for item in self.items:
            row = Gtk.ListBoxRow()
            row.get_style_context().add_class("key-option")
            title = label("Keep current mapping" if item == "Keep current" else item)
            title.set_margin_top(6)
            title.set_margin_bottom(6)
            title.set_margin_start(9)
            title.set_margin_end(9)
            row.add(title)
            choices.add(row)
            self.row_keys[row] = item
        choices.set_filter_func(lambda row: search.get_text().casefold()
                                in self.row_keys[row].casefold())
        search.connect("changed", lambda *_: choices.invalidate_filter())
        choices.connect("row-activated", self.on_row_activated)
        self.set_popover(popover)
        popover.show_all()
        popover.hide()

    def on_row_activated(self, _list, row):
        self.set_active_id(self.row_keys[row])
        self.get_popover().hide()

    def set_active_id(self, item):
        if item not in self.items:
            item = "Keep current"
        self.active_id = item
        self.set_label(("Keep current mapping" if item == "Keep current" else item) + "  ▾")

    def get_active_id(self):
        return self.active_id


class SideButtonsWindow(Gtk.Window):
    """Hardware button mappings, with a small key/button event tester."""

    def __init__(self, parent: Gtk.Window) -> None:
        super().__init__(title="Side buttons")
        self.set_transient_for(parent)
        self.set_default_size(440, 480)
        self.set_resizable(False)
        self.set_border_width(18)
        self.busy = False
        self.device = None
        self.recent_inputs = []
        self.connect("key-press-event", self.on_key_press)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.connect("button-press-event", self.on_button_press)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        root.get_style_context().add_class("app-root")
        self.add(root)
        heading = label("Side buttons")
        heading.set_markup("<span size='x-large' weight='bold'>Side buttons</span>")
        root.pack_start(heading, False, False, 0)
        root.pack_start(label(
            "Assign two distinct keyboard keys for games. The cable is used when connected; otherwise the receiver is used.",
            "muted"), False, False, 0)

        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        panel.get_style_context().add_class("buttons-panel")
        root.pack_start(panel, False, False, 0)
        self.back = self.add_choice(panel, "Back side button")
        self.forward = self.add_choice(panel, "Front side button")
        self.back.set_active_id("F10")
        self.forward.set_active_id("F9")
        panel.pack_start(label("Front: F9 · Back: F10 to start. Pick any two different keys your game accepts.", "muted"),
                         False, False, 0)

        actions = Gtk.Box(spacing=8)
        self.save_button = Gtk.Button(label="Save to mouse")
        self.save_button.get_style_context().add_class("primary")
        self.save_button.connect("clicked", self.on_save)
        actions.pack_start(self.save_button, True, True, 0)
        self.factory_button = Gtk.Button(label="Factory buttons")
        self.factory_button.connect("clicked", self.on_factory)
        actions.pack_start(self.factory_button, False, False, 0)
        self.reload_button = Gtk.Button(label="Reload")
        self.reload_button.connect("clicked", lambda *_: self.load())
        actions.pack_start(self.reload_button, False, False, 0)
        root.pack_start(actions, False, False, 0)

        test = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        test.get_style_context().add_class("test-panel")
        test.pack_start(label("Test what the computer receives", "section-title"), False, False, 0)
        test.pack_start(label("Click here, then press each side button.", "muted"), False, False, 0)
        self.last_input = label("Waiting for a button press")
        test.pack_start(self.last_input, False, False, 0)
        self.test_area = Gtk.EventBox()
        self.test_area.set_can_focus(True)
        self.test_area.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.test_area.connect("button-press-event", self.on_test_click)
        self.test_area.connect("key-press-event", self.on_key_press)
        self.test_area.add(test)
        root.pack_start(self.test_area, False, False, 0)

        linux_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        root.pack_start(linux_box, False, False, 0)
        linux_box.pack_start(label(
            "If the game still sees Back/Forward, apply the chosen keys in Linux too. This needs your system password.",
            "muted"), False, False, 0)
        linux_actions = Gtk.Box(spacing=8)
        linux_box.pack_start(linux_actions, False, False, 0)
        self.linux_button = Gtk.Button(label="Apply game keys in Linux")
        self.linux_button.connect("clicked", self.on_linux_apply)
        linux_actions.pack_start(self.linux_button, True, True, 0)
        self.linux_remove_button = Gtk.Button(label="Remove Linux rule")
        self.linux_remove_button.connect("clicked", self.on_linux_remove)
        linux_actions.pack_start(self.linux_remove_button, False, False, 0)

        self.message = label("Reading current mappings…", "status-line")
        root.pack_start(self.message, False, False, 0)
        self.load()

    def add_choice(self, panel, title):
        row = Gtk.Box(spacing=10)
        name = label(title, "section-title")
        name.set_size_request(145, -1)
        row.pack_start(name, False, False, 0)
        choice = KeyPicker()
        row.pack_start(choice, True, True, 0)
        panel.pack_start(row, False, False, 0)
        return choice

    def active_device(self):
        targets = target_devices()
        paths = [d for d in discover_devices() if (d.vendor_id, d.serial) in targets]
        return paths[0] if paths else None  # Cable first; receiver when unplugged.

    def set_message(self, message, error=False):
        self.message.set_text(message)
        context = self.message.get_style_context()
        if error:
            context.add_class("status-error")
        else:
            context.remove_class("status-error")

    def load(self):
        if self.busy:
            return
        self.device = self.active_device()
        if not self.device:
            self.save_button.set_sensitive(False)
            self.factory_button.set_sensitive(False)
            self.set_message("Connect the cable or 2.4 GHz receiver to save mappings.", True)
            return
        self.busy = True
        self.save_button.set_sensitive(False)
        self.factory_button.set_sensitive(False)

        def worker():
            try:
                result = read_buttons(self.device)
                GLib.idle_add(self.finish_load, result, None)
            except MouseError as exc:
                GLib.idle_add(self.finish_load, None, exc)
        threading.Thread(target=worker, daemon=True).start()

    def finish_load(self, result, error):
        self.busy = False
        if error:
            self.set_message(str(error), True)
            return False
        for choice, entry in ((self.back, result[3]), (self.forward, result[4])):
            name = action_name(entry)
            choice.set_active_id(name if name != "Other device mapping" else "Keep current")
        self.save_button.set_sensitive(True)
        self.factory_button.set_sensitive(True)
        self.set_message(f"Current mappings read through {self.device.connection.lower()}.")
        return False

    def on_save(self, *_):
        if self.busy:
            return
        back, forward = self.back.get_active_id(), self.forward.get_active_id()
        if not back or not forward:
            self.set_message("Choose an action for both side buttons.", True)
            return
        if back == forward and back not in ("Factory", "Disabled", "Keep current"):
            self.set_message("Choose two different inputs so your game can tell them apart.", True)
            return
        self.device = self.active_device()
        if not self.device:
            self.set_message("Connect the cable or 2.4 GHz receiver to save mappings.", True)
            return
        self.busy = True
        self.save_button.set_sensitive(False)
        self.factory_button.set_sensitive(False)
        self.set_message("Saving both side buttons…")

        def worker():
            try:
                result = set_518_side_buttons(self.device, back, forward)
                GLib.idle_add(self.finish_save, result, None)
            except (MouseError, ValueError) as exc:
                GLib.idle_add(self.finish_save, None, exc)
        threading.Thread(target=worker, daemon=True).start()

    def finish_save(self, result, error):
        self.busy = False
        self.save_button.set_sensitive(True)
        self.factory_button.set_sensitive(True)
        if error:
            self.set_message(f"Could not verify mappings: {error}", True)
        else:
            self.back.set_active_id(action_name(result[3]))
            self.forward.set_active_id(action_name(result[4]))
            self.set_message("Saved to mouse. Apply game keys in Linux too for wireless, then reconnect the dongle.")
        return False

    def on_factory(self, *_):
        self.back.set_active_id("Factory")
        self.forward.set_active_id("Factory")
        self.on_save()

    def on_key_press(self, _widget, event):
        name = Gdk.keyval_name(event.keyval) or "unknown key"
        self.record_input(f"Keyboard: {name}")
        return False

    def on_button_press(self, _widget, event):
        if event.button in (4, 5, 8, 9):
            self.record_input(f"Mouse button: {event.button}")
        return False

    def record_input(self, item):
        self.recent_inputs = (self.recent_inputs + [item])[-4:]
        self.last_input.set_text("Received: " + "  ·  ".join(self.recent_inputs))

    def on_test_click(self, _widget, event):
        self.test_area.grab_focus()
        return self.on_button_press(_widget, event)

    def linux_key_name(self, choice):
        if choice in KEY_CHOICES:
            key = choice.lower()
            if key in ("space", "tab", "enter", "escape"):
                return "esc" if key == "escape" else key
            if len(key) == 1 and key.isalnum() or key.startswith("f") and key[1:].isdigit():
                return key
        raise ValueError("For the Linux rule choose F1–F24, a letter, digit, Space, Tab, Enter, or Escape.")

    def run_linux_rule(self, mode, back=None, front=None):
        if self.busy:
            return
        self.busy = True
        self.linux_button.set_sensitive(False)
        self.linux_remove_button.set_sensitive(False)
        self.set_message("Waiting for system authorization…")
        script = Path(__file__).with_name("game-input-fallback.sh")

        def worker():
            try:
                args = ["pkexec", "/bin/bash", str(script), mode]
                if mode == "install":
                    args += [back, front]
                proc = subprocess.run(args, capture_output=True, text=True,
                                      timeout=90, check=False)
                error = None if proc.returncode == 0 else MouseError(
                    "Authorization was cancelled or the Linux rule could not be changed"
                )
            except (OSError, subprocess.TimeoutExpired):
                error = MouseError("Could not finish the Linux game key setup")
            GLib.idle_add(self.finish_linux_rule, mode, error)
        threading.Thread(target=worker, daemon=True).start()

    def finish_linux_rule(self, mode, error):
        self.busy = False
        self.linux_button.set_sensitive(True)
        self.linux_remove_button.set_sensitive(True)
        if error:
            self.set_message(str(error), True)
        elif mode == "install":
            self.set_message("Linux key rule applied. Test both buttons; reconnect the dongle if needed.")
        else:
            self.set_message("Linux key rule removed. Reconnect the dongle if needed.")
        return False

    def on_linux_apply(self, *_):
        try:
            back = self.linux_key_name(self.back.get_active_id())
            front = self.linux_key_name(self.forward.get_active_id())
            if back == front:
                raise ValueError("Choose two different game keys.")
        except ValueError as exc:
            self.set_message(str(exc), True)
            return
        self.run_linux_rule("install", back, front)

    def on_linux_remove(self, *_):
        self.run_linux_rule("remove")


class MouseWindow(Gtk.Window):
    def __init__(self) -> None:
        super().__init__(title="Mouse Light & Battery")
        self.set_default_size(460, 610)
        self.set_resizable(False)
        self.connect("destroy", Gtk.main_quit)
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            self.get_screen(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        self.devices = []
        self.status: Status | None = None
        self.busy = False
        self.low_notified = False
        self.generation = 0
        self.buttons_window = None

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.get_style_context().add_class("app-root")
        root.set_border_width(18)
        self.add(root)

        header_row = Gtk.Box(spacing=10)
        header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        title = label("Mouse Light & Battery")
        title.set_markup("<span size='x-large' weight='bold'>Mouse Light &amp; Battery</span>")
        header.pack_start(title, False, False, 0)
        header.pack_start(label("Model 518  ·  USB and 2.4 GHz", "muted"), False, False, 0)
        header_row.pack_start(header, True, True, 0)
        buttons_button = Gtk.Button(label="Side buttons")
        buttons_button.connect("clicked", self.on_buttons_clicked)
        header_row.pack_end(buttons_button, False, False, 0)
        root.pack_start(header_row, False, False, 0)

        source_row = Gtk.Box(spacing=10)
        source_row.pack_start(label("Read through", "section-title"), False, False, 0)
        self.source = Gtk.ComboBoxText()
        self.source.set_hexpand(True)
        self.source.connect("changed", self.on_source_changed)
        source_row.pack_end(self.source, True, True, 0)
        root.pack_start(source_row, False, False, 4)

        battery = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        battery.get_style_context().add_class("battery-panel")
        battery.pack_start(label("BATTERY", "section-title"), False, False, 0)
        self.percent = label("—%", "big-number")
        battery.pack_start(self.percent, False, False, 0)
        self.bar = Gtk.ProgressBar()
        self.bar.set_fraction(0)
        battery.pack_start(self.bar, False, False, 4)
        self.battery_note = label("Waiting for a reading", "muted")
        battery.pack_start(self.battery_note, False, False, 0)
        root.pack_start(battery, False, False, 0)

        lighting = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        lighting.get_style_context().add_class("light-panel")
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        text.pack_start(label("Mouse light", "section-title"), False, False, 0)
        self.light_state = label("Checking mode…", "muted")
        text.pack_start(self.light_state, False, False, 0)
        lighting.pack_start(text, False, False, 0)
        controls = Gtk.Box(spacing=10)
        self.light_mode_choice = Gtk.ComboBoxText()
        for mode, name in ((0, "Off"), (1, "Steady"), (2, "Breathing")):
            self.light_mode_choice.append(str(mode), name)
        self.light_mode_choice.set_sensitive(False)
        controls.pack_start(self.light_mode_choice, True, True, 0)
        self.light_button = Gtk.Button(label="Apply")
        self.light_button.get_style_context().add_class("primary")
        self.light_button.connect("clicked", self.on_light_clicked)
        self.light_button.set_sensitive(False)
        controls.pack_end(self.light_button, False, False, 0)
        lighting.pack_start(controls, False, False, 0)
        lighting.pack_start(label(
            "The underside red / colorful / off switch can override this software mode.", "muted"
        ), False, False, 0)
        root.pack_start(lighting, False, False, 0)

        self.notify_check = Gtk.CheckButton(label="Notify me below 20% while this app is open")
        self.notify_check.set_active(True)
        root.pack_start(self.notify_check, False, False, 0)

        footer = Gtk.Box(spacing=8)
        self.message = label("", "status-line")
        self.message.set_hexpand(True)
        footer.pack_start(self.message, True, True, 0)
        self.grant_button = Gtk.Button(label="Grant access")
        self.grant_button.connect("clicked", self.on_grant_clicked)
        self.grant_button.set_no_show_all(True)
        footer.pack_end(self.grant_button, False, False, 0)
        self.refresh_button = Gtk.Button(label="Refresh")
        self.refresh_button.connect("clicked", lambda *_: self.refresh())
        footer.pack_end(self.refresh_button, False, False, 0)
        root.pack_start(footer, False, False, 0)

        self.rescan()
        GLib.timeout_add_seconds(60, self.on_tick)

    def selected_device(self):
        index = self.source.get_active()
        return self.devices[index] if 0 <= index < len(self.devices) else None

    def rescan(self):
        previous = self.selected_device()
        targets = target_devices()
        self.devices = [d for d in discover_devices() if (d.vendor_id, d.serial) in targets]
        self.source.handler_block_by_func(self.on_source_changed)
        self.source.remove_all()
        for device in self.devices:
            self.source.append_text(device.connection)
        if self.devices:
            previous_index = next(
                (i for i, device in enumerate(self.devices)
                 if previous and device.vendor_id == previous.vendor_id), 0
            )
            self.source.set_active(previous_index)  # cable first on initial launch
        self.source.handler_unblock_by_func(self.on_source_changed)
        if not self.devices:
            self.set_message("Configure mouse-profile.json, then connect your mouse.", True)
            self.battery_note.set_text("Connect the USB cable or 2.4 GHz receiver.")
        else:
            self.refresh()

    def on_source_changed(self, *_):
        self.status = None
        self.refresh()

    def on_tick(self):
        if not self.busy:
            self.rescan()
        return True

    def set_message(self, text: str, error: bool = False):
        self.message.set_text(text)
        context = self.message.get_style_context()
        if error:
            context.add_class("status-error")
        else:
            context.remove_class("status-error")

    def refresh(self):
        device = self.selected_device()
        if not device or self.busy:
            return
        self.busy = True
        self.generation += 1
        generation = self.generation
        self.refresh_button.set_sensitive(False)
        self.light_button.set_sensitive(False)
        self.light_mode_choice.set_sensitive(False)
        self.set_message("Reading mouse…")

        def worker():
            try:
                result = read_status(device)
                GLib.idle_add(self.finish_read, generation, result, None)
            except MouseError as exc:
                GLib.idle_add(self.finish_read, generation, None, exc)

        threading.Thread(target=worker, daemon=True).start()

    def finish_read(self, generation: int, result: Status | None, error: MouseError | None):
        if generation != self.generation:
            return False
        self.busy = False
        self.refresh_button.set_sensitive(True)
        self.grant_button.hide()
        if error:
            self.status = None
            self.percent.set_text("—%")
            self.bar.set_fraction(0)
            self.light_button.set_sensitive(False)
            self.light_mode_choice.set_sensitive(False)
            self.light_state.set_text("Unavailable")
            if isinstance(error, AccessDenied):
                self.set_message("Device access is needed to read the battery.", True)
                self.battery_note.set_text("Grant access, then read again.")
                self.grant_button.show()
            else:
                self.set_message(str(error), True)
                self.battery_note.set_text("Move or click the mouse, then refresh.")
            return False
        assert result is not None
        self.status = result
        self.percent.set_text(f"{result.battery_percent}%")
        self.bar.set_fraction(result.battery_percent / 100)
        self.battery_note.set_text(
            "Charging via USB" if result.charging else f"Reading through {result.device.connection.lower()}"
        )
        if result.light_mode in (0, 1, 2):
            name = ("Off", "Steady", "Breathing")[result.light_mode]
            self.light_state.set_text(f"Reported: {name} · underside switch may override")
            self.light_mode_choice.set_active_id(str(result.light_mode))
            self.light_mode_choice.set_sensitive(True)
            self.light_button.set_sensitive(True)
        else:
            self.light_state.set_text("Mode could not be verified")
            self.light_button.set_sensitive(False)
            self.light_mode_choice.set_sensitive(False)
        self.set_message("Updated from mouse")
        self.maybe_notify(result)
        return False

    def maybe_notify(self, result: Status):
        percent = result.battery_percent
        if result.charging or percent is None or percent > 25:
            self.low_notified = False
        if percent is None or percent > 20 or result.charging:
            return
        if self.low_notified or not self.notify_check.get_active():
            return
        self.low_notified = True
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            parameters = GLib.Variant(
                "(susssasa{sv}i)",
                ("Mouse Light & Battery", 0, "", "Mouse battery low",
                 f"{percent}% remaining. Connect the USB cable to charge.", [], {}, 8000),
            )
            bus.call_sync("org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                          "org.freedesktop.Notifications", "Notify", parameters,
                          GLib.VariantType.new("(u)"), Gio.DBusCallFlags.NONE, 2000, None)
        except GLib.Error:
            pass

    def on_light_clicked(self, *_):
        device = self.selected_device()
        if not device or not self.status or self.busy:
            return
        chosen = self.light_mode_choice.get_active_id()
        if chosen is None:
            return
        mode = int(chosen)
        self.busy = True
        self.light_button.set_sensitive(False)
        self.light_mode_choice.set_sensitive(False)
        self.refresh_button.set_sensitive(False)
        self.set_message("Changing light…")
        self.generation += 1
        generation = self.generation

        def worker():
            try:
                result = set_518_light_mode(device, mode)
                GLib.idle_add(self.finish_read, generation, result, None)
            except MouseError as exc:
                GLib.idle_add(self.finish_light_error, generation, exc)

        threading.Thread(target=worker, daemon=True).start()

    def finish_light_error(self, generation: int, error: MouseError):
        if generation != self.generation:
            return False
        self.busy = False
        self.refresh_button.set_sensitive(True)
        self.light_button.set_sensitive(False)
        self.light_mode_choice.set_sensitive(False)
        self.light_state.set_text("Change not verified")
        self.set_message(f"{error}. Refresh to check the light.", True)
        return False

    def on_grant_clicked(self, *_):
        if self.busy or not self.devices:
            return
        self.busy = True
        self.grant_button.set_sensitive(False)
        self.set_message("Waiting for system authorization…")
        user = pwd.getpwuid(os.getuid()).pw_name
        paths = [str(device.path) for device in self.devices]

        def worker():
            try:
                proc = subprocess.run(
                    ["pkexec", "/usr/bin/setfacl", "-m", f"u:{user}:rw", *paths],
                    capture_output=True, text=True, timeout=90, check=False,
                )
                error = None if proc.returncode == 0 else MouseError(
                    "Authorization was cancelled or device access could not be granted."
                )
            except (OSError, subprocess.TimeoutExpired):
                error = MouseError("Could not complete the system authorization.")
            GLib.idle_add(self.finish_grant, error)

        threading.Thread(target=worker, daemon=True).start()

    def on_buttons_clicked(self, *_):
        if self.buttons_window and self.buttons_window.get_visible():
            self.buttons_window.present()
            return
        self.buttons_window = SideButtonsWindow(self)
        self.buttons_window.show_all()

    def finish_grant(self, error):
        self.busy = False
        self.grant_button.set_sensitive(True)
        if error:
            self.set_message(str(error), True)
        else:
            self.refresh()
        return False


def main() -> None:
    window = MouseWindow()
    window.show_all()
    window.grant_button.hide()
    Gtk.main()


if __name__ == "__main__":
    main()
