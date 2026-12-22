#!/usr/bin/env python3
"""Native Qt6 companion application for the KDE Plasma 6 Google Authenticator Plasmoid.

Supports both PyQt6 and PySide6 automatically.
Provides:
  - Live Webcam QR scanner (OpenCV + zxing-cpp; single otpauth:// & multi-batch otpauth-migration://)
  - Screen-snip QR scanner (KDE Spectacle region capture with XDG Desktop Portal fallback)
  - Image file QR importer
  - Manual Setup Key & URI entry with live OTP preview
  - Export / Transfer QR code generator (single & multi-batch for scanning with phone)
  - Account manager (edit, reorder, delete, show QR)
"""

from __future__ import annotations

import argparse
import glob
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

_HELPER_DIR = Path(__file__).resolve().parent
_SHARED_DIR = _HELPER_DIR.parent / 'shared'
_REPO_SHARED_DIR = _HELPER_DIR.parent.parent / 'shared'
for _p in (_HELPER_DIR, _SHARED_DIR, _REPO_SHARED_DIR):
    if _p.is_dir() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import otp_core  # noqa: E402

# Support PyQt6 (Fedora system python3-pyqt6) OR PySide6 seamlessly
try:
    from PyQt6 import QtCore, QtGui, QtWidgets

    Signal = QtCore.pyqtSignal
except ImportError:
    from PySide6 import QtCore, QtGui, QtWidgets

    Signal = QtCore.Signal


def list_video_devices() -> list[tuple[int, str]]:
    """Return list of (v4l2_index, human_label) for capture-capable webcams."""
    devices: list[tuple[int, str]] = []
    for dev in sorted(glob.glob('/dev/video*')):
        name = Path(dev).name
        try:
            dev_num = int(name.replace('video', ''))
        except ValueError:
            continue
        sys_dir = Path('/sys/class/video4linux') / name
        idx_file = sys_dir / 'index'
        if idx_file.exists():
            try:
                if int(idx_file.read_text(encoding='utf-8').strip()) != 0:
                    continue
            except Exception:
                pass
        label = dev
        name_file = sys_dir / 'name'
        if name_file.exists():
            try:
                label = f"{name_file.read_text(encoding='utf-8').strip()} ({dev})"
            except Exception:
                pass
        devices.append((dev_num, label))
    return devices


class CameraWorker(QtCore.QObject):
    frame_ready = Signal(QtGui.QImage)
    qr_detected = Signal(list)
    camera_error = Signal(str)

    def __init__(self, device_index: int, mirror: bool = True):
        super().__init__()
        self._device_index = device_index
        self._mirror = mirror
        self._running = False
        self._thread: threading.Thread | None = None

    def set_mirror(self, mirror: bool) -> None:
        self._mirror = mirror

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._thread = None

    def _loop(self) -> None:
        try:
            import cv2
        except Exception as exc:
            self.camera_error.emit(f'OpenCV not available: {exc}')
            return

        cap = cv2.VideoCapture(self._device_index, cv2.CAP_V4L2)
        if not cap.isOpened():
            cap = cv2.VideoCapture(self._device_index)
        if not cap.isOpened():
            self.camera_error.emit(f'Could not open webcam (/dev/video{self._device_index}). It may be busy.')
            return

        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        last_scan = 0.0

        try:
            while self._running:
                ok, frame_bgr = cap.read()
                if not ok or frame_bgr is None:
                    time.sleep(0.03)
                    continue

                frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
                h, w, _ = frame_rgb.shape

                # Decode raw (unmirrored) frame at ~6 fps
                now = time.monotonic()
                if now - last_scan >= 0.16:
                    last_scan = now
                    try:
                        texts = otp_core.decode_qr_from_rgb_bytes(frame_rgb.tobytes(), w, h)
                        if texts:
                            self.qr_detected.emit(texts)
                    except Exception:
                        pass

                preview = cv2.flip(frame_rgb, 1) if self._mirror else frame_rgb
                qimg = QtGui.QImage(
                    preview.data,
                    w,
                    h,
                    w * 3,
                    QtGui.QImage.Format.Format_RGB888,
                ).copy()
                self.frame_ready.emit(qimg)
                time.sleep(0.025)
        finally:
            cap.release()


