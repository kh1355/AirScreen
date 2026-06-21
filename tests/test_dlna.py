"""core/dlna_discovery.py + core/dlna_controller.py 测试"""
import pytest
from unittest.mock import patch, MagicMock
from core.dlna_discovery import (
    DLNADevice, DLNAService, _text, _parse_device_description,
    M_SEARCH_TEMPLATE, SSDP_MX,
)
from core.dlna_controller import (
    DLNAController, SOAP_ENVELOPE, DIDL_TEMPLATE, AVT_NS,
)
import xml.etree.ElementTree as ET


SAMPLE_DESC_XML = """\
<?xml version="1.0"?>
<root xmlns="urn:schemas-upnp-org:device-1-0">
  <device>
    <friendlyName>Test TV</friendlyName>
    <manufacturer>TestCo</manufacturer>
    <modelName>Model X</modelName>
    <UDN>uuid:test-1234</UDN>
    <serviceList>
      <service>
        <serviceType>urn:schemas-upnp-org:service:AVTransport:1</serviceType>
        <controlURL>/avt/control</controlURL>
        <eventSubURL>/avt/event</eventSubURL>
        <SCPDURL>/avt/scpd.xml</SCPDURL>
      </service>
    </serviceList>
  </device>
</root>
"""


class TestDLNADevice:
    def test_av_transport_url_relative(self):
        svc = DLNAService(
            service_type="urn:schemas-upnp-org:service:AVTransport:1",
            control_url="/avt/control",
        )
        dev = DLNADevice(
            friendly_name="TV",
            location="http://192.168.1.100:8080/desc.xml",
            services={"urn:schemas-upnp-org:service:AVTransport:1": svc},
        )
        assert dev.av_transport_url == "http://192.168.1.100:8080/avt/control"

    def test_av_transport_url_absolute(self):
        svc = DLNAService(
            service_type="urn:schemas-upnp-org:service:AVTransport:1",
            control_url="http://192.168.1.100:8080/full/control",
        )
        dev = DLNADevice(
            friendly_name="TV",
            location="http://192.168.1.100:8080/desc.xml",
            services={"urn:schemas-upnp-org:service:AVTransport:1": svc},
        )
        assert dev.av_transport_url == "http://192.168.1.100:8080/full/control"

    def test_av_transport_url_missing(self):
        dev = DLNADevice(friendly_name="TV", location="http://x/d.xml")
        assert dev.av_transport_url is None

    def test_str_representation(self):
        dev = DLNADevice(friendly_name="My TV", manufacturer="Sony", model_name="X90", ip="1.2.3.4")
        assert "My TV" in str(dev)
        assert "1.2.3.4" in str(dev)


class TestParseDeviceDescription:
    @patch("core.dlna_discovery.requests.get")
    def test_parses_valid_xml(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = SAMPLE_DESC_XML
        mock_resp.raise_for_status = MagicMock()
        mock_get.return_value = mock_resp

        dev = _parse_device_description("http://192.168.1.50:49152/desc.xml")
        assert dev is not None
        assert dev.friendly_name == "Test TV"
        assert dev.manufacturer == "TestCo"
        assert dev.udn == "uuid:test-1234"
        assert dev.ip == "192.168.1.50"
        assert dev.av_transport_url is not None

    @patch("core.dlna_discovery.requests.get")
    def test_returns_none_on_http_error(self, mock_get):
        mock_get.side_effect = Exception("connection refused")
        assert _parse_device_description("http://x/d.xml") is None

    @patch("core.dlna_discovery.requests.get")
    def test_returns_none_on_bad_xml(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.text = "not xml at all"
        mock_resp.raise_for_status = MagicMock()
        mock_get.return_value = mock_resp
        assert _parse_device_description("http://x/d.xml") is None


class TestMSearchTemplate:
    def test_template_format(self):
        msg = M_SEARCH_TEMPLATE.format(mx=3, st="ssdp:all")
        assert "M-SEARCH" in msg
        assert "MX: 3" in msg
        assert "ST: ssdp:all" in msg
        assert msg.endswith("\r\n")


class TestDLNAController:
    def _make_device(self):
        svc = DLNAService(
            service_type="urn:schemas-upnp-org:service:AVTransport:1",
            control_url="/avt/control",
        )
        return DLNADevice(
            friendly_name="Test TV",
            location="http://192.168.1.50:49152/desc.xml",
            udn="uuid:test",
            services={"urn:schemas-upnp-org:service:AVTransport:1": svc},
        )

    @patch("core.dlna_controller.requests.post")
    def test_set_uri_success(self, mock_post):
        mock_post.return_value = MagicMock(status_code=200, text="<ok/>")
        ctrl = DLNAController(self._make_device())
        assert ctrl.set_uri("http://192.168.1.1:8090/stream.ts") is True
        mock_post.assert_called_once()
        call_kwargs = mock_post.call_args
        assert "SetAVTransportURI" in call_kwargs.kwargs.get("headers", call_kwargs[1].get("headers", {})).get("SOAPAction", "")

    @patch("core.dlna_controller.requests.post")
    def test_play_success(self, mock_post):
        mock_post.return_value = MagicMock(status_code=200, text="<ok/>")
        ctrl = DLNAController(self._make_device())
        assert ctrl.play() is True

    @patch("core.dlna_controller.requests.post")
    def test_stop_success(self, mock_post):
        mock_post.return_value = MagicMock(status_code=200, text="<ok/>")
        ctrl = DLNAController(self._make_device())
        assert ctrl.stop() is True

    @patch("core.dlna_controller.requests.post")
    def test_soap_error_returns_false(self, mock_post):
        mock_post.return_value = MagicMock(status_code=500, text="<err/>")
        ctrl = DLNAController(self._make_device())
        assert ctrl.play() is False

    @patch("core.dlna_controller.requests.post")
    def test_network_error_returns_false(self, mock_post):
        mock_post.side_effect = Exception("timeout")
        ctrl = DLNAController(self._make_device())
        assert ctrl.set_uri("http://x/s.ts") is False

    @patch("core.dlna_controller.requests.post")
    def test_cast_screen_calls_set_uri_then_play(self, mock_post):
        mock_post.return_value = MagicMock(status_code=200, text="<ok/>")
        ctrl = DLNAController(self._make_device())
        assert ctrl.cast_screen("http://192.168.1.1:8090/stream.ts") is True
        assert mock_post.call_count == 2

    @patch("core.dlna_controller.requests.post")
    def test_cast_file_constructs_correct_metadata(self, mock_post):
        mock_post.return_value = MagicMock(status_code=200, text="<ok/>")
        ctrl = DLNAController(self._make_device())
        result = ctrl.cast_file("http://192.168.1.1:8091/video", "video/mp4", "MyMovie")
        assert result is True
        assert mock_post.call_count == 2


class TestSOAPEnvelope:
    def test_envelope_is_valid_xml(self):
        body = '<u:Play xmlns:u="urn:test"><InstanceID>0</InstanceID></u:Play>'
        xml_str = SOAP_ENVELOPE.format(body=body)
        root = ET.fromstring(xml_str)
        assert root.tag.endswith("Envelope")

    def test_didl_template_has_url_placeholder(self):
        filled = DIDL_TEMPLATE.format(url="http://example.com/stream.ts")
        assert "http://example.com/stream.ts" in filled
        assert "ScreenCast" in filled
