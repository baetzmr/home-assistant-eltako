"""Make eltakobus importable without pyserial-asyncio.

Home Assistant 2026.12 reports ``pyserial-asyncio`` as deprecated and states
that it "will stop working in Home Assistant 2027.2" (to be replaced by
serialx). eltakobus 2.x (up to 2.0.9) imports ``serial_asyncio`` at module level in
``eltakobus/serial.py`` but only uses it in the asyncio-based
``RS485SerialInterface`` - this integration uses the thread-based
``RS485SerialInterfaceV2`` (pyserial) and the ESP3 transports (pyserial /
sockets) only.

So the integration does not require pyserial-asyncio. If it is not installed,
a minimal placeholder module is registered so the import succeeds. If the
package IS installed (e.g. pulled in by another integration), the real module
is used and nothing changes.
"""
from __future__ import annotations

import importlib.util
import sys
import types

STUB_MARKER = "__eltako_serial_asyncio_stub__"


def ensure_serial_asyncio_importable() -> bool:
    """Register a placeholder ``serial_asyncio`` if the package is missing.

    Returns True if the placeholder was installed.
    """
    if "serial_asyncio" in sys.modules:
        return getattr(sys.modules["serial_asyncio"], STUB_MARKER, False)
    try:
        if importlib.util.find_spec("serial_asyncio") is not None:
            return False
    except (ImportError, ValueError):
        pass  # broken/blocked installation: behave as if not installed

    stub = types.ModuleType("serial_asyncio")
    setattr(stub, STUB_MARKER, True)

    async def create_serial_connection(*_args, **_kwargs):
        raise RuntimeError(
            "pyserial-asyncio is not installed. The asyncio RS485 interface of "
            "eltakobus is not used by the Eltako integration (it uses "
            "RS485SerialInterfaceV2)."
        )

    stub.create_serial_connection = create_serial_connection
    sys.modules["serial_asyncio"] = stub
    return True
