"""Telegram monitor and admin panel of the Eltako integration.

Optional (``general_settings: enable_panel: true``). Nothing in here is needed
for the integration to work; it only watches what the gateways receive and
send and shows it in a panel in the Home Assistant sidebar:

* gateway status: connection, telegrams per minute, last activity,
* live telegrams of all gateways (ring buffer, newest first), decoded with
  the EEP of the configured device - on whichever gateway it is configured,
* events: the same telegram received by several gateways (e.g. a radio
  sensor via USB300 *and* via the FAM14 onto the bus) is one event,
* FAM14 radio ids: the FAM14 repeats bus status telegrams by radio with its
  own base id (base + bus position). The base id is learned from the traffic
  (same telegram on the bus and by radio within a few 100 ms),
* reception per device: which gateway received how many of its events,
* bus actuators seen by their status telegrams (00-00-00-nn) compared with
  the configuration; FAM14 polls are counted if a gateway passes them on,
* repeaters: the repeater counter in the status byte of radio telegrams and
  the signal strength (dBm, ESP3 gateways) show per device and gateway what
  arrives directly and what only via a repeater. A repeated copy of a
  telegram the same gateway already received is counted, not a new event,
* the learned FAM14 radio base id is stored and known again after a restart,
* devices: every configured device with its last telegram (stored, survives a
  restart) and whether it is silent for longer than usual for this device.

Thread model: ``record_*`` is called from the reader threads of the bus
library (RS485 / ESP3) and from the HA event loop. It only takes a lock,
does dictionary look-ups, updates counters and appends to deques - no I/O,
no decoding, nothing that can block. Every exception is swallowed: the
monitor must never be able to disturb the reception of telegrams.
Subscribers are notified in the event loop, batched, via
``call_soon_threadsafe``.
"""

from __future__ import annotations

import enum
import threading
import time
from collections import deque
from datetime import timedelta
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.const import (CONF_DEVICE_CLASS, CONF_DEVICES, CONF_ID, CONF_NAME,
                                 EVENT_HOMEASSISTANT_STOP)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store

from eltakobus.eep import EEP
from eltakobus.message import EltakoDiscoveryReply, EltakoPoll
from eltakobus.util import b2s

from .const import (CONF_EEP, CONF_GATEWAY, CONF_SENDER, DATA_ELTAKO, DOMAIN, ELTAKO_CONFIG, GATEWAY_DEFAULT_NAME,
                    LOGGER, OLD_GATEWAY_DEFAULT_NAME)

if TYPE_CHECKING:
    from .gateway import EnOceanGateway

DATA_MONITOR = "monitor"

PANEL_URL_PATH = "eltako-monitor"
PANEL_COMPONENT = "eltako-monitor-panel"
PANEL_STATIC_URL = "/eltako_monitor_static"
PANEL_FILE = "eltako-monitor-panel.js"

RING_SIZE = 1000            # telegrams kept in memory (all gateways)
RATE_BUCKET_SECONDS = 10    # telegrams per minute = sum of the last 6 buckets
RATE_BUCKETS = 6
PUSH_BATCH_SECONDS = 0.25   # subscribers get new telegrams at most 4x per second

EVENT_WINDOW = 1.0          # same telegram on another gateway within 1 s = same event
FAM14_WINDOW = 0.5          # bus status <-> FAM14 radio repeat
FAM14_VOTES = 2             # consistent observations before a FAM14 base id is used
RECENT_EVENTS = 128

STORAGE_KEY = "eltako_monitor"
STORAGE_VERSION = 1
STORAGE_SAVE_DELAY = 5
STORAGE_INTERVAL = timedelta(minutes=15)    # last telegram per device

# Silence of devices that report by themselves. All times are "observed time":
# the clock only runs while the monitor runs, so a stopped Home Assistant
# neither creates a gap nor a false warning.
SMOKE_LIMIT = 25 * 3600     # same limit as EltakoSmokeDetector (sensor "Online")
SILENCE_FACTOR = 3          # x longest gap of the last days
SILENCE_MIN = 2 * 3600
LEARN_TIME = 24 * 3600      # observe at least one day ...
LEARN_GAPS = 10             # ... and this many gaps before judging
NEVER_LIMIT = 48 * 3600
GAP_MIN = 10                # shorter gaps belong to one burst
GAP_DAYS = 7

WS_OVERVIEW = "eltako/monitor/overview"
WS_TELEGRAMS = "eltako/monitor/telegrams"
WS_SUBSCRIBE = "eltako/monitor/subscribe"
WS_CLEAR = "eltako/monitor/clear"
WS_RECEPTION = "eltako/monitor/reception"
WS_BUS = "eltako/monitor/bus"
WS_DEVICES = "eltako/monitor/devices"

BUS_PREFIX = b"\x00\x00\x00"


# ----------------------------------------------------------------------------
# small helpers
# ----------------------------------------------------------------------------

class _Rate:
    """Events per minute in 10-s buckets (no per-event timestamps)."""

    def __init__(self):
        self._buckets: deque[list] = deque(maxlen=RATE_BUCKETS)

    def add(self, now: float) -> None:
        key = int(now // RATE_BUCKET_SECONDS)
        if self._buckets and self._buckets[-1][0] == key:
            self._buckets[-1][1] += 1
        else:
            self._buckets.append([key, 1])

    def per_minute(self, now: float) -> int:
        oldest = int(now // RATE_BUCKET_SECONDS) - RATE_BUCKETS + 1
        return sum(c for k, c in self._buckets if k >= oldest)


def _address_str(address: Any) -> str | None:
    if isinstance(address, (bytes, bytearray)) and len(address) == 4:
        return b2s(bytes(address)).upper()
    return None


def _addr_int(address: str) -> int:
    return int(address.replace("-", ""), 16)


def _int_addr(value: int) -> str:
    return b2s(value.to_bytes(4, "big")).upper()


def _hex(value: Any) -> str | None:
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).hex(" ").upper()
    if isinstance(value, int) and not isinstance(value, bool):
        return f"{value:02X}"
    return None


def _repeat_count(message: Any) -> int | None:
    """Repeater counter of a radio telegram (lower nibble of the status byte)."""
    status = getattr(message, "status", None)
    if isinstance(status, int) and not isinstance(status, bool):
        return status & 0x0F
    return None


def _dbm(message: Any) -> int | None:
    value = getattr(message, "dBm", None)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _jsonable(value: Any) -> Any:
    if isinstance(value, enum.Enum):
        return value.name
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).hex(" ").upper()
    if isinstance(value, float):
        return round(value, 2)
    if isinstance(value, (bool, int, str)) or value is None:
        return value
    return str(value)


