"""core/screen_streamer.py 测试"""
import queue
import time
import threading
import pytest
from unittest.mock import patch, MagicMock
from core.screen_streamer import _StreamBroadcaster, ScreenStreamer, CHUNK_SIZE, DEFAULT_PORT


class TestStreamBroadcaster:
    def test_subscribe_returns_queue(self):
        b = _StreamBroadcaster()
        q = b.subscribe()
        assert isinstance(q, queue.Queue)

    def test_broadcast_delivers_to_subscriber(self):
        b = _StreamBroadcaster()
        q = b.subscribe()
        b.broadcast(b"hello")
        assert q.get_nowait() == b"hello"

    def test_broadcast_to_multiple_subscribers(self):
        b = _StreamBroadcaster()
        q1 = b.subscribe()
        q2 = b.subscribe()
        b.broadcast(b"data")
        assert q1.get_nowait() == b"data"
        assert q2.get_nowait() == b"data"

    def test_unsubscribe_stops_delivery(self):
        b = _StreamBroadcaster()
        q = b.subscribe()
        b.unsubscribe(q)
        b.broadcast(b"data")
        assert q.empty()

    def test_unsubscribe_nonexistent_is_safe(self):
        b = _StreamBroadcaster()
        q = queue.Queue()
        b.unsubscribe(q)

    def test_drop_policy_replaces_oldest(self):
        b = _StreamBroadcaster()
        q = b.subscribe()
        for i in range(200):
            b.broadcast(f"chunk_{i}".encode())
        assert b.drop_count > 0
        last = None
        while not q.empty():
            last = q.get_nowait()
        assert last == b"chunk_199"

    def test_throughput_tracks_bytes(self):
        b = _StreamBroadcaster()
        b.clear()
        b.broadcast(b"x" * 1000)
        time.sleep(0.05)
        assert b.throughput_kbps > 0

    def test_clear_resets_state(self):
        b = _StreamBroadcaster()
        q = b.subscribe()
        b.broadcast(b"data")
        b.clear()
        assert b.throughput_kbps == 0
        assert b.drop_count == 0

    def test_thread_safety(self):
        b = _StreamBroadcaster()
        q = b.subscribe()
        errors = []

        def writer():
            try:
                for i in range(100):
                    b.broadcast(f"w{i}".encode())
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=writer) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert len(errors) == 0


class TestStreamBroadcasterStress:
    """广播器压力/并发测试"""

    def test_high_throughput_no_data_loss(self):
        """单客户端高频广播不丢数据"""
        b = _StreamBroadcaster()
        q = b.subscribe()
        total_chunks = 100
        for i in range(total_chunks):
            b.broadcast(f"d{i}".encode())

        received = 0
        while not q.empty():
            q.get_nowait()
            received += 1
        assert received == total_chunks

    def test_concurrent_subscribe_unsubscribe(self):
        """并发订阅/退订不崩溃"""
        b = _StreamBroadcaster()
        errors = []

        def sub_unsub():
            try:
                for _ in range(50):
                    q = b.subscribe()
                    b.broadcast(b"test")
                    b.unsubscribe(q)
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=sub_unsub) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert len(errors) == 0

    def test_many_clients(self):
        """10 个客户端同时订阅接收"""
        b = _StreamBroadcaster()
        queues = [b.subscribe() for _ in range(10)]
        b.broadcast(b"msg")
        for q in queues:
            assert q.get_nowait() == b"msg"

    def test_broadcast_after_clear(self):
        """clear 后广播不影响新订阅者"""
        b = _StreamBroadcaster()
        q1 = b.subscribe()
        b.broadcast(b"old")
        b.clear()
        q2 = b.subscribe()
        b.broadcast(b"new")
        assert q2.get_nowait() == b"new"


