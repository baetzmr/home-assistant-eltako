"""Telegram monitor (monitor.py): counting, decoding, robustness, threads, push."""
import asyncio
import logging
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from eltakobus.message import (EltakoDiscoveryReply, EltakoPoll, EltakoWrappedRPS, RPSMessage,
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
                       "sender": {"id": "EF-00-00-01", "eep": "A5-38-08"}},
                      {"id": "00-00-00-0C", "name": "Licht Kueche", "eep": "M5-38-08",
                       "sender": {"id": "EF-00-00-0C", "eep": "A5-38-08"}},
                      {"id": "00-00-00-14", "name": "Licht Reserve", "eep": "M5-38-08",
                       "sender": {"id": "EF-00-00-14", "eep": "A5-38-08"}}],
            "binary_sensor": [{"id": "00-33-D0-3A", "name": "Taster Diele", "eep": "F6-02-01"}],
        },
    }, {
        "id": 2, "device_type": "enocean-usb300", "base_id": "FF-B0-E9-00",
        "devices": {
            "binary_sensor": [{"id": "05-92-14-60", "name": "Tracker Markus", "eep": "A5-07-01"}],
            "switch": [{"id": "FF-C6-04-02", "name": "Dachfenster Zu", "eep": "M5-38-08",
                        "sender": {"id": "FF-B0-E9-2F", "eep": "A5-38-08"}}],
        },
    }]
}


def _gw(dev_id, dev_type, protocol, base):
    return SimpleNamespace(dev_id=dev_id, dev_name=f"EnOcean Gateway - {dev_type.value} (Id: {dev_id}, BaseId: {base})",
                           dev_type=dev_type, native_protocol=protocol,
                           base_id=AddressExpression.parse(base), serial_path=f"/dev/gw{dev_id}",
                           _bus=SimpleNamespace(is_active=lambda: True))


def make(loop=None, both=False):
    hass = SimpleNamespace(data={DATA_ELTAKO: {ELTAKO_CONFIG: CONFIG}}, loop=loop or mock.Mock())
    gw = _gw(1, GatewayDeviceType.GatewayEltakoFGW14USB, "ESP2", "EF-00-00-00")
    m = mon.TelegramMonitor(hass)
    m.register_gateway(gw)
    if not both:
        return m, gw
    radio = _gw(2, GatewayDeviceType.USB300, "ESP3", "FF-B0-E9-00")
    m.register_gateway(radio)
    return m, gw, radio


def rps(addr, data=b"\x70", status=0x30):
    return RPSMessage(A(addr), status, data)


def bus_status(pos, data=b"\x70"):
    return EltakoWrappedRPS(bytes([0, 0, 0, pos]), 0x30, data)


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


