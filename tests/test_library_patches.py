"""Library fixes applied at runtime (formerly scripts/patch_libraries.sh Fix 1-4)."""
import importlib
import importlib.util
import unittest
from unittest import mock

from custom_components.eltako import library_patches as lp


class TestEltakobusSerial(unittest.TestCase):

    def setUp(self):
        lp.patch_eltakobus_serial()
        # not "import eltakobus.serial": the package attribute "serial" is
        # shadowed by pyserial (star import in eltakobus/__init__.py)
        self.es = importlib.import_module("eltakobus.serial")

    def test_idempotent(self):
        self.assertFalse(lp.patch_eltakobus_serial())

    def test_busy_loop_sleep_stretched(self):
        with mock.patch.object(self.es.time._real, "sleep") as sleep:
            self.es.time.sleep(.00001)
        sleep.assert_called_once_with(lp.BUSY_LOOP_SLEEP)

    def test_message_delay_and_zero_untouched(self):
        with mock.patch.object(self.es.time._real, "sleep") as sleep:
            self.es.time.sleep(.001)
            self.es.time.sleep(0)
            self.es.time.sleep(5)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [.001, 0, 5])

    def test_time_and_serial_attributes_forwarded(self):
        import serial
        import time
        self.assertIs(self.es.time.monotonic, time.monotonic)
        self.assertIs(self.es.serial.SerialException, serial.SerialException)

    def test_write_timeout_raised(self):
        with mock.patch.object(self.es.serial._real, "serial_for_url") as sfu:
            self.es.serial.serial_for_url("/dev/x", 57600, timeout=0.1, write_timeout=0.1)
        self.assertEqual(sfu.call_args.kwargs["write_timeout"], lp.WRITE_TIMEOUT_PATCHED)
        self.assertEqual(sfu.call_args.kwargs["timeout"], 0.1)

    def test_other_write_timeout_untouched(self):
        with mock.patch.object(self.es.serial._real, "serial_for_url") as sfu:
            self.es.serial.serial_for_url("/dev/x", 57600, write_timeout=2)
        self.assertEqual(sfu.call_args.kwargs["write_timeout"], 2)


@unittest.skipIf(importlib.util.find_spec("esp2_gateway_adapter") is None,
                 "esp2_gateway_adapter not installed (v2.x)")
class TestEsp2GatewayAdapter(unittest.TestCase):

    def setUp(self):
        lp.patch_esp2_gateway_adapter()
        from esp2_gateway_adapter.esp3_serial_com import ESP3SerialCommunicator
        self.cls = ESP3SerialCommunicator

    def test_idempotent(self):
        self.assertFalse(lp.patch_esp2_gateway_adapter())

    def test_radio_packet_without_response_returns_none(self):
        """The crash from the log: RadioPacket (e.g. VLD) has no .response."""
        from enocean.protocol.packet import RadioPacket
        from enocean.protocol.constants import PACKET
        packet = RadioPacket(PACKET.RADIO_ERP1, data=[0xD2, 0x01, 0x02, 0xFE, 0xF1, 0x23, 0x45, 0x00],
                             optional=[0x01, 0xFF, 0xFF, 0xFF, 0xFF, 0x40, 0x00])
        packet.parse()
        self.assertFalse(hasattr(packet, "response"))
        self.assertIsNone(self.cls.convert_esp3_to_esp2_message(packet))

    def test_rps_still_converted(self):
        from enocean.protocol.packet import RadioPacket
        from enocean.protocol.constants import PACKET
        packet = RadioPacket(PACKET.RADIO_ERP1, data=[0xF6, 0x50, 0xFF, 0xA2, 0x24, 0x01, 0x30],
                             optional=[0x00, 0xFF, 0xFF, 0xFF, 0xFF, 0x40, 0x00])
        packet.parse()
        msg = self.cls.convert_esp3_to_esp2_message(packet)
        self.assertIsNotNone(msg)
        self.assertEqual(msg.org, 0x05)

    def test_callback_wrapper_keeps_thread_alive(self):
        """An empty RESPONSE (msg.data[0] -> IndexError) must not escape."""
        from enocean.protocol.packet import Packet
        from enocean.protocol.constants import PACKET
        com = self.cls.__new__(self.cls)
        com.logger = mock.Mock()
        com._outside_callback = mock.Mock()
        com.esp2_translation_enabled = True
        empty_response = Packet(PACKET.RESPONSE, data=[])
        # must not raise
        com._ESP3SerialCommunicator__callback_wrapper(empty_response)
        com._outside_callback.assert_not_called()


if __name__ == "__main__":
    unittest.main()