class TestScreenStreamerBuildCmd:
    def _make_streamer(self, **kwargs):
        defaults = dict(
            fps=20, quality="medium", capture_mode="fullscreen",
            bind_ip="192.168.1.100", scale_to="720p",
        )
        defaults.update(kwargs)
        return ScreenStreamer(**defaults)

    @patch("core.screen_streamer._get_ffmpeg_path", return_value="ffmpeg")
    def test_fullscreen_720p_command(self, _):
        s = self._make_streamer()
        cmd = s._build_ffmpeg_cmd()
        cmd_str = " ".join(cmd)
        assert "gdigrab" in cmd_str
        assert "desktop" in cmd_str
        assert "scale=1280:720" in cmd_str
        assert "libx264" in cmd_str
        assert "ultrafast" in cmd_str
        assert "zerolatency" in cmd_str
        assert "pipe:1" in cmd_str

    @patch("core.screen_streamer._get_ffmpeg_path", return_value="ffmpeg")
    def test_monitor_region_command(self, _):
        s = self._make_streamer(capture_mode="monitor", capture_region=(100, 200, 1920, 1080))
        cmd = s._build_ffmpeg_cmd()
        cmd_str = " ".join(cmd)
        assert "-offset_x 100" in cmd_str
        assert "-offset_y 200" in cmd_str
        assert "-video_size 1920x1080" in cmd_str

    @patch("core.screen_streamer._get_ffmpeg_path", return_value="ffmpeg")
    def test_window_region_uses_desktop(self, _):
        s = self._make_streamer(capture_mode="window", capture_region=(50, 50, 800, 600))
        cmd = s._build_ffmpeg_cmd()
        cmd_str = " ".join(cmd)
        assert "desktop" in cmd_str
        assert "title=" not in cmd_str

    @patch("core.screen_streamer._get_ffmpeg_path", return_value="ffmpeg")
    def test_original_scale_no_filter(self, _):
        s = self._make_streamer(scale_to="original")
        cmd = s._build_ffmpeg_cmd()
        cmd_str = " ".join(cmd)
        assert "scale=" not in cmd_str

    @patch("core.screen_streamer._get_ffmpeg_path", return_value="ffmpeg")
    def test_480p_scale(self, _):
        s = self._make_streamer(scale_to="480p")
        cmd = s._build_ffmpeg_cmd()
        cmd_str = " ".join(cmd)
        assert "scale=854:480" in cmd_str

    @patch("core.screen_streamer._get_ffmpeg_path", return_value="ffmpeg")
    def test_audio_enabled_uses_pipe(self, _):
        s = self._make_streamer(capture_audio=True)
        cmd = s._build_ffmpeg_cmd()
        cmd_str = " ".join(cmd)
        assert "pipe:0" in cmd_str
        assert "s16le" in cmd_str
        assert "-map 1:v" in cmd_str
        assert "-map 0:a" in cmd_str

    @patch("core.screen_streamer._get_ffmpeg_path", return_value="ffmpeg")
    def test_no_audio_uses_anullsrc(self, _):
        s = self._make_streamer(capture_audio=False)
        cmd = s._build_ffmpeg_cmd()
        cmd_str = " ".join(cmd)
        assert "anullsrc" in cmd_str
        assert "-map 0:v" in cmd_str
        assert "-map 1:a" in cmd_str

    @patch("core.screen_streamer._get_ffmpeg_path", return_value="ffmpeg")
    def test_quality_bitrate_mapping(self, _):
        for quality, expected_br in [("low", "2000k"), ("medium", "3500k"), ("high", "5000k")]:
            s = self._make_streamer(quality=quality)
            cmd = s._build_ffmpeg_cmd()
            assert expected_br in cmd, f"quality={quality} should use bitrate {expected_br}"

    @patch("core.screen_streamer._get_ffmpeg_path", return_value="ffmpeg")
    def test_fps_capped_at_25_with_scaling(self, _):
        s = self._make_streamer(fps=30, scale_to="720p")
        cmd = s._build_ffmpeg_cmd()
        assert "-framerate 25" in " ".join(cmd)

    @patch("core.screen_streamer._get_ffmpeg_path", return_value="ffmpeg")
    def test_negative_offset_clamped_to_zero(self, _):
        s = self._make_streamer(capture_mode="window", capture_region=(-10, -20, 800, 600))
        cmd = s._build_ffmpeg_cmd()
        cmd_str = " ".join(cmd)
        assert "-offset_x 0" in cmd_str
        assert "-offset_y 0" in cmd_str


class TestScreenStreamerProperties:
    def test_stream_url_format(self):
        s = ScreenStreamer(bind_ip="10.0.0.1")
        assert s.stream_url.startswith("http://10.0.0.1:")
        assert s.stream_url.endswith("/stream.ts")

    def test_initial_state(self):
        s = ScreenStreamer()
        assert s.is_running is False
        assert s.ffmpeg_error == ""

    def test_stop_without_start_is_safe(self):
        s = ScreenStreamer()
        s.stop()
        assert s.is_running is False
