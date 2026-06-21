"""core/window_utils.py 测试"""
from core.window_utils import MonitorInfo, WindowInfo, list_monitors


class TestMonitorInfo:
    def test_primary_label(self):
        m = MonitorInfo(index=1, left=0, top=0, width=1920, height=1080, is_primary=True)
        assert "主屏幕" in m.label
        assert "1920x1080" in m.label

    def test_secondary_label(self):
        m = MonitorInfo(index=2, left=1920, top=0, width=2560, height=1440, is_primary=False)
        assert "扩展屏幕" in m.label
        assert "2560x1440" in m.label

    def test_str_equals_label(self):
        m = MonitorInfo(index=1, left=0, top=0, width=1920, height=1080, is_primary=True)
        assert str(m) == m.label


class TestWindowInfo:
    def test_width_height(self):
        w = WindowInfo(hwnd=123, title="Test", rect=(100, 200, 900, 800))
        assert w.width == 800
        assert w.height == 600

    def test_str_contains_title(self):
        w = WindowInfo(hwnd=1, title="Notepad", rect=(0, 0, 640, 480))
        assert "Notepad" in str(w)
        assert "640x480" in str(w)

    def test_zero_size_window(self):
        w = WindowInfo(hwnd=1, title="X", rect=(100, 100, 100, 100))
        assert w.width == 0
        assert w.height == 0


class TestListMonitors:
    def test_returns_nonempty_list(self):
        monitors = list_monitors()
        assert len(monitors) >= 1

    def test_has_primary(self):
        monitors = list_monitors()
        primaries = [m for m in monitors if m.is_primary]
        assert len(primaries) >= 1

    def test_monitors_have_positive_size(self):
        for m in list_monitors():
            assert m.width > 0
            assert m.height > 0
