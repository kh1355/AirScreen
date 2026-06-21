"""utils/network.py 测试"""
import socket
import pytest
from utils.network import _is_typical_lan_ip, get_local_ip, get_all_local_ips, find_free_port


class TestIsTypicalLanIp:
    def test_192_168_is_lan(self):
        assert _is_typical_lan_ip("192.168.1.100") is True
        assert _is_typical_lan_ip("192.168.0.1") is True

    def test_10_x_is_lan(self):
        assert _is_typical_lan_ip("10.0.0.1") is True
        assert _is_typical_lan_ip("10.255.255.255") is True

    def test_172_16_to_31_is_lan(self):
        assert _is_typical_lan_ip("172.16.0.1") is True
        assert _is_typical_lan_ip("172.31.255.255") is True

    def test_172_outside_range_not_lan(self):
        assert _is_typical_lan_ip("172.15.0.1") is False
        assert _is_typical_lan_ip("172.32.0.1") is False

    def test_vpn_198_18_excluded(self):
        assert _is_typical_lan_ip("198.18.0.1") is False
        assert _is_typical_lan_ip("198.19.255.255") is False

    def test_public_ip_not_lan(self):
        assert _is_typical_lan_ip("8.8.8.8") is False
        assert _is_typical_lan_ip("1.1.1.1") is False
        assert _is_typical_lan_ip("203.0.113.1") is False

    def test_loopback_not_lan(self):
        assert _is_typical_lan_ip("127.0.0.1") is False

    def test_invalid_ip_returns_false(self):
        assert _is_typical_lan_ip("not_an_ip") is False
        assert _is_typical_lan_ip("") is False
        assert _is_typical_lan_ip("256.1.1.1") is False


class TestFindFreePort:
    def test_finds_port_in_range(self):
        port = find_free_port(start=19000, tries=10)
        assert 19000 <= port < 19010

    def test_returned_port_is_bindable(self):
        port = find_free_port(start=19100)
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.bind(("0.0.0.0", port))
        s.close()

    def test_skips_occupied_port(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.bind(("0.0.0.0", 19200))
        s.listen(1)
        try:
            port = find_free_port(start=19200, tries=5)
            assert port > 19200
        finally:
            s.close()

    def test_raises_when_all_occupied(self):
        socks = []
        base = 19300
        try:
            for i in range(3):
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.bind(("0.0.0.0", base + i))
                s.listen(1)
                socks.append(s)
            with pytest.raises(RuntimeError, match="全部被占用"):
                find_free_port(start=base, tries=3)
        finally:
            for s in socks:
                s.close()


class TestGetLocalIp:
    def test_returns_non_loopback(self):
        ip = get_local_ip()
        assert ip != ""
        assert isinstance(ip, str)

    def test_returns_valid_ipv4_format(self):
        ip = get_local_ip()
        parts = ip.split(".")
        assert len(parts) == 4
        for p in parts:
            assert 0 <= int(p) <= 255


class TestGetAllLocalIps:
    def test_returns_list(self):
        ips = get_all_local_ips()
        assert isinstance(ips, list)

    def test_no_loopback_in_results(self):
        ips = get_all_local_ips()
        assert "127.0.0.1" not in ips