_TYPE_LABELS = {
    "fgw14usb": "FGW14-USB",
    "fam14": "FAM14",
    "fam-usb": "FAM-USB",
    "fgw14": "FGW14",
    "enocean-usb300": "USB300",
    "esp3-gateway": "ESP3",
    "lan": "LAN",
    "mgw-lan": "MGW-LAN",
}


def _type_label(dev_type: str) -> str:
    return _TYPE_LABELS.get(dev_type, dev_type.upper())


def _gateway_label(gateway) -> str:
    """Short name: the configured name, otherwise "Gateway <id>"."""
    name = str(gateway.dev_name).split(" - ")[0].strip()
    if not name or name in (GATEWAY_DEFAULT_NAME, OLD_GATEWAY_DEFAULT_NAME):
        return f"Gateway {gateway.dev_id}"
    return name


def _decode(eep: EEP | None, message) -> dict | None:
    """Decoded fields of a telegram, or None. Runs in the event loop only."""
    if eep is None:
        return None
    try:
        decoded = eep.decode_message(message)
    except Exception:  # noqa: BLE001 - wrong EEP, teach-in, other ORG ...
        return None
    fields: dict[str, Any] = {}
    _flatten(decoded, "", fields, depth=0)
    return fields or None


def _flatten(obj: Any, prefix: str, out: dict, depth: int) -> None:
    """Public attributes of a decoded EEP object; nested objects as a.b."""
    try:
        items = vars(obj).items()
    except TypeError:
        return
    for key, value in items:
        key = key.lstrip("_")
        if not key or callable(value) or value is None:
            continue
        name = f"{prefix}{key}"
        if depth < 2 and hasattr(value, "__dict__") and not isinstance(value, enum.Enum):
            _flatten(value, f"{name}.", out, depth + 1)
        else:
            out[name] = _jsonable(value)


@dataclass
class _DeviceInfo:
    name: str
    platform: str
    eep_name: str | None
    role: str = "device"            # "device" or "sender"
    eep: EEP | None = None
    sender: str | None = None       # sender address of an actuator
    device_class: str | None = None


