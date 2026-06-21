"""屏幕捕获 + FFmpeg 编码 + HTTP 流媒体服务器"""

from __future__ import annotations

import socket
import subprocess
import threading
import queue
import time
import logging
from http.server import HTTPServer, BaseHTTPRequestHandler
from socketserver import ThreadingMixIn
from typing import Optional

from utils.network import get_local_ip, find_free_port
from core.audio_utils import AudioLoopbackCapture, mute_system_audio, unmute_system_audio

logger = logging.getLogger(__name__)

DEFAULT_PORT = 8090
CHUNK_SIZE = 8192


def _get_ffmpeg_path() -> str:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        return "ffmpeg"


class _StreamBroadcaster:
    def __init__(self):
        self._clients: list[queue.Queue] = []
        self._lock = threading.Lock()
        self._bytes_sent = 0
        self._start_time = 0.0
        self._drop_count = 0

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=128)
        with self._lock:
            self._clients.append(q)
        return q

    def unsubscribe(self, q: queue.Queue):
        with self._lock:
            if q in self._clients:
                self._clients.remove(q)

    def broadcast(self, data: bytes):
        with self._lock:
            clients = list(self._clients)

        dropped = 0
        for q in clients:
            try:
                q.put_nowait(data)
            except queue.Full:
                try:
                    q.get_nowait()
                except queue.Empty:
                    pass
                try:
                    q.put_nowait(data)
                except queue.Full:
                    pass
                dropped += 1

        with self._lock:
            self._bytes_sent += len(data)
            if dropped:
                self._drop_count += dropped

    def clear(self):
        with self._lock:
            self._clients.clear()
            self._bytes_sent = 0
            self._start_time = time.time()
            self._drop_count = 0

    @property
    def throughput_kbps(self) -> float:
        with self._lock:
            elapsed = time.time() - self._start_time if self._start_time else 0
            if elapsed > 0:
                return (self._bytes_sent * 8 / 1000) / elapsed
            return 0

    @property
    def drop_count(self) -> int:
        with self._lock:
            return self._drop_count


_broadcaster = _StreamBroadcaster()