class GAuthQtWindow(QtWidgets.QMainWindow):
    def __init__(self, initial_mode: str = 'webcam', target_id: str | None = None):
        super().__init__()
        self.setWindowTitle('Google Authenticator')
        self.resize(700, 650)

        self._initial_mode = initial_mode
        self._target_id = target_id
        self._accounts: list[dict] = []
        self._existing_fps: set[str] = set()

        self._devices = list_video_devices()
        self._selected_dev_index = self._devices[0][0] if self._devices else 0
        self._camera_worker: CameraWorker | None = None
        self._cam_collector = otp_core.ImportCollector()
        self._file_collector = otp_core.ImportCollector()

        self._export_checks: dict[str, QtWidgets.QCheckBox] = {}
        self._export_uris: list[str] = []
        self._export_chunks: list[list[dict]] = []
        self._export_index = 0
        self._single_export_account: dict | None = None
        self._opening_single_export = False
        self._editing_id: str | None = None

        self._reload_vault()
        self._build_ui()
        self._navigate_initial_mode()

    def _reload_vault(self) -> None:
        try:
            self._accounts = otp_core.load_accounts()
        except Exception as exc:
            self._accounts = []
            self.statusBar().showMessage(f'Secret Service error: {exc}', 5000)
        self._existing_fps = {otp_core.account_fingerprint(a) for a in self._accounts}

    def _build_ui(self) -> None:
        self._tabs = QtWidgets.QTabWidget()
        self.setCentralWidget(self._tabs)

        self._tab_webcam = self._build_webcam_tab()
        self._tab_import = self._build_import_tab()
        self._tab_manual = self._build_manual_tab()
        self._tab_export = self._build_export_tab()
        self._tab_manage = self._build_manage_tab()

        self._tabs.addTab(self._tab_webcam, 'Scan Webcam')
        self._tabs.addTab(self._tab_import, 'Screen / File')
        self._tabs.addTab(self._tab_manual, 'Setup Key')
        self._tabs.addTab(self._tab_export, 'Export QR')
        self._tabs.addTab(self._tab_manage, 'Manage')

        self._tabs.currentChanged.connect(self._on_tab_changed)

    def _show_message(self, text: str) -> None:
        self.statusBar().showMessage(text, 4500)

    # ------------------------------------------------------------------
    # TAB 1: Live Webcam QR Scanner
    # ------------------------------------------------------------------

    def _build_webcam_tab(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setSpacing(10)

        banner = QtWidgets.QLabel(
            '<b>Import from Phone (Google Authenticator Transfer) or Any 2FA QR</b><br>'
            'On your phone: Google Authenticator → Menu (☰) → Transfer accounts → Export accounts → hold each QR code up to your webcam.'
        )
        banner.setWordWrap(True)
        banner.setStyleSheet('padding: 10px; border-radius: 8px; background: palette(alternate-base); border: 1px solid palette(mid);')
        lay.addWidget(banner)

        ctrl = QtWidgets.QHBoxLayout()
        self._cam_combo = QtWidgets.QComboBox()
        if self._devices:
            for _idx, label in self._devices:
                self._cam_combo.addItem(label)
            self._cam_combo.currentIndexChanged.connect(self._on_camera_changed)
        else:
            self._cam_combo.addItem('No webcam detected (/dev/video*)')
            self._cam_combo.setEnabled(False)
        ctrl.addWidget(self._cam_combo, 1)

        self._mirror_chk = QtWidgets.QCheckBox('Mirror')
        self._mirror_chk.setChecked(True)
        self._mirror_chk.toggled.connect(self._on_mirror_toggled)
        ctrl.addWidget(self._mirror_chk)

        self._cam_btn = QtWidgets.QPushButton('Stop Camera')
        self._cam_btn.clicked.connect(self._toggle_camera)
        ctrl.addWidget(self._cam_btn)
        lay.addLayout(ctrl)

        self._cam_view = QtWidgets.QLabel('Camera preview')
        self._cam_view.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self._cam_view.setMinimumHeight(280)
        self._cam_view.setStyleSheet(
            'background: palette(base); border-radius: 10px; border: 2px solid palette(highlight);'
        )
        lay.addWidget(self._cam_view, 1)

        self._cam_status = QtWidgets.QLabel('Point a QR code at the camera…')
        self._cam_status.setWordWrap(True)
        lay.addWidget(self._cam_status)

        self._cam_progress = QtWidgets.QProgressBar()
        self._cam_progress.setVisible(False)
        lay.addWidget(self._cam_progress)

        self._cam_list = QtWidgets.QListWidget()
        self._cam_list.setMaximumHeight(130)
        self._cam_list.setVisible(False)
        lay.addWidget(self._cam_list)

        btns = QtWidgets.QHBoxLayout()
        btns.addStretch(1)
        self._cam_clear_btn = QtWidgets.QPushButton('Clear Scanned')
        self._cam_clear_btn.setVisible(False)
        self._cam_clear_btn.clicked.connect(self._clear_cam_collector)
        btns.addWidget(self._cam_clear_btn)

        self._cam_import_btn = QtWidgets.QPushButton('Import Accounts')
        self._cam_import_btn.setVisible(False)
        self._cam_import_btn.clicked.connect(self._commit_cam_import)
        btns.addWidget(self._cam_import_btn)
        lay.addLayout(btns)
        return w

    def _on_camera_changed(self, combo_idx: int) -> None:
        if 0 <= combo_idx < len(self._devices):
            self._selected_dev_index = self._devices[combo_idx][0]
            if self._camera_worker is not None:
                self._stop_camera()
                self._start_camera()

    def _on_mirror_toggled(self, checked: bool) -> None:
        if self._camera_worker is not None:
            self._camera_worker.set_mirror(checked)

    def _toggle_camera(self) -> None:
        if self._camera_worker is not None:
            self._stop_camera()
        else:
            self._start_camera()

    def _start_camera(self) -> None:
        if self._camera_worker is not None:
            return
        if not self._devices:
            self._cam_status.setText('No webcam found. Use the "Screen / File" or "Setup Key" tab.')
            self._cam_btn.setText('Retry Camera')
            return

        worker = CameraWorker(self._selected_dev_index, mirror=self._mirror_chk.isChecked())
        worker.frame_ready.connect(self._on_camera_frame)
        worker.qr_detected.connect(self._on_camera_qr)
        worker.camera_error.connect(self._on_camera_error)
        worker.start()
        self._camera_worker = worker
        self._cam_btn.setText('Stop Camera')
        if not self._cam_collector.accounts:
            self._cam_status.setText('Camera active — hold your phone QR code up to the lens…')

    def _stop_camera(self) -> None:
        if self._camera_worker is not None:
            self._camera_worker.stop()
            self._camera_worker = None
        self._cam_btn.setText('Start Camera')

    def _on_camera_frame(self, qimg: QtGui.QImage) -> None:
        pix = QtGui.QPixmap.fromImage(qimg).scaled(
            self._cam_view.size(),
            QtCore.Qt.AspectRatioMode.KeepAspectRatio,
            QtCore.Qt.TransformationMode.SmoothTransformation,
        )
        self._cam_view.setPixmap(pix)

    def _on_camera_error(self, msg: str) -> None:
        self._stop_camera()
        self._cam_status.setText(msg)

    def _on_camera_qr(self, texts: list[str]) -> None:
        updated = False
        last_info = None
        last_err = None
        for t in texts:
            try:
                info = self._cam_collector.add_uri(t)
                if info['status'] == 'ok':
                    updated = True
                    last_info = info
            except Exception as exc:
                last_err = str(exc)

        if updated and last_info:
            self._cam_view.setStyleSheet('background: palette(base); border-radius: 10px; border: 3px solid #27ae60;')
            QtCore.QTimer.singleShot(
                700,
                lambda: self._cam_view.setStyleSheet(
                    'background: palette(base); border-radius: 10px; border: 2px solid palette(highlight);'
                ),
            )
            self._refresh_cam_collector_ui(last_info)
        elif last_err and not self._cam_collector.accounts:
            self._cam_status.setText(f'Ignored QR: {last_err}')

    def _refresh_cam_collector_ui(self, last_info: dict | None = None) -> None:
        self._cam_list.clear()
        accounts = self._cam_collector.accounts
        new_count = 0
        for acc in accounts:
            dup = otp_core.account_fingerprint(acc) in self._existing_fps
            if not dup:
                new_count += 1
            title = f"{acc['issuer']} ({acc['name']})" if acc['issuer'] else acc['name']
            tag = ' [Already in Vault]' if dup else ' [New]'
            self._cam_list.addItem(title + tag)

        has_any = len(accounts) > 0
        self._cam_list.setVisible(has_any)
        self._cam_clear_btn.setVisible(has_any)
        self._cam_import_btn.setVisible(has_any)
        self._cam_import_btn.setText(
            f"Import {new_count} New Account{'s' if new_count != 1 else ''}"
            if new_count > 0
            else 'All Already Imported'
        )
        self._cam_import_btn.setEnabled(new_count > 0)

        if last_info and last_info.get('batchSize', 1) > 1:
            done = last_info['batchScannedCount']
            total = last_info['batchSize']
            self._cam_progress.setVisible(True)
            self._cam_progress.setMaximum(total)
            self._cam_progress.setValue(done)
            self._cam_progress.setFormat(f'Scanned {done} of {total} transfer QR codes')
            if done < total:
                self._cam_status.setText(f'QR {done} of {total} scanned! Swipe to the next QR code on your phone…')
            else:
                self._cam_status.setText(f'All {total} transfer QR codes scanned ({len(accounts)} accounts found)!')
        elif has_any:
            self._cam_progress.setVisible(False)
            self._cam_status.setText(f'Scanned {len(accounts)} account(s) — click Import to save to KWallet / Secret Service.')

    def _clear_cam_collector(self) -> None:
        self._cam_collector.reset()
        self._cam_progress.setVisible(False)
        self._cam_status.setText('Point a QR code at the camera…')
        self._refresh_cam_collector_ui()

    def _commit_cam_import(self) -> None:
        self._commit_accounts(self._cam_collector.accounts)
        self._clear_cam_collector()

    # ------------------------------------------------------------------
    # TAB 2: Screen Snip (KDE Spectacle) & Image File Import
    # ------------------------------------------------------------------

    def _build_import_tab(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setSpacing(12)

        desc = QtWidgets.QLabel(
            '<b>Import QR Codes Without Webcam</b><br>'
            'Capture any 2FA QR code from your browser using KDE Spectacle, or choose saved QR screenshots/photos.'
        )
        desc.setWordWrap(True)
        desc.setStyleSheet('padding: 10px; border-radius: 8px; background: palette(alternate-base); border: 1px solid palette(mid);')
        lay.addWidget(desc)

        btn_row = QtWidgets.QHBoxLayout()
        screen_btn = QtWidgets.QPushButton('Capture Region from Screen')
        screen_btn.clicked.connect(self._trigger_screen_capture)
        btn_row.addWidget(screen_btn)

        file_btn = QtWidgets.QPushButton('Choose Image File(s)…')
        file_btn.clicked.connect(self._trigger_file_picker)
        btn_row.addWidget(file_btn)
        lay.addLayout(btn_row)

        self._import_status = QtWidgets.QLabel('')
        self._import_status.setWordWrap(True)
        lay.addWidget(self._import_status)

        self._import_list = QtWidgets.QListWidget()
        self._import_list.setVisible(False)
        lay.addWidget(self._import_list, 1)

        actions = QtWidgets.QHBoxLayout()
        actions.addStretch(1)
        self._import_clear_btn = QtWidgets.QPushButton('Clear')
        self._import_clear_btn.setVisible(False)
        self._import_clear_btn.clicked.connect(self._clear_file_collector)
        actions.addWidget(self._import_clear_btn)

        self._import_commit_btn = QtWidgets.QPushButton('Import Accounts')
        self._import_commit_btn.setVisible(False)
        self._import_commit_btn.clicked.connect(self._commit_file_import)
        actions.addWidget(self._import_commit_btn)
        lay.addLayout(actions)
        lay.addStretch(1)
        return w

    def _trigger_screen_capture(self) -> None:
        spectacle = shutil.which('spectacle')
        if not spectacle:
            self._import_status.setText(
                'KDE Spectacle was not found. Take a screenshot and use "Choose Image File(s)…".'
            )
            return

        self._import_status.setText('Select the region containing the QR code…')
        QtWidgets.QApplication.processEvents()

        fd, tmp_path = tempfile.mkstemp(prefix='gauth_snip_', suffix='.png')
        os.close(fd)
        try:
            res = subprocess.run(
                [spectacle, '-r', '-b', '-n', '-o', tmp_path],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if res.returncode != 0 or not os.path.exists(tmp_path) or os.path.getsize(tmp_path) == 0:
                self._import_status.setText('Screen capture cancelled.')
                return
            self._decode_image_paths([tmp_path], source='screenshot')
        except Exception as exc:
            self._import_status.setText(f'Screen capture failed: {exc}')
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    def _trigger_file_picker(self) -> None:
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self,
            'Select QR Code Image(s)',
            str(Path.home()),
            'Images (*.png *.jpg *.jpeg *.webp *.bmp)',
        )
        if paths:
            self._decode_image_paths(paths, source='image')

    def _decode_image_paths(self, paths: list[str], source: str = 'image') -> None:
        found_any = False
        errors: list[str] = []
        for p in paths:
            try:
                texts = otp_core.decode_qr_from_file(p)
                if not texts:
                    errors.append(f'No QR code found in {Path(p).name}')
                    continue
                for t in texts:
                    try:
                        info = self._file_collector.add_uri(t)
                        if info['status'] == 'ok':
                            found_any = True
                    except Exception as exc:
                        errors.append(str(exc))
            except Exception as exc:
                errors.append(f'Could not read {Path(p).name}: {exc}')

        self._refresh_file_collector_ui()
        if found_any:
            self._import_status.setText(f'Decoded {len(self._file_collector.accounts)} account(s) from {source}!')
        elif errors:
            self._import_status.setText(errors[0])
        else:
            self._import_status.setText('Those QR code(s) were already scanned.')

    def _refresh_file_collector_ui(self) -> None:
        self._import_list.clear()
        accounts = self._file_collector.accounts
        new_count = 0
        for acc in accounts:
            dup = otp_core.account_fingerprint(acc) in self._existing_fps
            if not dup:
                new_count += 1
            title = f"{acc['issuer']} ({acc['name']})" if acc['issuer'] else acc['name']
            self._import_list.addItem(title + (' [Already in Vault]' if dup else ' [New]'))

        has_any = len(accounts) > 0
        self._import_list.setVisible(has_any)
        self._import_clear_btn.setVisible(has_any)
        self._import_commit_btn.setVisible(has_any)
        self._import_commit_btn.setText(
            f"Import {new_count} New Account{'s' if new_count != 1 else ''}"
            if new_count > 0
            else 'All Already Imported'
        )
        self._import_commit_btn.setEnabled(new_count > 0)

    def _clear_file_collector(self) -> None:
        self._file_collector.reset()
        self._import_status.setText('')
        self._refresh_file_collector_ui()

    def _commit_file_import(self) -> None:
        self._commit_accounts(self._file_collector.accounts)
        self._clear_file_collector()

    def _commit_accounts(self, incoming: list[dict]) -> None:
        self._reload_vault()
        merged = otp_core.merge_accounts(self._accounts, incoming)
        try:
            otp_core.save_accounts(merged['accounts'], touch_marker=True)
            self._reload_vault()
            self._refresh_manage_list()
            self._refresh_export_list()
            added = merged['added']
            skipped = merged['skipped']
            msg = f"Imported {added} account{'s' if added != 1 else ''}"
            if skipped:
                msg += f' ({skipped} duplicate{"s" if skipped != 1 else ""} skipped)'
            self._show_message(msg)
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, 'Secret Service Error', str(exc))

    # ------------------------------------------------------------------
    # TAB 3: Manual Setup Key & URI Paste
    # ------------------------------------------------------------------

    def _build_manual_tab(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setSpacing(10)

        form = QtWidgets.QFormLayout()
        self._m_issuer = QtWidgets.QLineEdit()
        self._m_issuer.setPlaceholderText('e.g. GitHub, Google')
        self._m_name = QtWidgets.QLineEdit()
        self._m_name.setPlaceholderText('e.g. you@email.com')
        self._m_secret = QtWidgets.QLineEdit()
        self._m_secret.setPlaceholderText('Base32 secret key')
        self._m_secret.textChanged.connect(self._update_manual_preview)

        self._m_type = QtWidgets.QComboBox()
        self._m_type.addItems(['Time based (TOTP)', 'Counter based (HOTP)'])
        self._m_type.currentIndexChanged.connect(self._update_manual_preview)

        self._m_algo = QtWidgets.QComboBox()
        self._m_algo.addItems(['SHA1', 'SHA256', 'SHA512'])
        self._m_algo.currentIndexChanged.connect(self._update_manual_preview)

        self._m_digits = QtWidgets.QComboBox()
        self._m_digits.addItems(['6 digits', '8 digits'])
        self._m_digits.currentIndexChanged.connect(self._update_manual_preview)

        self._m_period = QtWidgets.QSpinBox()
        self._m_period.setRange(5, 300)
        self._m_period.setValue(30)
        self._m_period.valueChanged.connect(self._update_manual_preview)

        self._m_counter = QtWidgets.QSpinBox()
        self._m_counter.setRange(0, 10000000)
        self._m_counter.setValue(0)
        self._m_counter.valueChanged.connect(self._update_manual_preview)

        form.addRow('Service / Issuer:', self._m_issuer)
        form.addRow('Account Name:', self._m_name)
        form.addRow('Your Key:', self._m_secret)
        form.addRow('Type of Key:', self._m_type)
        form.addRow('Algorithm:', self._m_algo)
        form.addRow('Digits:', self._m_digits)
        form.addRow('Period (s):', self._m_period)
        form.addRow('Initial Counter:', self._m_counter)
        lay.addLayout(form)

        preview_box = QtWidgets.QHBoxLayout()
        self._m_preview_hint = QtWidgets.QLabel('Enter a valid Base32 secret key to preview')
        self._m_preview_code = QtWidgets.QLabel('--- ---')
        self._m_preview_code.setStyleSheet('font-size: 26px; font-weight: 700; color: palette(highlight); letter-spacing: 2px;')
        preview_box.addWidget(self._m_preview_hint, 1)
        preview_box.addWidget(self._m_preview_code)
        lay.addLayout(preview_box)

        add_btn = QtWidgets.QPushButton('Add Account')
        add_btn.clicked.connect(self._on_add_manual)
        lay.addWidget(add_btn)

        sep = QtWidgets.QFrame()
        sep.setFrameShape(QtWidgets.QFrame.Shape.HLine)
        lay.addWidget(sep)

        uri_row = QtWidgets.QHBoxLayout()
        self._uri_input = QtWidgets.QLineEdit()
        self._uri_input.setPlaceholderText('Or paste otpauth://totp/… or otpauth-migration://offline?data=…')
        uri_btn = QtWidgets.QPushButton('Import URI')
        uri_btn.clicked.connect(self._on_import_uri)
        uri_row.addWidget(self._uri_input, 1)
        uri_row.addWidget(uri_btn)
        lay.addLayout(uri_row)
        lay.addStretch(1)

        self._preview_timer = QtCore.QTimer(self)
        self._preview_timer.setInterval(1000)
        self._preview_timer.timeout.connect(self._update_manual_preview)
        self._preview_timer.start()
        return w

    def _manual_values(self) -> dict:
        return {
            'issuer': self._m_issuer.text().strip(),
            'name': self._m_name.text().strip(),
            'secret': self._m_secret.text().strip(),
            'type': 'hotp' if self._m_type.currentIndex() == 1 else 'totp',
            'algorithm': self._m_algo.currentText(),
            'digits': 8 if self._m_digits.currentIndex() == 1 else 6,
            'period': self._m_period.value(),
            'counter': self._m_counter.value(),
        }

    def _update_manual_preview(self) -> None:
        if self._tabs.currentWidget() is not self._tab_manual:
            return
        vals = self._manual_values()
        if not vals['secret']:
            self._m_preview_code.setText('--- ---')
            self._m_preview_hint.setText('Enter a valid Base32 secret key to preview')
            return
        try:
            acc = otp_core.normalize_account({**vals, 'name': vals['name'] or 'Preview'})
            code = otp_core.generate_account_code(acc)
            self._m_preview_code.setText(otp_core.format_code(code))
            if acc['type'] == 'totp':
                rem = acc['period'] - (int(time.time()) % acc['period'])
                self._m_preview_hint.setText(f'Valid key · refreshes in {rem}s')
            else:
                self._m_preview_hint.setText(f"Valid HOTP key · counter #{acc['counter']}")
        except Exception as exc:
            self._m_preview_code.setText('--- ---')
            self._m_preview_hint.setText(str(exc))

    def _on_add_manual(self) -> None:
        vals = self._manual_values()
        if not vals['name'] and not vals['issuer']:
            self._show_message('Please enter an account name or service issuer.')
            return
        try:
            acc = otp_core.normalize_account(vals)
        except Exception as exc:
            self._show_message(str(exc))
            return

        self._reload_vault()
        merged = otp_core.merge_accounts(self._accounts, [acc])
        if merged['added'] == 0:
            self._show_message('This account already exists in your vault.')
            return
        otp_core.save_accounts(merged['accounts'], touch_marker=True)
        self._reload_vault()
        self._refresh_manage_list()
        self._refresh_export_list()
        self._m_issuer.clear()
        self._m_name.clear()
        self._m_secret.clear()
        self._show_message(f"Added {acc['issuer'] or acc['name']}!")

        ask = QtWidgets.QMessageBox.question(
            self,
            'Account Added',
            f"Added {acc['issuer'] or acc['name']}. Show its QR code now so you can scan it into your phone?",
        )
        if ask == QtWidgets.QMessageBox.StandardButton.Yes:
            self._open_single_export(acc)

    def _on_import_uri(self) -> None:
        raw = self._uri_input.text().strip()
        if not raw:
            return
        try:
            parsed = otp_core.parse_any_uri(raw)
        except Exception as exc:
            self._show_message(str(exc))
            return
        self._commit_accounts(parsed['accounts'])
        self._uri_input.clear()

    # ------------------------------------------------------------------
    # TAB 4: Export / Transfer QR Code Generator
    # ------------------------------------------------------------------

    def _build_export_tab(self) -> QtWidgets.QWidget:
        self._export_stack = QtWidgets.QStackedWidget()

        # Page 0: Account selection
        sel_w = QtWidgets.QWidget()
        sel_lay = QtWidgets.QVBoxLayout(sel_w)
        sel_lay.setSpacing(10)

        banner = QtWidgets.QLabel(
            '<b>Transfer Accounts to Your Phone</b><br>'
            'Select accounts to generate Google Authenticator Transfer QR code(s). Scan them on your phone via '
            'Menu (☰) → Transfer accounts → Import accounts.'
        )
        banner.setWordWrap(True)
        banner.setStyleSheet('padding: 10px; border-radius: 8px; background: palette(alternate-base); border: 1px solid palette(mid);')
        sel_lay.addWidget(banner)

        top = QtWidgets.QHBoxLayout()
        all_btn = QtWidgets.QPushButton('Select All')
        all_btn.clicked.connect(lambda: self._set_all_export(True))
        none_btn = QtWidgets.QPushButton('Deselect All')
        none_btn.clicked.connect(lambda: self._set_all_export(False))
        top.addWidget(all_btn)
        top.addWidget(none_btn)
        top.addStretch(1)
        sel_lay.addLayout(top)

        self._export_scroll = QtWidgets.QScrollArea()
        self._export_scroll.setWidgetResizable(True)
        self._export_container = QtWidgets.QWidget()
        self._export_box = QtWidgets.QVBoxLayout(self._export_container)
        self._export_box.addStretch(1)
        self._export_scroll.setWidget(self._export_container)
        sel_lay.addWidget(self._export_scroll, 1)

        self._export_gen_btn = QtWidgets.QPushButton('Generate Transfer QR Code(s)')
        self._export_gen_btn.clicked.connect(self._generate_batch_export)
        sel_lay.addWidget(self._export_gen_btn)

        # Page 1: QR Display
        qr_w = QtWidgets.QWidget()
        qr_lay = QtWidgets.QVBoxLayout(qr_w)
        qr_lay.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        qr_lay.setSpacing(10)

        self._qr_title = QtWidgets.QLabel('Scan with Google Authenticator')
        self._qr_title.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self._qr_title.setStyleSheet('font-size: 18px; font-weight: 700;')
        qr_lay.addWidget(self._qr_title)

        self._qr_sub = QtWidgets.QLabel('')
        self._qr_sub.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self._qr_sub.setWordWrap(True)
        qr_lay.addWidget(self._qr_sub)

        self._qr_img = QtWidgets.QLabel()
        self._qr_img.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self._qr_img.setFixedSize(310, 310)
        self._qr_img.setStyleSheet('background: #ffffff; border-radius: 14px; padding: 12px;')
        qr_lay.addWidget(self._qr_img, 0, QtCore.Qt.AlignmentFlag.AlignCenter)

        self._qr_accounts_lbl = QtWidgets.QLabel('')
        self._qr_accounts_lbl.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self._qr_accounts_lbl.setWordWrap(True)
        qr_lay.addWidget(self._qr_accounts_lbl)

        nav = QtWidgets.QHBoxLayout()
        back_btn = QtWidgets.QPushButton('Back to Selection')
        back_btn.clicked.connect(lambda: self._export_stack.setCurrentIndex(0))
        self._qr_prev_btn = QtWidgets.QPushButton('Previous QR')
        self._qr_prev_btn.clicked.connect(lambda: self._step_export_qr(-1))
        self._qr_next_btn = QtWidgets.QPushButton('Next QR')
        self._qr_next_btn.clicked.connect(lambda: self._step_export_qr(1))
        nav.addWidget(back_btn)
        nav.addWidget(self._qr_prev_btn)
        nav.addWidget(self._qr_next_btn)
        qr_lay.addLayout(nav)

        self._export_stack.addWidget(sel_w)
        self._export_stack.addWidget(qr_w)
        self._refresh_export_list()
        return self._export_stack

    def _refresh_export_list(self) -> None:
        while self._export_box.count():
            item = self._export_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._export_checks.clear()

        if not self._accounts:
            self._export_box.addWidget(QtWidgets.QLabel('No accounts stored yet.'))
            self._export_gen_btn.setEnabled(False)
        else:
            self._export_gen_btn.setEnabled(True)
            for acc in self._accounts:
                label = f"{acc['issuer']} ({acc['name']})" if acc['issuer'] else acc['name']
                chk = QtWidgets.QCheckBox(label)
                chk.setChecked(True)
                self._export_checks[acc['id']] = chk
                self._export_box.addWidget(chk)
        self._export_box.addStretch(1)

    def _set_all_export(self, checked: bool) -> None:
        for chk in self._export_checks.values():
            chk.setChecked(checked)

    def _generate_batch_export(self) -> None:
        selected = [a for a in self._accounts if self._export_checks.get(a['id']) and self._export_checks[a['id']].isChecked()]
        if not selected:
            self._show_message('Select at least one account to export.')
            return
        self._single_export_account = None
        self._export_uris = otp_core.encode_migration_uris(selected, max_per_batch=10)
        self._export_chunks = [selected[i:i + 10] for i in range(0, len(selected), 10)]
        self._export_index = 0
        self._render_export_qr()
        self._export_stack.setCurrentIndex(1)

    def _open_single_export(self, account: dict) -> None:
        self._opening_single_export = True
        try:
            self._single_export_account = account
            self._export_uris = [otp_core.build_otpauth_uri(account)]
            self._export_chunks = [[account]]
            self._export_index = 0
            self._tabs.setCurrentWidget(self._tab_export)
            self._render_export_qr()
            self._export_stack.setCurrentIndex(1)
        finally:
            self._opening_single_export = False

    def _step_export_qr(self, delta: int) -> None:
        nxt = self._export_index + delta
        if 0 <= nxt < len(self._export_uris):
            self._export_index = nxt
            self._render_export_qr()

    def _render_export_qr(self) -> None:
        if not self._export_uris:
            return
        uri = self._export_uris[self._export_index]
        chunk = self._export_chunks[self._export_index]
        total = len(self._export_uris)

        if self._single_export_account:
            acc = self._single_export_account
            self._qr_title.setText(acc['issuer'] or acc['name'])
            self._qr_sub.setText('In Google Authenticator on your phone, tap + → Scan a QR code')
            self._qr_accounts_lbl.setText(acc['name'] if acc['issuer'] else '')
        else:
            self._qr_title.setText(f'Transfer QR Code ({self._export_index + 1} of {total})')
            self._qr_sub.setText('In Google Authenticator: Menu (☰) → Transfer accounts → Import accounts → Scan QR code')
            names = ', '.join((a['issuer'] or a['name']) for a in chunk)
            self._qr_accounts_lbl.setText(f'Contains {len(chunk)} account(s): {names}')

        png = otp_core.render_qr_png_bytes(uri, scale=8, border=4)
        pix = QtGui.QPixmap()
        pix.loadFromData(png, 'PNG')
        self._qr_img.setPixmap(
            pix.scaled(286, 286, QtCore.Qt.AspectRatioMode.KeepAspectRatio, QtCore.Qt.TransformationMode.FastTransformation)
        )
        self._qr_prev_btn.setVisible(total > 1)
        self._qr_next_btn.setVisible(total > 1)
        self._qr_prev_btn.setEnabled(self._export_index > 0)
        self._qr_next_btn.setEnabled(self._export_index < total - 1)

    # ------------------------------------------------------------------
    # TAB 5: Manage & Edit Accounts
    # ------------------------------------------------------------------

    def _build_manage_tab(self) -> QtWidgets.QWidget:
        self._manage_stack = QtWidgets.QStackedWidget()

        # Page 0: list
        list_w = QtWidgets.QWidget()
        list_lay = QtWidgets.QVBoxLayout(list_w)
        self._manage_list = QtWidgets.QListWidget()
        list_lay.addWidget(self._manage_list, 1)

        btns = QtWidgets.QHBoxLayout()
        up_btn = QtWidgets.QPushButton('Move Up')
        up_btn.clicked.connect(lambda: self._move_selected(-1))
        down_btn = QtWidgets.QPushButton('Move Down')
        down_btn.clicked.connect(lambda: self._move_selected(1))
        qr_btn = QtWidgets.QPushButton('Show QR')
        qr_btn.clicked.connect(self._qr_selected)
        edit_btn = QtWidgets.QPushButton('Edit')
        edit_btn.clicked.connect(self._edit_selected)
        del_btn = QtWidgets.QPushButton('Delete')
        del_btn.clicked.connect(self._delete_selected)
        for b in (up_btn, down_btn, qr_btn, edit_btn, del_btn):
            btns.addWidget(b)
        list_lay.addLayout(btns)

        # Page 1: edit form
        edit_w = QtWidgets.QWidget()
        edit_lay = QtWidgets.QVBoxLayout(edit_w)
        form = QtWidgets.QFormLayout()
        self._e_issuer = QtWidgets.QLineEdit()
        self._e_name = QtWidgets.QLineEdit()
        self._e_counter = QtWidgets.QSpinBox()
        self._e_counter.setRange(0, 10000000)
        self._e_counter_lbl = QtWidgets.QLabel('HOTP Counter:')
        form.addRow('Service / Issuer:', self._e_issuer)
        form.addRow('Account Name:', self._e_name)
        form.addRow(self._e_counter_lbl, self._e_counter)
        edit_lay.addLayout(form)

        e_btns = QtWidgets.QHBoxLayout()
        e_btns.addStretch(1)
        cancel_btn = QtWidgets.QPushButton('Cancel')
        cancel_btn.clicked.connect(lambda: self._manage_stack.setCurrentIndex(0))
        save_btn = QtWidgets.QPushButton('Save Changes')
        save_btn.clicked.connect(self._save_edit)
        e_btns.addWidget(cancel_btn)
        e_btns.addWidget(save_btn)
        edit_lay.addLayout(e_btns)
        edit_lay.addStretch(1)

        self._manage_stack.addWidget(list_w)
        self._manage_stack.addWidget(edit_w)
        self._refresh_manage_list()
        return self._manage_stack

    def _refresh_manage_list(self) -> None:
        cur_row = self._manage_list.currentRow()
        self._manage_list.clear()
        for acc in self._accounts:
            title = f"{acc['issuer']} ({acc['name']})" if acc['issuer'] else acc['name']
            detail = f" — {acc['type'].upper()} · {acc['algorithm']} · {acc['digits']}d"
            self._manage_list.addItem(title + detail)
        if 0 <= cur_row < len(self._accounts):
            self._manage_list.setCurrentRow(cur_row)

    def _selected_account(self) -> tuple[int, dict | None]:
        idx = self._manage_list.currentRow()
        if 0 <= idx < len(self._accounts):
            return idx, self._accounts[idx]
        return -1, None

    def _move_selected(self, delta: int) -> None:
        idx, acc = self._selected_account()
        target = idx + delta
        if acc is None or target < 0 or target >= len(self._accounts):
            return
        self._accounts[idx], self._accounts[target] = self._accounts[target], self._accounts[idx]
        otp_core.save_accounts(self._accounts, touch_marker=True)
        self._refresh_manage_list()
        self._manage_list.setCurrentRow(target)
        self._refresh_export_list()

    def _qr_selected(self) -> None:
        _idx, acc = self._selected_account()
        if acc:
            self._open_single_export(acc)

    def _edit_selected(self) -> None:
        _idx, acc = self._selected_account()
        if acc:
            self._open_edit_account(acc)

    def _open_edit_account(self, acc: dict) -> None:
        self._editing_id = acc['id']
        self._e_issuer.setText(acc.get('issuer', ''))
        self._e_name.setText(acc.get('name', ''))
        is_hotp = acc.get('type') == 'hotp'
        self._e_counter.setVisible(is_hotp)
        self._e_counter_lbl.setVisible(is_hotp)
        self._e_counter.setValue(int(acc.get('counter', 0)))
        self._tabs.setCurrentWidget(self._tab_manage)
        self._manage_stack.setCurrentIndex(1)

    def _save_edit(self) -> None:
        if not self._editing_id:
            return
        idx = next((i for i, a in enumerate(self._accounts) if a['id'] == self._editing_id), -1)
        if idx == -1:
            return
        updated = dict(self._accounts[idx])
        updated['issuer'] = self._e_issuer.text().strip()
        updated['name'] = self._e_name.text().strip()
        if updated['type'] == 'hotp':
            updated['counter'] = self._e_counter.value()
        try:
            self._accounts[idx] = otp_core.normalize_account(updated)
            otp_core.save_accounts(self._accounts, touch_marker=True)
            self._reload_vault()
            self._refresh_manage_list()
            self._refresh_export_list()
            self._manage_stack.setCurrentIndex(0)
            self._show_message('Account updated')
        except Exception as exc:
            self._show_message(str(exc))

    def _delete_selected(self) -> None:
        _idx, acc = self._selected_account()
        if not acc:
            return
        label = acc['issuer'] or acc['name']
        res = QtWidgets.QMessageBox.question(
            self,
            f'Delete "{label}"?',
            'This removes the 2FA secret from your laptop KWallet / Secret Service. Your phone app is unaffected.',
        )
        if res == QtWidgets.QMessageBox.StandardButton.Yes:
            self._accounts = [a for a in self._accounts if a['id'] != acc['id']]
            otp_core.save_accounts(self._accounts, touch_marker=True)
            self._reload_vault()
            self._refresh_manage_list()
            self._refresh_export_list()
            self._show_message(f'Removed {label}')

    # ------------------------------------------------------------------
    # Navigation & lifecycle
    # ------------------------------------------------------------------

    def _navigate_initial_mode(self) -> None:
        m = self._initial_mode
        if m == 'webcam':
            self._tabs.setCurrentWidget(self._tab_webcam)
            self._start_camera()
        elif m == 'screen':
            self._tabs.setCurrentWidget(self._tab_import)
            QtCore.QTimer.singleShot(150, self._trigger_screen_capture)
        elif m == 'image':
            self._tabs.setCurrentWidget(self._tab_import)
            QtCore.QTimer.singleShot(150, self._trigger_file_picker)
        elif m == 'manual':
            self._tabs.setCurrentWidget(self._tab_manual)
        elif m == 'export':
            if self._target_id:
                acc = next((a for a in self._accounts if a['id'] == self._target_id), None)
                if acc:
                    self._open_single_export(acc)
                    return
            self._tabs.setCurrentWidget(self._tab_export)
            self._export_stack.setCurrentIndex(0)
        elif m == 'edit':
            if self._target_id:
                acc = next((a for a in self._accounts if a['id'] == self._target_id), None)
                if acc:
                    self._open_edit_account(acc)
                    return
            self._tabs.setCurrentWidget(self._tab_manage)
        elif m == 'manage':
            self._tabs.setCurrentWidget(self._tab_manage)
        else:
            self._tabs.setCurrentWidget(self._tab_webcam)
            self._start_camera()

    def _on_tab_changed(self, _index: int) -> None:
        cur = self._tabs.currentWidget()
        if cur is self._tab_webcam:
            self._start_camera()
        else:
            self._stop_camera()

        if cur is self._tab_export:
            self._reload_vault()
            self._refresh_export_list()
            if not self._opening_single_export:
                self._export_stack.setCurrentIndex(0)
        elif cur is self._tab_manage:
            self._reload_vault()
            self._refresh_manage_list()

    def closeEvent(self, event) -> None:
        self._stop_camera()
        super().closeEvent(event)


def main() -> int:
    parser = argparse.ArgumentParser(description='Google Authenticator KDE Plasma 6 Companion')
    parser.add_argument(
        '--mode',
        choices=['webcam', 'screen', 'image', 'manual', 'export', 'edit', 'manage'],
        default='webcam',
    )
    parser.add_argument('--id', dest='target_id', default=None)
    args, qt_args = parser.parse_known_args()

    app = QtWidgets.QApplication([sys.argv[0], *qt_args])
    app.setApplicationName('Google Authenticator')
    win = GAuthQtWindow(initial_mode=args.mode, target_id=args.target_id)
    win.show()
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
