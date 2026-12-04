"""Gateway: no hand-over to a closed / stopping event loop (v1.6.3)."""
import asyncio
import unittest
from unittest import mock

from tests.mocks import *
from eltakobus.message import Regular4BSMessage


class TestGatewayShutdown(unittest.TestCase):

    def create(self, loop) -> GatewayMock:
        # HassMock reads asyncio.get_event_loop() - give it a current loop.
        asyncio.set_event_loop(asyncio.new_event_loop())
        gw = GatewayMock()
        gw._loop = loop
        gw.hass.loop = loop
        return gw

    def test_closed_loop_drops_telegram_silently(self):
        loop = asyncio.new_event_loop()
        loop.close()
        gw = self.create(loop)
        handler = mock.AsyncMock()
        gw.set_received_message_count_handler(handler)
        with mock.patch('custom_components.eltako.gateway.dispatcher_send') as ds, \
             mock.patch('custom_components.eltako.gateway.LOGGER') as log:
            gw._callback_receive_message_from_serial_bus(
                Regular4BSMessage(b'\x00\x00\x00\x01', 0x00, b'\x00\x00\x00\x08', True))
            ds.assert_not_called()
            log.error.assert_not_called()

    def test_stopping_flag_blocks_status_handler(self):
        loop = asyncio.new_event_loop()
        gw = self.create(loop)
        gw._stopping = True
        handler = mock.AsyncMock()
        gw._connection_state_handler = handler
        with mock.patch('asyncio.run_coroutine_threadsafe') as rct:
            gw._fire_connection_state_changed_event(False)
            rct.assert_not_called()
        loop.close()

    def test_loop_closing_between_check_and_handover(self):
        loop = asyncio.new_event_loop()
        gw = self.create(loop)
        handler = mock.AsyncMock()
        gw._connection_state_handler = handler
        with mock.patch('asyncio.run_coroutine_threadsafe',
                        side_effect=RuntimeError('Event loop is closed')):
            gw._fire_connection_state_changed_event(True)   # must not raise
        loop.close()

    def test_unload_sets_stopping_and_removes_listener(self):
        loop = asyncio.new_event_loop()
        gw = self.create(loop)
        unsub = mock.Mock()
        gw._ha_stop_unsub = unsub
        gw.dispatcher_disconnect_handle = mock.Mock()
        gw._bus = mock.Mock()
        gw.unload()
        self.assertTrue(gw._stopping)
        unsub.assert_called_once()
        gw._bus.stop.assert_called_once()
        gw._bus.join.assert_not_called()
        loop.close()

    def test_running_loop_dispatches(self):
        loop = asyncio.new_event_loop()
        gw = self.create(loop)
        with mock.patch('custom_components.eltako.gateway.dispatcher_send') as ds:
            gw._callback_receive_message_from_serial_bus(
                Regular4BSMessage(b'\x00\x00\x00\x01', 0x00, b'\x00\x00\x00\x08', True))
            ds.assert_called_once()
        loop.close()


if __name__ == '__main__':
    unittest.main()
