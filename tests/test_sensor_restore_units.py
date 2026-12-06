"""Restoring sensor values after a restart must not convert units twice."""
import unittest
from types import SimpleNamespace
from unittest import mock

from homeassistant.util.unit_system import METRIC_SYSTEM

from homeassistant.core import State
from homeassistant.helpers.entity import Entity
from homeassistant.const import Platform

from tests.mocks import *
from custom_components.eltako.sensor import *
from eltakobus.eep import EEP
from eltakobus.util import AddressExpression

Entity.schedule_update_ha_state = mock.Mock(return_value=None)


def weather(description):
    s = EltakoWeatherStation(Platform.SENSOR, GatewayMock(), AddressExpression.parse("05-1D-FF-AF"),
                             "FWS61", EEP.find("A5-13-01"), description)
    s.hass.config = SimpleNamespace(units=METRIC_SYSTEM)   # metric HA, like the user's
    return s


class TestRestoreUnits(unittest.TestCase):

    def test_wind_speed_restored_from_kmh_to_ms(self):
        s = weather(SENSOR_DESC_WEATHER_STATION_WIND_SPEED)
        # HA shows wind speed in km/h (metric), native unit is m/s
        s.load_value_initially(State(s.entity_id, "31.6235294117647",
                                     {"state_class": "measurement", "unit_of_measurement": "km/h"}))
        self.assertAlmostEqual(s.native_value, 31.6235294117647 / 3.6, places=6)

    def test_same_unit_unchanged(self):
        s = weather(SENSOR_DESC_WEATHER_STATION_TEMPERATURE)
        s.load_value_initially(State(s.entity_id, "20.2",
                                     {"state_class": "measurement", "unit_of_measurement": "°C"}))
        self.assertEqual(s.native_value, 20.2)

    def test_temperature_in_fahrenheit_converted_back(self):
        s = weather(SENSOR_DESC_WEATHER_STATION_TEMPERATURE)
        s.load_value_initially(State(s.entity_id, "68.0",
                                     {"state_class": "measurement", "unit_of_measurement": "°F"}))
        self.assertAlmostEqual(s.native_value, 20.0, places=6)

    def test_unknown_unit_dropped(self):
        s = weather(SENSOR_DESC_WEATHER_STATION_WIND_SPEED)
        s.load_value_initially(State(s.entity_id, "5.0",
                                     {"state_class": "measurement", "unit_of_measurement": "furlong/fortnight"}))
        self.assertIsNone(s.native_value)

    def test_no_unit_attribute_kept(self):
        s = weather(SENSOR_DESC_WEATHER_STATION_WIND_SPEED)
        s.load_value_initially(State(s.entity_id, "5.0", {"state_class": "measurement"}))
        self.assertEqual(s.native_value, 5.0)


if __name__ == '__main__':
    unittest.main()
