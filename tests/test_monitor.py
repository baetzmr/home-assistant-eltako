"""Telegram monitor (monitor.py): counting, decoding, robustness, threads, push."""
import asyncio
import logging
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from eltakobus.message import (EltakoDiscoveryReply, EltakoPoll, RPSMessage,
                               Regular4BSMessage)
from eltakobus.util import AddressExpression

from custom_components.eltako import monitor as mon
from custom_components.eltako.const import DATA_ELTAKO, ELTAKO_CONFIG, GatewayDeviceType

A = bytes.fromhex

CONFIG = {
    "gateway": [{
        "id": 1, "device_type": "fgw14usb", "base_id": "EF-00-00-00",
        "devices": {
            "light": [{"id": "00-00-00-01", "name": "Licht Diele", "eep": "M5-38-08",
                       "sender": {"id": "EF-00-00-01", "eep": "A5-38-08"}}],
            "binary_sensor": [{"id": "00-33-D0-3A", "name": "Taster Diele", "eep": "F6-02-01"}],
        },
    }]
}


def make(loop=None):
    hass = SimpleNamespace(data={DATA_ELTAKO: {ELTAKO_CONFIG: CONFIG}}, loop=loop or mock.Mock())
    gw = SimpleNamespace(dev_id=1, dev_name="EnOcean Gateway - fgw14usb (Id: 1, BaseId: EF-00-00-00)",
                         dev_type=GatewayDeviceType.GatewayEltakoFGW14USB, native_protocol="ESP2",
                         base_id=AddressExpression.parse("EF-00-00-00"), serial_path="/dev/fgw14",
                         _bus=SimpleNamespace(is_active=lambda: True))
    m = mon.TelegramMonitor(hass)
    m.register_gateway(gw)
    return m, gw


