"""本地视频文件 HTTP 服务 — 支持 Range 请求，供 DLNA 设备直接播放"""

from __future__ import annotations

import os
import time
import threading
import logging
import mimetypes
from http.server import HTTPServer, BaseHTTPRequestHandler
from socketserver import ThreadingMixIn
from typing import Optional

from utils.network import get_local_ip, find_free_port

logger = logging.getLogger(__name__)

MIME_MAP = {
    ".mp4": "video/mp4",
    ".mkv": "video/x-matroska",
    ".avi": "video/avi",
    ".ts": "video/mp2t",
    ".mov": "video/quicktime",
    ".wmv": "video/x-ms-wmv",
    ".flv": "video/x-flv",
    ".webm": "video/webm",
    ".mpg": "video/mpeg",
    ".mpeg": "video/mpeg",
    ".m4v": "video/mp4",
    ".3gp": "video/3gpp",
}

DLNA_PN_MAP = {
    "video/mp4": "DLNA.ORG_PN=AVC_MP4_MP_SD_AAC_MULT5",
    "video/x-matroska": "DLNA.ORG_PN=MATROSKA",
    "video/avi": "DLNA.ORG_PN=AVI",
    "video/mp2t": "DLNA.ORG_PN=MPEG_TS_SD_NA",
}


def _guess_mime(filepath: str) -> str:
    ext = os.path.splitext(filepath)[1].lower()
    return MIME_MAP.get(ext, mimetypes.guess_type(filepath)[0] or "video/mp4")


class _FileHandler(BaseHTTPRequestHandler):
    """支持 Range 请求的静态文件服务，通过 self.server 获取文件信息"""

    def _ctx(self):
        return self.server  # type: _ThreadedFileServer

    def _is_valid_path(self) -> bool:
        return self.path in ("/video", "/video/", "/")

    def do_HEAD(self):
        ctx = self._ctx()
        if not ctx.file_path or not self._is_valid_path():
            self.send_error(404)
            return
        self.send_response(200)
        self._send_common_headers(ctx)
        self.send_header("Content-Length", str(ctx.file_size))
        self.end_headers()

    def do_GET(self):
        ctx = self._ctx()
        if not ctx.file_path or not self._is_valid_path():
            self.send_error(404)
            return

        range_header = self.headers.get("Range")
        if range_header:
            self._handle_range(ctx, range_header)
        else:
            self._handle_full(ctx)

    def _send_common_headers(self, ctx: _ThreadedFileServer):
        self.send_header("Content-Type", ctx.file_mime)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Connection", "keep-alive")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("transferMode.dlna.org", "Streaming")
        pn = DLNA_PN_MAP.get(ctx.file_mime, "")
        if pn:
            self.send_header(
                "contentFeatures.dlna.org",
                f"{pn};DLNA.ORG_OP=01;"
                "DLNA.ORG_FLAGS=01700000000000000000000000000000",
            )

    def _handle_full(self, ctx: _ThreadedFileServer):
        self.send_response(200)
        self._send_common_headers(ctx)
        self.send_header("Content-Length", str(ctx.file_size))
        self.end_headers()

        logger.info("File GET (full) from %s, size=%d", self.client_address[0], ctx.file_size)
        self._send_file_range(ctx.file_path, 0, ctx.file_size)

    def _handle_range(self, ctx: _ThreadedFileServer, range_header: str):
        file_size = ctx.file_size
        try:
            range_spec = range_header.replace("bytes=", "").strip()
            parts = range_spec.split("-", 1)
            if not parts[0] and parts[1]:
                suffix_len = int(parts[1])
                start = max(0, file_size - suffix_len)
                end = file_size - 1
            else:
                start = int(parts[0]) if parts[0] else 0
                end = int(parts[1]) if parts[1] else file_size - 1
            end = min(end, file_size - 1)
            length = end - start + 1
        except (ValueError, IndexError):
            self.send_error(416, "Invalid Range")
            return

        if start >= file_size:
            self.send_error(416, "Range Not Satisfiable")
            return

        self.send_response(206)
        self._send_common_headers(ctx)
        self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
        self.send_header("Content-Length", str(length))
        self.end_headers()

        logger.info("File GET (range %d-%d) from %s", start, end, self.client_address[0])
        self._send_file_range(ctx.file_path, start, length)

    def _send_file_range(self, path: str, offset: int, length: int):
        try:
            with open(path, "rb") as f:
                if offset:
                    f.seek(offset)
                remaining = length
                while remaining > 0:
                    chunk = f.read(min(65536, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def log_message(self, format, *args):
        pass


class _ThreadedFileServer(ThreadingMixIn, HTTPServer):
    allow_reuse_address = True
    daemon_threads = True
    file_path: str = ""
    file_mime: str = "video/mp4"
    file_size: int = 0

    def server_bind(self):
        import socket as _sock
        self.socket.setsockopt(_sock.IPPROTO_TCP, _sock.TCP_NODELAY, 1)
        super().server_bind()


class FileServer:
    """提供本地视频文件的 HTTP 服务，供 DLNA 设备播放"""

    def __init__(self, bind_ip: str = ""):
        self._local_ip = bind_ip or get_local_ip()
        self._port = 0
        self._mime = "video/mp4"
        self._server: Optional[_ThreadedFileServer] = None
        self._thread: Optional[threading.Thread] = None
        self._running = False

    def start(self, filepath: str) -> str:
        if not os.path.isfile(filepath):
            raise FileNotFoundError(f"文件不存在: {filepath}")

        self._mime = _guess_mime(filepath)
        file_size = os.path.getsize(filepath)
        self._port = find_free_port(8091)
        self._running = True

        def _run():
            try:
                self._server = _ThreadedFileServer(
                    ("0.0.0.0", self._port), _FileHandler
                )
                self._server.timeout = 1
                self._server.file_path = filepath
                self._server.file_mime = self._mime
                self._server.file_size = file_size
                logger.info(
                    "File server on port %d: %s (%s, %.1f MB)",
                    self._port, os.path.basename(filepath),
                    self._mime, file_size / 1048576,
                )
                while self._running:
                    self._server.handle_request()
            except Exception as e:
                logger.error("File server error: %s", e)

        self._thread = threading.Thread(target=_run, daemon=True)
        self._thread.start()
        time.sleep(0.3)

        url = f"http://{self._local_ip}:{self._port}/video"
        logger.info("File URL: %s", url)
        return url

    def stop(self):
        self._running = False
        if self._server:
            self._server.file_path = ""
            try:
                self._server.server_close()
            except Exception:
                pass
            self._server = None

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def mime_type(self) -> str:
        return self._mime
