"""Representation of an Eltako gateway."""
import glob

from os.path import basename, normpath
import pytz
from datetime import datetime, UTC

import serial
import asyncio

import logging
import queue

from eltakobus.serial import RS485SerialInterfaceV2
from eltakobus.esp3_serial import ESP3SerialInterface, ESP3TCPInterface
from eltakobus.message import ESP2Message, EltakoPoll

from eltakobus.util import AddressExpression, b2s
from eltakobus.eep import EEP

from homeassistant.core import HomeAssistant, Event, callback
from homeassistant.const import CONF_MAC, EVENT_HOMEASSISTANT_STOP
from homeassistant.helpers.dispatcher import async_dispatcher_connect, dispatcher_send
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceRegistry
from homeassistant.config_entries import ConfigEntry

from .const import *
from . import config_helpers


# ----------------------------------------------------------------------
# ESP3 transport (eltakobus 2.x): queue limits
# ----------------------------------------------------------------------
# With a receive callback set, eltakobus 2.x (checked up to 2.0.9) still puts every received
# ESP3 packet into `received_packets` and every RESPONSE (e.g. RET_OK after
# each sent telegram) into `_response_queue`. Both queues are unbounded and
# only read by code paths this integration does not use (raw packet access,
# common commands like base-id requests). Without a limit they grow for the
# whole HA uptime (~260 bytes per telegram).

class _DiscardQueue:
    """Queue stand-in that drops everything (raw packets are not used)."""

    maxsize = 0

    def put_nowait(self, item) -> None:
        return None

    def put(self, item, block=True, timeout=None) -> None:
        return None

    def get_nowait(self):
        raise queue.Empty

    def get(self, block=True, timeout=None):
        raise queue.Empty

    def qsize(self) -> int:
        return 0

    def empty(self) -> bool:
        return True


class _DropOldestQueue(queue.Queue):
    """Bounded queue that silently drops the oldest entry when full.

    Used for ESP3 responses: send_common_command() drains the queue before
    sending and then waits for the next response, so only the newest entries
    matter. A plain bounded queue would log an error on every sent telegram.
    """

    def put_nowait(self, item) -> None:
        while True:
            try:
                super().put_nowait(item)
                return
            except queue.Full:
                try:
                    self.get_nowait()
                except queue.Empty:
                    pass


ESP3_RESPONSE_QUEUE_SIZE = 8