@dataclass
class _Health:
    """When a device reported; *_obs = observed time, see SILENCE_*."""
    known_obs: float                                     # first seen in the configuration
    last: float | None = None                            # wall clock of the last telegram
    last_obs: float | None = None
    first_obs: float | None = None
    gaps: int = 0
    max_gap: dict[int, float] = field(default_factory=dict)   # observed day -> longest gap

    def seen(self, now: float, obs: float) -> None:
        if self.last_obs is None:
            self.first_obs = obs
        else:
            gap = obs - self.last_obs
            if gap >= GAP_MIN:
                self.gaps += 1
                day = int(obs // 86400)
                self.max_gap[day] = max(gap, self.max_gap.get(day, 0))
                while len(self.max_gap) > GAP_DAYS:
                    del self.max_gap[min(self.max_gap)]
        self.last = now
        self.last_obs = obs


@dataclass
class _GatewayStats:
    gateway: "EnOceanGateway"
    devices: dict[str, _DeviceInfo] = field(default_factory=dict)
    rx_total: int = 0
    tx_total: int = 0
    rx_rate: _Rate = field(default_factory=_Rate)
    tx_rate: _Rate = field(default_factory=_Rate)
    last_rx: float | None = None
    last_tx: float | None = None
    polls_total: int = 0
    poll_rate: _Rate = field(default_factory=_Rate)
    last_poll: float | None = None
    polled_positions: dict[int, float] = field(default_factory=dict)
    discovery: dict[int, dict] = field(default_factory=dict)
    unknown_addresses: dict[str, list] = field(default_factory=dict)   # addr -> [count, last]
    bus_seen: dict[int, list] = field(default_factory=dict)            # position -> [count, last, type]
    repeat_seen: bool = False      # bus gateway: a telegram with repeater counter > 0 was seen

    @property
    def is_bus(self) -> bool:
        return getattr(self.gateway, "native_protocol", "") == "ESP2"


@dataclass
class _Event:
    """One telegram, possibly received by several gateways."""
    id: int
    ts: float
    key: tuple
    payload: tuple
    first_seq: int
    first_gw: int
    first_addr: str | None
    first_is_bus: bool
    sent: bool
    gws: dict[int, float] = field(default_factory=dict)   # gateways that RECEIVED it (not the sender)
    rc: dict[int, int] = field(default_factory=dict)      # gw -> repeater counter of its first copy
    radio: str | None = None       # radio gateways: "direct", "repeated" (only via repeater) or None


@dataclass
class _Signal:
    """dBm statistics of one gateway for one device."""
    n: int = 0
    total: int = 0
    min: int = 0
    max: int = 0
    last: int | None = None

    def add(self, dbm: int) -> None:
        if self.n == 0:
            self.min = self.max = dbm
        self.n += 1
        self.total += dbm
        self.min = min(self.min, dbm)
        self.max = max(self.max, dbm)
        self.last = dbm

    def view(self) -> dict | None:
        if not self.n:
            return None
        return {"avg": round(self.total / self.n), "min": self.min, "max": self.max, "last": self.last, "n": self.n}


@dataclass
class _Reception:
    events: int = 0
    per_gw: dict[int, int] = field(default_factory=dict)
    delay: dict[int, list] = field(default_factory=dict)     # gw -> [sum_s, n]
    last: float = 0.0
    addresses: set = field(default_factory=set)
    direct: dict[int, int] = field(default_factory=dict)     # gw -> first copies with counter 0
    repeated: dict[int, int] = field(default_factory=dict)   # gw -> first copies with counter > 0
    copies: dict[int, int] = field(default_factory=dict)     # gw -> additional repeated copies
    radio_events: int = 0                                    # events a radio gateway received
    repeated_only: int = 0                                   # ... of these none directly
    signal: dict[tuple, _Signal] = field(default_factory=dict)   # (gw, "direct"|"repeated") -> dBm
    echo: bool = False                                       # own telegram heard back


# ----------------------------------------------------------------------------
# monitor
# ----------------------------------------------------------------------------

class TelegramMonitor:
    """Collects telegrams of all gateways. One instance per HA instance."""

    def __init__(self, hass: HomeAssistant):
        self.hass = hass
        self._lock = threading.Lock()
        self._ring: deque[dict] = deque(maxlen=RING_SIZE)
        self._seq = 0
        self._gateways: dict[int, _GatewayStats] = {}
        # statistics of unloaded gateways, restored when the entry is set up
        # again (reload of the integration keeps counters and history)
        self._retired: dict[int, _GatewayStats] = {}
        self._subscribers: dict[Any, Callable[[list[dict]], None]] = {}
        self._pending: list[dict] = []
        self._flush_scheduled = False
        self._events: deque[_Event] = deque(maxlen=RECENT_EVENTS)
        self._event_seq = 0
        self._reception: dict[tuple, _Reception] = {}
        # FAM14 radio base ids: bus gateway id -> {"base": int, "radio_gw": int, "since": ts}
        self._fam14: dict[int, dict] = {}
        self._fam14_votes: dict[tuple, int] = {}
        self._store: Store | None = None
        self._health: dict[tuple, _Health] = {}
        self._last_entry: dict[tuple, dict] = {}     # last telegram (pushbutton: last press)
        self._observed_before = 0.0
        self.started = time.time()
        self.reception_since = self.started

    # -- gateways -------------------------------------------------------------

    def register_gateway(self, gateway: "EnOceanGateway") -> None:
        devices = self._device_map(gateway)
        with self._lock:
            stats = self._gateways.get(gateway.dev_id) or self._retired.pop(gateway.dev_id, None)
            if stats is None:
                stats = _GatewayStats(gateway=gateway, devices=devices)
            else:   # reload of the config entry: keep the counters
                stats.gateway = gateway
                stats.devices = devices
            self._gateways[gateway.dev_id] = stats
            obs = self._observed(time.time())
            for address, info in devices.items():
                if info.role == "device":
                    self._health.setdefault((gateway.dev_id, address), _Health(known_obs=obs))

    def unregister_gateway(self, gateway: "EnOceanGateway") -> None:
        with self._lock:
            stats = self._gateways.get(gateway.dev_id)
            if stats is not None and stats.gateway is gateway:
                self._retired[gateway.dev_id] = self._gateways.pop(gateway.dev_id)

    def _device_map(self, gateway: "EnOceanGateway") -> dict[str, _DeviceInfo]:
        """address -> device info from the yaml configuration of this gateway."""
        result: dict[str, _DeviceInfo] = {}
        try:
            config = self.hass.data[DATA_ELTAKO][ELTAKO_CONFIG]
            gw_conf = next((g for g in config.get(CONF_GATEWAY, []) if g.get(CONF_ID) == gateway.dev_id), None)
            devices = (gw_conf or {}).get(CONF_DEVICES, {}) or {}
            for platform, entries in devices.items():
                for entry in entries or []:
                    name = entry.get(CONF_NAME) or entry.get(CONF_ID)
                    self._add_device(result, entry.get(CONF_ID), name, str(platform), entry.get(CONF_EEP), "device")
                    sender = entry.get(CONF_SENDER)
                    info = result.get(str(entry.get(CONF_ID)).split(" ")[0].upper())
                    if info is not None:
                        info.device_class = str(entry[CONF_DEVICE_CLASS]) if entry.get(CONF_DEVICE_CLASS) else None
                    if isinstance(sender, dict):
                        if info is not None and sender.get(CONF_ID):
                            info.sender = str(sender[CONF_ID]).split(" ")[0].upper()
                        self._add_device(result, sender.get(CONF_ID), name, str(platform), sender.get(CONF_EEP), "sender")
        except Exception:  # noqa: BLE001
            LOGGER.debug("[Monitor] Device list of gateway %s not available.", gateway.dev_id, exc_info=True)
        return result

    @staticmethod
    def _add_device(result: dict, dev_id: Any, name: str, platform: str, eep_name: Any, role: str) -> None:
        if not dev_id:
            return
        key = str(dev_id).split(" ")[0].upper()     # "00-00-00-01 left" -> address only
        eep = None
        if eep_name:
            try:
                eep = EEP.find(str(eep_name))
            except Exception:  # noqa: BLE001
                eep = None
        if key not in result or role == "device":
            result[key] = _DeviceInfo(name=name, platform=platform, eep_name=str(eep_name) if eep_name else None,
                                      role=role, eep=eep)

    # -- address resolution (caller holds the lock) ---------------------------

    def _resolve(self, gw_id: int, address: str | None) -> tuple[tuple, _DeviceInfo | None, str | None]:
        """Identity of a sender: (key, device info, via).

        key  = (gateway id where it is configured, address) - the same device
               has the same key on every gateway.
        via  = None (configured on this gateway), "fam14" (radio repeat of a
               bus telegram by the FAM14) or "other" (configured on another
               gateway).
        """
        if address is None:
            return ("?", None), None, None
        stats = self._gateways.get(gw_id)
        if stats is not None and address in stats.devices:
            return (gw_id, address), stats.devices[address], None
        # FAM14 radio id: base + bus position -> bus device 00-00-00-nn
        if self._fam14:
            value = _addr_int(address)
            for bus_gw, learned in self._fam14.items():
                offset = value - learned["base"]
                if 0 < offset < 0x80:
                    bus_addr = _int_addr(offset)
                    bus_stats = self._gateways.get(bus_gw)
                    info = bus_stats.devices.get(bus_addr) if bus_stats else None
                    return (bus_gw, bus_addr), info, "fam14"
        for other_id, other in self._gateways.items():
            if other_id != gw_id and address in other.devices:
                return (other_id, address), other.devices[address], "other"
        return ("?", address), None, None

    # -- recording (any thread) ------------------------------------------------

    def record_received(self, gateway: "EnOceanGateway", message: Any) -> None:
        self._record(gateway, "rx", message)

    def record_sent(self, gateway: "EnOceanGateway", message: Any) -> None:
        self._record(gateway, "tx", message)

    def _record(self, gateway: "EnOceanGateway", direction: str, message: Any) -> None:
        try:
            now = time.time()
            with self._lock:
                stats = self._gateways.get(gateway.dev_id)
                if stats is None:
                    return
                if isinstance(message, EltakoPoll):
                    # The FAM14 polls every bus position all the time. Only
                    # counted - storing them would flush the ring in seconds.
                    stats.polls_total += 1
                    stats.poll_rate.add(now)
                    stats.last_poll = now
                    if isinstance(message.address, int):
                        stats.polled_positions[message.address] = now
                    return
                if isinstance(message, EltakoDiscoveryReply):
                    stats.discovery[message.reported_address] = {
                        "position": message.reported_address,
                        "size": message.reported_size,
                        "memory_size": message.memory_size,
                        "model": _hex(message.model),
                        "is_fam": bool(message.is_fam),
                        "seen": now,
                    }
                if direction == "rx":
                    stats.rx_total += 1
                    stats.rx_rate.add(now)
                    stats.last_rx = now
                else:
                    stats.tx_total += 1
                    stats.tx_rate.add(now)
                    stats.last_tx = now

                raw_address = getattr(message, "address", None)
                address = _address_str(raw_address)
                position = None
                if isinstance(message, EltakoDiscoveryReply):
                    position = message.reported_address
                elif isinstance(raw_address, int) and not isinstance(raw_address, bool):
                    position = raw_address

                self._seq += 1
                entry = {
                    "seq": self._seq,
                    "ts": now,
                    "gw": gateway.dev_id,
                    "dir": direction,
                    "type": type(message).__name__,
                    "address": address,
                    "position": position,
                    "org": _hex(getattr(message, "org", None)),
                    "data": _hex(getattr(message, "data", None)),
                    "status": _hex(getattr(message, "status", None)),
                    "event": None,
                    "dup_of": None,
                    "delay_ms": None,
                    "repeat": None,
                    "dbm": _dbm(message),
                    "copy_of": None,
                    "_msg": message,
                }
                if direction == "rx" and address is not None and not (stats.is_bus and bytes(raw_address[:3]) == BUS_PREFIX):
                    entry["repeat"] = _repeat_count(message)
                if address is not None:
                    if direction == "rx" and stats.is_bus and bytes(raw_address[:3]) == BUS_PREFIX:
                        seen = stats.bus_seen.setdefault(raw_address[3], [0, now, entry["type"]])
                        seen[0] += 1
                        seen[1] = now
                        seen[2] = entry["type"]
                    self._track_event(entry, stats, now)

                self._ring.append(entry)
                if self._subscribers:
                    self._pending.append(entry)
                    schedule = not self._flush_scheduled
                    self._flush_scheduled = True
                else:
                    schedule = False
            if schedule:
                self._schedule_flush()
        except Exception:  # noqa: BLE001 - must never disturb the bus thread
            LOGGER.debug("[Monitor] Telegram could not be recorded.", exc_info=True)

    # -- events (caller holds the lock) ----------------------------------------

    def _observed(self, now: float) -> float:
        return self._observed_before + max(0.0, now - self.started)

    def _note_seen(self, key: tuple, info: _DeviceInfo | None, entry: dict, now: float) -> None:
        if info is None or info.role != "device":
            return
        obs = self._observed(now)
        self._health.setdefault(key, _Health(known_obs=obs)).seen(now, obs)
        # keep the press of a pushbutton, not its release
        if not ((info.eep_name or "").startswith("F6-02") and entry["data"] == "00"):
            self._last_entry[key] = entry

    @staticmethod
    def _count_radio(rec: _Reception, event: _Event, stats: _GatewayStats, rc: int | None) -> None:
        """Repeater needed? Judged by radio gateways only.

        It is not certain that the FAM14 passes the repeater counter on to the
        bus. "0" on the bus is therefore no proof of direct reception.
        """
        if rc is None:
            return
        if stats.is_bus:
            stats.repeat_seen = stats.repeat_seen or rc > 0
            return
        if event.radio is None:
            rec.radio_events += 1
            event.radio = "repeated" if rc > 0 else "direct"
            rec.repeated_only += rc > 0
        elif event.radio == "repeated" and rc == 0:
            event.radio = "direct"
            rec.repeated_only -= 1

    def _track_event(self, entry: dict, stats: _GatewayStats, now: float) -> None:
        gw_id = entry["gw"]
        address = entry["address"]
        payload = (entry["org"], entry["data"])
        rx = entry["dir"] == "rx"
        key, info, _via = self._resolve(gw_id, address)

        if rx and info is None:
            seen = stats.unknown_addresses.setdefault(address, [0, now])
            seen[0] += 1
            seen[1] = now

        # A repeated copy of a telegram this gateway already received (once
        # directly, once via a repeater): not a new event.
        if rx:
            copy = self._match_copy(now, gw_id, key, payload, entry["repeat"])
            if copy is not None:
                entry["event"] = copy.id
                entry["copy_of"] = copy.first_seq
                entry["delay_ms"] = round((now - copy.ts) * 1000)
                if key[0] != "?":
                    rec = self._reception.setdefault(key, _Reception())
                    rec.copies[gw_id] = rec.copies.get(gw_id, 0) + 1
                    if entry["dbm"] is not None:
                        rec.signal.setdefault((gw_id, "repeated"), _Signal()).add(entry["dbm"])
                return

        event = self._match_event(now, gw_id, key, payload)
        if event is None and rx and self._learn_fam14(now, gw_id, stats.is_bus, address, payload):
            key, info, _via = self._resolve(gw_id, address)
            event = self._match_event(now, gw_id, key, payload)

        rc = entry["repeat"]
        if event is None:
            self._event_seq += 1
            event = _Event(id=self._event_seq, ts=now, key=key, payload=payload, first_seq=entry["seq"],
                           first_gw=gw_id, first_addr=address, first_is_bus=stats.is_bus,
                           sent=not rx, gws={gw_id: now} if rx else {}, rc={gw_id: rc} if rx else {})
            self._events.append(event)
            entry["event"] = event.id
            if rx and key[0] != "?":
                rec = self._reception.setdefault(key, _Reception())
                rec.events += 1
                rec.per_gw[gw_id] = rec.per_gw.get(gw_id, 0) + 1
                rec.last = now
                rec.addresses.add((gw_id, address))
                rec.echo = rec.echo or (info is not None and info.role == "sender")
                self._count_first(rec, gw_id, rc, entry["dbm"])
                self._count_radio(rec, event, stats, rc)
                self._note_seen(key, info, entry, now)
            return

        first_echo = event.sent and not event.gws     # own telegram, first time heard back
        event.gws[gw_id] = now
        event.rc[gw_id] = rc
        entry["event"] = event.id
        entry["dup_of"] = event.first_seq
        entry["delay_ms"] = round((now - event.ts) * 1000)
        if rx and key[0] != "?":
            rec = self._reception.setdefault(key, _Reception())
            if first_echo:
                rec.events += 1
                rec.echo = True
            self._count_radio(rec, event, stats, rc)
            rec.per_gw[gw_id] = rec.per_gw.get(gw_id, 0) + 1
            delay = rec.delay.setdefault(gw_id, [0.0, 0])
            delay[0] += now - event.ts
            delay[1] += 1
            rec.last = now
            rec.addresses.add((gw_id, address))
            self._count_first(rec, gw_id, rc, entry["dbm"])

    @staticmethod
    def _count_first(rec: _Reception, gw_id: int, rc: int | None, dbm: int | None) -> None:
        """First copy of an event at a gateway: direct or via repeater, signal."""
        if rc is None:          # bus telegram, no radio
            return
        kind = "direct" if rc == 0 else "repeated"
        target = rec.direct if rc == 0 else rec.repeated
        target[gw_id] = target.get(gw_id, 0) + 1
        if dbm is not None:
            rec.signal.setdefault((gw_id, kind), _Signal()).add(dbm)

    def _match_copy(self, now: float, gw_id: int, key: tuple, payload: tuple, rc: int | None) -> _Event | None:
        """Event this gateway already received, of which this is a repeated copy."""
        if rc is None or rc == 0 or (key[0] == "?" and key[1] is None):
            return None
        for event in reversed(self._events):
            if now - event.ts > EVENT_WINDOW:
                break
            if (gw_id in event.gws and event.key == key and event.payload == payload
                    and (event.rc.get(gw_id) or 0) < rc):
                return event
        return None

    def _match_event(self, now: float, gw_id: int, key: tuple, payload: tuple) -> _Event | None:
        if key[0] == "?" and key[1] is None:
            return None
        for event in reversed(self._events):
            if now - event.ts > EVENT_WINDOW:
                break
            if gw_id not in event.gws and event.key == key and event.payload == payload:
                return event
        return None

    def _learn_fam14(self, now: float, gw_id: int, is_bus: bool, address: str, payload: tuple) -> bool:
        """Learn the FAM14 radio base id from a bus status telegram and its radio repeat.

        The FAM14 repeats status telegrams of bus position n by radio with
        the id <base> + n (base: FF-xx-xx-x0 with the lower 7 bits 0).
        """
        value = _addr_int(address)
        for event in reversed(self._events):
            if now - event.ts > FAM14_WINDOW:
                break
            if event.sent or event.first_gw == gw_id or event.payload != payload or event.first_addr is None:
                continue
            if is_bus and not event.first_is_bus:
                bus_gw, bus_value, radio_gw, radio_value = gw_id, value, event.first_gw, _addr_int(event.first_addr)
            elif not is_bus and event.first_is_bus:
                bus_gw, bus_value, radio_gw, radio_value = event.first_gw, _addr_int(event.first_addr), gw_id, value
            else:
                continue
            if not (0 < bus_value < 0x80) or (radio_value >> 24) != 0xFF:
                continue
            base = radio_value - bus_value
            if base & 0x7F:
                continue
            vote = (bus_gw, base, radio_gw)
            votes = self._fam14_votes[vote] = self._fam14_votes.get(vote, 0) + 1
            known = self._fam14.get(bus_gw)
            # a stored id is replaced only if a different one is seen consistently
            if votes >= FAM14_VOTES and (known is None or (known["base"] != base and votes >= 2 * FAM14_VOTES)):
                self._fam14[bus_gw] = {"base": base, "radio_gw": radio_gw, "since": now, "stored": False}
                LOGGER.info("[Monitor] FAM14 radio base id of gateway %s learned: %s", bus_gw, _int_addr(base))
                self._merge_learned(bus_gw, base, radio_gw)
                self._schedule_save()
                return True
        return False

    def _merge_learned(self, bus_gw: int, base: int, radio_gw: int) -> None:
        """Count the radio repeats seen before the FAM14 id was known (caller holds the lock)."""
        for ev in list(self._events):
            if ev.sent or ev.first_gw != radio_gw or ev.key[0] != "?" or ev.first_addr is None:
                continue
            offset = _addr_int(ev.first_addr) - base
            if not 0 < offset < 0x80:
                continue
            bus_key = (bus_gw, _int_addr(offset))
            target = next((e for e in self._events if e is not ev and not e.sent and e.key == bus_key
                           and e.payload == ev.payload and radio_gw not in e.gws
                           and abs(e.ts - ev.ts) <= FAM14_WINDOW), None)
            if target is None:
                ev.key = bus_key            # later copies of other gateways can still join it
                continue
            target.gws[radio_gw] = ev.ts
            target.rc[radio_gw] = ev.rc.get(radio_gw)
            rec = self._reception.get(bus_key)
            if rec is not None:
                rec.per_gw[radio_gw] = rec.per_gw.get(radio_gw, 0) + 1
                delay = rec.delay.setdefault(radio_gw, [0.0, 0])
                delay[0] += abs(ev.ts - target.ts)
                delay[1] += 1
                rec.addresses.add((radio_gw, ev.first_addr))
                entry = next((e for e in self._ring if e["seq"] == ev.first_seq), None)
                self._count_first(rec, radio_gw, ev.rc.get(radio_gw), entry["dbm"] if entry else None)
                if radio_gw in self._gateways:
                    self._count_radio(rec, target, self._gateways[radio_gw], ev.rc.get(radio_gw))
            self._events.remove(ev)
            if ev.ts >= target.ts:
                for entry in reversed(self._ring):
                    if entry["seq"] == ev.first_seq:
                        entry["event"] = target.id
                        entry["dup_of"] = target.first_seq
                        entry["delay_ms"] = round((ev.ts - target.ts) * 1000)
                        entry.pop("_view", None)
                        break

    # -- persistence -----------------------------------------------------------

    def load(self, data: dict | None) -> None:
        """Restore the learned FAM14 radio ids and the last telegram per device."""
        try:
            for bus_gw, item in ((data or {}).get("fam14") or {}).items():
                self._fam14[int(bus_gw)] = {"base": _addr_int(item["base"]), "radio_gw": int(item["radio_gw"]),
                                            "since": None, "stored": True}
        except Exception:  # noqa: BLE001 - a broken file must not stop the integration
            LOGGER.warning("[Monitor] Stored data could not be read.", exc_info=True)
        try:
            health = {}
            for key, h in ((data or {}).get("devices") or {}).items():
                gw_id, address = key.split(":", 1)
                health[(int(gw_id), address)] = _Health(
                    known_obs=float(h["known"]), last=h["last"], last_obs=h["last_obs"], first_obs=h["first_obs"],
                    gaps=int(h["gaps"]), max_gap={int(d): float(g) for d, g in h["max_gap"].items()})
            observed = float((data or {}).get("observed") or 0)
        except Exception:  # noqa: BLE001
            LOGGER.warning("[Monitor] Stored device data could not be read.", exc_info=True)
            return
        self._observed_before = observed
        self._health.update(health)

    def _data_to_save(self) -> dict:
        with self._lock:
            devices = {}
            for (gw_id, address), h in self._health.items():
                stats = self._gateways.get(gw_id)
                if stats is not None and address not in stats.devices:
                    continue            # removed from the configuration
                devices[f"{gw_id}:{address}"] = {
                    "known": round(h.known_obs), "last": h.last, "last_obs": h.last_obs, "first_obs": h.first_obs,
                    "gaps": h.gaps, "max_gap": {str(d): round(g) for d, g in h.max_gap.items()}}
            return {"observed": round(self._observed(time.time())), "devices": devices, "fam14": {str(gw): {"base": _int_addr(v["base"]), "radio_gw": v["radio_gw"]}
                              for gw, v in self._fam14.items()}}

    def _schedule_save(self) -> None:
        """Called with the lock held, possibly from a bus thread."""
        if self._store is None:
            return
        loop = self.hass.loop
        try:
            if not loop.is_closed():
                loop.call_soon_threadsafe(self._save_in_loop)
        except RuntimeError:
            pass

    @callback
    def _save_in_loop(self) -> None:
        if self._store is not None:
            self._store.async_delay_save(self._data_to_save, STORAGE_SAVE_DELAY)

    # -- push to subscribers ---------------------------------------------------

    def _schedule_flush(self) -> None:
        loop = self.hass.loop
        try:
            if loop.is_closed():
                return
            loop.call_soon_threadsafe(self._schedule_flush_in_loop)
        except RuntimeError:    # loop closed during shutdown
            pass

    @callback
    def _schedule_flush_in_loop(self) -> None:
        self.hass.loop.call_later(PUSH_BATCH_SECONDS, self._flush)

    @callback
    def _flush(self) -> None:
        with self._lock:
            pending, self._pending = self._pending, []
            self._flush_scheduled = False
            subscribers = list(self._subscribers.values())
        rows = self._rows(pending) if pending and subscribers else []
        for send in subscribers:
            if not rows:
                break
            try:
                send(rows)
            except Exception:  # noqa: BLE001
                LOGGER.debug("[Monitor] Subscriber failed.", exc_info=True)

    # -- views (event loop, caller holds the lock) -----------------------------

    def _gw_name(self, gw_id: Any) -> str:
        stats = self._gateways.get(gw_id) or self._retired.get(gw_id)
        return _gateway_label(stats.gateway) if stats else f"Gateway {gw_id}"

    def _rows(self, entries: list[dict]) -> list[dict]:
        """Serializable views of ring entries (event loop, without the lock held).

        Names are resolved under the lock (dictionary look-ups only); decoding
        and serializing run afterwards so the bus threads never wait for it.
        """
        with self._lock:
            prepared = [(e, e.get("_view") or self._row_prepare(e)) for e in entries]
        rows = []
        for entry, row in prepared:
            if "_view" not in entry:
                eep = row.pop("_eep", None)
                row["decoded"] = _decode(eep, entry["_msg"]) if eep is not None else None
                try:
                    row["raw"] = entry["_msg"].serialize().hex(" ").upper()
                except Exception:  # noqa: BLE001
                    row["raw"] = None
                entry["_view"] = row      # built once, entries are immutable
            rows.append(entry["_view"])
        return rows

    def _row_prepare(self, entry: dict) -> dict:
        """Row without decoding; caller holds the lock."""
        row = {k: v for k, v in entry.items() if not k.startswith("_")}
        row["gw_name"] = self._gw_name(entry["gw"])
        key, info, via = self._resolve(entry["gw"], entry["address"])
        row["via"] = via
        row["configured_gw"] = key[0] if key[0] not in ("?", entry["gw"]) else None
        row["configured_gw_name"] = self._gw_name(key[0]) if row["configured_gw"] is not None else None
        row["bus_address"] = key[1] if via == "fam14" else None
        if info:
            row["name"] = info.name
            row["platform"] = info.platform
            row["eep"] = info.eep_name
            row["role"] = info.role
            row["_eep"] = info.eep
        else:
            row["name"] = None
        row["known"] = key[0] != "?"
        row["key"] = f"{key[0]}:{key[1]}" if row["known"] else None
        row["device_class"] = info.device_class if info else None
        row["echo"] = bool(info and info.role == "sender" and entry["dir"] == "rx")
        return row

    def telegrams(self, limit: int = 500, gateway_id: int | None = None) -> list[dict]:
        with self._lock:
            entries = [e for e in self._ring if gateway_id is None or e["gw"] == gateway_id][-limit:]
        return self._rows(entries)

    def overview(self) -> dict:
        now = time.time()
        gateways = []
        with self._lock:
            for s in sorted(self._gateways.values(), key=lambda s: s.gateway.dev_id):
                gw = s.gateway
                try:
                    connected = bool(gw._bus is not None and gw._bus.is_active())
                except Exception:  # noqa: BLE001
                    connected = False
                unknown = []
                for address, (count, last) in sorted(s.unknown_addresses.items(), key=lambda i: -i[1][1]):
                    if self._resolve(gw.dev_id, address)[0][0] == "?":    # may be known by now (FAM14)
                        unknown.append({"address": address, "count": count, "last": last})
                fam14 = self._fam14.get(gw.dev_id)
                gateways.append({
                    "id": gw.dev_id,
                    "name": _gateway_label(gw),
                    "full_name": gw.dev_name,
                    "type": gw.dev_type.value,
                    "type_label": _type_label(gw.dev_type.value),
                    "protocol": gw.native_protocol,
                    "base_id": b2s(gw.base_id[0]).upper(),
                    "serial_path": gw.serial_path,
                    "connected": connected,
                    "devices": len([d for d in s.devices.values() if d.role == "device"]),
                    "rx_total": s.rx_total,
                    "tx_total": s.tx_total,
                    "rx_per_minute": s.rx_rate.per_minute(now),
                    "tx_per_minute": s.tx_rate.per_minute(now),
                    "last_rx": s.last_rx,
                    "last_tx": s.last_tx,
                    "polls_total": s.polls_total,
                    "polls_per_minute": s.poll_rate.per_minute(now),
                    "last_poll": s.last_poll,
                    "polled_positions": sorted(s.polled_positions),
                    "discovery": sorted(s.discovery.values(), key=lambda d: d["position"]),
                    "bus_seen": len(s.bus_seen),
                    "fam14_base_id": _int_addr(fam14["base"]) if fam14 else None,
                    "fam14_radio_gw": self._gw_name(fam14["radio_gw"]) if fam14 else None,
                    "fam14_stored": bool(fam14 and fam14.get("stored")),
                    "unknown_addresses": unknown,
                })
        return {"now": now, "started": self.started, "ring_size": RING_SIZE, "gateways": gateways}

    def reception(self) -> dict:
        """Per device: how many of its events each gateway received."""
        now = time.time()
        devices = []
        with self._lock:
            gateways = [{"id": s.gateway.dev_id, "name": _gateway_label(s.gateway), "is_bus": s.is_bus,
                         "repeat_seen": s.repeat_seen}
                        for s in sorted(self._gateways.values(), key=lambda s: s.gateway.dev_id)]
            for key, rec in self._reception.items():
                gw_id, address = key
                stats = self._gateways.get(gw_id)
                info = stats.devices.get(address) if stats else None
                devices.append({
                    "key": f"{gw_id}:{address}",
                    "name": info.name if info else None,
                    "role": info.role if info else None,
                    "platform": info.platform if info else None,
                    "address": address,
                    "configured_gw": gw_id,
                    "configured_gw_name": self._gw_name(gw_id),
                    "events": rec.events,
                    "per_gw": {str(g): n for g, n in rec.per_gw.items()},
                    "delay_ms": {str(g): round(d[0] / d[1] * 1000) for g, d in rec.delay.items() if d[1]},
                    "addresses": sorted({f"{self._gw_name(g)}: {a}" for g, a in rec.addresses}),
                    "last": rec.last,
                    "direct": {str(g): n for g, n in rec.direct.items()},
                    "repeated": {str(g): n for g, n in rec.repeated.items()},
                    "copies": {str(g): n for g, n in rec.copies.items()},
                    "radio_events": rec.radio_events,
                    "repeated_only": rec.repeated_only,
                    "radio": bool(rec.direct or rec.repeated),
                    "echo": rec.echo,
                    "signal": self._signal_view(rec),
                })
        devices.sort(key=lambda d: ((d["name"] or "~").lower(), d["address"]))
        return {"now": now, "started": self.started, "since": self.reception_since,
                "gateways": gateways, "devices": devices}

    @staticmethod
    def _silence_limit(info: _DeviceInfo, h: _Health) -> float | None:
        """Observed seconds without a telegram that are unusual; None = no judgement."""
        eep = info.eep_name or ""
        if eep == "F6-05-02":
            return SMOKE_LIMIT
        # Actuators and pushbuttons only report when used. A5-07-01 is a
        # presence tracker here: silence means "not at home".
        if info.platform not in ("sensor", "binary_sensor") or eep.startswith("F6") or eep == "A5-07-01":
            return None
        if h.last_obs is None:
            return NEVER_LIMIT
        if h.gaps < LEARN_GAPS or h.last_obs - (h.first_obs or 0) < LEARN_TIME or not h.max_gap:
            return None
        return max(SILENCE_MIN, SILENCE_FACTOR * max(h.max_gap.values()))

    def devices(self) -> dict:
        """All configured devices with registry data, last telegram and health."""
        now = time.time()
        result, entries = [], []
        with self._lock:
            obs = self._observed(now)
            for s in sorted(self._gateways.values(), key=lambda s: s.gateway.dev_id):
                gw_id = s.gateway.dev_id
                for address, info in s.devices.items():
                    if info.role != "device":
                        continue
                    h = self._health.setdefault((gw_id, address), _Health(known_obs=obs))
                    limit = self._silence_limit(info, h)
                    silent_for = obs - (h.last_obs if h.last_obs is not None else h.known_obs)
                    problem = None
                    if limit is not None and silent_for > limit:
                        problem = "silent" if h.last_obs is not None else "never"
                    result.append({
                        "key": f"{gw_id}:{address}", "address": address, "name": info.name,
                        "platform": info.platform, "eep": info.eep_name, "sender": info.sender,
                        "device_class": info.device_class, "gw": gw_id, "gw_name": _gateway_label(s.gateway),
                        "last": h.last, "problem": problem, "limit": round(limit) if limit is not None else None,
                        "last_telegram": None,
                    })
                    entry = self._last_entry.get((gw_id, address))
                    if entry is not None:
                        entries.append((result[-1], entry))
        rows = self._rows([e for _, e in entries])
        for (device, _), row in zip(entries, rows):
            device["last_telegram"] = row
        with self._lock:
            entry_ids = {g: getattr(s.gateway, "config_entry_id", None) for g, s in self._gateways.items()}
        for device in result:
            device.update(self._registry_info(device["address"], entry_ids.get(device["gw"])))
        return {"now": now, "devices": result}

    def _registry_info(self, address: str, config_entry_id: str | None) -> dict:
        """Area and entities from the registries (event loop only)."""
        info: dict[str, Any] = {"device_id": None, "area": None, "entities": []}
        try:
            registry = dr.async_get(self.hass)
            if hasattr(registry, "async_get_device_by_identifier"):
                device = registry.async_get_device_by_identifier((DOMAIN, address), config_entry_id)
            else:       # older Home Assistant
                device = registry.async_get_device(identifiers={(DOMAIN, address)})
            if device is None:
                return info
            entities = [e for e in er.async_entries_for_device(er.async_get(self.hass), device.id)
                        if e.platform == DOMAIN]
            area_id = device.area_id or next((e.area_id for e in entities if e.area_id), None)
            area = ar.async_get(self.hass).async_get_area(area_id) if area_id else None
            info["device_id"] = device.id
            info["area"] = area.name if area else None
            info["entities"] = [e.entity_id for e in entities]
        except Exception:  # noqa: BLE001 - cards work without registry data
            LOGGER.debug("[Monitor] No registry data for %s.", address, exc_info=True)
        return info

    @staticmethod
    def _signal_view(rec: _Reception) -> dict:
        result: dict[str, dict] = {}
        for (gw_id, kind), sig in rec.signal.items():
            result.setdefault(str(gw_id), {})[kind] = sig.view()
        return result

    def bus(self) -> dict:
        """Bus actuators (00-00-00-nn) seen by their status telegrams vs. configuration."""
        now = time.time()
        result = []
        with self._lock:
            for s in sorted(self._gateways.values(), key=lambda s: s.gateway.dev_id):
                if not s.is_bus:
                    continue
                configured: dict[int, list[str]] = {}
                for address, info in s.devices.items():
                    value = _addr_int(address)
                    if info.role == "device" and 0 < value < 0x100:
                        configured.setdefault(value, []).append(info.name)
                positions = sorted(set(configured) | set(s.bus_seen))
                fam14 = self._fam14.get(s.gateway.dev_id)
                result.append({
                    "id": s.gateway.dev_id,
                    "name": _gateway_label(s.gateway),
                    "polls_total": s.polls_total,
                    "fam14_base_id": _int_addr(fam14["base"]) if fam14 else None,
                    "positions": [{
                        "position": p,
                        "address": _int_addr(p),
                        "names": configured.get(p, []),
                        "configured": p in configured,
                        "seen": p in s.bus_seen,
                        "count": s.bus_seen[p][0] if p in s.bus_seen else 0,
                        "last": s.bus_seen[p][1] if p in s.bus_seen else None,
                        "radio_id": _int_addr(fam14["base"] + p) if fam14 and p < 0x80 else None,
                    } for p in positions],
                })
        return {"now": now, "started": self.started, "gateways": result}

    def clear(self, scope: str = "all") -> None:
        """Clear the telegram list and/or the reception counters."""
        with self._lock:
            if scope in ("all", "telegrams"):
                self._ring.clear()
                for s in self._gateways.values():
                    s.unknown_addresses.clear()
            if scope in ("all", "reception"):
                self._events.clear()
                self._reception.clear()
                self.reception_since = time.time()
                for s in self._gateways.values():
                    s.repeat_seen = False

    # -- subscriptions (event loop) -------------------------------------------

    @callback
    def subscribe(self, key: Any, send: Callable[[list[dict]], None]) -> Callable[[], None]:
        with self._lock:
            self._subscribers[key] = send

        @callback
        def unsubscribe() -> None:
            with self._lock:
                self._subscribers.pop(key, None)
        return unsubscribe


# ----------------------------------------------------------------------------
# setup: websocket api + panel
# ----------------------------------------------------------------------------

def get_monitor(hass: HomeAssistant) -> TelegramMonitor | None:
    return hass.data.get(DATA_ELTAKO, {}).get(DATA_MONITOR)


async def async_setup_monitor(hass: HomeAssistant) -> TelegramMonitor:
    """Create the monitor and register websocket commands and panel (once)."""
    monitor = get_monitor(hass)
    if monitor is not None:
        return monitor
    monitor = TelegramMonitor(hass)
    hass.data.setdefault(DATA_ELTAKO, {})[DATA_MONITOR] = monitor
    try:
        store = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        monitor.load(await store.async_load())
        monitor._store = store
    except Exception:  # noqa: BLE001
        LOGGER.warning("[Monitor] Storage not available.", exc_info=True)

    @callback
    def _save(_now_or_event=None) -> None:
        monitor._save_in_loop()

    async_track_time_interval(hass, _save, STORAGE_INTERVAL, cancel_on_shutdown=True)
    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _save)

    for command in (ws_overview, ws_telegrams, ws_subscribe, ws_clear, ws_reception, ws_bus, ws_devices):
        websocket_api.async_register_command(hass, command)

    try:
        await _async_register_panel(hass)
    except Exception:  # noqa: BLE001 - the integration works without the panel
        LOGGER.warning("[Monitor] Panel could not be registered.", exc_info=True)
    return monitor


