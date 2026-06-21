"""网络工具 — 获取本机 LAN IP、可用网络接口、端口探测"""

from __future__ import annotations

import socket
import ipaddress


def get_all_local_ips() -> list[str]:
    """获取本机所有 IPv4 地址"""
    try:
        infos = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
        return list({info[4][0] for info in infos if info[4][0] != "127.0.0.1"})
    except Exception:
        return []


def _is_typical_lan_ip(ip_str: str) -> bool:
    """判断是否为常见的局域网 IP（192.168.x.x / 10.x.x.x / 172.16-31.x.x），
    排除 VPN/代理常用的 198.18.x.x 段"""
    try:
        addr = ipaddress.ip_address(ip_str)
        if not addr.is_private:
            return False
        first_octet = int(ip_str.split(".")[0])
        second_octet = int(ip_str.split(".")[1])
        if first_octet == 198 and 18 <= second_octet <= 19:
            return False
        if first_octet == 172 and 16 <= second_octet <= 31:
            return True
        return first_octet in (192, 10)
    except Exception:
        return False


def get_local_ip() -> str:
    """优先返回真实局域网 IP，而非 VPN/代理地址"""
    all_ips = get_all_local_ips()

    lan_ips = [ip for ip in all_ips if _is_typical_lan_ip(ip)]
    for ip in lan_ips:
        if ip.startswith("192.168."):
            return ip
    if lan_ips:
        return lan_ips[0]

    if all_ips:
        return all_ips[0]

    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def find_free_port(start: int = 8090, tries: int = 20) -> int:
    """从 start 端口开始，寻找第一个可用的 TCP 端口。
    不使用 SO_REUSEADDR 以确保在 Windows 上检测准确。"""
    for port in range(start, start + tries):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.bind(("0.0.0.0", port))
            s.close()
            return port
        except OSError:
            continue
    raise RuntimeError(f"端口 {start}-{start + tries} 全部被占用")
