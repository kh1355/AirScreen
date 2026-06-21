"""主窗口 — ScreenCast 投屏控制界面"""

from __future__ import annotations

import os
import logging
from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QListWidget, QListWidgetItem, QPushButton, QRadioButton,
    QButtonGroup, QComboBox, QGroupBox, QMessageBox, QSizePolicy,
    QCheckBox,
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QSize, QTimer

from core.dlna_discovery import DLNADevice, discover_devices
from core.dlna_controller import DLNAController
from core.screen_streamer import ScreenStreamer
from core.file_server import FileServer
from core.window_utils import list_windows, list_monitors, MonitorInfo, WindowInfo
from core.audio_utils import list_speakers
from utils.network import get_local_ip, get_all_local_ips, _is_typical_lan_ip
from ui.styles import MAIN_STYLE

logger = logging.getLogger(__name__)


class _DiscoveryWorker(QThread):
    finished = pyqtSignal(list)
    error = pyqtSignal(str)

    def __init__(self, bind_ip: str = ""):
        super().__init__()
        self.bind_ip = bind_ip

    def run(self):
        try:
            all_devices: dict[str, object] = {}
            ips = [self.bind_ip] if self.bind_ip else self._get_scan_ips()
            for ip in ips:
                try:
                    found = discover_devices(timeout=5.0, local_ip=ip)
                    for d in found:
                        all_devices.setdefault(d.udn, d)
                except Exception:
                    continue
            self.finished.emit(list(all_devices.values()))
        except Exception as e:
            self.error.emit(str(e))

    @staticmethod
    def _get_scan_ips() -> list[str]:
        ips = get_all_local_ips()
        lan = [ip for ip in ips if _is_typical_lan_ip(ip)]
        return lan if lan else ips


class _CastWorker(QThread):
    success = pyqtSignal()
    error = pyqtSignal(str)

    def __init__(self, controller: DLNAController, stream_url: str):
        super().__init__()
        self.controller = controller
        self.stream_url = stream_url

    def run(self):
        try:
            if self.controller.cast_screen(self.stream_url):
                self.success.emit()
            else:
                self.error.emit("电视未响应投屏指令，请确认电视已开启且支持 DLNA")
        except Exception as e:
            self.error.emit(str(e))


class _FileCastWorker(QThread):
    success = pyqtSignal()
    error = pyqtSignal(str)

    def __init__(self, controller: DLNAController, file_url: str,
                 mime: str, title: str):
        super().__init__()
        self.controller = controller
        self.file_url = file_url
        self.mime = mime
        self.title = title

    def run(self):
        try:
            if self.controller.cast_file(self.file_url, self.mime, self.title):
                self.success.emit()
            else:
                self.error.emit("电视未响应文件投屏指令")
        except Exception as e:
            self.error.emit(str(e))