class TestEvents(unittest.TestCase):
    """Several gateways, the FAM14 repeating telegrams between bus and radio."""

    def test_device_of_other_gateway_is_known(self):
        m, bus, radio = make(both=True)
        m.record_received(bus, Regular4BSMessage(A("05921460"), 0x00, A("7500F00F")))
        row = m.telegrams()[0]
        self.assertEqual(row["name"], "Tracker Markus")
        self.assertEqual(row["via"], "other")
        self.assertEqual(row["configured_gw"], 2)
        self.assertTrue(row["known"])
        self.assertIsNotNone(row["decoded"])
        self.assertEqual(m.overview()["gateways"][0]["unknown_addresses"], [])

    def test_same_telegram_on_both_gateways_is_one_event(self):
        m, bus, radio = make(both=True)
        msg = Regular4BSMessage(A("05921460"), 0x00, A("7500F00F"))
        m.record_received(radio, msg)
        m.record_received(bus, msg)
        first, second = m.telegrams()
        self.assertIsNone(first["dup_of"])
        self.assertEqual(second["dup_of"], first["seq"])
        self.assertEqual(second["event"], first["event"])
        self.assertGreaterEqual(second["delay_ms"], 0)
        dev = next(d for d in m.reception()["devices"] if d["address"] == "05-92-14-60")
        self.assertEqual(dev["events"], 1)
        self.assertEqual(dev["per_gw"], {"2": 1, "1": 1})
        self.assertIn("1", dev["delay_ms"])

    def test_different_data_or_late_is_not_merged(self):
        m, bus, radio = make(both=True)
        m.record_received(radio, Regular4BSMessage(A("05921460"), 0x00, A("7500F00F")))
        m.record_received(bus, Regular4BSMessage(A("05921460"), 0x00, A("7600F00F")))   # other data
        with mock.patch.object(mon.time, "time", return_value=mon.time.time() + mon.EVENT_WINDOW + 1):
            m.record_received(bus, Regular4BSMessage(A("05921460"), 0x00, A("7500F00F")))  # too late
        self.assertTrue(all(r["dup_of"] is None for r in m.telegrams()))
        dev = next(d for d in m.reception()["devices"] if d["address"] == "05-92-14-60")
        self.assertEqual(dev["events"], 3)

    def test_same_gateway_twice_is_not_merged(self):
        m, bus, radio = make(both=True)
        m.record_received(bus, rps("0033D03A"))
        m.record_received(bus, rps("0033D03A"))         # repeated telegram, same gateway
        self.assertTrue(all(r["dup_of"] is None for r in m.telegrams()))

    def test_fam14_radio_id_is_learned(self):
        m, bus, radio = make(both=True)
        # status of bus position 0C on the bus, FAM14 repeats it by radio as FF-A6-49-8C
        for data in (b"\x70", b"\x50"):
            m.record_received(bus, bus_status(0x0C, data))
            m.record_received(radio, rps("FFA6498C", data))
        self.assertEqual(m.overview()["gateways"][0]["fam14_base_id"], "FF-A6-49-80")
        rows = m.telegrams()
        self.assertEqual(rows[-1]["name"], "Licht Kueche")
        self.assertEqual(rows[-1]["via"], "fam14")
        self.assertEqual(rows[-1]["bus_address"], "00-00-00-0C")
        self.assertEqual(rows[-1]["dup_of"], rows[-2]["seq"])
        # radio id of another position resolves without having been seen before
        m.record_received(radio, rps("FFA64981", b"\x30"))
        self.assertEqual(m.telegrams()[-1]["name"], "Licht Diele")
        self.assertNotIn("FF-A6-49-8C", [u["address"] for u in m.overview()["gateways"][1]["unknown_addresses"]])

    def test_fam14_needs_consistent_pattern(self):
        m, bus, radio = make(both=True)
        # radio id that does not fit base + position (lower 7 bits not 0)
        for data in (b"\x70", b"\x50", b"\x70"):
            m.record_received(bus, bus_status(0x0C, data))
            m.record_received(radio, rps("FFA64990", data))
        self.assertIsNone(m.overview()["gateways"][0]["fam14_base_id"])
        # only one observation is not enough
        m2, bus2, radio2 = make(both=True)
        m2.record_received(bus2, bus_status(0x0C, b"\x70"))
        m2.record_received(radio2, rps("FFA6498C", b"\x70"))
        self.assertIsNone(m2.overview()["gateways"][0]["fam14_base_id"])

    def test_sent_telegram_and_its_echo(self):
        m, bus, radio = make(both=True)
        msg = Regular4BSMessage(A("FFB0E92F"), 0x00, A("01000009"), outgoing=True)
        m.record_sent(radio, msg)
        m.record_received(bus, Regular4BSMessage(A("FFB0E92F"), 0x00, A("01000009")))
        sent, echo = m.telegrams()
        self.assertEqual(echo["dup_of"], sent["seq"])
        self.assertEqual(echo["name"], "Dachfenster Zu")
        self.assertTrue(echo["echo"])
        dev = m.reception()["devices"][0]                # heard back: an echo, counted once
        self.assertTrue(dev["echo"])
        self.assertEqual(dev["events"], 1)
        self.assertEqual(dev["per_gw"], {"1": 1})

    def test_bus_overview(self):
        m, bus, radio = make(both=True)
        m.record_received(bus, bus_status(0x01))
        m.record_received(bus, bus_status(0x01, b"\x50"))
        m.record_received(bus, bus_status(0x22))           # not configured
        m.record_received(bus, rps("0033D03A"))            # pushbutton: no bus actuator
        g = m.bus()["gateways"]
        self.assertEqual(len(g), 1)                         # only the bus gateway
        pos = {p["position"]: p for p in g[0]["positions"]}
        self.assertTrue(pos[0x01]["seen"] and pos[0x01]["configured"])
        self.assertEqual(pos[0x01]["count"], 2)
        self.assertEqual(pos[0x01]["names"], ["Licht Diele"])
        self.assertTrue(pos[0x0C]["configured"] and not pos[0x0C]["seen"])
        self.assertTrue(pos[0x22]["seen"] and not pos[0x22]["configured"])
        self.assertNotIn(0x3A, pos)
        self.assertEqual(m.overview()["gateways"][0]["bus_seen"], 2)

    def test_threads_with_events(self):
        m, bus, radio = make(both=True)
        msgs = [Regular4BSMessage(A("05921460"), 0x00, bytes([i % 256, 0, 0xF0, 0x0F])) for i in range(2000)]

        def run(gw):
            for msg in msgs:
                m.record_received(gw, msg)

        threads = [threading.Thread(target=run, args=(g,)) for g in (bus, radio)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        dev = next(d for d in m.reception()["devices"] if d["address"] == "05-92-14-60")
        self.assertEqual(sum(dev["per_gw"].values()), 4000)
        self.assertGreaterEqual(dev["events"], 2000)
        m.telegrams(limit=mon.RING_SIZE)


def radio4bs(addr, data="7500F00F", status=0x00, dbm=None):
    msg = Regular4BSMessage(A(addr), status, A(data))
    if dbm is not None:
        msg.dBm = dbm
    return msg


class TestRepeater(unittest.TestCase):
    """Repeater counter, copies at the same gateway, signal strength, persistence."""

    def _dev(self, m, address):
        return next(d for d in m.reception()["devices"] if d["address"] == address)

    def test_repeated_copy_is_not_a_new_event(self):
        m, bus, radio = make(both=True)
        m.record_received(radio, radio4bs("05921460", status=0x00, dbm=-62))   # direct
        m.record_received(radio, radio4bs("05921460", status=0x01, dbm=-80))   # same via repeater
        m.record_received(bus, radio4bs("05921460", status=0x00))              # FAM14, direct
        dev = self._dev(m, "05-92-14-60")
        self.assertEqual(dev["events"], 1)
        self.assertEqual(dev["direct"], {"2": 1, "1": 1})
        self.assertEqual(dev["copies"], {"2": 1})
        self.assertEqual(dev["repeated_only"], 0)
        self.assertEqual(dev["signal"]["2"]["direct"]["avg"], -62)
        self.assertEqual(dev["signal"]["2"]["repeated"]["avg"], -80)
        rows = m.telegrams()
        self.assertEqual(rows[1]["copy_of"], rows[0]["seq"])
        self.assertEqual(rows[1]["repeat"], 1)
        self.assertEqual(rows[0]["dbm"], -62)

    def test_only_via_repeater(self):
        m, bus, radio = make(both=True)
        m.record_received(radio, radio4bs("05921460", "7500F00F", status=0x01))
        m.record_received(bus, radio4bs("05921460", "7500F00F", status=0x01))
        m.record_received(radio, radio4bs("05921460", "7600F00F", status=0x01))
        m.record_received(bus, radio4bs("05921460", "7600F00F", status=0x00))   # FAM14 heard it directly
        dev = self._dev(m, "05-92-14-60")
        self.assertEqual(dev["events"], 2)
        # judged by the radio gateway only: "direct" on the bus is no proof
        self.assertEqual(dev["repeated_only"], 2)
        self.assertEqual(dev["radio_events"], 2)
        self.assertTrue(m.reception()["gateways"][0]["repeat_seen"])
        self.assertEqual(dev["repeated"], {"2": 2, "1": 1})
        self.assertEqual(dev["direct"], {"1": 1})
        self.assertTrue(dev["radio"])

    def test_pressed_twice_is_two_events(self):
        m, bus, radio = make(both=True)
        m.record_received(radio, radio4bs("05921460", status=0x00))
        m.record_received(radio, radio4bs("05921460", status=0x00))   # sent again, not repeated
        self.assertEqual(self._dev(m, "05-92-14-60")["events"], 2)
        self.assertEqual(self._dev(m, "05-92-14-60")["copies"], {})

    def test_bus_telegrams_have_no_repeater_counter(self):
        m, bus, radio = make(both=True)
        m.record_received(bus, bus_status(0x01))
        self.assertIsNone(m.telegrams()[0]["repeat"])
        dev = self._dev(m, "00-00-00-01")
        self.assertFalse(dev["radio"])
        self.assertEqual(dev["repeated_only"], 0)

    def test_learning_observations_are_counted(self):
        m, bus, radio = make(both=True)
        for data in (b"\x70", b"\x50"):
            m.record_received(bus, bus_status(0x0C, data))
            m.record_received(radio, rps("FFA6498C", data))
        dev = self._dev(m, "00-00-00-0C")
        self.assertEqual(dev["events"], 2)
        self.assertEqual(dev["per_gw"], {"1": 2, "2": 2})       # both repeats counted, also the first
        rows = m.telegrams()
        self.assertEqual(rows[1]["dup_of"], rows[0]["seq"])     # first radio repeat merged afterwards
        self.assertIsNone([d for d in m.reception()["devices"] if d["address"] == "FF-A6-49-8C"] or None)

    def test_fam14_id_restored_from_storage(self):
        m, bus, radio = make(both=True)
        m.load({"fam14": {"1": {"base": "FF-A6-49-80", "radio_gw": 2}}})
        m.record_received(bus, bus_status(0x0C))
        m.record_received(radio, rps("FFA6498C"))
        self.assertEqual(m.telegrams()[-1]["name"], "Licht Kueche")
        self.assertEqual(m.telegrams()[-1]["dup_of"], m.telegrams()[0]["seq"])
        g = m.overview()["gateways"][0]
        self.assertTrue(g["fam14_stored"])
        self.assertEqual(m._data_to_save()["fam14"], {"1": {"base": "FF-A6-49-80", "radio_gw": 2}})
        m.load({"fam14": "kaputt"})                              # broken file: ignored

    def test_stored_id_replaced_only_by_consistent_new_one(self):
        m, bus, radio = make(both=True)
        m.load({"fam14": {"1": {"base": "FF-11-22-00", "radio_gw": 2}}})
        for i, data in enumerate((b"\x70", b"\x50", b"\x70", b"\x50")):
            m.record_received(bus, bus_status(0x0C, data))
            m.record_received(radio, rps("FFA6498C", data))
            if i == 1:
                self.assertEqual(m.overview()["gateways"][0]["fam14_base_id"], "FF-11-22-00")
        self.assertEqual(m.overview()["gateways"][0]["fam14_base_id"], "FF-A6-49-80")

    def test_own_telegram_heard_back(self):
        m, bus, radio = make(both=True)
        m.record_sent(radio, Regular4BSMessage(A("FFB0E92F"), 0x00, A("01000009"), outgoing=True))
        m.record_received(radio, Regular4BSMessage(A("FFB0E92F"), 0x01, A("01000009")))  # via repeater
        m.record_received(bus, Regular4BSMessage(A("FFB0E92F"), 0x00, A("01000009")))    # FAM14
        sent, back, fam = m.telegrams()
        self.assertTrue(back["echo"])
        self.assertEqual(back["dup_of"], sent["seq"])
        self.assertEqual(fam["dup_of"], sent["seq"])
        dev = self._dev(m, "FF-B0-E9-2F")
        self.assertTrue(dev["echo"])
        self.assertEqual(dev["events"], 1)
        self.assertEqual(dev["repeated"], {"2": 1})
        self.assertEqual(dev["direct"], {"1": 1})
        self.assertEqual(dev["repeated_only"], 1)


class TestDevices(unittest.TestCase):
    """Device list, silence detection in observed time, persistence."""
    H = 3600

    def _at(self, m, seconds):
        return mock.patch.object(mon.time, "time", return_value=m.started + seconds)

    def _dev(self, m, key):
        return next(d for d in m.devices()["devices"] if d["key"] == key)

    def _smoke(self, m):
        m._gateways[2].devices["05-17-56-F9"] = mon._DeviceInfo("Rauchmelder", "binary_sensor", "F6-05-02")
        m._gateways[2].devices["05-1D-FF-AF"] = mon._DeviceInfo("Wetter", "sensor", "A5-13-01")

    def test_list_and_last_telegram(self):
        m, bus, radio = make(both=True)
        self.assertEqual(len(m.devices()["devices"]), 6)          # senders are no devices
        self.assertEqual(self._dev(m, "1:00-00-00-01")["sender"], "EF-00-00-01")
        m.record_received(bus, rps("0033D03A", b"\x30"))
        m.record_received(bus, rps("0033D03A", b"\x00", 0x20))   # release does not hide the press
        dev = self._dev(m, "1:00-33-D0-3A")
        self.assertEqual(dev["last_telegram"]["data"], "30")
        self.assertIsNotNone(dev["last"])
        # the FAM14 copy on the other gateway counts for the same device
        m.record_received(bus, radio4bs("05921460"))
        self.assertIsNotNone(self._dev(m, "2:05-92-14-60")["last"])

    def test_smoke_detector_silent_after_25h(self):
        m, bus, radio = make(both=True)
        self._smoke(m)
        with self._at(m, 60):
            self.assertIsNone(self._dev(m, "2:05-17-56-F9")["problem"])
            m.record_received(radio, rps("051756F9", b"\x00"))
        with self._at(m, 25 * self.H):
            self.assertIsNone(self._dev(m, "2:05-17-56-F9")["problem"])
        with self._at(m, 26 * self.H):
            self.assertEqual(self._dev(m, "2:05-17-56-F9")["problem"], "silent")

    def test_interval_is_learned(self):
        m, bus, radio = make(both=True)
        self._smoke(m)
        for i in range(60):                                        # every 30 min for 30 h
            with self._at(m, i * 1800):
                m.record_received(radio, radio4bs("051DFFAF", f"{i:02X}400318"))
        end = 59 * 1800
        with self._at(m, end + 1.9 * self.H):
            self.assertIsNone(self._dev(m, "2:05-1D-FF-AF")["problem"])
        with self._at(m, end + 2.1 * self.H):
            self.assertEqual(self._dev(m, "2:05-1D-FF-AF")["problem"], "silent")

    def test_no_warning_without_basis(self):
        m, bus, radio = make(both=True)
        self._smoke(m)
        m.record_received(radio, radio4bs("051DFFAF", "10400318"))
        m.record_received(radio, radio4bs("05921460"))
        m.record_received(bus, bus_status(1))
        m.record_received(bus, rps("0033D03A"))
        with self._at(m, 500 * self.H):
            for key in ("2:05-1D-FF-AF", "2:05-92-14-60", "1:00-00-00-01", "1:00-33-D0-3A", "1:00-00-00-14"):
                self.assertIsNone(self._dev(m, key)["problem"], key)

    def test_restart_and_downtime(self):
        m, bus, radio = make(both=True)
        self._smoke(m)
        with self._at(m, 10 * self.H):
            m.record_received(radio, rps("051756F9", b"\x00"))
        with self._at(m, 20 * self.H):
            data = m._data_to_save()
            last = self._dev(m, "2:05-17-56-F9")["last"]
        # Home Assistant off for 3 days, then started again
        m2, bus2, radio2 = make(both=True)
        self._smoke(m2)
        m2.load(__import__("json").loads(__import__("json").dumps(data)))
        self.assertEqual(self._dev(m2, "2:05-17-56-F9")["last"], last)
        with self._at(m2, 14 * self.H):                            # 10 h + 14 h observed
            self.assertIsNone(self._dev(m2, "2:05-17-56-F9")["problem"])
        with self._at(m2, 16 * self.H):
            self.assertEqual(self._dev(m2, "2:05-17-56-F9")["problem"], "silent")
        m2.load({"devices": {"x": 1}})                             # broken: ignored
        self.assertEqual(self._dev(m2, "2:05-17-56-F9")["last"], last)

    def test_clear_scopes(self):
        m, bus, radio = make(both=True)
        m.record_received(radio, radio4bs("05921460"))
        m.clear("telegrams")
        self.assertEqual((len(m.telegrams()), len(m.reception()["devices"])), (0, 1))
        m.record_received(radio, radio4bs("05921460", "7600F00F"))
        m.clear("reception")
        self.assertEqual((len(m.telegrams()), len(m.reception()["devices"])), (1, 0))
        self.assertIsNotNone(self._dev(m, "2:05-92-14-60")["last"])   # last telegram stays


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
