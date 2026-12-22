#!/usr/bin/env python3
"""GTK4 + Libadwaita companion app for Google Authenticator GNOME Extension.

Provides:
- Live Webcam QR scanner (single otpauth:// & multi-batch otpauth-migration://)
- Wayland Screen-Snip QR scanner (via org.freedesktop.portal.Screenshot)
- Image file QR importer
- Manual Setup Key & URI entry with live OTP preview
- Export / Transfer QR code generator (single & batch for scanning with phone)
- Account manager (edit, reorder, delete, show QR)
"""

from __future__ import annotations

import argparse
import glob
import os
import sys
import threading
import time
import urllib.parse
import uuid
from pathlib import Path

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
gi.require_version('Gdk', '4.0')
gi.require_version('Gst', '1.0')
gi.require_version('GstApp', '1.0')

from gi.repository import Adw, Gdk, Gio, GLib, Gst, Gtk

_HELPER_DIR = Path(__file__).resolve().parent
_VENDOR_DIR = _HELPER_DIR / 'vendor'
_SHARED_DIR = _HELPER_DIR.parent.parent / 'shared'
for _p in (_VENDOR_DIR, _HELPER_DIR, _SHARED_DIR):
    if _p.is_dir() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import otp_core  # noqa: E402

Gst.init(None)

CSS = """
.gauth-window-banner {
    background-color: alpha(@accent_bg_color, 0.14);
    border-radius: 12px;
    padding: 12px 14px;
}
.gauth-camera-frame {
    background-color: #111317;
    border-radius: 14px;
    border: 2px solid alpha(@accent_color, 0.45);
    min-height: 290px;
}
.gauth-camera-detected {
    border: 3px solid #34a853;
}
.gauth-qr-card {
    background-color: #ffffff;
    border-radius: 16px;
    padding: 16px;
}
.gauth-preview-code {
    font-size: 28px;
    font-weight: 700;
    letter-spacing: 2px;
    color: @accent_color;
}
.gauth-pill-badge {
    font-size: 11px;
    font-weight: 700;
    padding: 2px 8px;
    border-radius: 99px;
    background-color: alpha(#34a853, 0.22);
    color: #81c995;
}
.gauth-pill-dup {
    font-size: 11px;
    font-weight: 600;
    padding: 2px 8px;
    border-radius: 99px;
    background-color: alpha(@window_fg_color, 0.12);
    color: alpha(@window_fg_color, 0.65);
}
"""


def list_video_devices() -> list[tuple[str, str]]:
    """Return list of (device_path, human_label) for capture-capable V4L2 devices."""
    devices: list[tuple[str, str]] = []
    # Check V4L2 device capability via sysfs / v4l2 index (skip metadata nodes where index != 0 if possible)
    candidates = sorted(glob.glob('/dev/video*'))
    for dev in candidates:
        name = Path(dev).name
        sys_dir = Path('/sys/class/video4linux') / name
        label = name
        index_path = sys_dir / 'index'
        name_path = sys_dir / 'name'
        if name_path.exists():
            try:
                label = f"{name_path.read_text(encoding='utf-8').strip()} ({dev})"
            except Exception:
                label = dev
        # On Linux UVC webcams, index 0 is video capture and index 1 is metadata
        if index_path.exists():
            try:
                idx = int(index_path.read_text(encoding='utf-8').strip())
                if idx != 0:
                    continue
            except Exception:
                pass
        devices.append((dev, label))

    if not devices and candidates:
        devices.append((candidates[0], candidates[0]))
    return devices


class GAuthHelperWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application, initial_mode: str = 'webcam', target_id: str | None = None):
        super().__init__(application=app, title='Google Authenticator')
        self.set_default_size(680, 640)

        self._initial_mode = initial_mode
        self._target_id = target_id
        self._accounts: list[dict] = []
        self._existing_fps: set[str] = set()

        # Webcam state
        self._pipeline = None
        self._mirror_preview = True
        self._scan_lock = threading.Lock()
        self._scan_busy = False
        self._last_scan_ts = 0.0
        self._collector = otp_core.ImportCollector()
        self._devices = list_video_devices()
        self._selected_device = self._devices[0][0] if self._devices else '/dev/video0'

        # Export state
        self._export_checks: dict[str, Gtk.CheckButton] = {}
        self._export_uris: list[str] = []
        self._export_chunks: list[list[dict]] = []
        self._export_index = 0
        self._single_export_account: dict | None = None
        self._opening_single_export = False

        # Edit state
        self._editing_account_id: str | None = None

        # Live OTP preview timer
        self._preview_timer_id = 0

        self._load_css()
        self._reload_vault()
        self._build_ui()
        self._navigate_initial_mode()

        self.connect('close-request', self._on_close_request)

    def _load_css(self) -> None:
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS.encode('utf-8'))
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(),
            provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

    def _reload_vault(self) -> None:
        try:
            self._accounts = otp_core.load_accounts()
        except Exception as exc:
            self._accounts = []
            print(f'Error loading vault: {exc}', file=sys.stderr)
        self._existing_fps = {otp_core.account_fingerprint(a) for a in self._accounts}

    def _build_ui(self) -> None:
        self._toast_overlay = Adw.ToastOverlay()
        self.set_content(self._toast_overlay)

        toolbar_view = Adw.ToolbarView()
        self._toast_overlay.set_child(toolbar_view)

        header = Adw.HeaderBar()
        self._view_stack = Adw.ViewStack()

        switcher = Adw.ViewSwitcher(stack=self._view_stack, policy=Adw.ViewSwitcherPolicy.WIDE)
        header.set_title_widget(switcher)
        toolbar_view.add_top_bar(header)

        # Pages
        self._webcam_page = self._build_webcam_page()
        self._import_page = self._build_screen_image_page()
        self._manual_page = self._build_manual_page()
        self._export_page = self._build_export_page()
        self._manage_page = self._build_manage_page()

        self._view_stack.add_titled_with_icon(self._webcam_page, 'webcam', 'Scan Webcam', 'camera-photo-symbolic')
        self._view_stack.add_titled_with_icon(self._import_page, 'import', 'Screen / File', 'applets-screenshooter-symbolic')
        self._view_stack.add_titled_with_icon(self._manual_page, 'manual', 'Setup Key', 'dialog-password-symbolic')
        self._view_stack.add_titled_with_icon(self._export_page, 'export', 'Export QR', 'view-grid-symbolic')
        self._view_stack.add_titled_with_icon(self._manage_page, 'manage', 'Manage', 'document-edit-symbolic')

        self._view_stack.connect('notify::visible-child-name', self._on_tab_changed)
        toolbar_view.set_content(self._view_stack)

    def _show_toast(self, title: str, button_label: str | None = None, callback=None) -> None:
        toast = Adw.Toast(title=title, timeout=4)
        if button_label and callback:
            toast.set_button_label(button_label)
            toast.connect('button-clicked', lambda _t: callback())
        self._toast_overlay.add_toast(toast)

    # ------------------------------------------------------------------
    # TAB 1: Live Webcam QR Scanner
    # ------------------------------------------------------------------

    def _build_webcam_page(self) -> Gtk.Widget:
        scrolled = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        clamp = Adw.Clamp(maximum_size=620, margin_top=14, margin_bottom=16, margin_start=16, margin_end=16)
        scrolled.set_child(clamp)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        clamp.set_child(root)

        # Instructions banner
        banner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        banner.add_css_class('gauth-window-banner')
        b_title = Gtk.Label(label='Import from Phone (Google Authenticator Transfer) or Any 2FA QR', xalign=0)
        b_title.add_css_class('heading')
        b_desc = Gtk.Label(
            label='On your phone: Google Authenticator → Menu (☰) → Transfer accounts → Export accounts → hold each QR code up to your webcam.',
            xalign=0,
            wrap=True,
        )
        b_desc.add_css_class('dim-label')
        banner.append(b_title)
        banner.append(b_desc)
        root.append(banner)

        # Camera toolbar
        cam_controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        if self._devices:
            dev_labels = [lbl for _dev, lbl in self._devices]
            self._cam_dropdown = Gtk.DropDown.new_from_strings(dev_labels)
            self._cam_dropdown.set_hexpand(True)
            self._cam_dropdown.connect('notify::selected', self._on_camera_selected)
            cam_controls.append(self._cam_dropdown)
        else:
            no_cam_lbl = Gtk.Label(label='No webcam detected (/dev/video*)', xalign=0, hexpand=True)
            no_cam_lbl.add_css_class('error')
            cam_controls.append(no_cam_lbl)

        self._mirror_switch = Gtk.ToggleButton(label='Mirror', active=True)
        self._mirror_switch.connect('toggled', lambda btn: setattr(self, '_mirror_preview', btn.get_active()))
        cam_controls.append(self._mirror_switch)

        self._cam_toggle_btn = Gtk.Button(label='Stop Camera')
        self._cam_toggle_btn.connect('clicked', self._on_toggle_camera)
        cam_controls.append(self._cam_toggle_btn)
        root.append(cam_controls)

        # Live video frame
        self._cam_frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._cam_frame.add_css_class('gauth-camera-frame')
        self._cam_frame.set_overflow(Gtk.Overflow.HIDDEN)

        self._cam_picture = Gtk.Picture()
        self._cam_picture.set_size_request(-1, 290)
        self._cam_picture.set_content_fit(Gtk.ContentFit.CONTAIN)
        self._cam_frame.append(self._cam_picture)
        root.append(self._cam_frame)

        # Live status & multi-batch progress
        self._cam_status_label = Gtk.Label(label='Point a QR code at the camera…', xalign=0, wrap=True)
        self._cam_status_label.add_css_class('heading')
        root.append(self._cam_status_label)

        self._batch_progress = Gtk.ProgressBar(visible=False, show_text=True)
        root.append(self._batch_progress)

        # Scanned accounts preview list
        self._cam_results_group = Adw.PreferencesGroup(title='Scanned Accounts Ready to Import', visible=False)
        self._cam_results_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self._cam_results_list.add_css_class('boxed-list')
        self._cam_results_group.add(self._cam_results_list)
        root.append(self._cam_results_group)

        # Action bar
        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        self._cam_clear_btn = Gtk.Button(label='Clear Scanned', visible=False)
        self._cam_clear_btn.connect('clicked', lambda _b: self._clear_webcam_collector())
        btn_row.append(self._cam_clear_btn)

        self._cam_import_btn = Gtk.Button(label='Import Accounts', visible=False)
        self._cam_import_btn.add_css_class('suggested-action')
        self._cam_import_btn.connect('clicked', self._on_commit_webcam_import)
        btn_row.append(self._cam_import_btn)
        root.append(btn_row)

        return scrolled

    def _on_camera_selected(self, dropdown, _pspec) -> None:
        idx = dropdown.get_selected()
        if 0 <= idx < len(self._devices):
            self._selected_device = self._devices[idx][0]
            if self._pipeline is not None:
                self._stop_camera()
                self._start_camera()

    def _on_toggle_camera(self, _btn) -> None:
        if self._pipeline is not None:
            self._stop_camera()
        else:
            self._start_camera()

    def _start_camera(self) -> None:
        if self._pipeline is not None:
            return
        if not self._devices:
            self._cam_status_label.set_label('No webcam found. Use "Screen / File" or "Setup Key" tabs.')
            self._cam_toggle_btn.set_label('Retry Camera')
            return

        pipeline_desc = (
            f'v4l2src device={self._selected_device} ! '
            'videoconvert ! '
            'videoscale ! '
            'video/x-raw,format=RGB,width=640,height=480 ! '
            'appsink name=sink emit-signals=true max-buffers=1 drop=true sync=false'
        )
        try:
            pipeline = Gst.parse_launch(pipeline_desc)
        except Exception as exc:
            self._cam_status_label.set_label(f'Failed to open webcam: {exc}')
            self._cam_toggle_btn.set_label('Start Camera')
            return

        sink = pipeline.get_by_name('sink')
        sink.connect('new-sample', self._on_new_camera_sample)

        bus = pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect('message::error', self._on_gst_error)

        ret = pipeline.set_state(Gst.State.PLAYING)
        if ret == Gst.StateChangeReturn.FAILURE:
            pipeline.set_state(Gst.State.NULL)
            self._cam_status_label.set_label(
                f'Could not start camera ({self._selected_device}). It may be busy in another app.'
            )
            self._cam_toggle_btn.set_label('Start Camera')
            return

        self._pipeline = pipeline
        self._cam_toggle_btn.set_label('Stop Camera')
        if not self._collector.accounts:
            self._cam_status_label.set_label('Camera active — hold your phone QR code up to the lens…')

    def _stop_camera(self) -> None:
        if self._pipeline is not None:
            try:
                bus = self._pipeline.get_bus()
                if bus:
                    bus.remove_signal_watch()
                self._pipeline.set_state(Gst.State.NULL)
            except Exception:
                pass
            self._pipeline = None
        self._cam_toggle_btn.set_label('Start Camera')

    def _on_gst_error(self, _bus, msg) -> None:
        err, _dbg = msg.parse_error()
        GLib.idle_add(self._handle_camera_error, str(err))

    def _handle_camera_error(self, message: str) -> bool:
        self._stop_camera()
        self._cam_status_label.set_label(f'Camera error: {message}')
        return GLib.SOURCE_REMOVE

    def _on_new_camera_sample(self, sink):
        sample = sink.emit('pull-sample')
        if not sample:
            return Gst.FlowReturn.OK

        caps = sample.get_caps()
        struct = caps.get_structure(0)
        width = struct.get_value('width')
        height = struct.get_value('height')
        buf = sample.get_buffer()
        ok, map_info = buf.map(Gst.MapFlags.READ)
        if not ok:
            return Gst.FlowReturn.OK

        try:
            raw_bytes = bytes(map_info.data)
        finally:
            buf.unmap(map_info)

        # Schedule QR decode on background thread (throttled ~6 fps)
        now = time.monotonic()
        if now - self._last_scan_ts >= 0.16:
            with self._scan_lock:
                if not self._scan_busy:
                    self._scan_busy = True
                    self._last_scan_ts = now
                    threading.Thread(
                        target=self._decode_frame_worker,
                        args=(raw_bytes, width, height),
                        daemon=True,
                    ).start()

        # Prepare preview bytes (optionally horizontally mirrored for intuitive UX)
        preview_bytes = raw_bytes
        if self._mirror_preview:
            from PIL import Image, ImageOps

            img = Image.frombytes('RGB', (width, height), raw_bytes)
            preview_bytes = ImageOps.mirror(img).tobytes()

        GLib.idle_add(self._update_camera_texture, preview_bytes, width, height)
        return Gst.FlowReturn.OK

    def _update_camera_texture(self, rgb_bytes: bytes, width: int, height: int) -> bool:
        if self._pipeline is None:
            return GLib.SOURCE_REMOVE
        texture = Gdk.MemoryTexture.new(
            width,
            height,
            Gdk.MemoryFormat.R8G8B8,
            GLib.Bytes.new(rgb_bytes),
            width * 3,
        )
        self._cam_picture.set_paintable(texture)
        return GLib.SOURCE_REMOVE

    def _decode_frame_worker(self, rgb_bytes: bytes, width: int, height: int) -> None:
        try:
            texts = otp_core.decode_qr_from_rgb_bytes(rgb_bytes, width, height)
            if texts:
                GLib.idle_add(self._on_webcam_qr_texts, texts)
        except Exception:
            pass
        finally:
            with self._scan_lock:
                self._scan_busy = False

    def _on_webcam_qr_texts(self, texts: list[str]) -> bool:
        any_update = False
        last_error = None
        last_info = None

        for text in texts:
            try:
                info = self._collector.add_uri(text)
                if info['status'] == 'ok':
                    any_update = True
                    last_info = info
            except Exception as exc:
                last_error = str(exc)

        if any_update and last_info:
            self._flash_camera_success()
            self._refresh_webcam_collector_ui(last_info)
        elif last_error and not self._collector.accounts:
            self._cam_status_label.set_label(f'Ignored QR: {last_error}')

        return GLib.SOURCE_REMOVE

    def _flash_camera_success(self) -> None:
        self._cam_frame.add_css_class('gauth-camera-detected')
        GLib.timeout_add(700, lambda: (self._cam_frame.remove_css_class('gauth-camera-detected'), False)[1])

    def _refresh_webcam_collector_ui(self, last_info: dict | None = None) -> None:
        # Clear list box
        while True:
            row = self._cam_results_list.get_first_child()
            if row is None:
                break
            self._cam_results_list.remove(row)

        accounts = self._collector.accounts
        new_count = 0
        for acc in accounts:
            is_dup = otp_core.account_fingerprint(acc) in self._existing_fps
            if not is_dup:
                new_count += 1
            row = Adw.ActionRow(
                title=acc['issuer'] or acc['name'],
                subtitle=acc['name'] if acc['issuer'] else f"{acc['type'].upper()} · {acc['digits']} digits",
            )
            badge = Gtk.Label(label='Already in Vault' if is_dup else 'New')
            badge.add_css_class('gauth-pill-dup' if is_dup else 'gauth-pill-badge')
            badge.set_valign(Gtk.Align.CENTER)
            row.add_suffix(badge)
            self._cam_results_list.append(row)

        has_any = len(accounts) > 0
        self._cam_results_group.set_visible(has_any)
        self._cam_clear_btn.set_visible(has_any)
        self._cam_import_btn.set_visible(has_any)
        self._cam_import_btn.set_label(
            f'Import {new_count} New Account{"s" if new_count != 1 else ""}'
            if new_count > 0
            else 'All Already Imported'
        )
        self._cam_import_btn.set_sensitive(new_count > 0)

        if last_info and last_info.get('batchSize', 1) > 1:
            done = last_info['batchScannedCount']
            total = last_info['batchSize']
            self._batch_progress.set_visible(True)
            self._batch_progress.set_fraction(min(1.0, done / total))
            self._batch_progress.set_text(f'Scanned {done} of {total} transfer QR codes')
            if done < total:
                self._cam_status_label.set_label(
                    f'QR {done} of {total} scanned! Swipe to the next QR code on your phone…'
                )
            else:
                self._cam_status_label.set_label(
                    f'All {total} transfer QR codes scanned ({len(accounts)} accounts found)!'
                )
        elif has_any:
            self._batch_progress.set_visible(False)
            self._cam_status_label.set_label(
                f'Scanned {len(accounts)} account{"s" if len(accounts) != 1 else ""} — click Import to save to GNOME Keyring.'
            )

    def _clear_webcam_collector(self) -> None:
        self._collector.reset()
        self._batch_progress.set_visible(False)
        self._cam_status_label.set_label('Point a QR code at the camera…')
        self._refresh_webcam_collector_ui()

    def _on_commit_webcam_import(self, _btn) -> None:
        self._commit_imported_accounts(self._collector.accounts)
        self._clear_webcam_collector()

    # ------------------------------------------------------------------
    # TAB 2: Screen Snip & Image File QR Import
    # ------------------------------------------------------------------

    def _build_screen_image_page(self) -> Gtk.Widget:
        scrolled = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        clamp = Adw.Clamp(maximum_size=620, margin_top=16, margin_bottom=16, margin_start=16, margin_end=16)
        scrolled.set_child(clamp)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        clamp.set_child(root)

        self._file_collector = otp_core.ImportCollector()

        # Action cards
        group = Adw.PreferencesGroup(
            title='Import QR Codes Without Webcam',
            description='Snip any 2FA QR code directly from your browser, or open screenshots/photos of Google Authenticator export QR codes.',
        )

        screen_row = Adw.ActionRow(
            title='Scan QR Code from Screen',
            subtitle='Opens Ubuntu interactive screenshot selector (area, window, or screen)',
        )
        screen_btn = Gtk.Button(label='Capture Screen', valign=Gtk.Align.CENTER)
        screen_btn.add_css_class('suggested-action')
        screen_btn.connect('clicked', lambda _b: self._trigger_screen_capture())
        screen_row.add_suffix(screen_btn)
        group.add(screen_row)

        img_row = Adw.ActionRow(
            title='Import QR from Image File(s)',
            subtitle='Supports PNG, JPEG, WebP — select multiple files for multi-QR exports',
        )
        img_btn = Gtk.Button(label='Choose Images…', valign=Gtk.Align.CENTER)
        img_btn.connect('clicked', lambda _b: self._trigger_image_picker())
        img_row.add_suffix(img_btn)
        group.add(img_row)

        root.append(group)

        self._import_status = Gtk.Label(label='', xalign=0, wrap=True)
        self._import_status.add_css_class('heading')
        root.append(self._import_status)

        self._import_results_group = Adw.PreferencesGroup(title='Discovered Accounts', visible=False)
        self._import_results_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self._import_results_list.add_css_class('boxed-list')
        self._import_results_group.add(self._import_results_list)
        root.append(self._import_results_group)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        self._import_clear_btn = Gtk.Button(label='Clear', visible=False)
        self._import_clear_btn.connect('clicked', lambda _b: self._clear_file_collector())
        btn_row.append(self._import_clear_btn)

        self._import_commit_btn = Gtk.Button(label='Import Accounts', visible=False)
        self._import_commit_btn.add_css_class('suggested-action')
        self._import_commit_btn.connect('clicked', self._on_commit_file_import)
        btn_row.append(self._import_commit_btn)
        root.append(btn_row)

        return scrolled

    def _trigger_screen_capture(self) -> None:
        self._import_status.set_label('Select the area or screen containing the QR code…')
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            unique_name = bus.get_unique_name().lstrip(':').replace('.', '_')
            token = f'gauth_{uuid.uuid4().hex[:12]}'
            req_path = f'/org/freedesktop/portal/desktop/request/{unique_name}/{token}'

            sub_id_holder = [0]

            def on_response(_conn, _sender, _path, _iface, _sig, params):
                if sub_id_holder[0]:
                    bus.signal_unsubscribe(sub_id_holder[0])
                    sub_id_holder[0] = 0
                code, results = params.unpack()
                if code != 0:
                    self._import_status.set_label('Screen capture cancelled.')
                    return
                uri = results.get('uri')
                if not uri:
                    self._import_status.set_label('No screenshot returned by desktop portal.')
                    return
                parsed = urllib.parse.urlparse(uri)
                file_path = urllib.parse.unquote(parsed.path)
                self._decode_image_paths([file_path], source_label='screenshot')

            sub_id_holder[0] = bus.signal_subscribe(
                'org.freedesktop.portal.Desktop',
                'org.freedesktop.portal.Request',
                'Response',
                req_path,
                None,
                Gio.DBusSignalFlags.NONE,
                on_response,
            )

            options = {
                'handle_token': GLib.Variant('s', token),
                'interactive': GLib.Variant('b', True),
            }
            bus.call_sync(
                'org.freedesktop.portal.Desktop',
                '/org/freedesktop/portal/desktop',
                'org.freedesktop.portal.Screenshot',
                'Screenshot',
                GLib.Variant('(sa{sv})', ('', options)),
                None,
                Gio.DBusCallFlags.NONE,
                -1,
                None,
            )
        except Exception as exc:
            self._import_status.set_label(f'Screen capture failed: {exc}')

    def _trigger_image_picker(self) -> None:
        dialog = Gtk.FileDialog(title='Select QR Code Image(s)')
        img_filter = Gtk.FileFilter()
        img_filter.set_name('Images (PNG, JPEG, WebP, BMP)')
        for mime in ('image/png', 'image/jpeg', 'image/webp', 'image/bmp'):
            img_filter.add_mime_type(mime)
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(img_filter)
        dialog.set_filters(filters)
        dialog.open_multiple(self, None, self._on_images_chosen)

    def _on_images_chosen(self, dialog, result) -> None:
        try:
            files = dialog.open_multiple_finish(result)
        except GLib.Error:
            return
        paths = []
        for i in range(files.get_n_items()):
            gfile = files.get_item(i)
            p = gfile.get_path()
            if p:
                paths.append(p)
        if paths:
            self._decode_image_paths(paths, source_label='image')

    def _decode_image_paths(self, paths: list[str], source_label: str = 'image') -> None:
        found_any = False
        errors = []
        for p in paths:
            try:
                texts = otp_core.decode_qr_from_file(p)
                if not texts:
                    errors.append(f'No QR code found in {Path(p).name}')
                    continue
                for text in texts:
                    try:
                        info = self._file_collector.add_uri(text)
                        if info['status'] == 'ok':
                            found_any = True
                    except Exception as exc:
                        errors.append(str(exc))
            except Exception as exc:
                errors.append(f'Could not read {Path(p).name}: {exc}')

        self._refresh_file_collector_ui()
        if found_any:
            self._import_status.set_label(
                f'Decoded {len(self._file_collector.accounts)} account(s) from {source_label}!'
            )
        elif errors:
            self._import_status.set_label(errors[0])
        else:
            self._import_status.set_label('Those QR code(s) were already scanned.')

    def _refresh_file_collector_ui(self) -> None:
        while True:
            row = self._import_results_list.get_first_child()
            if row is None:
                break
            self._import_results_list.remove(row)

        accounts = self._file_collector.accounts
        new_count = 0
        for acc in accounts:
            is_dup = otp_core.account_fingerprint(acc) in self._existing_fps
            if not is_dup:
                new_count += 1
            row = Adw.ActionRow(
                title=acc['issuer'] or acc['name'],
                subtitle=acc['name'] if acc['issuer'] else f"{acc['type'].upper()} · {acc['digits']} digits",
            )
            badge = Gtk.Label(label='Already in Vault' if is_dup else 'New')
            badge.add_css_class('gauth-pill-dup' if is_dup else 'gauth-pill-badge')
            badge.set_valign(Gtk.Align.CENTER)
            row.add_suffix(badge)
            self._import_results_list.append(row)

        has_any = len(accounts) > 0
        self._import_results_group.set_visible(has_any)
        self._import_clear_btn.set_visible(has_any)
        self._import_commit_btn.set_visible(has_any)
        self._import_commit_btn.set_label(
            f'Import {new_count} New Account{"s" if new_count != 1 else ""}'
            if new_count > 0
            else 'All Already Imported'
        )
        self._import_commit_btn.set_sensitive(new_count > 0)

    def _clear_file_collector(self) -> None:
        self._file_collector.reset()
        self._import_status.set_label('')
        self._refresh_file_collector_ui()

    def _on_commit_file_import(self, _btn) -> None:
        self._commit_imported_accounts(self._file_collector.accounts)
        self._clear_file_collector()

    def _commit_imported_accounts(self, incoming: list[dict]) -> None:
        self._reload_vault()
        merged = otp_core.merge_accounts(self._accounts, incoming)
        try:
            otp_core.save_accounts(merged['accounts'], touch_marker=True)
            self._reload_vault()
            self._refresh_manage_list()
            self._refresh_export_selection_list()
            added = merged['added']
            skipped = merged['skipped']
            msg = f"Imported {added} account{'s' if added != 1 else ''}"
            if skipped:
                msg += f' ({skipped} duplicate{"s" if skipped != 1 else ""} skipped)'
            self._show_toast(msg)
        except Exception as exc:
            self._show_toast(f'Failed to save to Keyring: {exc}')

    # ------------------------------------------------------------------
    # TAB 3: Manual Setup Key / Paste URI
    # ------------------------------------------------------------------

    def _build_manual_page(self) -> Gtk.Widget:
        scrolled = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        clamp = Adw.Clamp(maximum_size=560, margin_top=16, margin_bottom=16, margin_start=16, margin_end=16)
        scrolled.set_child(clamp)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        clamp.set_child(root)

        # Manual key form (matches Google Authenticator's "Enter a setup key")
        form_group = Adw.PreferencesGroup(
            title='Enter a Setup Key',
            description='Same fields as Google Authenticator on your phone.',
        )

        self._m_issuer = Adw.EntryRow(title='Service / Issuer (e.g. GitHub, Google)')
        self._m_name = Adw.EntryRow(title='Account Name (e.g. you@email.com)')
        self._m_secret = Adw.EntryRow(title='Your Key (Base32 Secret)')
        self._m_secret.connect('changed', lambda _e: self._update_manual_preview())

        self._m_type = Adw.ComboRow(title='Type of Key')
        self._m_type.set_model(Gtk.StringList.new(['Time based (TOTP)', 'Counter based (HOTP)']))
        self._m_type.connect('notify::selected', lambda _c, _p: self._update_manual_preview())

        form_group.add(self._m_issuer)
        form_group.add(self._m_name)
        form_group.add(self._m_secret)
        form_group.add(self._m_type)
        root.append(form_group)

        # Advanced expander
        adv_group = Adw.PreferencesGroup()
        adv_exp = Adw.ExpanderRow(title='Advanced Options', subtitle='Algorithm, digits, period / counter')
        self._m_algo = Adw.ComboRow(title='Algorithm')
        self._m_algo.set_model(Gtk.StringList.new(['SHA1 (Default)', 'SHA256', 'SHA512']))
        self._m_algo.connect('notify::selected', lambda _c, _p: self._update_manual_preview())

        self._m_digits = Adw.ComboRow(title='Digits')
        self._m_digits.set_model(Gtk.StringList.new(['6 digits (Default)', '8 digits']))
        self._m_digits.connect('notify::selected', lambda _c, _p: self._update_manual_preview())

        self._m_period = Adw.SpinRow.new_with_range(5, 300, 5)
        self._m_period.set_title('Period (seconds, TOTP)')
        self._m_period.set_value(30)
        self._m_period.connect('notify::value', lambda _s, _p: self._update_manual_preview())

        self._m_counter = Adw.SpinRow.new_with_range(0, 1000000, 1)
        self._m_counter.set_title('Initial Counter (HOTP)')
        self._m_counter.set_value(0)
        self._m_counter.connect('notify::value', lambda _s, _p: self._update_manual_preview())

        adv_exp.add_row(self._m_algo)
        adv_exp.add_row(self._m_digits)
        adv_exp.add_row(self._m_period)
        adv_exp.add_row(self._m_counter)
        adv_group.add(adv_exp)
        root.append(adv_group)

        # Live code preview box
        preview_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        preview_box.add_css_class('gauth-window-banner')
        p_left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        p_left.append(Gtk.Label(label='Live Code Preview', xalign=0))
        self._m_preview_hint = Gtk.Label(label='Enter a valid Base32 secret key to preview', xalign=0)
        self._m_preview_hint.add_css_class('dim-label')
        p_left.append(self._m_preview_hint)
        preview_box.append(p_left)

        self._m_preview_code = Gtk.Label(label='--- ---')
        self._m_preview_code.add_css_class('gauth-preview-code')
        preview_box.append(self._m_preview_code)
        root.append(preview_box)

        add_btn = Gtk.Button(label='Add Account', halign=Gtk.Align.END)
        add_btn.add_css_class('suggested-action')
        add_btn.add_css_class('pill')
        add_btn.connect('clicked', self._on_add_manual_account)
        root.append(add_btn)

        # Direct URI paste section
        uri_group = Adw.PreferencesGroup(
            title='Or Paste an otpauth:// / otpauth-migration:// URI',
            description='Paste one or multiple URIs (one per line).',
        )
        self._uri_entry = Adw.EntryRow(title='otpauth://totp/… or otpauth-migration://offline?data=…')
        uri_btn = Gtk.Button(label='Import URI', valign=Gtk.Align.CENTER)
        uri_btn.connect('clicked', self._on_import_pasted_uri)
        self._uri_entry.add_suffix(uri_btn)
        uri_group.add(self._uri_entry)
        root.append(uri_group)

        self._preview_timer_id = GLib.timeout_add(1000, self._tick_manual_preview)
        return scrolled

    def _get_manual_form_values(self) -> dict:
        algos = ['SHA1', 'SHA256', 'SHA512']
        return {
            'issuer': self._m_issuer.get_text().strip(),
            'name': self._m_name.get_text().strip(),
            'secret': self._m_secret.get_text().strip(),
            'type': 'hotp' if self._m_type.get_selected() == 1 else 'totp',
            'algorithm': algos[self._m_algo.get_selected()],
            'digits': 8 if self._m_digits.get_selected() == 1 else 6,
            'period': int(self._m_period.get_value()),
            'counter': int(self._m_counter.get_value()),
        }

    def _tick_manual_preview(self) -> bool:
        if self._view_stack.get_visible_child_name() == 'manual':
            self._update_manual_preview()
        return GLib.SOURCE_CONTINUE

    def _update_manual_preview(self) -> None:
        vals = self._get_manual_form_values()
        if not vals['secret']:
            self._m_preview_code.set_label('--- ---')
            self._m_preview_hint.set_label('Enter a valid Base32 secret key to preview')
            return
        try:
            acc = otp_core.normalize_account({**vals, 'name': vals['name'] or 'Preview'})
            code = otp_core.generate_account_code(acc)
            self._m_preview_code.set_label(otp_core.format_code(code))
            if acc['type'] == 'totp':
                rem = acc['period'] - (int(time.time()) % acc['period'])
                self._m_preview_hint.set_label(f"Valid key · refreshes in {rem}s")
            else:
                self._m_preview_hint.set_label(f"Valid HOTP key · counter #{acc['counter']}")
        except Exception as exc:
            self._m_preview_code.set_label('--- ---')
            self._m_preview_hint.set_label(str(exc))

    def _on_add_manual_account(self, _btn) -> None:
        vals = self._get_manual_form_values()
        if not vals['name'] and not vals['issuer']:
            self._show_toast('Please enter an account name or service issuer.')
            return
        try:
            acc = otp_core.normalize_account(vals)
        except Exception as exc:
            self._show_toast(str(exc))
            return

        self._reload_vault()
        merged = otp_core.merge_accounts(self._accounts, [acc])
        if merged['added'] == 0:
            self._show_toast('This account already exists in your vault.')
            return
        try:
            otp_core.save_accounts(merged['accounts'], touch_marker=True)
            self._reload_vault()
            self._refresh_manage_list()
            self._refresh_export_selection_list()
            self._m_issuer.set_text('')
            self._m_name.set_text('')
            self._m_secret.set_text('')
            self._update_manual_preview()
            self._show_toast(
                f"Added {acc['issuer'] or acc['name']}!",
                button_label='Show QR for Phone',
                callback=lambda a=acc: self._open_single_export(a),
            )
        except Exception as exc:
            self._show_toast(f'Error saving account: {exc}')

    def _on_import_pasted_uri(self, _btn) -> None:
        raw = self._uri_entry.get_text().strip()
        if not raw:
            return
        try:
            parsed = otp_core.parse_any_uri(raw)
        except Exception as exc:
            self._show_toast(str(exc))
            return
        self._commit_imported_accounts(parsed['accounts'])
        self._uri_entry.set_text('')

    # ------------------------------------------------------------------
    # TAB 4: Export / Transfer Accounts to Phone (QR Code Generator)
    # ------------------------------------------------------------------

    def _build_export_page(self) -> Gtk.Widget:
        self._export_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)

        # Sub-page A: Select accounts for Transfer QR (like Google Authenticator "Export accounts")
        sel_scroll = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        sel_clamp = Adw.Clamp(maximum_size=600, margin_top=14, margin_bottom=16, margin_start=16, margin_end=16)
        sel_scroll.set_child(sel_clamp)
        sel_root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        sel_clamp.set_child(sel_root)

        banner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        banner.add_css_class('gauth-window-banner')
        t = Gtk.Label(label='Transfer Accounts to Your Phone', xalign=0)
        t.add_css_class('heading')
        d = Gtk.Label(
            label='Select accounts to generate Google Authenticator Transfer QR code(s). Scan them on your phone via Menu (☰) → Transfer accounts → Import accounts.',
            xalign=0,
            wrap=True,
        )
        d.add_css_class('dim-label')
        banner.append(t)
        banner.append(d)
        sel_root.append(banner)

        top_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        sel_all_btn = Gtk.Button(label='Select All')
        sel_all_btn.connect('clicked', lambda _b: self._set_all_export_checks(True))
        sel_none_btn = Gtk.Button(label='Deselect All')
        sel_none_btn.connect('clicked', lambda _b: self._set_all_export_checks(False))
        top_bar.append(sel_all_btn)
        top_bar.append(sel_none_btn)
        sel_root.append(top_bar)

        self._export_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self._export_list.add_css_class('boxed-list')
        sel_root.append(self._export_list)

        self._export_empty_lbl = Gtk.Label(label='No accounts stored yet.', visible=False)
        self._export_empty_lbl.add_css_class('dim-label')
        sel_root.append(self._export_empty_lbl)

        gen_btn = Gtk.Button(label='Generate Transfer QR Code(s)', halign=Gtk.Align.END)
        gen_btn.add_css_class('suggested-action')
        gen_btn.add_css_class('pill')
        gen_btn.connect('clicked', self._on_generate_batch_export)
        self._export_gen_btn = gen_btn
        sel_root.append(gen_btn)

        # Sub-page B: QR Display view
        qr_scroll = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        qr_clamp = Adw.Clamp(maximum_size=540, margin_top=14, margin_bottom=16, margin_start=16, margin_end=16)
        qr_scroll.set_child(qr_clamp)
        qr_root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, halign=Gtk.Align.CENTER)
        qr_clamp.set_child(qr_root)

        self._qr_title = Gtk.Label(label='Scan with Google Authenticator', wrap=True)
        self._qr_title.add_css_class('title-2')
        qr_root.append(self._qr_title)

        self._qr_subtitle = Gtk.Label(label='', wrap=True, justify=Gtk.Justification.CENTER)
        self._qr_subtitle.add_css_class('dim-label')
        qr_root.append(self._qr_subtitle)

        qr_card = Gtk.Box(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        qr_card.add_css_class('gauth-qr-card')
        self._qr_picture = Gtk.Picture()
        self._qr_picture.set_size_request(290, 290)
        self._qr_picture.set_content_fit(Gtk.ContentFit.CONTAIN)
        qr_card.append(self._qr_picture)
        qr_root.append(qr_card)

        self._qr_accounts_lbl = Gtk.Label(label='', wrap=True, justify=Gtk.Justification.CENTER)
        self._qr_accounts_lbl.add_css_class('dim-label')
        qr_root.append(self._qr_accounts_lbl)

        nav_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.CENTER)
        self._qr_back_btn = Gtk.Button(label='Back to Selection')
        self._qr_back_btn.connect('clicked', lambda _b: self._export_stack.set_visible_child_name('select'))
        self._qr_prev_btn = Gtk.Button(label='Previous QR')
        self._qr_prev_btn.connect('clicked', lambda _b: self._step_export_qr(-1))
        self._qr_next_btn = Gtk.Button(label='Next QR')
        self._qr_next_btn.add_css_class('suggested-action')
        self._qr_next_btn.connect('clicked', lambda _b: self._step_export_qr(1))

        nav_row.append(self._qr_back_btn)
        nav_row.append(self._qr_prev_btn)
        nav_row.append(self._qr_next_btn)
        qr_root.append(nav_row)

        self._export_stack.add_named(sel_scroll, 'select')
        self._export_stack.add_named(qr_scroll, 'qr')
        self._refresh_export_selection_list()
        return self._export_stack

    def _refresh_export_selection_list(self) -> None:
        while True:
            row = self._export_list.get_first_child()
            if row is None:
                break
            self._export_list.remove(row)
        self._export_checks.clear()

        has_accounts = len(self._accounts) > 0
        self._export_empty_lbl.set_visible(not has_accounts)
        self._export_list.set_visible(has_accounts)
        self._export_gen_btn.set_sensitive(has_accounts)

        for acc in self._accounts:
            row = Adw.ActionRow(
                title=acc['issuer'] or acc['name'],
                subtitle=acc['name'] if acc['issuer'] else acc['type'].upper(),
            )
            chk = Gtk.CheckButton(active=True, valign=Gtk.Align.CENTER)
            row.add_prefix(chk)
            row.set_activatable_widget(chk)
            self._export_checks[acc['id']] = chk
            self._export_list.append(row)

    def _set_all_export_checks(self, state: bool) -> None:
        for chk in self._export_checks.values():
            chk.set_active(state)

    def _on_generate_batch_export(self, _btn) -> None:
        selected = [a for a in self._accounts if self._export_checks.get(a['id']) and self._export_checks[a['id']].get_active()]
        if not selected:
            self._show_toast('Select at least one account to export.')
            return

        self._single_export_account = None
        self._export_uris = otp_core.encode_migration_uris(selected, max_per_batch=10)
        self._export_chunks = [selected[i:i + 10] for i in range(0, len(selected), 10)]
        self._export_index = 0
        self._render_current_export_qr()
        self._export_stack.set_visible_child_name('qr')

    def _open_single_export(self, account: dict) -> None:
        self._opening_single_export = True
        try:
            self._single_export_account = account
            self._export_uris = [otp_core.build_otpauth_uri(account)]
            self._export_chunks = [[account]]
            self._export_index = 0
            self._view_stack.set_visible_child_name('export')
            self._render_current_export_qr()
            self._export_stack.set_visible_child_name('qr')
        finally:
            self._opening_single_export = False

    def _step_export_qr(self, delta: int) -> None:
        nxt = self._export_index + delta
        if 0 <= nxt < len(self._export_uris):
            self._export_index = nxt
            self._render_current_export_qr()

    def _render_current_export_qr(self) -> None:
        if not self._export_uris:
            return
        uri = self._export_uris[self._export_index]
        chunk = self._export_chunks[self._export_index]
        total = len(self._export_uris)

        if self._single_export_account:
            acc = self._single_export_account
            self._qr_title.set_label(acc['issuer'] or acc['name'])
            self._qr_subtitle.set_label(
                'In Google Authenticator on your phone, tap + → Scan a QR code'
            )
            self._qr_accounts_lbl.set_label(acc['name'] if acc['issuer'] else '')
        else:
            self._qr_title.set_label(f'Transfer QR Code ({self._export_index + 1} of {total})')
            self._qr_subtitle.set_label(
                'In Google Authenticator: Menu (☰) → Transfer accounts → Import accounts → Scan QR code'
            )
            names = ', '.join((a['issuer'] or a['name']) for a in chunk)
            self._qr_accounts_lbl.set_label(f'Contains {len(chunk)} account(s): {names}')

        png_bytes = otp_core.render_qr_png_bytes(uri, scale=8, border=4)
        tex = Gdk.Texture.new_from_bytes(GLib.Bytes.new(png_bytes))
        self._qr_picture.set_paintable(tex)

        self._qr_prev_btn.set_visible(total > 1)
        self._qr_next_btn.set_visible(total > 1)
        self._qr_prev_btn.set_sensitive(self._export_index > 0)
        self._qr_next_btn.set_sensitive(self._export_index < total - 1)

    # ------------------------------------------------------------------
    # TAB 5: Manage & Edit Accounts
    # ------------------------------------------------------------------

    def _build_manage_page(self) -> Gtk.Widget:
        self._manage_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)

        # Sub-page A: Account list
        list_scroll = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        list_clamp = Adw.Clamp(maximum_size=620, margin_top=14, margin_bottom=16, margin_start=16, margin_end=16)
        list_scroll.set_child(list_clamp)
        list_root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        list_clamp.set_child(list_root)

        self._manage_group = Adw.PreferencesGroup(
            title='Stored Accounts (GNOME Keyring)',
            description='Edit labels, reorder how accounts appear in the top bar dropdown, show a QR code, or remove accounts.',
        )
        self._manage_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self._manage_list.add_css_class('boxed-list')
        self._manage_group.add(self._manage_list)
        list_root.append(self._manage_group)

        self._manage_empty_lbl = Gtk.Label(label='No accounts yet. Scan a QR code or enter a setup key to begin.', visible=False)
        self._manage_empty_lbl.add_css_class('dim-label')
        list_root.append(self._manage_empty_lbl)

        # Sub-page B: Edit account form
        edit_scroll = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        edit_clamp = Adw.Clamp(maximum_size=540, margin_top=16, margin_bottom=16, margin_start=16, margin_end=16)
        edit_scroll.set_child(edit_clamp)
        edit_root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        edit_clamp.set_child(edit_root)

        edit_group = Adw.PreferencesGroup(title='Edit Account')
        self._e_issuer = Adw.EntryRow(title='Service / Issuer')
        self._e_name = Adw.EntryRow(title='Account Name')
        self._e_counter = Adw.SpinRow.new_with_range(0, 10000000, 1)
        self._e_counter.set_title('HOTP Counter')
        edit_group.add(self._e_issuer)
        edit_group.add(self._e_name)
        edit_group.add(self._e_counter)
        edit_root.append(edit_group)

        edit_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        cancel_edit_btn = Gtk.Button(label='Cancel')
        cancel_edit_btn.connect('clicked', lambda _b: self._manage_stack.set_visible_child_name('list'))
        save_edit_btn = Gtk.Button(label='Save Changes')
        save_edit_btn.add_css_class('suggested-action')
        save_edit_btn.connect('clicked', self._on_save_account_edit)
        edit_btns.append(cancel_edit_btn)
        edit_btns.append(save_edit_btn)
        edit_root.append(edit_btns)

        self._manage_stack.add_named(list_scroll, 'list')
        self._manage_stack.add_named(edit_scroll, 'edit')
        self._refresh_manage_list()
        return self._manage_stack

    def _refresh_manage_list(self) -> None:
        while True:
            row = self._manage_list.get_first_child()
            if row is None:
                break
            self._manage_list.remove(row)

        has_any = len(self._accounts) > 0
        self._manage_list.set_visible(has_any)
        self._manage_empty_lbl.set_visible(not has_any)

        for idx, acc in enumerate(self._accounts):
            subtitle_parts = []
            if acc['issuer'] and acc['name']:
                subtitle_parts.append(acc['name'])
            subtitle_parts.append(f"{acc['type'].upper()} · {acc['algorithm']} · {acc['digits']}d")
            row = Adw.ActionRow(
                title=acc['issuer'] or acc['name'],
                subtitle=' · '.join(subtitle_parts),
            )

            controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4, valign=Gtk.Align.CENTER)

            up_btn = Gtk.Button(icon_name='go-up-symbolic', tooltip_text='Move up')
            up_btn.add_css_class('flat')
            up_btn.set_sensitive(idx > 0)
            up_btn.connect('clicked', lambda _b, aid=acc['id']: self._move_account(aid, -1))

            down_btn = Gtk.Button(icon_name='go-down-symbolic', tooltip_text='Move down')
            down_btn.add_css_class('flat')
            down_btn.set_sensitive(idx < len(self._accounts) - 1)
            down_btn.connect('clicked', lambda _b, aid=acc['id']: self._move_account(aid, 1))

            qr_btn = Gtk.Button(icon_name='view-grid-symbolic', tooltip_text='Show QR for phone')
            qr_btn.add_css_class('flat')
            qr_btn.connect('clicked', lambda _b, a=acc: self._open_single_export(a))

            edit_btn = Gtk.Button(icon_name='document-edit-symbolic', tooltip_text='Edit')
            edit_btn.add_css_class('flat')
            edit_btn.connect('clicked', lambda _b, a=acc: self._open_edit_account(a))

            del_btn = Gtk.Button(icon_name='user-trash-symbolic', tooltip_text='Delete')
            del_btn.add_css_class('flat')
            del_btn.add_css_class('destructive-action')
            del_btn.connect('clicked', lambda _b, a=acc: self._confirm_delete_account(a))

            for b in (up_btn, down_btn, qr_btn, edit_btn, del_btn):
                controls.append(b)
            row.add_suffix(controls)
            self._manage_list.append(row)

    def _move_account(self, account_id: str, delta: int) -> None:
        idx = next((i for i, a in enumerate(self._accounts) if a['id'] == account_id), -1)
        target = idx + delta
        if idx == -1 or target < 0 or target >= len(self._accounts):
            return
        self._accounts[idx], self._accounts[target] = self._accounts[target], self._accounts[idx]
        otp_core.save_accounts(self._accounts, touch_marker=True)
        self._refresh_manage_list()
        self._refresh_export_selection_list()

    def _open_edit_account(self, account: dict) -> None:
        self._editing_account_id = account['id']
        self._e_issuer.set_text(account.get('issuer', ''))
        self._e_name.set_text(account.get('name', ''))
        is_hotp = account.get('type') == 'hotp'
        self._e_counter.set_visible(is_hotp)
        self._e_counter.set_value(int(account.get('counter', 0)))
        self._view_stack.set_visible_child_name('manage')
        self._manage_stack.set_visible_child_name('edit')

    def _on_save_account_edit(self, _btn) -> None:
        if not self._editing_account_id:
            return
        idx = next((i for i, a in enumerate(self._accounts) if a['id'] == self._editing_account_id), -1)
        if idx == -1:
            return
        updated = dict(self._accounts[idx])
        updated['issuer'] = self._e_issuer.get_text().strip()
        updated['name'] = self._e_name.get_text().strip()
        if updated['type'] == 'hotp':
            updated['counter'] = int(self._e_counter.get_value())
        try:
            self._accounts[idx] = otp_core.normalize_account(updated)
            otp_core.save_accounts(self._accounts, touch_marker=True)
            self._reload_vault()
            self._refresh_manage_list()
            self._refresh_export_selection_list()
            self._manage_stack.set_visible_child_name('list')
            self._show_toast('Account updated')
        except Exception as exc:
            self._show_toast(str(exc))

    def _confirm_delete_account(self, account: dict) -> None:
        label = account['issuer'] or account['name']
        dlg = Adw.MessageDialog(
            transient_for=self,
            heading=f'Delete "{label}"?',
            body='This removes the 2FA secret from your laptop GNOME Keyring. Your phone app is unaffected.',
        )
        dlg.add_response('cancel', 'Cancel')
        dlg.add_response('delete', 'Delete')
        dlg.set_response_appearance('delete', Adw.ResponseAppearance.DESTRUCTIVE)
        dlg.set_default_response('cancel')
        dlg.set_close_response('cancel')

        def on_resp(_d, resp):
            if resp == 'delete':
                self._accounts = [a for a in self._accounts if a['id'] != account['id']]
                otp_core.save_accounts(self._accounts, touch_marker=True)
                self._reload_vault()
                self._refresh_manage_list()
                self._refresh_export_selection_list()
                self._show_toast(f'Removed {label}')

        dlg.connect('response', on_resp)
        dlg.present()

    # ------------------------------------------------------------------
    # Tab navigation & lifecycle
    # ------------------------------------------------------------------

    def _navigate_initial_mode(self) -> None:
        mode = self._initial_mode
        if mode == 'webcam':
            self._view_stack.set_visible_child_name('webcam')
            self._start_camera()
        elif mode == 'screen':
            self._view_stack.set_visible_child_name('import')
            GLib.idle_add(lambda: (self._trigger_screen_capture(), False)[1])
        elif mode == 'image':
            self._view_stack.set_visible_child_name('import')
            GLib.idle_add(lambda: (self._trigger_image_picker(), False)[1])
        elif mode == 'manual':
            self._view_stack.set_visible_child_name('manual')
        elif mode == 'export':
            if self._target_id:
                acc = next((a for a in self._accounts if a['id'] == self._target_id), None)
                if acc:
                    self._open_single_export(acc)
                    return
            self._view_stack.set_visible_child_name('export')
            self._export_stack.set_visible_child_name('select')
        elif mode == 'edit':
            if self._target_id:
                acc = next((a for a in self._accounts if a['id'] == self._target_id), None)
                if acc:
                    self._open_edit_account(acc)
                    return
            self._view_stack.set_visible_child_name('manage')
        elif mode == 'manage':
            self._view_stack.set_visible_child_name('manage')
        else:
            self._view_stack.set_visible_child_name('webcam')
            self._start_camera()

    def _on_tab_changed(self, stack, _pspec) -> None:
        name = stack.get_visible_child_name()
        if name == 'webcam':
            self._start_camera()
        else:
            self._stop_camera()

        if name == 'export':
            self._reload_vault()
            self._refresh_export_selection_list()
            if not self._opening_single_export:
                self._export_stack.set_visible_child_name('select')
        elif name == 'manage':
            self._reload_vault()
            self._refresh_manage_list()

    def _on_close_request(self, _win) -> bool:
        self._stop_camera()
        if self._preview_timer_id:
            GLib.source_remove(self._preview_timer_id)
            self._preview_timer_id = 0
        return False


class GAuthHelperApp(Adw.Application):
    def __init__(self, mode: str, target_id: str | None):
        super().__init__(
            application_id='org.gnome.shell.extensions.googleauthenticator.helper',
            flags=Gio.ApplicationFlags.NON_UNIQUE,
        )
        self._mode = mode
        self._target_id = target_id

    def do_activate(self) -> None:
        win = self.props.active_window
        if not win:
            win = GAuthHelperWindow(self, initial_mode=self._mode, target_id=self._target_id)
        win.present()


def main() -> int:
    parser = argparse.ArgumentParser(description='Google Authenticator GNOME Extension Helper')
    parser.add_argument(
        '--mode',
        choices=['webcam', 'screen', 'image', 'manual', 'export', 'edit', 'manage'],
        default='webcam',
    )
    parser.add_argument('--id', dest='target_id', default=None)
    args, unknown = parser.parse_known_args()

    app = GAuthHelperApp(mode=args.mode, target_id=args.target_id)
    return app.run([sys.argv[0], *unknown])


if __name__ == '__main__':
    raise SystemExit(main())