_VIDEO_EXTS = {".mp4", ".mkv", ".avi", ".ts", ".mov", ".wmv", ".flv", ".webm", ".mpg", ".mpeg", ".m4v", ".3gp"}


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ScreenCast - 无线投屏")
        self.setMinimumSize(500, 760)
        self.resize(500, 820)
        self.setAcceptDrops(True)

        self._devices: list[DLNADevice] = []
        self._monitors: list[MonitorInfo] = []
        self._windows: list[WindowInfo] = []
        self._speakers: list[dict] = []
        self._streamer: ScreenStreamer | None = None
        self._file_server: FileServer | None = None
        self._selected_file: str = ""
        self._controller: DLNAController | None = None
        self._discovery_worker: _DiscoveryWorker | None = None
        self._cast_worker: _CastWorker | None = None

        self._status_timer = QTimer()
        self._status_timer.timeout.connect(self._update_live_status)

        self._init_ui()
        self.setStyleSheet(MAIN_STYLE)
        self._load_monitors()
        self._load_speakers()

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(500, self._on_scan)

    def _init_ui(self):
        central = QWidget()
        central.setObjectName("centralWidget")
        self.setCentralWidget(central)

        root = QVBoxLayout(central)
        root.setContentsMargins(24, 16, 24, 20)
        root.setSpacing(10)

        # ── 标题 ──
        title = QLabel("ScreenCast")
        title.setObjectName("titleLabel")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(title)

        subtitle = QLabel("将屏幕画面无线投射到智能电视")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setStyleSheet("color: #808090; font-size: 12px; margin-bottom: 4px;")
        root.addWidget(subtitle)

        # ── 设备列表 ──
        dev_header = QHBoxLayout()
        dev_label = QLabel("可用设备")
        dev_label.setObjectName("sectionLabel")
        dev_header.addWidget(dev_label)
        dev_header.addStretch()
        self._btn_refresh = QPushButton("重新扫描")
        self._btn_refresh.setObjectName("refreshButton")
        self._btn_refresh.clicked.connect(self._on_scan)
        dev_header.addWidget(self._btn_refresh)
        root.addLayout(dev_header)

        self._device_list = QListWidget()
        self._device_list.setMinimumHeight(100)
        self._device_list.setMaximumHeight(160)
        self._device_list.currentRowChanged.connect(self._on_device_selected)
        root.addWidget(self._device_list)

        # ── 投屏源设置 ──
        source_group = QGroupBox("投屏源")
        sl = QVBoxLayout(source_group)
        sl.setSpacing(8)

        # 模式选择
        mode_row = QHBoxLayout()
        self._mode_group = QButtonGroup()
        self._radio_monitor = QRadioButton("指定屏幕")
        self._radio_monitor.setChecked(True)
        self._radio_all = QRadioButton("所有屏幕")
        self._radio_window = QRadioButton("指定窗口")
        self._radio_file = QRadioButton("视频文件")
        self._mode_group.addButton(self._radio_monitor, 0)
        self._mode_group.addButton(self._radio_all, 1)
        self._mode_group.addButton(self._radio_window, 2)
        self._mode_group.addButton(self._radio_file, 3)
        mode_row.addWidget(self._radio_monitor)
        mode_row.addWidget(self._radio_all)
        mode_row.addWidget(self._radio_window)
        mode_row.addWidget(self._radio_file)
        mode_row.addStretch()
        sl.addLayout(mode_row)
        self._radio_monitor.toggled.connect(self._on_mode_changed)
        self._radio_all.toggled.connect(self._on_mode_changed)
        self._radio_window.toggled.connect(self._on_mode_changed)
        self._radio_file.toggled.connect(self._on_mode_changed)

        # 显示器选择
        self._monitor_row = QWidget()
        mr = QHBoxLayout(self._monitor_row)
        mr.setContentsMargins(0, 0, 0, 0)
        mr.addWidget(QLabel("屏幕"))
        self._combo_monitors = QComboBox()
        self._combo_monitors.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        mr.addWidget(self._combo_monitors)
        sl.addWidget(self._monitor_row)

        # 窗口选择
        self._window_row = QWidget()
        wr = QHBoxLayout(self._window_row)
        wr.setContentsMargins(0, 0, 0, 0)
        wr.addWidget(QLabel("窗口"))
        self._combo_windows = QComboBox()
        self._combo_windows.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        wr.addWidget(self._combo_windows)
        btn_rw = QPushButton("刷新")
        btn_rw.setObjectName("refreshButton")
        btn_rw.setFixedWidth(54)
        btn_rw.clicked.connect(self._refresh_windows)
        wr.addWidget(btn_rw)
        sl.addWidget(self._window_row)
        self._window_row.setVisible(False)

        # 文件选择
        self._file_row = QWidget()
        fl = QVBoxLayout(self._file_row)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(4)
        file_pick = QHBoxLayout()
        file_pick.addWidget(QLabel("文件"))
        self._lbl_file = QLabel("拖放视频文件到此窗口，或点击浏览...")
        self._lbl_file.setObjectName("dropHintLabel")
        self._lbl_file.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        file_pick.addWidget(self._lbl_file)
        btn_browse = QPushButton("浏览...")
        btn_browse.setObjectName("refreshButton")
        btn_browse.setFixedWidth(64)
        btn_browse.clicked.connect(self._browse_file)
        file_pick.addWidget(btn_browse)
        fl.addLayout(file_pick)
        self._lbl_file_info = QLabel("")
        self._lbl_file_info.setStyleSheet("color: #808090; font-size: 11px; padding-left: 4px;")
        fl.addWidget(self._lbl_file_info)
        sl.addWidget(self._file_row)
        self._file_row.setVisible(False)

        root.addWidget(source_group)

        # ── 音频设置 ──
        audio_group = QGroupBox("音频")
        al = QVBoxLayout(audio_group)
        al.setSpacing(8)

        self._chk_audio = QCheckBox("同步系统音频到电视")
        self._chk_audio.setChecked(True)
        al.addWidget(self._chk_audio)

        self._chk_mute = QCheckBox("投屏时本机静音")
        self._chk_mute.setChecked(True)
        al.addWidget(self._chk_mute)

        audio_dev_row = QHBoxLayout()
        audio_dev_row.addWidget(QLabel("音频源"))
        self._combo_audio = QComboBox()
        self._combo_audio.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        audio_dev_row.addWidget(self._combo_audio)
        al.addLayout(audio_dev_row)

        root.addWidget(audio_group)

        # ── 编码设置 ──
        enc_group = QGroupBox("编码")
        el = QVBoxLayout(enc_group)
        row1 = QHBoxLayout()
        row1.addWidget(QLabel("画质"))
        self._combo_quality = QComboBox()
        self._combo_quality.addItems(["流畅", "标清", "高清"])
        self._combo_quality.setCurrentIndex(1)
        row1.addWidget(self._combo_quality)
        row1.addSpacing(12)
        row1.addWidget(QLabel("分辨率"))
        self._combo_scale = QComboBox()
        self._combo_scale.addItem("720p (推荐)", "720p")
        self._combo_scale.addItem("480p (极速)", "480p")
        self._combo_scale.addItem("原始", "original")
        self._combo_scale.setCurrentIndex(0)
        row1.addWidget(self._combo_scale)
        el.addLayout(row1)
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("帧率"))
        self._combo_fps = QComboBox()
        self._combo_fps.addItems(["15", "20", "25"])
        self._combo_fps.setCurrentIndex(1)
        row2.addWidget(self._combo_fps)
        row2.addSpacing(12)
        row2.addWidget(QLabel("网卡"))
        self._combo_nic = QComboBox()
        self._populate_nics()
        row2.addWidget(self._combo_nic)
        el.addLayout(row2)
        root.addWidget(enc_group)

        root.addSpacing(4)

        # ── 按钮 ──
        self._btn_cast = QPushButton("开始投屏")
        self._btn_cast.setObjectName("castButton")
        self._btn_cast.setEnabled(False)
        self._btn_cast.clicked.connect(self._on_cast)
        root.addWidget(self._btn_cast)

        self._btn_stop = QPushButton("停止投屏")
        self._btn_stop.setObjectName("stopButton")
        self._btn_stop.clicked.connect(self._on_stop)
        self._btn_stop.setVisible(False)
        root.addWidget(self._btn_stop)

        root.addStretch()

        # ── 状态栏 ──
        self._status = QLabel("正在扫描设备...")
        self._status.setObjectName("statusLabel")
        self._status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._status.setWordWrap(True)
        root.addWidget(self._status)

    # ────────── 数据加载 ──────────

    def _load_monitors(self):
        self._monitors = list_monitors()
        self._combo_monitors.clear()
        for m in self._monitors:
            self._combo_monitors.addItem(m.label)
        for i, m in enumerate(self._monitors):
            if m.is_primary:
                self._combo_monitors.setCurrentIndex(i)
                break

    def _load_speakers(self):
        self._speakers = list_speakers()
        self._combo_audio.clear()
        for s in self._speakers:
            tag = " (默认)" if s["is_default"] else ""
            self._combo_audio.addItem(f"{s['name']}{tag}", s["id"])
        for i, s in enumerate(self._speakers):
            if s["is_default"]:
                self._combo_audio.setCurrentIndex(i)
                break

    def _populate_nics(self):
        self._combo_nic.clear()
        self._combo_nic.addItem("自动", "")
        for ip in get_all_local_ips():
            tag = " [LAN]" if _is_typical_lan_ip(ip) else ""
            self._combo_nic.addItem(f"{ip}{tag}", ip)
        best = get_local_ip()
        for i in range(self._combo_nic.count()):
            if self._combo_nic.itemData(i) == best:
                self._combo_nic.setCurrentIndex(i)
                break

    def _selected_ip(self) -> str:
        return self._combo_nic.currentData() or ""

    # ────────── 设备扫描 ──────────

    def _on_scan(self):
        self._btn_refresh.setEnabled(False)
        self._btn_refresh.setText("扫描中...")
        self._status.setText("正在扫描局域网设备...")
        self._device_list.clear()

        self._discovery_worker = _DiscoveryWorker(bind_ip=self._selected_ip())
        self._discovery_worker.finished.connect(self._on_scan_done)
        self._discovery_worker.error.connect(self._on_scan_error)
        self._discovery_worker.start()

    def _on_scan_done(self, devices: list):
        self._devices = devices
        self._device_list.clear()
        for dev in devices:
            self._device_list.addItem(
                QListWidgetItem(f"  {dev.friendly_name}  [{dev.ip}]")
            )
        self._btn_refresh.setEnabled(True)
        self._btn_refresh.setText("重新扫描")
        if devices:
            self._status.setText(f"发现 {len(devices)} 台设备，选择后点击投屏")
            self._device_list.setCurrentRow(0)
        else:
            self._status.setText("未发现设备 — 请确认电视已开机且在同一局域网")
            self._btn_cast.setEnabled(False)

    def _on_scan_error(self, msg: str):
        self._btn_refresh.setEnabled(True)
        self._btn_refresh.setText("重新扫描")
        self._status.setText(f"扫描出错: {msg}")

    def _on_device_selected(self, row: int):
        self._btn_cast.setEnabled(row >= 0 and not self._is_casting())

    # ────────── 投屏模式 ──────────

    def _on_mode_changed(self, _: bool):
        is_file = self._radio_file.isChecked()
        self._monitor_row.setVisible(self._radio_monitor.isChecked())
        self._window_row.setVisible(self._radio_window.isChecked())
        self._file_row.setVisible(is_file)
        # 文件投屏不需要编码/音频设置
        for w in (self._combo_quality, self._combo_scale, self._combo_fps,
                  self._chk_audio, self._chk_mute, self._combo_audio):
            w.setEnabled(not is_file)
        if self._radio_window.isChecked() and self._combo_windows.count() == 0:
            self._refresh_windows()

    def _browse_file(self):
        from PyQt6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(
            self, "选择视频文件", "",
            "视频文件 (*.mp4 *.mkv *.avi *.ts *.mov *.wmv *.flv *.webm *.mpg *.mpeg *.m4v);;所有文件 (*)",
        )
        if path:
            self._set_selected_file(path)

    def _set_selected_file(self, path: str):
        self._selected_file = path
        name = os.path.basename(path)
        if len(name) > 40:
            name = name[:37] + "..."
        self._lbl_file.setText(name)
        self._lbl_file.setObjectName("")
        self._lbl_file.setStyleSheet("color: #e0e0e8; font-size: 12px;")
        size_mb = os.path.getsize(path) / 1048576
        ext = os.path.splitext(path)[1].upper().lstrip(".")
        self._lbl_file_info.setText(f"{ext} | {size_mb:.1f} MB")

    def _refresh_windows(self):
        self._combo_windows.clear()
        self._windows = list_windows()
        for w in self._windows:
            t = w.title if len(w.title) <= 36 else w.title[:33] + "..."
            self._combo_windows.addItem(f"{t} ({w.width}x{w.height})")

    # ────────── 投屏控制 ──────────

    def _is_casting(self) -> bool:
        if self._streamer is not None and self._streamer.is_running:
            return True
        if self._file_server is not None and self._file_server.is_running:
            return True
        return False

    def _on_cast(self):
        row = self._device_list.currentRow()
        if row < 0 or row >= len(self._devices):
            return

        device = self._devices[row]
        bind_ip = self._selected_ip() or get_local_ip()

        self._status.setText("正在启动投屏...")
        self._btn_cast.setEnabled(False)
        self._set_settings_enabled(False)

        if self._radio_file.isChecked():
            self._on_cast_file(device, bind_ip)
        else:
            self._on_cast_screen(device, bind_ip)

    def _on_cast_file(self, device: DLNADevice, bind_ip: str):
        """视频文件投屏 — 直接提供文件给电视下载播放"""
        if not self._selected_file or not os.path.isfile(self._selected_file):
            QMessageBox.warning(self, "提示", "请先选择一个视频文件")
            self._btn_cast.setEnabled(True)
            self._set_settings_enabled(True)
            return

        try:
            self._file_server = FileServer(bind_ip=bind_ip)
            file_url = self._file_server.start(self._selected_file)
        except Exception as e:
            self._status.setText(f"启动文件服务失败: {e}")
            self._btn_cast.setEnabled(True)
            self._set_settings_enabled(True)
            return

        self._controller = DLNAController(device)
        self._status.setText(f"正在推送文件到 {device.friendly_name}...")

        mime = self._file_server.mime_type
        title = os.path.basename(self._selected_file)

        self._cast_worker = _FileCastWorker(self._controller, file_url, mime, title)
        self._cast_worker.success.connect(self._on_cast_success)
        self._cast_worker.error.connect(self._on_cast_error)
        self._cast_worker.start()

    def _on_cast_screen(self, device: DLNADevice, bind_ip: str):
        """屏幕镜像投屏"""
        quality_map = {0: "low", 1: "medium", 2: "high"}
        quality = quality_map.get(self._combo_quality.currentIndex(), "medium")
        fps = int(self._combo_fps.currentText())

        capture_mode = "fullscreen"
        window_title = ""
        capture_region = None

        if self._radio_monitor.isChecked():
            idx = self._combo_monitors.currentIndex()
            if 0 <= idx < len(self._monitors):
                m = self._monitors[idx]
                capture_mode = "monitor"
                capture_region = (m.left, m.top, m.width, m.height)
        elif self._radio_window.isChecked():
            capture_mode = "window"
            idx = self._combo_windows.currentIndex()
            if 0 <= idx < len(self._windows):
                w = self._windows[idx]
                left, top, right, bottom = w.rect
                capture_region = (left, top, right - left, bottom - top)
            else:
                QMessageBox.warning(self, "提示", "请先选择一个窗口")
                self._btn_cast.setEnabled(True)
                self._set_settings_enabled(True)
                return

        capture_audio = self._chk_audio.isChecked()
        mute_local = self._chk_mute.isChecked()
        audio_id = self._combo_audio.currentData() or ""
        scale_to = self._combo_scale.currentData() or "720p"

        try:
            self._streamer = ScreenStreamer(
                fps=fps,
                quality=quality,
                capture_mode=capture_mode,
                window_title=window_title,
                bind_ip=bind_ip,
                capture_region=capture_region,
                capture_audio=capture_audio,
                audio_speaker_id=audio_id,
                mute_local=mute_local,
                scale_to=scale_to,
            )
            self._streamer.start()
        except RuntimeError as e:
            self._status.setText(f"启动失败: {e}")
            self._btn_cast.setEnabled(True)
            self._set_settings_enabled(True)
            return

        self._controller = DLNAController(device)
        self._status.setText(f"正在连接 {device.friendly_name}...")

        self._cast_worker = _CastWorker(self._controller, self._streamer.stream_url)
        self._cast_worker.success.connect(self._on_cast_success)
        self._cast_worker.error.connect(self._on_cast_error)
        self._cast_worker.start()

    def _on_cast_success(self):
        dev = self._devices[self._device_list.currentRow()]
        self._status.setText(f"正在投屏到 {dev.friendly_name}")
        self._btn_cast.setVisible(False)
        self._btn_stop.setVisible(True)
        self._device_list.setEnabled(False)
        self._status_timer.start(2000)

    def _on_cast_error(self, msg: str):
        detail = msg
        if self._streamer and self._streamer.ffmpeg_error:
            detail += f" | FFmpeg: {self._streamer.ffmpeg_error[:200]}"
        self._status.setText(f"投屏失败: {detail[:150]}")
        logger.error("投屏失败: %s", detail)
        self._btn_cast.setEnabled(True)
        self._set_settings_enabled(True)
        if self._streamer:
            self._streamer.stop()
            self._streamer = None

    def _on_stop(self):
        self._status_timer.stop()
        self._status.setText("正在停止...")
        if self._controller:
            try:
                self._controller.stop()
            except Exception:
                pass
            self._controller = None
        if self._streamer:
            self._streamer.stop()
            self._streamer = None
        if self._file_server:
            self._file_server.stop()
            self._file_server = None

        self._btn_stop.setVisible(False)
        self._btn_cast.setVisible(True)
        self._btn_cast.setEnabled(self._device_list.currentRow() >= 0)
        self._device_list.setEnabled(True)
        self._set_settings_enabled(True)
        self._status.setText("投屏已停止")

    def _update_live_status(self):
        if not self._is_casting():
            self._status_timer.stop()
            return
        dev_name = ""
        row = self._device_list.currentRow()
        if 0 <= row < len(self._devices):
            dev_name = self._devices[row].friendly_name
        if self._file_server and self._file_server.is_running:
            fname = os.path.basename(self._selected_file) if self._selected_file else ""
            self._status.setText(f"正在播放 {fname} -> {dev_name}")
        elif self._streamer:
            kbps = self._streamer.throughput_kbps
            drops = self._streamer.drop_count
            drop_text = f"  丢包 {drops}" if drops else ""
            self._status.setText(
                f"正在投屏到 {dev_name}  |  码率 {kbps:.0f} kbps{drop_text}"
            )

    def _set_settings_enabled(self, enabled: bool):
        for w in (
            self._combo_monitors, self._combo_windows, self._combo_quality,
            self._combo_fps, self._combo_nic, self._combo_audio,
            self._combo_scale, self._chk_audio, self._chk_mute,
            self._radio_monitor, self._radio_all, self._radio_window,
            self._radio_file,
        ):
            w.setEnabled(enabled)

    # ────────── 拖放支持 ──────────

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                path = url.toLocalFile()
                ext = os.path.splitext(path)[1].lower()
                if ext in _VIDEO_EXTS:
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            ext = os.path.splitext(path)[1].lower()
            if ext in _VIDEO_EXTS and os.path.isfile(path):
                self._set_selected_file(path)
                self._radio_file.setChecked(True)
                self._status.setText(f"已选择: {os.path.basename(path)}")
                break

    # ────────── 窗口事件 ──────────

    def closeEvent(self, event):
        self._on_stop()
        event.accept()