class TestMonitor(unittest.TestCase):

    def test_polls_counted_not_stored(self):
        m, gw = make()
        for pos in (1, 2, 3, 2, 1):
            m.record_received(gw, EltakoPoll(pos))
        g = m.overview()["gateways"][0]
        self.assertEqual(g["polls_total"], 5)
        self.assertEqual(g["polled_positions"], [1, 2, 3])
        self.assertEqual(g["rx_total"], 0)
        self.assertEqual(m.telegrams(), [])

    def test_known_device_is_named_and_decoded(self):
        m, gw = make()
        m.record_received(gw, RPSMessage(A("0033D03A"), 0x30, b"\x70"))
        row = m.telegrams()[0]
        self.assertEqual(row["name"], "Taster Diele")
        self.assertEqual(row["eep"], "F6-02-01")
        self.assertEqual(row["dir"], "rx")
        self.assertEqual(row["address"], "00-33-D0-3A")
        self.assertEqual(row["decoded"]["rocker_first_action"], 3)
        self.assertTrue(row["raw"].startswith("A5 5A"))
        self.assertEqual(row["gw_name"], "Gateway 1")

    def test_sent_telegram_matches_sender_and_flattens_nested(self):
        m, gw = make()
        m.record_sent(gw, Regular4BSMessage(A("EF000001"), 0x00, A("01000009"), outgoing=True))
        row = m.telegrams()[0]
        self.assertEqual(row["dir"], "tx")
        self.assertEqual(row["role"], "sender")
        self.assertEqual(row["name"], "Licht Diele")
        self.assertFalse(any("object at 0x" in str(v) for v in row["decoded"].values()))
        self.assertTrue(any(k.startswith("switching.") for k in row["decoded"]))
        self.assertEqual(m.overview()["gateways"][0]["tx_total"], 1)

    def test_unknown_address_tracked(self):
        m, gw = make()
        for _ in range(3):
            m.record_received(gw, RPSMessage(A("0033AA01"), 0x30, b"\x30"))
        g = m.overview()["gateways"][0]
        self.assertEqual(g["unknown_addresses"][0]["address"], "00-33-AA-01")
        self.assertEqual(g["unknown_addresses"][0]["count"], 3)
        self.assertIsNone(m.telegrams()[0]["name"])

    def test_discovery_reply_position(self):
        m, gw = make()
        m.record_received(gw, EltakoDiscoveryReply(5, 4, 0x80, b"\x04\x01\x00\x00", False))
        g = m.overview()["gateways"][0]
        self.assertEqual(g["discovery"][0]["position"], 5)
        self.assertEqual(g["discovery"][0]["size"], 4)
        self.assertEqual(m.telegrams()[0]["position"], 5)
        self.assertIsNone(m.telegrams()[0]["address"])

    def test_never_raises(self):
        m, gw = make()

        class Broken:
            address = property(lambda self: 1 / 0)

        class NoSerialize(RPSMessage):
            def serialize(self):
                raise ValueError("boom")

        m.record_received(gw, object())
        m.record_received(gw, Broken())
        m.record_received(gw, None)
        m.record_received(SimpleNamespace(dev_id=99), RPSMessage(A("00000001"), 0x30, b"\x70"))
        m.record_received(gw, NoSerialize(A("00000001"), 0x30, b"\x70"))
        rows = m.telegrams()
        self.assertIsNone(rows[-1]["raw"])
        m.overview()

    def test_ring_is_bounded(self):
        m, gw = make()
        for _ in range(mon.RING_SIZE + 50):
            m.record_received(gw, RPSMessage(A("00000001"), 0x30, b"\x70"))
        self.assertEqual(len(m.telegrams(limit=mon.RING_SIZE)), mon.RING_SIZE)
        self.assertEqual(m.overview()["gateways"][0]["rx_total"], mon.RING_SIZE + 50)

    def test_concurrent_threads(self):
        m, gw = make()

        def worker():
            for i in range(3000):
                m.record_received(gw, EltakoPoll(i % 20) if i % 2 else RPSMessage(A("00000001"), 0x30, b"\x70"))

        threads = [threading.Thread(target=worker) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        g = m.overview()["gateways"][0]
        self.assertEqual(g["polls_total"], 6000)
        self.assertEqual(g["rx_total"], 6000)

    def test_subscriber_gets_batched_rows(self):
        async def run():
            loop = asyncio.get_running_loop()
            m, gw = make(loop)
            got = []
            unsub = m.subscribe("k", got.append)
            # recorded from another thread like the bus reader
            t = threading.Thread(target=lambda: [m.record_received(gw, RPSMessage(A("0033D03A"), 0x30, b"\x70")) for _ in range(5)])
            t.start(); t.join()
            await asyncio.sleep(mon.PUSH_BATCH_SECONDS + 0.2)
            unsub()
            m.record_received(gw, RPSMessage(A("0033D03A"), 0x30, b"\x70"))
            await asyncio.sleep(mon.PUSH_BATCH_SECONDS + 0.2)
            return got
        got = asyncio.run(run())
        self.assertEqual(len(got), 1)                 # one batch ...
        self.assertEqual(len(got[0]), 5)              # ... with all five telegrams
        self.assertEqual(got[0][0]["name"], "Taster Diele")

    def test_closed_loop_is_ignored(self):
        loop = asyncio.new_event_loop()
        loop.close()
        m, gw = make(loop)
        m.subscribe("k", lambda rows: None)
        m.record_received(gw, RPSMessage(A("0033D03A"), 0x30, b"\x70"))   # must not raise

    def test_reregister_keeps_counters(self):
        m, gw = make()
        m.record_received(gw, RPSMessage(A("00000001"), 0x30, b"\x70"))
        gw2 = SimpleNamespace(**vars(gw))
        m.register_gateway(gw2)
        self.assertEqual(m.overview()["gateways"][0]["rx_total"], 1)
        m.unregister_gateway(gw)          # old object: ignored
        self.assertEqual(len(m.overview()["gateways"]), 1)
        m.unregister_gateway(gw2)
        self.assertEqual(m.overview()["gateways"], [])
        m.register_gateway(gw)            # set up again after unload
        self.assertEqual(m.overview()["gateways"][0]["rx_total"], 1)


class TestGatewayHook(unittest.TestCase):
    """The gateway hands every telegram to the monitor without risk for the thread."""

    def _gateway(self):
        from custom_components.eltako.gateway import EnOceanGateway
        gw = EnOceanGateway.__new__(EnOceanGateway)
        gw._loop = mock.Mock(is_closed=lambda: False)
        gw._stopping = False
        gw._attr_dev_id = 1
        gw._attr_base_id = AddressExpression.parse("EF-00-00-00")
        gw.hass = mock.Mock()
        gw.monitor = None
        return gw

    def test_monitor_gets_polls_and_discovery_without_errors(self):
        gw = self._gateway()
        gw.monitor = mock.Mock()
        with self.assertNoLogs("eltako", level=logging.ERROR), \
                mock.patch("custom_components.eltako.gateway.dispatcher_send") as send:
            gw._callback_receive_message_from_serial_bus(EltakoPoll(3))
            gw._callback_receive_message_from_serial_bus(EltakoDiscoveryReply(5, 4, 0x80, b"\x04\x01\x00\x00", False))
            gw._callback_receive_message_from_serial_bus(RPSMessage(A("0033D03A"), 0x30, b"\x70"))
        self.assertEqual(gw.monitor.record_received.call_count, 3)
        self.assertEqual(send.call_count, 1)          # only the telegram with a 4-byte address

    def test_failing_monitor_does_not_stop_dispatch(self):
        gw = self._gateway()
        gw.monitor = mock.Mock()
        gw.monitor.record_received.side_effect = RuntimeError("monitor broken")
        with mock.patch("custom_components.eltako.gateway.dispatcher_send") as send, \
                self.assertNoLogs("eltako", level=logging.ERROR):
            gw._callback_receive_message_from_serial_bus(RPSMessage(A("0033D03A"), 0x30, b"\x70"))
        self.assertEqual(send.call_count, 1)          # telegram still delivered to the entities


if __name__ == "__main__":
    unittest.main()
