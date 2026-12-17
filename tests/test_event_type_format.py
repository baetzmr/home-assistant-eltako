"""v2: Event-IDs muessen zu v1 kompatibel bleiben (Base-ID klein geschrieben)."""
import unittest

from eltakobus.util import AddressExpression

from custom_components.eltako.config_helpers import get_bus_event_type
from custom_components.eltako.const import EVENT_BUTTON_PRESSED, EVENT_CONTACT_CLOSED


class TestEventTypeFormat(unittest.TestCase):

    def test_base_id_is_lowercase_like_v1(self):
        base_id = AddressExpression.parse("FF-B0-E9-00")
        sid = AddressExpression.parse("05-1C-55-14")
        self.assertEqual(
            get_bus_event_type(base_id, EVENT_CONTACT_CLOSED, sid),
            "eltako.gw_ff-b0-e9-00.contact_closed.sid_05-1C-55-14",
        )

    def test_gateway_number_unchanged(self):
        sid = AddressExpression.parse("00-33-BC-E6")
        self.assertEqual(
            get_bus_event_type(1, EVENT_BUTTON_PRESSED, sid, "LB"),
            "eltako.gw_1.btn_pressed.sid_00-33-BC-E6.d_LB",
        )
