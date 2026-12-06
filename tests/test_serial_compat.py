"""v2: integration works without pyserial-asyncio (deprecated in HA, breaks 2027.2)."""
import subprocess
import sys
import textwrap
import unittest
from unittest import mock

from custom_components.eltako import serial_compat


class TestSerialCompat(unittest.TestCase):

    def test_real_module_untouched_when_installed(self):
        real = mock.Mock()
        with mock.patch.dict(sys.modules, {"serial_asyncio": real}):
            self.assertFalse(serial_compat.ensure_serial_asyncio_importable())
            self.assertIs(sys.modules["serial_asyncio"], real)

    def test_stub_registered_when_missing(self):
        with mock.patch.dict(sys.modules, {}, clear=False):
            sys.modules.pop("serial_asyncio", None)
            with mock.patch("importlib.util.find_spec", return_value=None):
                self.assertTrue(serial_compat.ensure_serial_asyncio_importable())
            stub = sys.modules["serial_asyncio"]
            self.assertTrue(getattr(stub, serial_compat.STUB_MARKER))

    def test_eltakobus_serial_importable_without_pyserial_asyncio(self):
        """Fresh interpreter in which serial_asyncio cannot be imported."""
        code = textwrap.dedent("""
            import sys, importlib.abc
            class Block(importlib.abc.MetaPathFinder):
                def find_spec(self, name, path, target=None):
                    if name == "serial_asyncio":
                        raise ImportError("blocked for test")
                    return None
            sys.meta_path.insert(0, Block())
            sys.path.insert(0, ".")
            from custom_components.eltako.serial_compat import ensure_serial_asyncio_importable
            assert ensure_serial_asyncio_importable() is True
            from eltakobus.serial import RS485SerialInterfaceV2
            from eltakobus.esp3_serial import ESP3SerialInterface
            print("OK")
        """)
        res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
        self.assertIn("OK", res.stdout, res.stderr)


if __name__ == '__main__':
    unittest.main()
