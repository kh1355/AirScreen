"""core/file_server.py 测试"""
import os
import tempfile
import time
import pytest
import urllib.request
from core.file_server import _guess_mime, FileServer, MIME_MAP, DLNA_PN_MAP


class TestFileServerConcurrency:
    """文件服务器并发请求测试"""

    def test_concurrent_full_downloads(self):
        content = b"DATA" * 2000
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            f.write(content)
            path = f.name
        fs = FileServer(bind_ip="127.0.0.1")
        try:
            url = fs.start(path)
            time.sleep(0.5)

            import concurrent.futures
            def fetch():
                return urllib.request.urlopen(url).read()

            with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
                futures = [pool.submit(fetch) for _ in range(5)]
                results = [f.result() for f in futures]
            for r in results:
                assert r == content
        finally:
            fs.stop()
            time.sleep(0.2)
            os.unlink(path)

    def test_concurrent_range_requests(self):
        content = b"A" * 500 + b"B" * 500 + b"C" * 500
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            f.write(content)
            path = f.name
        fs = FileServer(bind_ip="127.0.0.1")
        try:
            url = fs.start(path)
            time.sleep(0.5)

            import concurrent.futures
            ranges = [
                ("bytes=0-499", b"A" * 500),
                ("bytes=500-999", b"B" * 500),
                ("bytes=1000-1499", b"C" * 500),
                ("bytes=-500", b"C" * 500),
            ]

            def fetch_range(rng, expected):
                req = urllib.request.Request(url, headers={"Range": rng})
                return urllib.request.urlopen(req).read() == expected

            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                futures = [pool.submit(fetch_range, r, e) for r, e in ranges]
                results = [f.result() for f in futures]
            assert all(results)
        finally:
            fs.stop()
            time.sleep(0.2)
            os.unlink(path)


class TestGuessMime:
    @pytest.mark.parametrize("ext,expected", [
        (".mp4", "video/mp4"),
        (".mkv", "video/x-matroska"),
        (".avi", "video/avi"),
        (".ts", "video/mp2t"),
        (".mov", "video/quicktime"),
        (".wmv", "video/x-ms-wmv"),
        (".flv", "video/x-flv"),
        (".webm", "video/webm"),
        (".m4v", "video/mp4"),
        (".3gp", "video/3gpp"),
    ])
    def test_known_extensions(self, ext, expected):
        assert _guess_mime(f"video{ext}") == expected

    def test_unknown_extension_fallback(self):
        result = _guess_mime("file.xyz123")
        assert isinstance(result, str)

    def test_case_insensitive(self):
        assert _guess_mime("VIDEO.MP4") == "video/mp4"


class TestDLNAPnMap:
    def test_mp4_has_pn(self):
        assert "DLNA.ORG_PN" in DLNA_PN_MAP["video/mp4"]

    def test_unknown_mime_returns_empty(self):
        assert DLNA_PN_MAP.get("video/unknown", "") == ""


class TestFileServerLifecycle:
    def test_start_with_nonexistent_file_raises(self):
        fs = FileServer(bind_ip="127.0.0.1")
        with pytest.raises(FileNotFoundError):
            fs.start("/nonexistent/video.mp4")

    def test_start_and_stop(self):
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            f.write(b"\x00" * 1024)
            path = f.name
        try:
            fs = FileServer(bind_ip="127.0.0.1")
            url = fs.start(path)
            assert url.startswith("http://127.0.0.1:")
            assert "/video" in url
            assert fs.is_running is True
            assert fs.mime_type == "video/mp4"
            fs.stop()
            assert fs.is_running is False
        finally:
            os.unlink(path)

    def test_http_get_full_file(self):
        content = b"FAKE_VIDEO_DATA_" * 100
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            f.write(content)
            path = f.name
        try:
            fs = FileServer(bind_ip="127.0.0.1")
            url = fs.start(path)
            time.sleep(0.5)

            resp = urllib.request.urlopen(url)
            data = resp.read()
            assert data == content
            assert resp.status == 200

            fs.stop()
        finally:
            os.unlink(path)

    def test_http_range_request(self):
        content = b"A" * 100 + b"B" * 100 + b"C" * 100
        with tempfile.NamedTemporaryFile(suffix=".ts", delete=False) as f:
            f.write(content)
            path = f.name
        try:
            fs = FileServer(bind_ip="127.0.0.1")
            url = fs.start(path)
            time.sleep(0.5)

            req = urllib.request.Request(url, headers={"Range": "bytes=100-199"})
            resp = urllib.request.urlopen(req)
            data = resp.read()
            assert data == b"B" * 100
            assert resp.status == 206

            fs.stop()
        finally:
            os.unlink(path)

    def test_http_404_on_invalid_path(self):
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            f.write(b"\x00" * 100)
            path = f.name
        try:
            fs = FileServer(bind_ip="127.0.0.1")
            url = fs.start(path)
            time.sleep(0.5)
            bad_url = url.replace("/video", "/invalid")
            with pytest.raises(urllib.error.HTTPError) as exc_info:
                urllib.request.urlopen(bad_url)
            assert exc_info.value.code == 404
            fs.stop()
        finally:
            os.unlink(path)

    def test_http_range_suffix_request(self):
        """bytes=-50 应返回文件最后50字节"""
        content = b"A" * 200 + b"Z" * 50
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            f.write(content)
            path = f.name
        fs = FileServer(bind_ip="127.0.0.1")
        try:
            url = fs.start(path)
            time.sleep(0.5)

            req = urllib.request.Request(url, headers={"Range": "bytes=-50"})
            resp = urllib.request.urlopen(req)
            data = resp.read()
            assert data == b"Z" * 50
            assert resp.status == 206
        finally:
            fs.stop()
            time.sleep(0.2)
            os.unlink(path)

    def test_http_range_open_end(self):
        """bytes=100- 应返回从第100字节到文件末尾"""
        content = b"H" * 100 + b"T" * 150
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            f.write(content)
            path = f.name
        try:
            fs = FileServer(bind_ip="127.0.0.1")
            url = fs.start(path)
            time.sleep(0.5)

            req = urllib.request.Request(url, headers={"Range": "bytes=100-"})
            resp = urllib.request.urlopen(req)
            data = resp.read()
            assert data == b"T" * 150
            assert resp.status == 206

            fs.stop()
        finally:
            os.unlink(path)

    def test_head_request(self):
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            f.write(b"\x00" * 2048)
            path = f.name
        try:
            fs = FileServer(bind_ip="127.0.0.1")
            url = fs.start(path)
            time.sleep(0.5)
            req = urllib.request.Request(url, method="HEAD")
            resp = urllib.request.urlopen(req)
            assert resp.status == 200
            assert resp.headers.get("Content-Length") == "2048"
            assert resp.headers.get("Accept-Ranges") == "bytes"
            fs.stop()
        finally:
            os.unlink(path)