async def _async_register_panel(hass: HomeAssistant) -> None:
    from homeassistant.components import panel_custom
    from homeassistant.components.http import StaticPathConfig

    directory = Path(__file__).parent / "frontend"
    version = await hass.async_add_executor_job(lambda: int((directory / PANEL_FILE).stat().st_mtime))
    await hass.http.async_register_static_paths(
        [StaticPathConfig(PANEL_STATIC_URL, str(directory), False)]
    )
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_URL_PATH,
        webcomponent_name=PANEL_COMPONENT,
        sidebar_title="Eltako",
        sidebar_icon="mdi:access-point-network",
        module_url=f"{PANEL_STATIC_URL}/{PANEL_FILE}?v={version}",
        require_admin=True,
        config={},
    )
    LOGGER.info("[Monitor] Panel 'Eltako' registered (/%s).", PANEL_URL_PATH)


def _monitor_or_error(hass: HomeAssistant, connection, msg) -> TelegramMonitor | None:
    monitor = get_monitor(hass)
    if monitor is None:
        connection.send_error(msg["id"], "not_enabled", "Eltako monitor is not enabled")
    return monitor


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): WS_OVERVIEW})
@callback
def ws_overview(hass: HomeAssistant, connection, msg) -> None:
    if (monitor := _monitor_or_error(hass, connection, msg)) is not None:
        connection.send_result(msg["id"], monitor.overview())


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): WS_TELEGRAMS,
    vol.Optional("limit", default=500): vol.All(int, vol.Range(min=1, max=RING_SIZE)),
    vol.Optional("gateway"): int,
})
@callback
def ws_telegrams(hass: HomeAssistant, connection, msg) -> None:
    if (monitor := _monitor_or_error(hass, connection, msg)) is not None:
        connection.send_result(msg["id"], monitor.telegrams(msg["limit"], msg.get("gateway")))


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): WS_RECEPTION})
@callback
def ws_reception(hass: HomeAssistant, connection, msg) -> None:
    if (monitor := _monitor_or_error(hass, connection, msg)) is not None:
        connection.send_result(msg["id"], monitor.reception())


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): WS_DEVICES})
@callback
def ws_devices(hass: HomeAssistant, connection, msg) -> None:
    if (monitor := _monitor_or_error(hass, connection, msg)) is not None:
        connection.send_result(msg["id"], monitor.devices())


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): WS_BUS})
@callback
def ws_bus(hass: HomeAssistant, connection, msg) -> None:
    if (monitor := _monitor_or_error(hass, connection, msg)) is not None:
        connection.send_result(msg["id"], monitor.bus())


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): WS_SUBSCRIBE})
@callback
def ws_subscribe(hass: HomeAssistant, connection, msg) -> None:
    if (monitor := _monitor_or_error(hass, connection, msg)) is None:
        return

    @callback
    def send(rows: list[dict]) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], {"telegrams": rows}))

    connection.subscriptions[msg["id"]] = monitor.subscribe((id(connection), msg["id"]), send)
    connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): WS_CLEAR,
    vol.Optional("scope", default="all"): vol.In(("all", "telegrams", "reception")),
})
@callback
def ws_clear(hass: HomeAssistant, connection, msg) -> None:
    if (monitor := _monitor_or_error(hass, connection, msg)) is not None:
        monitor.clear(msg["scope"])
        connection.send_result(msg["id"])
