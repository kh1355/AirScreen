"""DLNA AVTransport 控制 — 向电视发送播放/停止/暂停指令"""

from __future__ import annotations

import logging
import time
import xml.etree.ElementTree as ET
from html import escape

import requests

from core.dlna_discovery import DLNADevice

logger = logging.getLogger(__name__)

AVT_NS = "urn:schemas-upnp-org:service:AVTransport:1"

SOAP_ENVELOPE = (
    '<?xml version="1.0" encoding="utf-8"?>'
    '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"'
    ' s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
    "<s:Body>{body}</s:Body>"
    "</s:Envelope>"
)

DIDL_TEMPLATE = (
    '<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/"'
    ' xmlns:dc="http://purl.org/dc/elements/1.1/"'
    ' xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/">'
    '<item id="0" parentID="-1" restricted="1">'
    "<dc:title>ScreenCast</dc:title>"
    "<upnp:class>object.item.videoItem</upnp:class>"
    '<res protocolInfo="http-get:*:video/mp2t:DLNA.ORG_PN=MPEG_TS_SD_NA;DLNA.ORG_OP=00;DLNA.ORG_CI=1;DLNA.ORG_FLAGS=21700000000000000000000000000000">{url}</res>'
    "</item></DIDL-Lite>"
)


class DLNAController:
    def __init__(self, device: DLNADevice):
        self.device = device
        self.control_url = device.av_transport_url
        logger.info("DLNA Controller -> %s at %s", device.friendly_name, self.control_url)

    def _soap_action(self, action: str, body_xml: str) -> tuple[bool, str]:
        headers = {
            "Content-Type": 'text/xml; charset="utf-8"',
            "SOAPAction": f'"{AVT_NS}#{action}"',
        }
        xml_body = SOAP_ENVELOPE.format(body=body_xml)
        logger.debug("SOAP %s -> %s", action, self.control_url)

        try:
            resp = requests.post(
                self.control_url, data=xml_body, headers=headers, timeout=10
            )
            logger.info("SOAP %s response: %d", action, resp.status_code)
            if resp.status_code != 200:
                logger.warning("SOAP %s body: %s", action, resp.text[:500])
            return resp.status_code == 200, resp.text
        except Exception as e:
            logger.error("SOAP %s error: %s", action, e)
            return False, str(e)

    def set_uri(self, stream_url: str) -> bool:
        metadata = escape(DIDL_TEMPLATE.format(url=stream_url))
        body = (
            f'<u:SetAVTransportURI xmlns:u="{AVT_NS}">'
            f"<InstanceID>0</InstanceID>"
            f"<CurrentURI>{escape(stream_url)}</CurrentURI>"
            f"<CurrentURIMetaData>{metadata}</CurrentURIMetaData>"
            f"</u:SetAVTransportURI>"
        )
        ok, _ = self._soap_action("SetAVTransportURI", body)
        return ok

    def play(self) -> bool:
        body = (
            f'<u:Play xmlns:u="{AVT_NS}">'
            f"<InstanceID>0</InstanceID>"
            f"<Speed>1</Speed>"
            f"</u:Play>"
        )
        ok, _ = self._soap_action("Play", body)
        return ok

    def stop(self) -> bool:
        body = (
            f'<u:Stop xmlns:u="{AVT_NS}">'
            f"<InstanceID>0</InstanceID>"
            f"</u:Stop>"
        )
        ok, _ = self._soap_action("Stop", body)
        return ok

    def pause(self) -> bool:
        body = (
            f'<u:Pause xmlns:u="{AVT_NS}">'
            f"<InstanceID>0</InstanceID>"
            f"</u:Pause>"
        )
        ok, _ = self._soap_action("Pause", body)
        return ok

    def get_transport_info(self) -> str | None:
        body = (
            f'<u:GetTransportInfo xmlns:u="{AVT_NS}">'
            f"<InstanceID>0</InstanceID>"
            f"</u:GetTransportInfo>"
        )
        ok, text = self._soap_action("GetTransportInfo", body)
        if ok:
            try:
                root = ET.fromstring(text)
                state = root.find(".//{%s}CurrentTransportState" % AVT_NS)
                return state.text if state is not None else None
            except Exception:
                return None
        return None

    def cast_file(self, file_url: str, mime: str = "video/mp4", title: str = "Video") -> bool:
        """投屏本地视频文件（电视直接下载播放，无需转码）"""
        from core.file_server import DLNA_PN_MAP
        pn = DLNA_PN_MAP.get(mime, "")
        pn_part = f"{pn};" if pn else ""
        didl = (
            '<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/"'
            ' xmlns:dc="http://purl.org/dc/elements/1.1/"'
            ' xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/">'
            '<item id="0" parentID="-1" restricted="1">'
            f"<dc:title>{escape(title)}</dc:title>"
            "<upnp:class>object.item.videoItem</upnp:class>"
            f'<res protocolInfo="http-get:*:{mime}:{pn_part}'
            f'DLNA.ORG_OP=01;DLNA.ORG_FLAGS=01700000000000000000000000000000">'
            f"{escape(file_url)}</res>"
            "</item></DIDL-Lite>"
        )
        metadata = escape(didl)
        body = (
            f'<u:SetAVTransportURI xmlns:u="{AVT_NS}">'
            f"<InstanceID>0</InstanceID>"
            f"<CurrentURI>{escape(file_url)}</CurrentURI>"
            f"<CurrentURIMetaData>{metadata}</CurrentURIMetaData>"
            f"</u:SetAVTransportURI>"
        )
        logger.info("Cast file: SetAVTransportURI -> %s (%s)", file_url, mime)
        ok, _ = self._soap_action("SetAVTransportURI", body)
        if not ok:
            logger.error("Cast file: SetAVTransportURI FAILED")
            return False
        time.sleep(0.5)
        logger.info("Cast file: Play")
        return self.play()

    def cast_screen(self, stream_url: str) -> bool:
        logger.info("Cast: SetAVTransportURI -> %s", stream_url)
        if not self.set_uri(stream_url):
            logger.error("Cast: SetAVTransportURI FAILED")
            return False
        time.sleep(0.3)
        logger.info("Cast: Play")
        if not self.play():
            logger.error("Cast: Play FAILED")
            return False
        return True
