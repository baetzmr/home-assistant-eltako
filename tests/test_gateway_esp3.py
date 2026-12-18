"""v2: USB300/LAN over the ESP3 transport of eltakobus 2.x."""
import asyncio
import logging
import unittest
from unittest import mock

from tests.mocks import *
from custom_components.eltako import gateway as gw_mod
from custom_components.eltako.const import GatewayDeviceType
from eltakobus.esp3_serial import ESP3SerialInterface, ESP3TCPInterface
from eltakobus.esp3_frame import ESP3Frame
from eltakobus.esp3_packet import ESP3PacketType
from eltakobus.eep import A5_38_08, CentralCommandSwitching
from eltakobus.message import Regular4BSMessage, RPSMessage
from eltakobus.util import AddressExpression

OPT_RX = bytes([0x01, 0xFF, 0xFF, 0xFF, 0xFF, 0x40, 0x00])


def make_usb300(dev_type=GatewayDeviceType.USB300) -> GatewayMock:
    asyncio.set_event_loop(asyncio.new_event_loop())
    gw = GatewayMock(base_id=AddressExpression.parse('FF-B0-E9-00'))
    gw._attr_dev_type = dev_type
    gw._attr_serial_path = '/dev/null' if dev_type != GatewayDeviceType.LAN else '127.0.0.1'
    gw._init_bus()
    return gw


class TestGatewayEsp3(unittest.TestCase):

    def test_usb300_uses_eltakobus_esp3(self):
        gw = make_usb300()
        self.assertIsInstance(gw._bus, ESP3SerialInterface)
        self.assertTrue(gw._bus.esp2_translation_enabled)

    def test_lan_uses_eltakobus_esp3_tcp(self):
        gw = make_usb300(GatewayDeviceType.LAN)
        self.assertIsInstance(gw._bus, ESP3TCPInterface)
        self.assertEqual(gw._bus.port, 5100)

    def test_no_esp2_gateway_adapter_needed(self):
        import sys
        self.assertNotIn('esp2_gateway_adapter', sys.modules)

    def test_received_telegrams_reach_callback_and_queues_stay_bounded(self):
        gw = make_usb300()
        got = []
        gw._bus._callback = got.append
        data = bytes([0xF6, 0x30, 0x05, 0x92, 0x14, 0x60, 0x30])
        for _ in range(5000):
            gw._bus._handle_frame(ESP3Frame(ESP3PacketType.RADIO_ERP1, data, OPT_RX))
            gw._bus._handle_frame(ESP3Frame(ESP3PacketType.RESPONSE, b'\x00'))   # RET_OK per send
        self.assertEqual(len(got), 5000)
        self.assertIsInstance(got[0], RPSMessage)
        self.assertEqual(got[0].address, b'\x05\x92\x14\x60')
        self.assertEqual(gw._bus.received_packets.qsize(), 0)
        self.assertLessEqual(gw._bus._response_queue.qsize(), gw_mod.ESP3_RESPONSE_QUEUE_SIZE)

    def test_base_id_request_still_works_with_bounded_queue(self):
        gw = make_usb300()
        bus = gw._bus
        for _ in range(20):   # stale RET_OKs from earlier sends
            bus._handle_frame(ESP3Frame(ESP3PacketType.RESPONSE, b'\x00'))

        async def run():
            async def fake_send(frame):
                bus._handle_frame(ESP3Frame(ESP3PacketType.RESPONSE, b'\x00\xff\xb0\xe9\x00'))
                return True
            with mock.patch.object(bus, 'send', side_effect=fake_send):
                return await bus.send_base_id_request()
        self.assertEqual(asyncio.run(run()), b'\xff\xb0\xe9\x00')

    def test_benign_esp3_warnings_are_filtered_errors_kept(self):
        """Drive real ESP3 frames through the transport and check its log."""
        gw = make_usb300()
        bus = gw._bus
        records = []

        class Catch(logging.Handler):
            def emit(self, record):
                records.append(record.getMessage())

        h = Catch(level=logging.WARNING)
        root = logging.getLogger()
        root.addHandler(h)
        try:
            bus._handle_frame(ESP3Frame(ESP3PacketType.RESPONSE, b'\x00'))          # RET_OK after send
            bus._handle_frame(ESP3Frame(ESP3PacketType.EVENT, b'\x02'))             # event packet
            bus._handle_frame(ESP3Frame(ESP3PacketType.RADIO_ERP1,                  # foreign UTE teach-in
                                        b'\xd4' + bytes(7) + b'\x01\x02\x03\x04\x00'))
            bus._handle_frame(ESP3Frame(ESP3PacketType.RESPONSE, b'\x02'))          # RET_NOT_SUPPORTED
        finally:
            root.removeHandler(h)
        text = "\n".join(records)
        self.assertNotIn("payload length: 0", text)
        self.assertNotIn("ESP3Event", text)
        self.assertNotIn("RadioTelegram", text)
        self.assertIn("return code 2", text)

    def test_filter_installed_once(self):
        make_usb300(); make_usb300()
        for name in gw_mod._ESP3_LOGGER_NAMES:
            log = logging.getLogger(name)
            self.assertEqual(sum(1 for f in log.filters if isinstance(f, gw_mod._Esp3BenignLogFilter)), 1)

    def test_send_converts_to_esp3_frame(self):
        gw = make_usb300()
        msg = A5_38_08(command=0x01, switching=CentralCommandSwitching(0, 1, 0, 0, 1)).encode_message(b'\xff\xb0\xe9\x29')
        frame = gw._bus._adapter.convert_esp2_to_esp3_frame(msg)
        # radio payload: RORG A5, data, sender, status
        self.assertEqual(frame.data.hex(), 'a501000009ffb0e92900')

    def test_send_error_is_logged(self):
        loop = asyncio.new_event_loop()
        gw = make_usb300()
        gw._loop = loop

        async def failing():
            raise ValueError("ESP3 transport cannot encode this ESP2 message")

        with self.assertLogs(level='ERROR') as cm:
            gw._run_coroutine_in_loop(failing())
            loop.run_until_complete(asyncio.sleep(0.05))
        self.assertTrue(any("cannot encode" in line for line in cm.output))
        loop.close()

    def test_reconnect_creates_fresh_transport(self):
        gw = make_usb300()
        old = gw._bus
        with mock.patch.object(ESP3SerialInterface, 'start'):
            gw.reconnect()
        self.assertIsNot(gw._bus, old)
        self.assertIsInstance(gw._bus, ESP3SerialInterface)
        self.assertEqual(gw._bus.received_packets.qsize(), 0)


if __name__ == '__main__':
    unittest.main()
