"""Windows 窗口和显示器枚举工具"""

from __future__ import annotations

import ctypes
import ctypes.wintypes
from dataclasses import dataclass
from typing import Optional

user32 = ctypes.windll.user32


@dataclass
class MonitorInfo:
    index: int
    left: int
    top: int
    width: int
    height: int
    is_primary: bool

    @property
    def label(self) -> str:
        tag = "主屏幕" if self.is_primary else f"扩展屏幕 {self.index}"
        return f"{tag} ({self.width}x{self.height})"

    def __str__(self):
        return self.label


@dataclass
class WindowInfo:
    hwnd: int
    title: str
    rect: tuple  # (left, top, right, bottom)

    @property
    def width(self) -> int:
        return self.rect[2] - self.rect[0]

    @property
    def height(self) -> int:
        return self.rect[3] - self.rect[1]

    def __str__(self):
        return f"{self.title} ({self.width}x{self.height})"


def list_monitors() -> list[MonitorInfo]:
    """枚举所有连接的显示器，返回按位置排序的列表"""
    try:
        import mss
        sct = mss.mss()
        monitors: list[MonitorInfo] = []
        primary_idx = -1
        for i, m in enumerate(sct.monitors):
            if i == 0:
                continue  # skip virtual combined screen
            is_primary = (m["left"] == 0 and m["top"] == 0)
            if is_primary:
                primary_idx = i
            monitors.append(MonitorInfo(
                index=i,
                left=m["left"],
                top=m["top"],
                width=m["width"],
                height=m["height"],
                is_primary=is_primary,
            ))
        if primary_idx == -1 and monitors:
            monitors[0].is_primary = True
        return monitors
    except ImportError:
        return [MonitorInfo(index=1, left=0, top=0, width=1920, height=1080, is_primary=True)]


def get_all_monitors_rect() -> tuple[int, int, int, int]:
    """获取所有显示器的组合区域 (left, top, width, height)"""
    try:
        import mss
        sct = mss.mss()
        virtual = sct.monitors[0]
        return (virtual["left"], virtual["top"], virtual["width"], virtual["height"])
    except Exception:
        return (0, 0, 1920, 1080)


def list_windows() -> list[WindowInfo]:
    """枚举所有可见的顶层窗口"""
    windows = []

    def _enum_callback(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return True

        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value

        if not title or title in ("Program Manager", "MSCTFIME UI", "ScreenCast - 无线投屏"):
            return True

        rect = ctypes.wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        w = rect.right - rect.left
        h = rect.bottom - rect.top
        if w < 100 or h < 100:
            return True

        windows.append(
            WindowInfo(
                hwnd=hwnd,
                title=title,
                rect=(rect.left, rect.top, rect.right, rect.bottom),
            )
        )
        return True

    WNDENUMPROC = ctypes.WINFUNCTYPE(
        ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM
    )
    user32.EnumWindows(WNDENUMPROC(_enum_callback), 0)
    return windows
