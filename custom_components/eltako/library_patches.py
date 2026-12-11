"""Runtime fixes for the libraries this integration depends on.

Up to v1.6.4 these fixes were applied by ``scripts/patch_libraries.sh``, which
edits files in site-packages. Home Assistant reinstalls the libraries on every
Core update, so the edits were lost, and when the script ran after the
integration had been imported, the old code stayed in memory until the next
restart (USB300 reader thread died with ``AttributeError: 'RadioPacket' object
has no attribute 'response'`` although the file on disk was already patched).

The fixes are applied here at import time instead, without touching any file.
They are idempotent and do not get in the way of the script: a file that is
already patched simply makes the corresponding fix a no-op.

Fix 1  eltakobus      busy loop: ``time.sleep(.00001)`` -> 10 ms
Fix 2  esp2_gateway_adapter (v1.6.x only)
                      an ESP3 packet that cannot be converted no longer kills
                      the USB300 / LAN reader thread
Fix 3  enocean (v1.6.x only)
                      ``XMLParsedAsHTMLWarning`` suppressed (cosmetic)
Fix 4  eltakobus      RS485 ``write_timeout`` 0.1 s -> 0.5 s
"""
from __future__ import annotations

import importlib
import importlib.util
import logging
import numbers
import types
import warnings

LOGGER = logging.getLogger("eltako")

PATCH_MARKER = "__eltako_library_patch__"

# Fix 1: the reader loop of eltakobus sleeps 10 µs per iteration. Only sleeps
# below this threshold are stretched; message delays (>= 1 ms) stay untouched.
BUSY_LOOP_THRESHOLD = 0.0001
BUSY_LOOP_SLEEP = 0.01

# Fix 4
WRITE_TIMEOUT_LIBRARY = 0.1
WRITE_TIMEOUT_PATCHED = 0.5


class _ModuleProxy(types.ModuleType):
    """Stands in for a module inside one library module only.

    Everything not overridden is forwarded to the real module, so e.g.
    ``serial.SerialException`` or ``time.time()`` keep working unchanged.
    """

    def __init__(self, real: types.ModuleType) -> None:
        super().__init__(real.__name__, real.__doc__)
        self._real = real
        setattr(self, PATCH_MARKER, True)

    def __getattr__(self, name: str):
        return getattr(self._real, name)


class _BusyLoopTime(_ModuleProxy):
    """``time`` for eltakobus.serial with a sane minimum loop sleep."""

    def sleep(self, seconds) -> None:
        if isinstance(seconds, numbers.Real) and 0 < seconds < BUSY_LOOP_THRESHOLD:
            seconds = BUSY_LOOP_SLEEP
        self._real.sleep(seconds)


class _SerialWithWriteTimeout(_ModuleProxy):
    """``serial`` for eltakobus.serial with a longer write timeout."""

    def serial_for_url(self, *args, **kwargs):
        if kwargs.get("write_timeout") == WRITE_TIMEOUT_LIBRARY:
            kwargs["write_timeout"] = WRITE_TIMEOUT_PATCHED
        return self._real.serial_for_url(*args, **kwargs)


def _is_patched(obj) -> bool:
    return getattr(obj, PATCH_MARKER, False)


def patch_eltakobus_serial() -> bool:
    """Fix 1 + Fix 4 (RS485 gateways: FAM14, FGW14-USB, FAM-USB)."""
    try:
        module = importlib.import_module("eltakobus.serial")
    except ImportError:
        LOGGER.warning("[Library patches] eltakobus.serial not importable - Fix 1/4 skipped")
        return False

    changed = False
    if not _is_patched(module.time):
        module.time = _BusyLoopTime(module.time)
        changed = True
    if not _is_patched(module.serial):
        module.serial = _SerialWithWriteTimeout(module.serial)
        changed = True
    return changed


def patch_esp2_gateway_adapter() -> bool:
    """Fix 2 (USB300 / LAN gateway with esp2_gateway_adapter, v1.6.x only).

    ``convert_esp3_to_esp2_message`` reads ``packet.response`` for every
    packet that is not RPS/1BS/4BS. Radio packets (e.g. VLD, UTE teach-in)
    have no such attribute, the AttributeError ends the reader thread and the
    gateway receives nothing until Home Assistant is restarted.

    Two layers:
    * the converter returns ``None`` for packets it cannot handle (same result
      as the old ``hasattr`` patch: logged and dropped),
    * the callback wrapper of the reader thread never lets an exception of a
      single packet escape (e.g. an empty RESPONSE: ``msg.data[0]``).
    """
    if importlib.util.find_spec("esp2_gateway_adapter") is None:
        return False  # v2.x: ESP3 transport of eltakobus is used instead
    try:
        module = importlib.import_module("esp2_gateway_adapter.esp3_serial_com")
    except ImportError as err:
        LOGGER.warning("[Library patches] esp2_gateway_adapter not importable (%s) - Fix 2 skipped", err)
        return False

    cls = module.ESP3SerialCommunicator
    changed = False

    convert = cls.__dict__.get("convert_esp3_to_esp2_message")
    if isinstance(convert, classmethod) and not _is_patched(convert.__func__):
        original_convert = convert.__func__

        def convert_esp3_to_esp2_message(klass, packet):
            try:
                return original_convert(klass, packet)
            except (AttributeError, IndexError, TypeError, ValueError) as err:
                LOGGER.debug("[Library patches] ESP3 packet not convertible (%s): %s", err, packet)
                return None

        setattr(convert_esp3_to_esp2_message, PATCH_MARKER, True)
        cls.convert_esp3_to_esp2_message = classmethod(convert_esp3_to_esp2_message)
        changed = True

    wrapper_name = "_ESP3SerialCommunicator__callback_wrapper"
    original_wrapper = cls.__dict__.get(wrapper_name)
    if callable(original_wrapper) and not _is_patched(original_wrapper):
        reported: set[type] = set()

        def callback_wrapper(self, msg):
            try:
                original_wrapper(self, msg)
            except Exception as err:  # noqa: BLE001 - keep the reader thread alive
                # First occurrence per exception type as warning, then debug,
                # so a recurring packet type cannot flood the log.
                level = logging.DEBUG if type(err) in reported else logging.WARNING
                reported.add(type(err))
                LOGGER.log(level, "[Library patches] ESP3 packet dropped, reader thread kept alive (%s: %s): %s",
                           type(err).__name__, err, msg, exc_info=level == logging.DEBUG)

        setattr(callback_wrapper, PATCH_MARKER, True)
        setattr(cls, wrapper_name, callback_wrapper)
        changed = True

    return changed


def suppress_enocean_xml_warning() -> bool:
    """Fix 3 (cosmetic, v1.6.x only)."""
    if importlib.util.find_spec("enocean") is None:
        return False
    try:
        from bs4 import XMLParsedAsHTMLWarning  # noqa: PLC0415
    except ImportError:
        return False
    warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
    return True


_applied = False


def apply_library_patches() -> None:
    """Apply all fixes once. Must run before the gateways are started."""
    global _applied  # noqa: PLW0603
    if _applied:
        return
    _applied = True

    results = {}
    for name, func in (
        ("eltakobus", patch_eltakobus_serial),
        ("esp2_gateway_adapter", patch_esp2_gateway_adapter),
        ("enocean", suppress_enocean_xml_warning),
    ):
        try:
            results[name] = func()
        except Exception:  # noqa: BLE001 - a failed fix must not block the integration
            LOGGER.exception("[Library patches] %s: fix could not be applied", name)
            results[name] = False

    LOGGER.debug("[Library patches] applied: %s",
                 ", ".join(n for n, ok in results.items() if ok) or "none")
