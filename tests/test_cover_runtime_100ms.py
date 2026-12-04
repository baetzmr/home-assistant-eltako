"""Cover: runtime with 100-ms resolution and echo detection (v1.6.3)."""
import asyncio
import copy
import unittest
from unittest import mock

from homeassistant.const import Platform
from homeassistant.helpers.entity import Entity

from tests.mocks import *
from custom_components.eltako.cover import EltakoCover
from custom_components.eltako.config_helpers import DEFAULT_GENERAL_SETTINGS
from custom_components.eltako.const import CONF_FAST_STATUS_CHANGE
from eltakobus.eep import EEP, G5_3F_7F
from eltakobus.message import Regular4BSMessage
from eltakobus.util import AddressExpression

Entity.schedule_update_ha_state = mock.Mock(return_value=None)
Entity.async_write_ha_state = mock.Mock(return_value=None)


class TestCoverRuntime100ms(unittest.TestCase):

    def setUp(self):
        self.sent = []

    def create(self, time_tilts=None) -> EltakoCover:
        settings = copy.deepcopy(DEFAULT_GENERAL_SETTINGS)
        settings[CONF_FAST_STATUS_CHANGE] = True
        gateway = GatewayMock(settings)
        cover = EltakoCover(Platform.COVER, gateway,
                            AddressExpression.parse('00-00-00-01'), 'cover',
                            EEP.find('G5-3F-7F'),
                            AddressExpression.parse('00-00-B1-06'), EEP.find('H5-3F-7F'),
                            'shutter', 30, 30, time_tilts)
        cover.send_message = self.sent.append
        cover.hass = None          # timers are not armed in unit tests
        return cover

    def test_intermediate_position_uses_100ms(self):
        c = self.create()
        c._attr_current_cover_position = 50
        c.set_cover_position(position=57)          # 7 % of 30 s = 2.1 s
        msg = self.sent[-1]
        self.assertEqual(msg.org, 0x07)
        self.assertEqual(bytes(msg.data), bytes([0x00, 21, 0x01, 0x0A]))
        self.assertEqual(msg.address, b'\x00\x00\xb1\x06')

    def test_long_runtime_msb_lsb(self):
        c = self.create()
        c._attr_current_cover_position = 100
        c.set_cover_position(position=1)           # 99 % of 30 s = 29.7 s -> 297
        self.assertEqual(bytes(self.sent[-1].data), bytes([0x01, 0x29, 0x02, 0x0A]))

    def test_end_move_runtime_rounded_up_to_100ms(self):
        c = self.create()
        c._attr_current_cover_position = 50
        c.close_cover()
        # 15 s needed + max(3 s, 10 % of 30 s) = 18.0 s
        self.assertEqual(bytes(self.sent[-1].data), bytes([0x00, 180, 0x02, 0x0A]))

    def test_stop_stays_seconds_format(self):
        c = self.create()
        c.stop_cover()
        self.assertEqual(bytes(self.sent[-1].data), bytes([0x00, 0x00, 0x00, 0x08]))

    def test_legacy_seconds_format(self):
        c = self.create()
        c._RUNTIME_IN_100MS = False
        c._attr_current_cover_position = 50
        c.set_cover_position(position=57)          # 2.1 s -> 3 s (ceil)
        self.assertEqual(bytes(self.sent[-1].data), bytes([0x00, 3, 0x01, 0x08]))

    def test_echo_of_own_command_is_ignored(self):
        c = self.create()
        c._attr_current_cover_position = 50
        c.set_cover_position(position=57)
        echo = Regular4BSMessage(b'\x00\x00\x00\x01', 0x00, bytes(self.sent[-1].data), True)
        self.assertTrue(c._is_own_command_echo(echo))
        c.value_changed(echo)
        self.assertEqual(c._attr_current_cover_position, 50)   # not counted

    def test_real_status_after_runtime_is_processed(self):
        c = self.create()
        c._attr_current_cover_position = 50
        c.set_cover_position(position=57)
        data, _sent_at, runtime = c._last_sent_command
        c._last_sent_command = (data, _sent_at - runtime, runtime)   # runtime elapsed
        status = G5_3F_7F(time=21, direction=0x01).encode_message(b'\x00\x00\x00\x01')
        self.assertFalse(c._is_own_command_echo(status))
        c.value_changed(status)
        self.assertEqual(c._attr_current_cover_position, 57)

    def test_different_status_is_never_an_echo(self):
        c = self.create()
        c._attr_current_cover_position = 50
        c.set_cover_position(position=57)
        status = G5_3F_7F(time=12, direction=0x01).encode_message(b'\x00\x00\x00\x01')
        self.assertFalse(c._is_own_command_echo(status))

    def test_tilt_sends_runtime_without_stop(self):
        c = self.create(time_tilts=15)             # 1.5 s full slat travel
        c._attr_current_cover_tilt_position = 0
        asyncio.run(c.async_set_cover_tilt_position(tilt_position=60))   # 0.9 s
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(bytes(self.sent[0].data), bytes([0x00, 9, 0x01, 0x0A]))
        # position comes from the actuator's stop telegram, not optimistically
        self.assertEqual(c._attr_current_cover_tilt_position, 0)
        self.assertTrue(c._tilt_active)
        status = G5_3F_7F(time=9, direction=0x01).encode_message(b'\x00\x00\x00\x01')
        c._last_sent_command = None
        c.value_changed(status)
        self.assertEqual(c._attr_current_cover_tilt_position, 60)
        self.assertFalse(c._tilt_active)


if __name__ == '__main__':
    unittest.main()
