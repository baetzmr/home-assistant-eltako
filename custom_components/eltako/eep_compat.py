"""v1-compatible EEP profiles for eltakobus 2.x.

eltakobus 2.x changed A5-10-06 (heating/cooling controller) on the wire and
in its API:

* ``Heater_Mode`` was renamed to ``HeaterMode`` with different values,
* the 4th constructor argument ``stand_by`` became ``priority``,
* encoding: DB3 0x70/0x30/0x50/0x10 instead of 0/12/25, DB0 priority code
  instead of 0x0F/0x0E, status 0x80 instead of 0x00.

Up to v1.6.3 this fork sent the telegrams of eltakobus 0.0.61 and they work
with the installed heating actuators. To keep the telegrams byte-identical,
the 0.0.61 implementation is reproduced here. Defining a class named
``A5_10_06`` registers it in eltakobus' EEP registry and replaces the library
profile, so ``EEP.find("A5-10-06")`` returns this class (same mechanism as
``eep_smoke.py`` for F6-05-02).

This module must be imported before any configuration is parsed.
"""
from __future__ import annotations

from enum import Enum

from eltakobus.eep import EEP
from eltakobus.error import WrongOrgError
from eltakobus.message import Regular4BSMessage


class _HeatingCoolingV1(EEP):
    """A5-10-06 exactly as in eltakobus 0.0.61."""

    min_temp: float = 0
    max_temp: float = 40
    usr: float = 255.0  # unscaled range

    class Heater_Mode(Enum):
        NORMAL = 0
        STAND_BY_2_DEGREES = 1
        NIGHT_SET_BACK_4_DEGREES = 2
        OFF = 3

    @classmethod
    def decode_message(cls, msg):
        if msg.org == 0x07:
            night_setback = msg.data[3] % 2 == 0
            # reversed range (from 40° to 0°)
            current_temp = ((cls.usr - msg.data[2]) / cls.usr) * cls.max_temp
            target_temp = (msg.data[1] / cls.usr) * cls.max_temp

            mode = cls.Heater_Mode.NORMAL
            d3 = msg.data[0]
            if d3 == 25:
                mode = cls.Heater_Mode.NIGHT_SET_BACK_4_DEGREES
            elif d3 == 12:
                mode = cls.Heater_Mode.STAND_BY_2_DEGREES
            elif d3 == 0 and target_temp == 0:
                mode = cls.Heater_Mode.OFF

            return cls(mode, target_temp, current_temp, night_setback)
        raise WrongOrgError

    def encode_message(self, address):
        data = bytearray([0, 0, 0, 0])

        data[3] = 15
        if self.stand_by:
            data[3] = 14

        # reversed range (from 40° to 0°)
        data[2] = int((self.max_temp - self.current_temperature) / self.max_temp * self.usr)
        data[1] = int(self.target_temperature / self.max_temp * self.usr)

        data[0] = 0
        if self.mode == _HeatingCoolingV1.Heater_Mode.NIGHT_SET_BACK_4_DEGREES:
            data[0] = 25
        elif self.mode == _HeatingCoolingV1.Heater_Mode.STAND_BY_2_DEGREES:
            data[0] = 12
        elif self.mode == _HeatingCoolingV1.Heater_Mode.OFF:
            data[1] = 0

        return Regular4BSMessage(address, 0x00, data, True)

    @property
    def mode(self):
        return self._mode

    @property
    def target_temperature(self):
        return self._target_temp

    @property
    def current_temperature(self):
        return self._current_temp

    @property
    def stand_by(self):
        return self._stand_by

    def __init__(self, mode: Heater_Mode, target_temp: float, current_temp: float, stand_by: bool):
        self._mode = mode
        self._target_temp = target_temp
        self._current_temp = current_temp
        self._stand_by = stand_by

    def __repr__(self) -> str:
        # eltakobus 2.0.6 enum __repr__ raised UnboundLocalError (fixed in 2.0.7); keep our
        # own representation simple and safe for logging.
        return (f"A5_10_06(mode={self._mode.name}, target={self._target_temp:.1f}, "
                f"current={self._current_temp:.1f}, stand_by={self._stand_by})")


class A5_10_06(_HeatingCoolingV1):
    """Heating and Cooling (v1-compatible, overrides the eltakobus 2.x profile)."""


# F6-05-02 (smoke detector): keep the fork's own v1 profile as well. It is
# defined in eep_smoke.py and - imported after eltakobus.eep - also replaces
# the F6-05-02 profile that eltakobus 2.x ships.
from .eep_smoke import F6_05_02  # noqa: E402

__all__ = ["A5_10_06", "F6_05_02"]