class _StreamHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        logger.info("HTTP GET %s from %s", self.path, self.client_address[0])
        if self.path not in ("/stream.ts", "/stream", "/"):
            self.send_error(404)
            return

        self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.send_response(200)
        self.send_header("Content-Type", "video/mp2t")
        self.send_header("Cache-Control", "no-cache, no-store")
        self.send_header("Pragma", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("transferMode.dlna.org", "Streaming")
        self.end_headers()

        client_queue = _broadcaster.subscribe()
        logger.info("Client connected: %s", self.client_address[0])
        try:
            while True:
                try:
                    data = client_queue.get(timeout=15)
                    self.wfile.write(data)
                    self.wfile.flush()
                except queue.Empty:
                    continue
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    break
        finally:
            _broadcaster.unsubscribe(client_queue)
            logger.info("Client disconnected: %s", self.client_address[0])

    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Type", "video/mp2t")
        self.send_header("transferMode.dlna.org", "Streaming")
        self.end_headers()

    def log_message(self, format, *args):
        pass


class _ThreadedHTTPServer(ThreadingMixIn, HTTPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 8

    def server_bind(self):
        self.socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 32768)
        super().server_bind()


class ScreenStreamer:
    def __init__(
        self,
        fps: int = 30,
        quality: str = "medium",
        capture_mode: str = "fullscreen",
        window_title: str = "",
        bind_ip: str = "",
        capture_region: tuple[int, int, int, int] | None = None,
        capture_audio: bool = False,
        audio_speaker_id: str = "",
        mute_local: bool = False,
        scale_to: str = "720p",
    ):
        self.fps = fps
        self.quality = quality
        self.capture_mode = capture_mode
        self.window_title = window_title
        self.capture_region = capture_region
        self.capture_audio = capture_audio
        self.audio_speaker_id = audio_speaker_id
        self.mute_local = mute_local
        self.scale_to = scale_to

        self._ffmpeg_proc: Optional[subprocess.Popen] = None
        self._http_server: Optional[_ThreadedHTTPServer] = None
        self._audio_capture: Optional[AudioLoopbackCapture] = None
        self._threads: list[threading.Thread] = []
        self._running = False
        self._local_ip = bind_ip or get_local_ip()
        self._port = DEFAULT_PORT
        self._ffmpeg_error: str = ""
        self._was_muted = False
        self._audio_write_count = 0

    @property
    def stream_url(self) -> str:
        return f"http://{self._local_ip}:{self._port}/stream.ts"

    @property
    def ffmpeg_error(self) -> str:
        return self._ffmpeg_error

    @property
    def throughput_kbps(self) -> float:
        return _broadcaster.throughput_kbps

    @property
    def drop_count(self) -> int:
        return _broadcaster.drop_count

    def _build_ffmpeg_cmd(self) -> list[str]:
        ffmpeg = _get_ffmpeg_path()

        scale_map = {
            "original": None,
            "720p": (1280, 720),
            "480p": (854, 480),
        }
        target_res = scale_map.get(self.scale_to)

        bitrate_map = {"low": "2000k", "medium": "3500k", "high": "5000k"}
        bitrate = bitrate_map.get(self.quality, "2500k")

        fps = min(self.fps, 25) if target_res else self.fps
        gop = fps

        logger.info(
            "Encoder: x264 | scale=%s fps=%d bitrate=%s",
            self.scale_to, fps, bitrate,
        )

        cmd = [ffmpeg, "-hide_banner", "-loglevel", "warning",
               "-probesize", "32",
               "-fflags", "+nobuffer+flush_packets",
               "-flags", "+low_delay"]

        if self.capture_audio:
            cmd += [
                "-f", "s16le", "-ar", "44100", "-ac", "2",
                "-thread_queue_size", "1024",
                "-i", "pipe:0",
            ]

        if self.capture_mode in ("window", "monitor") and self.capture_region:
            ox, oy, w, h = self.capture_region
            ox = max(0, ox)
            oy = max(0, oy)
            cmd += ["-f", "gdigrab",
                    "-offset_x", str(ox), "-offset_y", str(oy),
                    "-video_size", f"{w}x{h}",
                    "-framerate", str(fps),
                    "-thread_queue_size", "512",
                    "-i", "desktop"]
        else:
            cmd += ["-f", "gdigrab", "-framerate", str(fps),
                    "-thread_queue_size", "512",
                    "-i", "desktop"]

        if self.capture_audio:
            vid_idx = 1
            aud_idx = 0
        else:
            vid_idx = 0
            cmd += ["-f", "lavfi", "-i",
                    "anullsrc=channel_layout=stereo:sample_rate=44100"]
            aud_idx = 1

        cmd += ["-map", f"{vid_idx}:v", "-map", f"{aud_idx}:a"]

        vf_filters = []
        if target_res:
            w, h = target_res
            vf_filters.append(f"scale={w}:{h}:flags=lanczos")
        if vf_filters:
            cmd += ["-vf", ",".join(vf_filters)]

        cmd += ["-af", "aresample=async=1000:first_pts=0"]

        bitrate_int = int(bitrate.replace("k", ""))
        cmd += [
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-tune", "zerolatency",
            "-b:v", bitrate,
            "-maxrate", f"{int(bitrate_int * 1.2)}k",
            "-bufsize", f"{bitrate_int // 2}k",
            "-profile:v", "baseline",
            "-level", "3.1",
            "-pix_fmt", "yuv420p",
            "-g", str(gop),
            "-keyint_min", str(gop),
            "-sc_threshold", "0",
            "-x264-params",
            "rc-lookahead=0:sync-lookahead=0:no-mbtree=1:aq-mode=0:bframes=0:nal-hrd=cbr",
            "-c:a", "aac",
            "-b:a", "96k",
            "-ar", "44100",
            "-ac", "2",
            "-muxdelay", "0",
            "-muxpreload", "0",
            "-f", "mpegts",
            "-mpegts_flags", "+resend_headers",
            "-pat_period", "0.1",
            "-sdt_period", "0.5",
            "-flush_packets", "1",
            "pipe:1",
        ]
        return cmd

    def _reader_loop(self):
        while self._running and self._ffmpeg_proc and self._ffmpeg_proc.poll() is None:
            try:
                data = self._ffmpeg_proc.stdout.read(CHUNK_SIZE)
                if data:
                    _broadcaster.broadcast(data)
                else:
                    break
            except Exception as e:
                logger.error("Reader error: %s", e)
                break

        if self._ffmpeg_proc and self._ffmpeg_proc.poll() is not None:
            try:
                stderr = self._ffmpeg_proc.stderr.read()
                if stderr:
                    self._ffmpeg_error = stderr.decode("utf-8", errors="ignore")
                    logger.error("FFmpeg stderr: %s", self._ffmpeg_error)
            except Exception:
                pass

    def _server_loop(self):
        try:
            self._http_server = _ThreadedHTTPServer(
                ("0.0.0.0", self._port), _StreamHandler
            )
            self._http_server.timeout = 1
            logger.info("HTTP server on port %d", self._port)
            while self._running:
                self._http_server.handle_request()
        except Exception as e:
            logger.error("HTTP server error: %s", e)

    def _audio_data_callback(self, pcm_data: bytes):
        if self._ffmpeg_proc and self._ffmpeg_proc.stdin:
            try:
                self._ffmpeg_proc.stdin.write(pcm_data)
                self._audio_write_count += 1
                if self._audio_write_count % 5 == 0:
                    self._ffmpeg_proc.stdin.flush()
            except (BrokenPipeError, OSError):
                pass

    def start(self) -> bool:
        if self._running:
            return True

        _broadcaster.clear()
        self._port = find_free_port(DEFAULT_PORT)
        self._running = True

        server_thread = threading.Thread(target=self._server_loop, daemon=True)
        server_thread.start()
        self._threads.append(server_thread)
        time.sleep(0.3)

        cmd = self._build_ffmpeg_cmd()
        logger.info("FFmpeg: %s", " ".join(cmd))

        stdin_mode = subprocess.PIPE if self.capture_audio else subprocess.DEVNULL

        try:
            self._ffmpeg_proc = subprocess.Popen(
                cmd,
                stdin=stdin_mode,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except FileNotFoundError:
            self._running = False
            raise RuntimeError("找不到 FFmpeg。请安装: pip install imageio-ffmpeg")
        except Exception as e:
            self._running = False
            raise RuntimeError(f"启动 FFmpeg 失败: {e}")

        # reader 必须在 FFmpeg 启动后立即运行，防止 stdout 管道阻塞
        reader_thread = threading.Thread(target=self._reader_loop, daemon=True)
        reader_thread.start()
        self._threads.append(reader_thread)

        if self.capture_audio:
            # 预填 500ms 静默数据让 FFmpeg 立刻开始编码
            silence = b"\x00" * (44100 * 2 * 2 // 2)
            try:
                self._ffmpeg_proc.stdin.write(silence)
                self._ffmpeg_proc.stdin.flush()
            except Exception:
                pass
            self._audio_capture = AudioLoopbackCapture(
                speaker_id=self.audio_speaker_id,
            )
            self._audio_capture.start(self._audio_data_callback)
            logger.info("Audio loopback capture started")

        if self.mute_local:
            mute_system_audio()
            self._was_muted = True

        time.sleep(1.0)
        if self._ffmpeg_proc.poll() is not None:
            stderr = self._ffmpeg_proc.stderr.read().decode("utf-8", errors="ignore")
            self._running = False
            raise RuntimeError(f"FFmpeg 启动失败:\n{stderr[-300:]}")

        logger.info("Streaming at %s (throughput check in 3s...)", self.stream_url)

        def _log_throughput():
            time.sleep(3)
            while self._running:
                logger.info(
                    "Stream: %.0f kbps | drops=%d",
                    _broadcaster.throughput_kbps,
                    _broadcaster.drop_count,
                )
                time.sleep(5)

        threading.Thread(target=_log_throughput, daemon=True).start()
        return True

    def stop(self):
        self._running = False

        if self._audio_capture:
            try:
                self._audio_capture.stop()
            except Exception:
                pass
            self._audio_capture = None

        if self._ffmpeg_proc:
            try:
                if self._ffmpeg_proc.stdin:
                    self._ffmpeg_proc.stdin.close()
            except Exception:
                pass
            try:
                self._ffmpeg_proc.terminate()
                self._ffmpeg_proc.wait(timeout=3)
            except Exception:
                try:
                    self._ffmpeg_proc.kill()
                    self._ffmpeg_proc.wait(timeout=2)
                except Exception:
                    pass
            self._ffmpeg_proc = None

        if self._http_server:
            try:
                self._http_server.server_close()
            except Exception:
                pass
            self._http_server = None

        if getattr(self, "_was_muted", False):
            try:
                unmute_system_audio()
            except Exception:
                pass
            self._was_muted = False

        _broadcaster.clear()
        self._threads.clear()

    @property
    def is_running(self) -> bool:
        return (
            self._running
            and self._ffmpeg_proc is not None
            and self._ffmpeg_proc.poll() is None
        )