class _Esp3BenignLogFilter(logging.Filter):
    """Drop three benign warnings eltakobus 2.x (up to 2.0.9) logs for normal traffic.

    * The USB300 acknowledges every sent telegram with RET_OK without payload
      -> "Ignoring unsupported ESP3 response payload length: 0"
    * ESP3 EVENT packets go through the response converter
      -> "Ignoring ESP3 response conversion error: 'ESP3Event' object ..."
    * Radio telegrams with a RORG other than F6/D5/A5/D2 (e.g. teach-in D4,
      signal D0, MSC D1 - typically foreign devices in range) also end up in
      the response converter and cannot be used by the integration anyway
      -> "Ignoring ESP3 response conversion error: 'RadioTelegram' object has
         no attribute 'return_code'"
    Responses with an error return code are still logged.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.msg
        if msg == "Ignoring unsupported ESP3 response payload length: %d":
            return not (record.args and record.args[0] == 0)
        if msg == "Ignoring ESP3 response conversion error: %s":
            err = str(record.args[0] if record.args else "")
            if "ESP3Event" in err:
                return False
            if "RadioTelegram" in err and "return_code" in err:
                return False
            return True
        return True


_ESP3_LOG_FILTER = _Esp3BenignLogFilter()


# Logger filters do not apply to records of child loggers, so the filter is
# attached to every logger the ESP3 code of eltakobus 2.x uses. The transport
# hands its logger ("eltakobus.esp3_transport") to the message adapter.
_ESP3_LOGGER_NAMES = ("eltakobus.esp3_transport", "eltakobus.esp3")


def _install_esp3_log_filter(bus=None) -> None:
    loggers = [logging.getLogger(n) for n in _ESP3_LOGGER_NAMES]
    for obj in (bus, getattr(bus, "_adapter", None)):
        log = getattr(obj, "log", None)
        if isinstance(log, logging.Logger):
            loggers.append(log)
    for log in loggers:
        if _ESP3_LOG_FILTER not in log.filters:
            log.addFilter(_ESP3_LOG_FILTER)


def _limit_esp3_queues(bus) -> None:
    """Replace the unbounded ESP3 transport queues (see above)."""
    _install_esp3_log_filter(bus)
    if hasattr(bus, "received_packets"):
        bus.received_packets = _DiscardQueue()
    if hasattr(bus, "_response_queue"):
        bus._response_queue = _DropOldestQueue(maxsize=ESP3_RESPONSE_QUEUE_SIZE)


def _all_device_entries(device_registry: DeviceRegistry) -> list:
    """All device entries without the mapping API deprecated in HA 2026.x.

    Newer HA versions yield the device entries when iterating
    ``device_registry.devices`` and report ``.values()`` / lookups as
    deprecated (breaks in 2027.9). Older versions behave like a dict and yield
    the device ids when iterated.
    """
    items = list(device_registry.devices)
    if items and isinstance(items[0], str):
        return list(device_registry.devices.values())
    return items


async def async_get_base_ids_of_registered_gateway(device_registry: DeviceRegistry) -> list[str]:
    base_id_list = []
    for d in _all_device_entries(device_registry):
        if d.model and d.model.startswith(GATEWAY_DEFAULT_NAME):
            base_id_list.append( list(d.connections)[0][1] )
    return base_id_list

async def async_get_serial_path_of_registered_gateway(device_registry: DeviceRegistry) -> list[str]:
    serial_path_list = []
    for d in _all_device_entries(device_registry):
        if d.model and d.model.startswith(GATEWAY_DEFAULT_NAME):
            serial_path_list.append( list(d.identifiers)[0][1] )
    return serial_path_list

class EnOceanGateway:
    """Representation of an Eltako gateway.

    The gateway is responsible for receiving the Eltako frames,
    creating devices if needed, and dispatching messages to platforms.
    """

    def __init__(self, general_settings:dict, hass: HomeAssistant,
                dev_id: int, dev_type: GatewayDeviceType, serial_path: str, baud_rate: int, port: int, base_id: AddressExpression, dev_name: str, auto_reconnect: bool=True, message_delay:float=None,
                config_entry: ConfigEntry = None):
        """Initialize the Eltako gateway."""
        # The serial callbacks run in the reader thread of the library and
        # hand their work over to this loop. hass.loop instead of
        # asyncio.get_event_loop(): the latter is deprecated without a running
        # loop (Python 3.12+) and always resolves to hass.loop here anyway.
        self._loop = hass.loop
        # Set once HA is shutting down or the gateway was unloaded. Telegrams
        # arriving afterwards are dropped instead of being handed to a loop
        # which is about to close ("RuntimeError: Event loop is closed").
        self._stopping = False
        self._ha_stop_unsub = None
        self._bus_task = None
        self.baud_rate = baud_rate
        self._auto_reconnect = auto_reconnect
        self._message_delay = message_delay
        self.port = port
        self._attr_dev_type = dev_type
        self._attr_serial_path = serial_path
        self._attr_identifier = basename(normpath(serial_path))
        self.hass: HomeAssistant = hass
        self.dispatcher_disconnect_handle = None
        self.general_settings = general_settings
        self._attr_dev_id = dev_id
        self._attr_base_id = base_id
        self.config_entry_id = config_entry.entry_id

        self._last_message_received_handler = None
        self._connection_state_handler = None
        self._received_message_count_handler = None

        self._attr_model = GATEWAY_DEFAULT_NAME + " - " + self.dev_type.upper()

        if GatewayDeviceType.is_esp2_gateway(self.dev_type):
            self.native_protocol = 'ESP2'
        else:
            self.native_protocol = 'ESP3'
        self._attr_dev_name = config_helpers.get_gateway_name(dev_name, dev_type.value, dev_id, base_id)

        self._bus = None
        # Optional telegram monitor (monitor.py, general_settings: enable_panel).
        self.monitor = None

    def set_connection_state_changed_handler(self, handler):
        self._connection_state_handler = handler
        self._fire_connection_state_changed_event(self._bus.is_active())

    # ------------------------------------------------------------------
    # Thread -> event loop hand-over (safe during shutdown)
    # ------------------------------------------------------------------

    def _loop_available(self) -> bool:
        """True while work may still be handed over to the HA event loop."""
        loop = self._loop
        return not self._stopping and loop is not None and not loop.is_closed()

    def _run_coroutine_in_loop(self, coro) -> None:
        """Schedule `coro` in the HA event loop from any thread.

        During shutdown the loop may already be closed (or close between the
        check and the call). The coroutine is then closed without running so
        no "coroutine was never awaited" warning is produced.
        """
        if not self._loop_available():
            coro.close()
            return
        try:
            future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        except RuntimeError as e:
            coro.close()
            LOGGER.debug("[Gateway] [Id: %s] Event loop not available anymore: %s", self.dev_id, e)
            return
        # Exceptions of the scheduled coroutine (e.g. a telegram the ESP3
        # transport cannot convert) would otherwise vanish silently.
        future.add_done_callback(self._log_future_exception)

    def _log_future_exception(self, future) -> None:
        if future.cancelled():
            return
        exc = future.exception()
        if exc is not None:
            LOGGER.error(
                "[Gateway] [Id: %s] Fehler in Hintergrundaufgabe: %s: %s",
                self.dev_id, type(exc).__name__, exc,
            )

    def _call_soon_in_loop(self, func, *args) -> None:
        """Run `func(*args)` in the HA event loop from any thread (shutdown-safe)."""
        if not self._loop_available():
            return
        try:
            self._loop.call_soon_threadsafe(func, *args)
        except RuntimeError as e:
            LOGGER.debug("[Gateway] [Id: %s] Event loop not available anymore: %s", self.dev_id, e)

    def _fire_connection_state_changed_event(self, status):
        # Called by the library as status handler directly from its thread.
        if self._connection_state_handler:
            self._run_coroutine_in_loop(self._connection_state_handler(status))

    def set_last_message_received_handler(self, handler):
        self._last_message_received_handler = handler

    def _fire_last_message_received_event(self):
        if self._last_message_received_handler:
            self._run_coroutine_in_loop(
                self._last_message_received_handler(datetime.now(UTC).replace(tzinfo=pytz.UTC))
            )

    def set_received_message_count_handler(self, handler):
        self._received_message_count_handler = handler

    def _fire_received_message_count_event(self):
        self._received_message_count += 1
        if self._received_message_count_handler:
            self._run_coroutine_in_loop(
                self._received_message_count_handler(self._received_message_count)
            )

    def process_messages(self, data=None):
        """Received message from bus in HA loop. (Actions needs to run outside bus thread!)"""
        self._fire_received_message_count_event()
        self._fire_last_message_received_event()

    def _init_bus(self):
        self._received_message_count = 0
        self._fire_received_message_count_event()

        if GatewayDeviceType.is_esp2_gateway(self.dev_type):
            self._bus = RS485SerialInterfaceV2(self.serial_path,
                                            baud_rate=self.baud_rate,
                                            callback=self._callback_receive_message_from_serial_bus,
                                            delay_message=self._message_delay,
                                            auto_reconnect=self._auto_reconnect)

        elif GatewayDeviceType.is_lan_gateway(self.dev_type):
            # ESP3 transport of eltakobus 2.x (replaces esp2_gateway_adapter)
            self._bus = ESP3TCPInterface(self.serial_path,
                                         self.port,
                                         callback=self._callback_receive_message_from_serial_bus,
                                         esp2_translation_enabled=True,
                                         auto_reconnect=self._auto_reconnect)
            _limit_esp3_queues(self._bus)
        else:
            # USB300 & co: ESP3 transport of eltakobus 2.x
            self._bus = ESP3SerialInterface(self.serial_path,
                                            callback=self._callback_receive_message_from_serial_bus,
                                            esp2_translation_enabled=True,
                                            auto_reconnect=self._auto_reconnect)
            _limit_esp3_queues(self._bus)

        self._bus.set_status_changed_handler(self._fire_connection_state_changed_event)

    def _register_device(self) -> None:
        device_registry = dr.async_get(self.hass)
        device_entry = device_registry.async_get_or_create(
            config_entry_id=self.config_entry_id,
            identifiers={(DOMAIN, self.serial_path)},
            # connections={(CONF_MAC, config_helpers.format_address(self.base_id))},
            manufacturer=MANUFACTURER,
            name= self.dev_name,
            model=self.model,
        )
        # Stored so dependent entities can reference this gateway as their
        # via_device_id instead of the deprecated via_device=(DOMAIN, identifier).
        self._attr_device_id = device_entry.id


    ### address validation functions
    def validate_sender_id(self, sender_id: AddressExpression, device_name: str = "") -> bool:
        if GatewayDeviceType.is_transceiver(self.dev_type):
            return self.sender_id_validation_by_transmitter(sender_id, device_name)
        elif GatewayDeviceType.is_bus_gateway(self.dev_type):
            return self.sender_id_validation_by_bus_gateway(sender_id, device_name)
        return False

    def sender_id_validation_by_transmitter(self, sender_id: AddressExpression, device_name: str = "") -> bool:
        result = config_helpers.compare_enocean_ids(self.base_id[0], sender_id[0])
        if not result:
            LOGGER.warning(f"{device_name} ({sender_id}): Maybe have wrong sender id configured!")
        return result

    def sender_id_validation_by_bus_gateway(self, sender_id: AddressExpression, device_name: str = "") -> bool:
        return True # because no sender telegram is leaving the bus into wireless, only status update of the actuators and those ids are bease on the baseId.

    def validate_dev_id(self, dev_id: AddressExpression, device_name: str = "") -> bool:
        if GatewayDeviceType.is_transceiver(self.dev_type):
            return self.dev_id_validation_by_transmitter(dev_id, device_name)
        elif GatewayDeviceType.is_bus_gateway(self.dev_type):
            return self.dev_id_validation_by_bus_gateway(dev_id, device_name)
        return False

    def dev_id_validation_by_transmitter(self, dev_id: AddressExpression, device_name: str = "") -> bool:
        if GatewayDeviceType.is_transceiver(self.dev_type):
            return True
        result = 0xFF == dev_id[0][0]
        if not result:
            LOGGER.warning(f"{device_name} ({dev_id}): Maybe have wrong device id configured!")
        return result

    def dev_id_validation_by_bus_gateway(self, dev_id: AddressExpression, device_name: str = "") -> bool:
        result = config_helpers.compare_enocean_ids(b'\x00\x00\x00\x00', dev_id[0], len=2)
        if not result:
            LOGGER.warning(f"{device_name} ({dev_id}): Maybe have wrong device id configured!")
        return result

    ### send and receive funtions for RS485 bus (serial bus)
    ### all events are looped through the HA event bus so that other automations can work with those events. History about events can aslo be created.

    def reconnect(self):
        self._bus.stop()
        self._init_bus()
        self._bus.start()

    async def async_setup(self):
        """Initialized serial bus and register callback function on HA event bus."""
        await self.hass.async_add_executor_job(self._init_bus)
        self._register_device()
        self._stopping = False
        self._bus.start()
        LOGGER.debug("[Gateway] [Id: %d] Was started.", self.dev_id)

        # Stop the reader thread as soon as HA shuts down - before the event
        # loop is closed. Best effort: the guards in the thread callbacks are
        # what actually prevents "Event loop is closed" errors.
        self._ha_stop_unsub = self.hass.bus.async_listen_once(
            EVENT_HOMEASSISTANT_STOP, self._async_on_ha_stop
        )

        # receive messages from HA event bus
        event_id = config_helpers.get_bus_event_type(self.base_id, SIGNAL_SEND_MESSAGE)
        self.dispatcher_disconnect_handle = async_dispatcher_connect(
            self.hass, event_id, self._callback_send_message_to_serial_bus
        )

        # Register home assistant service for sending arbitrary telegrams.
        #
        # The service will be registered for each gateway, as the user
        # might have different gateways that cause the eltako relays
        # only to react on them.
        service_name = f"gateway_{self._attr_dev_id}_send_message"
        self.hass.services.async_register(DOMAIN, service_name, self.async_service_send_message)

    # Command Section
    async def async_service_send_message(self, event, raise_exception=False) -> None:
        """Send an arbitrary message with the provided eep."""
        LOGGER.debug(f"[Service Send Message: {event.service}] Received event data: {event.data}")

        try:
            sender_id_str = event.data.get("id", None)
            sender_id:AddressExpression = AddressExpression.parse(sender_id_str)
        except:
            LOGGER.error(f"[Service Send Message: {event.service}] No valid sender id defined. (Given sender id: {sender_id_str})")
            return

        try:
            sender_eep_str = event.data.get("eep", None)
            sender_eep:EEP = EEP.find(sender_eep_str)
        except:
            LOGGER.error(f"[Service Send Message: {event.service}] No valid sender id defined. (Given sender id: {sender_id_str})")
            return

        # prepare all arguements for eep constructor
        import inspect
        sig = inspect.signature(sender_eep.__init__)
        eep_init_args = [param.name for param in sig.parameters.values() if param.kind == param.POSITIONAL_OR_KEYWORD]
        knargs = {filter_key:event.data[filter_key] for filter_key in eep_init_args if filter_key in event.data and filter_key != 'self'}
        LOGGER.debug(f"[Service Send Message: {event.service}] Provided EEP ({sender_eep.__name__}) args: {knargs})")
        uknargs = {filter_key:0 for filter_key in eep_init_args if filter_key not in event.data and filter_key != 'self'}
        LOGGER.debug(f"[Service Send Message: {event.service}] Missing EEP ({sender_eep.__name__}) args: {uknargs})")
        eep_args = knargs
        eep_args.update(uknargs)

        try:
            # eltakobus 2.x validates value ranges already in the constructor
            # (e.g. 10..50 °C) and raises ValueError instead of sending garbage.
            eep:EEP = sender_eep(**eep_args)
            # create message
            msg = eep.encode_message(sender_id[0])
            if not isinstance(msg, ESP2Message):
                # e.g. D2-01 (VLD) profiles of eltakobus 2.x: cannot be sent
                # through this integration's ESP2 send path.
                raise ValueError(f"EEP {sender_eep_str} wird von send_message nicht unterstützt "
                                 f"({type(msg).__name__} statt ESP2-Telegramm)")
            LOGGER.debug(f"[Service Send Message: {event.service}] Generated message: {msg} Serialized: {msg.serialize().hex()}")
            # send message
            self.send_message(msg)
        except Exception as e:
            LOGGER.error(f"[Service Send Message: {event.service}] Cannot send message.", exc_info=True, stack_info=True)
            if raise_exception:
                raise e

    def send_message(self, msg: ESP2Message):
        """Put message on RS485 bus. First the message is put onto HA event bus so that other automations can react on messages."""
        event_id = config_helpers.get_bus_event_type(self.base_id, SIGNAL_SEND_MESSAGE)
        dispatcher_send(self.hass, event_id, msg)

    @callback
    def _async_on_ha_stop(self, _event: Event) -> None:
        """HA is shutting down: stop handing telegrams to the event loop."""
        # The once-listener removes itself when it fires; calling the unsub
        # afterwards would log an error.
        self._ha_stop_unsub = None
        LOGGER.debug("[Gateway] [Id: %s] Home Assistant is stopping - gateway is unloaded.", self.dev_id)
        self.unload()

    def unload(self):
        """Disconnect callbacks established at init time."""
        self._stopping = True
        if self._ha_stop_unsub is not None:
            try:
                self._ha_stop_unsub()
            except Exception:  # noqa: BLE001 - listener may already be gone
                pass
            self._ha_stop_unsub = None
        if self.dispatcher_disconnect_handle:
            self._bus.stop()
            # bus.join() blockiert den Event-Loop - entfernt!
            LOGGER.debug("[Gateway] [Id: %d] Was stopped.", self.dev_id)
            self.dispatcher_disconnect_handle()
            self.dispatcher_disconnect_handle = None

    def _callback_send_message_to_serial_bus(self, msg):
        try:
            if not self._bus.is_active():
                LOGGER.warning(
                    "[Gateway] [Id: %d] Serial port %s ist nicht verfügbar! Nachricht (%s) wurde nicht gesendet.",
                    self.dev_id, self.serial_path, msg,
                )
                return

            if not isinstance(msg, ESP2Message):
                return

            if self.monitor is not None:
                try:
                    self.monitor.record_sent(self, msg)
                except Exception:  # noqa: BLE001
                    LOGGER.debug("[Gateway] [Id: %d] Monitor failed.", self.dev_id, exc_info=True)

            # serialize().hex() nur berechnen, wenn wirklich geloggt wird
            if LOGGER.isEnabledFor(logging.DEBUG):
                LOGGER.debug(
                    "[Gateway] [Id: %d] Send message: %s - Serialized: %s",
                    self.dev_id, msg, msg.serialize().hex(),
                )

            self._run_coroutine_in_loop(self._bus.send(msg))

        except Exception:
            LOGGER.error(
                "[Gateway] [Id: %d] Fehler beim Senden - Nachricht verworfen.",
                self.dev_id, exc_info=True,
            )

    def _callback_receive_message_from_serial_bus(self, message):
        # Ein einzelnes fehlerhaftes Telegramm darf NIEMALS den Empfangs-Thread beenden.
        try:
            # Monitor first: it also counts the FAM14 polls dropped below.
            # Isolated: a monitor problem must never cost a telegram.
            if self.monitor is not None:
                try:
                    self.monitor.record_received(self, message)
                except Exception:  # noqa: BLE001
                    LOGGER.debug("[Gateway] [Id: %d] Monitor failed.", self.dev_id, exc_info=True)

            if type(message) in [EltakoPoll]:
                return

            # Late telegram during shutdown/unload: nothing may be handed to
            # the event loop anymore.
            if not self._loop_available():
                LOGGER.debug("[Gateway] [Id: %d] Telegram after stop ignored: %s", self.dev_id, message)
                return

            LOGGER.debug("[Gateway] [Id: %d] Received message: %s", self.dev_id, message)
            # process_messages ruft hass.create_task auf - muss im Event-Loop laufen!
            self._call_soon_in_loop(self.process_messages)

            if not isinstance(message, ESP2Message):
                return

            # Nur adressbehaftete Telegramme adress-spezifisch dispatchen.
            # Basis-ESP2Message (ACK/Response/Base-ID) hat kein .address -> überspringen.
            address = getattr(message, "address", None)
            # Eltako bus control telegrams (discovery reply, memory response,
            # ...) carry a bus position (int) instead of a 4-byte address.
            if not isinstance(address, (bytes, bytearray)) or len(address) != 4:
                return

            addr_str = b2s(address)
            event_id = config_helpers.get_bus_event_type(self.base_id, SIGNAL_RECEIVE_MESSAGE) + f".{addr_str}"
            dispatcher_send(self.hass, event_id, message)

        except RuntimeError as e:
            # The loop closed between the check above and the hand-over
            # (dispatcher_send uses call_soon_threadsafe internally).
            if self._loop_available():
                LOGGER.error(
                    "[Gateway] [Id: %d] Fehler bei empfangenem Telegramm - verworfen, Thread bleibt aktiv.",
                    self.dev_id, exc_info=True,
                )
            else:
                LOGGER.debug("[Gateway] [Id: %d] Telegram during shutdown dropped: %s", self.dev_id, e)

        except Exception:
            LOGGER.error(
                "[Gateway] [Id: %d] Fehler bei empfangenem Telegramm - verworfen, Thread bleibt aktiv.",
                self.dev_id, exc_info=True,
            )

    @property
    def unique_id(self) -> str:
        """Return the unique id of the gateway."""
        return self.serial_path

    @property
    def device_id(self) -> str | None:
        """Return the device registry id of this gateway's own device entry.

        Dependent entities (see EltakoEntity.device_info in device.py) pass this
        as `via_device_id` instead of the deprecated `via_device=(DOMAIN, identifier)`
        DeviceInfo field. Returns None until async_setup() -> _register_device()
        has run.
        """
        return getattr(self, "_attr_device_id", None)

    @property
    def serial_path(self) -> str:
        """Return the serial path of the gateway."""
        return self._attr_serial_path


    @property
    def dev_name(self) -> str:
        """Return the device name of the gateway."""
        return self._attr_dev_name


    @property
    def dev_id(self) -> int:
        """Return the device id of the gateway."""
        return self._attr_dev_id

    @property
    def dev_type(self) -> GatewayDeviceType:
        """Return the device type of the gateway."""
        return self._attr_dev_type


    @property
    def base_id(self) -> AddressExpression:
        """Return the base id of the gateway."""
        return self._attr_base_id


    @property
    def model(self) -> str:
        """Return the model of the gateway."""
        return self._attr_model


    @property
    def identifier(self) -> str:
        """Return the identifier of the gateway."""
        return self._attr_identifier

    @property
    def message_delay(self) -> str:
        """Return the message delay of single telegrams to be sent."""
        return str(self._message_delay)

    @property
    def is_auto_reconnect_enabled(self) -> str:
        """Return if auto connected is enabled."""
        return str(self._auto_reconnect)


def detect() -> list[str]:
    """Return a list of candidate paths for USB Eltako gateways.

    This method is currently a bit simplistic, it may need to be
    improved to support more configurations and OS.
    """
    globs_to_test = ["/dev/serial/by-id/*", "/dev/serial/by-path/*"]
    found_paths = []
    for current_glob in globs_to_test:
        found_paths.extend(glob.glob(current_glob))

    return found_paths


def validate_path(path: str, baud_rate: int):
    """Return True if the provided path points to a valid serial port, False otherwise."""
    try:
        serial.serial_for_url(path, baud_rate, timeout=0.1)
        return True
    except serial.SerialException as exception:
        LOGGER.warning("Gateway path %s is invalid: %s", path, str(exception))
        return False
