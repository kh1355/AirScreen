"""SSDP 设备发现 — 扫描局域网内的 DLNA MediaRenderer 设备"""

import socket
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Optional
import requests
import threading

SSDP_ADDR = "239.255.255.250"
SSDP_PORT = 1900
SSDP_MX = 3

SEARCH_TARGETS = [
    "ssdp:all",
    "upnp:rootdevice",
    "urn:schemas-upnp-org:device:MediaRenderer:1",
    "urn:schemas-upnp-org:service:AVTransport:1",
    "urn:dial-multiscreen-org:service:dial:1",
]

M_SEARCH_TEMPLATE = (
    "M-SEARCH * HTTP/1.1\r\n"
    "HOST: 239.255.255.250:1900\r\n"
    'MAN: "ssdp:discover"\r\n'
    "MX: {mx}\r\n"
    "ST: {st}\r\n"
    "\r\n"
)

NS = {
    "d": "urn:schemas-upnp-org:device-1-0",
    "s": "urn:schemas-upnp-org:service-1-0",
}


@dataclass
class DLNAService:
    service_type: str = ""
    control_url: str = ""
    event_url: str = ""
    scpd_url: str = ""


@dataclass
class DLNADevice:
    friendly_name: str = ""
    location: str = ""
    ip: str = ""
    manufacturer: str = ""
    model_name: str = ""
    udn: str = ""
    services: dict = field(default_factory=dict)

    @property
    def av_transport_url(self) -> Optional[str]:
        svc = self.services.get("urn:schemas-upnp-org:service:AVTransport:1")
        if svc:
            base = self.location.rsplit("/", 1)[0]
            url = svc.control_url
            return url if url.startswith("http") else base + url
        return None

    def __str__(self):
        return f"{self.friendly_name} ({self.manufacturer} {self.model_name}) [{self.ip}]"


def _parse_device_description(location: str) -> Optional[DLNADevice]:
    try:
        resp = requests.get(location, timeout=5)
        resp.raise_for_status()
    except Exception:
        return None

    try:
        root = ET.fromstring(resp.text)
    except ET.ParseError:
        return None

    dev_elem = root.find(".//d:device", NS)
    if dev_elem is None:
        return None

    device = DLNADevice(
        friendly_name=_text(dev_elem, "d:friendlyName"),
        location=location,
        manufacturer=_text(dev_elem, "d:manufacturer"),
        model_name=_text(dev_elem, "d:modelName"),
        udn=_text(dev_elem, "d:UDN"),
    )

    ip_match = re.search(r"https?://([^:/]+)", location)
    if ip_match:
        device.ip = ip_match.group(1)

    for svc in dev_elem.findall(".//d:service", NS):
        st = _text(svc, "d:serviceType")
        device.services[st] = DLNAService(
            service_type=st,
            control_url=_text(svc, "d:controlURL"),
            event_url=_text(svc, "d:eventSubURL"),
            scpd_url=_text(svc, "d:SCPDURL"),
        )

    return device


def _text(elem, tag: str) -> str:
    child = elem.find(tag, NS)
    return child.text.strip() if child is not None and child.text else ""


def discover_devices(timeout: float = 5.0, local_ip: str = "") -> list[DLNADevice]:
    """发送 SSDP M-SEARCH 并收集可用的 DLNA MediaRenderer 设备。
    发送两轮探测以提高发现率。"""
    locations: set[str] = set()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(timeout)

        if local_ip:
            try:
                sock.setsockopt(
                    socket.IPPROTO_IP,
                    socket.IP_MULTICAST_IF,
                    socket.inet_aton(local_ip),
                )
            except Exception:
                pass

        import time
        for _round in range(2):
            for st in SEARCH_TARGETS:
                msg = M_SEARCH_TEMPLATE.format(mx=SSDP_MX, st=st).encode("utf-8")
                try:
                    sock.sendto(msg, (SSDP_ADDR, SSDP_PORT))
                except Exception:
                    pass
            if _round == 0:
                time.sleep(0.5)

        while True:
            try:
                data, _ = sock.recvfrom(8192)
                text = data.decode("utf-8", errors="ignore")
                loc = re.search(r"LOCATION:\s*(.*?)\r?\n", text, re.IGNORECASE)
                if loc:
                    locations.add(loc.group(1).strip())
            except socket.timeout:
                break
    finally:
        sock.close()

    devices: dict[str, DLNADevice] = {}
    threads: list[threading.Thread] = []
    lock = threading.Lock()

    def _fetch(loc: str):
        dev = _parse_device_description(loc)
        if dev and dev.av_transport_url:
            with lock:
                if dev.udn not in devices:
                    devices[dev.udn] = dev

    for loc in locations:
        t = threading.Thread(target=_fetch, args=(loc,))
        t.start()
        threads.append(t)

    for t in threads:
        t.join(timeout=5)

    return list(devices.values())
