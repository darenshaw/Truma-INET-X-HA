"""What a bus parameter looks like in Home Assistant.

One table, keyed by the parameter's own name on the wire::

    (topic, parameter) -> the rows it is presented as

A row is presentation and nothing else: which platform, which device class,
which unit, how to scale the wire value, which translation key names it. The
*device* it belongs to is not in here, because that is a property of the bus,
not of the parameter -- a Combi and a roof air conditioner both publish
``AirCirculation.FanLevel`` and each gets its own fan from this one row.

Three things follow from the table being a table:

* **Unmapped parameters are skipped.** Serial numbers, vendor blobs and the
  hundred-odd housekeeping parameters a panel publishes need no special case;
  they simply have no row. (What an owner can still see of them, as a raw
  sensor that is off until enabled, is ``presented_raw`` below.)
* **New hardware is new rows.** It used to cost a typed state field, an entry
  in a topic map, a ``value_fn`` lambda and a row in an optional-sensor tuple,
  in four files.
* **The panel's own description refines a row, it never creates one.** 33
  topics with many parameters each would generate hundreds of nameless
  entities, and the panel's enum names arrive in its display language and
  differ per vehicle (#12), so they cannot be option strings either. What the
  description *is* good for is bounds, which values exist, and whether a
  parameter may be written at all -- see ``Device.bounds`` /
  ``allowed_values`` / ``writable``.

Qualifiers decorate a row rather than multiplying it. Two gas bottles are two
devices publishing one row, told apart by the device they hang off -- see
``TrumaCoordinator.device_info``, which names a device by its class instance.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.components.number import NumberDeviceClass
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.components.switch import SwitchDeviceClass
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    Platform,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfMass,
    UnitOfTemperature,
    UnitOfTime,
)

from .bus import ActiveState, Bus, Device

# Wire scale for a temperature: the protocol carries tenths of a degree.
TENTHS = 0.1
# What the panel publishes for a temperature input with no sensor on it.
_NO_TEMP_SENSOR = -299

# Display precision for a duration the wire carries as whole seconds.
#
# Stated rather than left to Home Assistant, which infers a precision from the
# device class when a sensor offers none and lands on two decimals for a
# duration in seconds -- so a panel that had been untouched for 2850 seconds
# read "2850.00", which is two digits of resolution the parameter does not
# have. It has rather less than one: measured on the van, the idle counter
# moves in steps of ten seconds, so the honest precision is -1. Home Assistant
# does not take one -- it clamps its own inferred precisions at 0 (see
# ``_calculate_precision_from_ratio``) -- and 0 shows every one of these
# parameters exactly as the device sent it, which is the point.
_WHOLE_SECONDS = 0


@dataclass(frozen=True, kw_only=True)
class Row:
    """How one parameter is presented on one platform."""

    platform: Platform
    # Names the entity (strings.json) and its icon (icons.json). Presentation
    # only: an entity's identity is its device, topic, parameter and platform
    # -- see TrumaParamEntity -- so a name that turns out to be wrong costs
    # the name to change and nothing else. This used to be half the unique_id,
    # which made every wrong name permanent, and "Flame" on an appliance
    # heating with its electric element is what that cost (#27).
    translation_key: str

    device_class: object | None = None
    state_class: object | None = None
    unit: str | None = None
    # Multiplier from the wire value to the native one. None means the wire
    # value is already what the unit says (a percentage, a level, a count).
    scale: float | None = None
    precision: int | None = None
    entity_category: EntityCategory | None = None
    enabled_default: bool = True

    # Whether the parameter arriving is enough on its own. Normally it is --
    # see ``async_add_rows``. A panel is the exception: it publishes all six
    # of its timer slots whether or not anything is in them, and says which
    # are filled in the `avail` flag of each one. A row that opts in here is
    # created only once its device stops saying the parameter is unavailable,
    # which for the timers means a slot appears when a timer is put in it.
    requires_avail: bool = False
    # With ``requires_avail``: hold to it even when the "detected hardware only"
    # option is off. An empty timer slot is worth showing there, because it is a
    # slot; a sensor socket with nothing plugged in is only ever "unknown".
    never_unfitted: bool = False

    # The values a translated name interpolates, given the parameter's own
    # name. For a row that a device publishes several numbered copies of: one
    # row, one translation key, one name per copy ("Timer 3"), and the number
    # comes from the wire name rather than from six near-identical rows.
    placeholders: Callable[[str], dict[str, str]] | None = None

    # select: the label shown for each value. Ours, never the panel's -- its
    # names arrive in its display language, and an option string an automation
    # matches on must not change with the panel's language (#12). Which of
    # them to offer is still the panel's call.
    labels: dict[int, str] | None = None
    # select: the parameter in the same topic that switches the whole function
    # off, so the select can carry an "off" the panel also offers.
    off_param: str | None = None

    # binary_sensor: the values that read as on. None means "anything
    # non-zero", which is right for a plain flag and wrong for the tri-state
    # Active family.
    on_values: tuple[int, ...] | None = None

    # number: the step, and the range to use while the owning device has
    # described none of its own.
    step: float = 1
    fallback_bounds: tuple[int, int] | None = None
    # number: a range to clip the device's own description into. The device is
    # the authority on what it accepts and that does not change here -- but a
    # panel that describes its display timeout as 0 to 4294967295 seconds is
    # stating the width of the field, not offering a control, and a slider
    # 136 years long is no control either.
    bounds_limit: tuple[int, int] | None = None

    # The attributes a row publishes beside its state, built from the raw wire
    # value. For a parameter whose value is a structure the row reduces to one
    # number: the number is the state, and what the structure also said is not
    # worth a second entity.
    attrs: Callable[[Any], dict] | None = None

    # Turns a structured wire value into the single one the row presents,
    # applied before `scale`. Nearly every parameter carries a scalar and
    # leaves this None; a handful carry a list, and a sensor handed one
    # raises inside Home Assistant on every coordinator update rather than
    # once -- measured, with BleDeviceManagement.NrFreeSlots.
    reduce: Callable[[Any], Any] | None = None

    # For a parameter two makes of appliance publish under one name and mean
    # differently by: whether this device is one this row is for. Anything
    # but True leaves the row unbuilt for now, and it is asked again at the
    # next update.
    when: Callable[[Device], bool] | None = None


def _supplier(device: Device) -> str | None:
    """Who made the device, as it says itself in ``Identify.Supplier``."""
    value = device.get("Identify", "Supplier")
    return value if isinstance(value, str) and value else None


def _is_alde(device: Device) -> bool:
    """Whether the device has said it is an Alde.

    An Alde Compact sits behind an iNet X panel on the same topics a Combi
    uses -- measured on a Compact 3020 HE at 0x0404, ``Identify.Supplier``
    "Alde" -- and means some of them differently: its electric element has
    three steps of 1 kW, and its hot water is switched rather than stepped.
    """
    return _supplier(device) == "Alde"


def _not_alde(device: Device) -> bool:
    """Everything that has not said it is an Alde, as before Alde rows existed.

    A device that names no supplier keeps the rows it always had, once
    discovery is over and it is clear none is coming. Until then a row gated
    on the make waits for ``Identify.Supplier`` (see ``async_add_rows``),
    because a device's name and its supplier can arrive in separate frames.
    """
    return not _is_alde(device)


def _fitted_temperature(value: Any) -> int | None:
    """A sensor reading, or None for what the panel sends with none fitted."""
    if not isinstance(value, int) or value == _NO_TEMP_SENSOR:
        return None
    return value


def _free_slots(value: object) -> int | None:
    """Total free bond slots, out of the panel's own breakdown by device kind.

    Measured on the van, the parameter is not the count its name suggests::

        [{"type": 12, "nrOfSlots": 1}, {"type": 9, "nrOfSlots": 2}]

    -- a count per kind of device, and nothing the panel publishes says which
    kind is which, so the kinds are not named here and the entity is their
    sum: the number that answers whether the next bond will be refused. The
    list itself arrives in a diagnostics download unchanged, which is where
    the breakdown belongs until something explains the types.
    """
    if not isinstance(value, list):
        return None
    total = 0
    for entry in value:
        count = entry.get("nrOfSlots") if isinstance(entry, dict) else None
        if not isinstance(count, int):
            return None
        total += count
    return total


def _has_error(value: object) -> int | None:
    """Whether anything is in the appliance's error list.

    ``ErrorReset.ErrCode`` is the codes currently raised: an empty list on a
    healthy appliance, measured on a Combi 4 (#22). That is all this reads out
    of it. What a code means is not known here, and a number nobody can look
    up is worse than a flag that says to go and read the panel -- the codes
    themselves are in a diagnostics download, unchanged.
    """
    if not isinstance(value, list):
        return None
    return 1 if value else 0


def _first_error(value: object) -> dict | None:
    """The first entry of an error list, or None if there is not one."""
    if isinstance(value, list) and value and isinstance(value[0], dict):
        return value[0]
    return None


def _error_code(value: object) -> int | None:
    """The code of the fault an appliance is currently raising.

    Measured on the van with the window above the heater open, which is a
    fault it raises at once::

        [{"sev": 1, "code": 412, "resettable": 0}]

    The first entry, not a joined string: the state is what somebody looks up
    in the manual, and the rest of the list is beside it in the attributes. A
    healthy appliance reports an empty list and this reads unknown -- there is
    no code, and 0 would be a code nobody can look up.
    """
    first = _first_error(value)
    code = first.get("code") if first else None
    return code if isinstance(code, int) else None


def _error_attrs(value: object) -> dict:
    """Every fault the appliance is raising, and what it says about the first.

    An appliance can raise more than one at a time, and the state can only be
    one of them, so the whole list is here -- always, and always in the same
    shape. An earlier version carried it only when there was more than one
    fault, which made an automation reading these attributes handle two
    shapes and see neither on a healthy appliance.

    ``severity`` and ``resettable`` describe the fault in the state, which is
    the first one the appliance listed. Not the most severe: nothing measured
    says which way ``sev`` runs, and ordering the list by a guess would put a
    code in the state that the appliance did not put first. ``resettable`` is
    per fault, which is why the reset button reads the list rather than this
    (see button.py) -- one of several faults can be clearable while the one in
    the state is not.
    """
    if not isinstance(value, list):
        return {}
    attrs: dict = {"count": len(value), "errors": value}
    first = _first_error(value)
    if first is None:
        return attrs
    if isinstance(first.get("sev"), int):
        attrs["severity"] = first["sev"]
    if first.get("resettable") is not None:
        attrs["resettable"] = bool(first["resettable"])
    return attrs


def _raw(value: object) -> dict:
    """The wire value itself, beside a state that names it."""
    return {"raw": value}


def _epoch(value: object) -> datetime | None:
    """A wire epoch as an aware datetime, or None if it is not a time.

    The parameters that carry one describe themselves as 0 to 4294967295,
    which is the width of the field rather than a range: 0 is a panel that
    has never been told the time, not midnight in 1970, and either end of
    that field would be graphed as a real reading. So anything before 2001 is
    read as "no time", and the rest is UTC -- measured on the van, where
    SystemTime 1789574460 stood against a panel displaying 18:01 in Prague.
    """
    if not isinstance(value, int) or isinstance(value, bool):
        return None
    if value < 1_000_000_000:
        return None
    return datetime.fromtimestamp(value, UTC)


# The panel's timers. Measured on the van, where one is configured::
#
#     TimerConfig.Timer1      {"id": 1, "name": "23 °C", "symbol": 1,
#                              "start": "06:30", "end": "",
#                              "wd": [1, 1, 1, 1, 1, 1, 1]}   type 206 perm 0
#     TimerConfig.Timer1State 1                               type 119
#     TimerConfig.Timer2..6   the same shape, all zeros, avail 0
#
# So: six fixed slots, each a structure the panel fills in and a flag saying
# whether that slot is armed. The flag carries no ``perm`` and is therefore
# writable (see ``Device.writable``), which is what the switch writes. The
# structure carries ``perm`` 0 -- the panel describes the timer itself as
# read-only -- so a timer is set up on the panel and switched on or off here.
TIMER_SLOTS = range(1, 7)

# ``wd`` lists the days Monday first. Not measured here -- the van's one timer
# runs every day -- but it is how Moormerlander's ESPHome build of the same
# panel reads it, which was checked against panels showing weekday timers.
_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _timer_fields(value: object) -> dict | None:
    """A filled timer slot's structure, or None for an empty or odd one.

    An empty slot is not blank but a structure of zeros named "DefaultTimer"
    (see test_timer_entities.py), so that is what is checked for.
    """
    if not isinstance(value, dict):
        return None
    if not value.get("id") and value.get("name") in (None, "", "DefaultTimer"):
        return None
    return value


def _timer_days(wd: object) -> str | None:
    """``[1, 1, 1, 1, 1, 0, 0]`` as "Mon Tue Wed Thu Fri", or "daily"."""
    if not isinstance(wd, list):
        return None
    days = [
        _WEEKDAYS[i] for i, on in enumerate(wd[:7]) if isinstance(on, int) and on
    ]
    if len(days) == 7:
        return "daily"
    return " ".join(days) if days else "no days"


def _timer_schedule(value: object) -> str | None:
    """A timer slot in one line, the way the panel shows it.

    The van's timer reads "23 °C: 06:30, daily". The panel leaves ``end``
    empty for a timer that only starts something, so an end is shown only
    when there is one.
    """
    timer = _timer_fields(value)
    if timer is None:
        return None
    start = timer.get("start") or "?"
    end = timer.get("end") or ""
    when = f"{start}-{end}" if end else start
    name = timer.get("name")
    text = f"{name}: {when}" if isinstance(name, str) and name else when
    days = _timer_days(timer.get("wd"))
    if days:
        text = f"{text}, {days}"
    # A sensor state is capped at 255 characters; a panel name is far shorter.
    return text[:255]


def _timer_attrs(value: object) -> dict:
    """The slot's parts, for an automation that wants the start time alone."""
    timer = _timer_fields(value)
    if timer is None:
        return {}
    return {
        "timer_name": timer.get("name"),
        "start": timer.get("start") or None,
        "end": timer.get("end") or None,
        "days": _timer_days(timer.get("wd")),
    }


def _timer_slot(param: str) -> dict[str, str]:
    """The slot number out of ``Timer3`` or ``Timer3State``, to name it."""
    return {"slot": param.removeprefix("Timer").removesuffix("State")}


_WATER_MODE_LABELS = {0: "Eco (40 °C)", 1: "Comfort (60 °C)", 2: "Hot (70 °C)"}
_ELECTRIC_LABELS = {0: "off", 1: "900 W", 2: "1800 W"}
# An Alde Compact's element, which its panel enumerates as "Electric off" /
# 1kW / 2kW / 3kW (Compact 3020 HE). The Combi's wattages would mislabel both
# of the steps they share and leave 3 kW out entirely.
_ALDE_ELECTRIC_LABELS = {0: "off", 1: "1 kW", 2: "2 kW", 3: "3 kW"}
# EnergySrc.EnergySourcePrio, enumerated by the same panel as 0 = Electric,
# 1 = Gas: which source the Alde reaches for first when both are enabled.
_ENERGY_PRIO_LABELS = {0: "Electric", 1: "Gas"}

# L1Bat.Type, in the order a Nordelettronica NE315 Gen2 names them (its "Pb" is
# lead-acid). State keys, named in strings.json.
_BATTERY_TYPE_LABELS = {0: "agm", 1: "gel", 2: "lead_acid", 3: "lifepo4"}
_AIR_MODE_LABELS = {0: "Fast", 1: "Comfort"}
# A roof air conditioner's own stages, measured on a Dometic FreshJet 2200 by
# switching all six at the panel one at a time (2026-09-02), and since read
# off that unit's own enum, which the panel publishes with names:
# {0: Low, 1: Mid, 2: High, 3: Max, 4: Night, 5: Auto} (#23). "Min" was this
# table's word for 0; the unit's own word is "Low". Not a thermostat mode: it
# is how hard the unit runs, which is why "Auto" sits inside it.
_COOLING_LABELS = {0: "Low", 1: "Mid", 2: "High", 3: "Max", 4: "Night", 5: "Auto"}
# The type-105 triple, under the names three appliances have now measured it
# at. Not FlameStatus's alone: every parameter in the family takes the same
# three, and one dict is what keeps them reading alike.
#
# A Combi 6 E with gas and an 1800 W element, watched against an independent
# shore-power meter (#15): 1 with the burner firing, still 1 with the gas off
# and the element drawing 1775 W -- which ruled out the reading that had it
# track the energy source -- and 1 -> 2 in the second the draw fell to 105 W
# when the target was set below the room.
#
# A Combi 4 gas, independently and on different hardware (#24): "0 = heater
# completely off, 1 = actively running with the room below the configured
# temperature, 2 = on with the room above it". The same three, and it says
# plainly what the idle state is *for*.
#
# A Dometic FreshJet roof air conditioner, on the same meter as the first
# (#23): AirCooling.Active 2 with cooling selected and the room at 13 C
# against a 16 C target, drawing 336 W where the vehicle's base load is 311 W
# -- the electronics awake and the compressor not -- and the same unit read
# 585 W while running earlier that month. So the idle state is the family's,
# not the burner's.
#
# Lower case, because these are the states an automation matches on and not
# the words anybody reads: the words are in strings.json, per language, and
# the state under them does not move when the translation does.
_ACTIVE_LABELS: dict[int, str] = {
    ActiveState.OFF: "off",
    ActiveState.ACTIVE: "running",
    ActiveState.IDLE: "idle",
}

ROWS: dict[tuple[str, str], tuple[Row, ...]] = {
    # -- temperatures ----------------------------------------------------
    ("AirHeating", "Temp"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="current_temp",
            device_class=SensorDeviceClass.TEMPERATURE,
            state_class=SensorStateClass.MEASUREMENT,
            unit=UnitOfTemperature.CELSIUS,
            scale=TENTHS,
        ),
    ),
    ("WaterHeating", "Temp"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="water_temp",
            device_class=SensorDeviceClass.TEMPERATURE,
            state_class=SensorStateClass.MEASUREMENT,
            unit=UnitOfTemperature.CELSIUS,
            scale=TENTHS,
        ),
    ),
    ("Temperature", "Internal"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="internal_temp",
            device_class=SensorDeviceClass.TEMPERATURE,
            state_class=SensorStateClass.MEASUREMENT,
            unit=UnitOfTemperature.CELSIUS,
            scale=TENTHS,
            enabled_default=False,
        ),
    ),
    # -- electrics -------------------------------------------------------
    ("Eol", "Vcc12"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="voltage",
            device_class=SensorDeviceClass.VOLTAGE,
            state_class=SensorStateClass.MEASUREMENT,
            unit=UnitOfElectricPotential.VOLT,
            # Millivolts here, unlike the vehicle batteries below. Two decimals
            # because the wire carries them; the VOLTAGE device class otherwise
            # rounds to whole volts and hides what we have.
            scale=0.001,
            precision=2,
            enabled_default=False,
        ),
    ),
    # The vehicle's batteries (#17), reported by the electrical block rather
    # than by the heater: VBat is the starter battery, L1Bat the leisure one.
    # Tenths of a volt on the wire -- 137 is 13.7 V -- which is a different
    # scale from Eol.Vcc12 above.
    ("VBat", "Voltage"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="starter_battery_voltage",
            device_class=SensorDeviceClass.VOLTAGE,
            state_class=SensorStateClass.MEASUREMENT,
            unit=UnitOfElectricPotential.VOLT,
            scale=TENTHS,
            precision=1,
        ),
    ),
    ("L1Bat", "Voltage"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="leisure_battery_voltage",
            device_class=SensorDeviceClass.VOLTAGE,
            state_class=SensorStateClass.MEASUREMENT,
            unit=UnitOfElectricPotential.VOLT,
            scale=TENTHS,
            precision=1,
        ),
    ),
    # -- leisure battery and 12 V, as a power distribution unit reports them --
    #
    # Not seen on this build's own bus. Taken from Moormerlander's ESPHome
    # build of the same panel (esphome-truma-inetx), where a Nordelettronica
    # NE315 Gen2 power distribution unit publishes them and testers checked them against
    # the unit. Other units leave them unpublished, so on most vehicles they
    # are "Not detected" stand-ins until the hardware says otherwise.
    ("L1Bat", "SoC"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="leisure_battery_soc",
            device_class=SensorDeviceClass.BATTERY,
            state_class=SensorStateClass.MEASUREMENT,
            unit=PERCENTAGE,
            precision=0,
        ),
    ),
    ("L1Bat", "Current"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="leisure_battery_current",
            device_class=SensorDeviceClass.CURRENT,
            state_class=SensorStateClass.MEASUREMENT,
            unit=UnitOfElectricCurrent.AMPERE,
            # Thousandths of an amp, positive while charging.
            scale=0.001,
            precision=2,
        ),
    ),
    ("L1Bat", "NomCapacity"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="leisure_battery_capacity",
            # Home Assistant has no unit constant for amp-hours.
            unit="Ah",
            precision=0,
            entity_category=EntityCategory.DIAGNOSTIC,
        ),
    ),
    ("L1Bat", "Type"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="leisure_battery_type",
            device_class=SensorDeviceClass.ENUM,
            labels=_BATTERY_TYPE_LABELS,
            entity_category=EntityCategory.DIAGNOSTIC,
        ),
    ),
    # The scale is taken from L1Bat.Current, which the same unit describes with
    # the same wire type (12): thousandths of an amp.
    ("BatteryMngmt", "SolarCharging"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="solar_charging_current",
            device_class=SensorDeviceClass.CURRENT,
            state_class=SensorStateClass.MEASUREMENT,
            unit=UnitOfElectricCurrent.AMPERE,
            scale=0.001,
            precision=2,
        ),
    ),
    ("PowerSupply", "DPlus"): (
        Row(
            platform=Platform.BINARY_SENSOR,
            translation_key="engine_running",
            # D+ is live while the vehicle's alternator is charging.
            device_class=BinarySensorDeviceClass.RUNNING,
        ),
    ),
    ("PowerSupply", "12VPower"): (
        Row(
            platform=Platform.BINARY_SENSOR,
            translation_key="supply_12v",
            device_class=BinarySensorDeviceClass.POWER,
        ),
    ),
    ("PowerSupply", "MainSwitch"): (
        Row(
            platform=Platform.BINARY_SENSOR,
            translation_key="main_switch_12v",
            device_class=BinarySensorDeviceClass.POWER,
        ),
    ),
    ("Switches", "Active"): (
        Row(
            platform=Platform.BINARY_SENSOR,
            translation_key="switch_outputs",
            entity_category=EntityCategory.DIAGNOSTIC,
        ),
    ),
    # Shore power as the electrical block sees it -- a second, independent
    # answer to a question many vehicles already answer with a smart plug, and
    # worth having precisely because the two can disagree.
    ("LinePower", "Plugged"): (
        Row(
            platform=Platform.BINARY_SENSOR,
            translation_key="line_power",
            device_class=BinarySensorDeviceClass.PLUG,
        ),
    ),
    # The panel's own answer to the same question, and the one most vehicles
    # have: LinePower belongs to an electrical block, which most vans do not
    # carry, while every panel publishes this. Measured on two vehicles -- 0
    # with the van unplugged (#22) and 1 on shore power (#17) -- and named the
    # same as the block's, because it is the same fact. Where both exist they
    # are two entities on two devices, which is what two sources are.
    ("System", "Plugged"): (
        Row(
            platform=Platform.BINARY_SENSOR,
            translation_key="line_power",
            device_class=BinarySensorDeviceClass.PLUG,
        ),
    ),
    # -- water -----------------------------------------------------------
    # There is no water device class in Home Assistant, so these carry an icon
    # instead (icons.json) and no device class at all. The sensor reports
    # quarter steps (0/25/50/75/100, measured on a Weinsberg), so a decimal
    # place would invent precision.
    ("FreshWater", "Level"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="fresh_water_level",
            state_class=SensorStateClass.MEASUREMENT,
            unit=PERCENTAGE,
            precision=0,
        ),
    ),
    ("GreyWater", "Level"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="grey_water_level",
            state_class=SensorStateClass.MEASUREMENT,
            unit=PERCENTAGE,
            precision=0,
        ),
    ),
    ("Switches", "FreshWaterPump"): (
        Row(
            platform=Platform.SWITCH,
            translation_key="water_pump",
            device_class=SwitchDeviceClass.SWITCH,
        ),
    ),
    # The vehicle's own lights, on its electrical block. Read off a
    # Nordelettronica NE315 Gen2 behind an iNet X Pro, which describes both
    # exactly as it does the pump above: type 104, no "perm": 0. One switch for
    # all the inside lights and one for the outside. The write has not been
    # tried on a vehicle yet.
    ("Switches", "InternalLights"): (
        Row(
            platform=Platform.SWITCH,
            translation_key="internal_lights",
            device_class=SwitchDeviceClass.SWITCH,
        ),
    ),
    ("Switches", "ExternalLights"): (
        Row(
            platform=Platform.SWITCH,
            translation_key="external_lights",
            device_class=SwitchDeviceClass.SWITCH,
        ),
    ),
    # "GW" is taken to be grey water: a heater that keeps the waste tank from
    # freezing. Read-only until somebody with one says what switching it does.
    # A block may publish it with no heater fitted.
    ("Switches", "GWHeatingMode"): (
        Row(
            platform=Platform.BINARY_SENSOR,
            translation_key="grey_water_heating",
        ),
    ),
    # The panel's "refill" button. While it is on, the tank sensor measures
    # continuously and the panel sounds a long tone at full; the rest of the
    # time it measures only now and then, which is the whole reason a level
    # lags behind a fill (#4, and see session.request_measurements, which asks
    # for one reading rather than leaving this on). Measured on a Weinsberg,
    # 2026-09-04. Not a switch to leave on: outside a fill there is nothing to
    # watch.
    ("FreshWater", "Autofill"): (
        Row(
            platform=Platform.SWITCH,
            translation_key="water_autofill",
            device_class=SwitchDeviceClass.SWITCH,
        ),
    ),
    ("WaterHeating", "Mode"): (
        Row(
            platform=Platform.SELECT,
            translation_key="water_mode",
            labels=_WATER_MODE_LABELS,
            # The panel switches water heating off in its own right, so the
            # select carries an off that writes WaterHeating.Active instead.
            off_param="Active",
        ),
    ),
    # The panel's two ways of putting the water first, from the
    # reverse-engineered schema in daaaaan/truma-inetx-ble: both documented as
    # 0/1 and nothing more, with the timed one carrying a duration beside it.
    # They are not a pair that arrives together -- the gas Combi in #22 and a
    # diesel van both report FasterHeatingMode and neither has BoostMode at
    # all -- so each has its own row and appears only where its own parameter
    # is published.
    ("WaterHeating", "BoostMode"): (
        Row(
            platform=Platform.SWITCH,
            translation_key="water_boost",
            device_class=SwitchDeviceClass.SWITCH,
        ),
    ),
    ("WaterHeating", "FasterHeatingMode"): (
        Row(
            platform=Platform.SWITCH,
            translation_key="faster_water_heating",
            device_class=SwitchDeviceClass.SWITCH,
        ),
    ),
    ("WaterHeating", "FasterHeatingModeTime"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="faster_water_heating_time",
            device_class=SensorDeviceClass.DURATION,
            unit=UnitOfTime.SECONDS,
            precision=_WHOLE_SECONDS,
            # No state class: until it is known whether this counts down or
            # states how long the mode was configured for, a long-term
            # statistic of it would mean nothing.
            entity_category=EntityCategory.DIAGNOSTIC,
        ),
    ),
    # -- energy ----------------------------------------------------------
    # Gas is commanded the way the panel commands it, on every make of heater
    # (ported from upstream 61aa226, #16 reopened). On a Combi it used to be a
    # read-only sensor, because the heater was seen moving the gas source on by
    # itself. Later measurements on the same Combi 6 E found the whole rule:
    # the setting is honoured while any other permitted source remains, and
    # overridden only when the last one is removed under a standing demand for
    # heat. The Combi manual documents that. So the switch owns a permission,
    # not a supply -- it reads 1 with both cylinders closed -- and its state is
    # whatever the appliance reports, never what was asked of it. Where a panel
    # marks the parameter read-only, the write is refused.
    ("EnergySrc", "GasLevel"): (
        Row(
            platform=Platform.SWITCH,
            translation_key="gas",
            device_class=SwitchDeviceClass.SWITCH,
        ),
    ),
    ("EnergySrc", "EnergySourcePrio"): (
        Row(
            platform=Platform.SELECT,
            translation_key="energy_priority",
            labels=_ENERGY_PRIO_LABELS,
        ),
    ),
    ("EnergySrc", "DieselLevel"): (
        Row(
            platform=Platform.SWITCH,
            translation_key="diesel",
            device_class=SwitchDeviceClass.SWITCH,
        ),
    ),
    # One select either way -- the two rows share a platform, so they share a
    # unique_id -- named in the steps of the element that is actually fitted.
    ("EnergySrc", "ElectricLevel"): (
        Row(
            platform=Platform.SELECT,
            translation_key="electric_level",
            labels=_ELECTRIC_LABELS,
            when=_not_alde,
        ),
        Row(
            platform=Platform.SELECT,
            translation_key="electric_level",
            labels=_ALDE_ELECTRIC_LABELS,
            when=_is_alde,
        ),
    ),
    # -- alde ------------------------------------------------------------
    # What a Compact 3020 HE publishes that a Combi does not, or publishes in
    # a shape the Combi's rows do not fit.
    #
    # Its outdoor sensor, in tenths of a degree; the panel republishes the
    # same value as Temperature.External.
    ("AirHeating", "ExtTemp"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="outside_temp",
            device_class=SensorDeviceClass.TEMPERATURE,
            state_class=SensorStateClass.MEASUREMENT,
            unit=UnitOfTemperature.CELSIUS,
            scale=TENTHS,
            precision=1,
        ),
    ),
    # The heater's own flag, beside the panel's FlameStatus -- which on this
    # vehicle is the panel's and reads 0 regardless. Type 105, read as the
    # Active family reads.
    ("AirHeating", "Active"): (
        Row(
            platform=Platform.BINARY_SENSOR,
            translation_key="air_heating_active",
            device_class=BinarySensorDeviceClass.RUNNING,
            on_values=(ActiveState.ACTIVE,),
        ),
    ),
    # An Alde's hot water has no temperature steps -- it publishes
    # WaterHeating.Active and BoostMode and no Mode at all -- so the Combi's
    # select, which carries its off on this parameter, never appears, and
    # without this nothing switches the water. A Combi keeps the select.
    ("WaterHeating", "Active"): (
        Row(
            platform=Platform.SWITCH,
            translation_key="water_heating",
            device_class=SwitchDeviceClass.SWITCH,
            when=_is_alde,
        ),
    ),
    # -- air -------------------------------------------------------------
    # AirHeating.Mode is how hard the heater works on the air, not whether it
    # does. Measured on a gas Combi in #22: the panel's own "fast" button
    # writes 0 and normal heating writes 1, with nothing else in the whole
    # parameter dump moving. No "off" -- whether the room is heated at all is
    # the climate entity's business (RoomClimate.Mode), and two controls over
    # one thing would disagree.
    ("AirHeating", "Mode"): (
        Row(
            platform=Platform.SELECT,
            translation_key="air_mode",
            labels=_AIR_MODE_LABELS,
        ),
    ),
    ("AirCirculation", "FanLevel"): (
        Row(
            platform=Platform.NUMBER,
            translation_key="fan_level",
            # Only while the owning device has described no range of its own.
            # 0-10 is a Combi's, and it used to be handed to every device that
            # published the parameter, roof air conditioners included.
            fallback_bounds=(0, 10),
        ),
    ),
    # Whether the fan is moving air, on a Combi or a roof unit. Read as 1 only,
    # as the ESPHome build reads it: the Active family's 2 is standing by.
    ("AirCirculation", "Active"): (
        Row(
            platform=Platform.BINARY_SENSOR,
            translation_key="air_circulation_active",
            device_class=BinarySensorDeviceClass.RUNNING,
            on_values=(ActiveState.ACTIVE,),
        ),
    ),
    # -- Truma Aventa Compact Plus 2nd gen -------------------------------
    #
    # From the ESPHome build's Aventa example (address 0x0801, Aventa firmware
    # 1.10.5, panel 3.5.38), contributed and tested by an Aventa owner there.
    ("AirDehumid", "Active"): (
        Row(
            platform=Platform.BINARY_SENSOR,
            translation_key="dehumidifying",
            device_class=BinarySensorDeviceClass.RUNNING,
            on_values=(ActiveState.ACTIVE,),
        ),
    ),
    ("AmbientLight", "Active"): (
        Row(
            platform=Platform.SWITCH,
            translation_key="ambient_light",
            device_class=SwitchDeviceClass.SWITCH,
        ),
    ),
    ("AmbientLight", "LightStep"): (
        Row(
            platform=Platform.NUMBER,
            translation_key="ambient_light_brightness",
            unit=PERCENTAGE,
            fallback_bounds=(0, 100),
        ),
    ),
    # -- cooling ---------------------------------------------------------
    # A roof air conditioner is its own device on the bus -- a Dometic
    # FreshJet 2200 at 0x0406 on the Weinsberg of #10 -- and it publishes its
    # own topic. Whether the room is cooled at all is still RoomClimate on the
    # panel, which is the climate entity's HVACMode.COOL; what is here is what
    # belongs to the unit itself.
    #
    # Measured with cooling actually running, on that vehicle (#23): the panel
    # at RoomClimate.Mode 2 and Active 1, the roof unit at AirCooling.Active 1,
    # Temp 210, TgtTemp 170, Mode 0 -- and 585 W on an independent shore-power
    # meter for the 45 seconds it ran, so this is the unit and not just bus
    # traffic. The two halves of "start cooling" live on two devices there,
    # which is what COMMAND_DEST keeping RoomClimate is for.
    ("AirCooling", "Temp"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="cooling_temp",
            device_class=SensorDeviceClass.TEMPERATURE,
            state_class=SensorStateClass.MEASUREMENT,
            unit=UnitOfTemperature.CELSIUS,
            scale=TENTHS,
        ),
    ),
    # AirCooling.TgtTemp deliberately has no row: it is the cooling setpoint,
    # and the climate entity already owns the setpoint of whichever mode is
    # running (see climate.py). Two controls over one thing would disagree --
    # the same reasoning that keeps AirHeating.TgtTemp out of this table.
    # The roof unit describes it as 160-310 against the same vehicle's
    # AirHeating.TgtTemp at 50-300 (#23) -- two ranges for one slider on one
    # bus, which is why the climate entity asks the field's owner rather than
    # carrying a range of its own.
    ("AirCooling", "Mode"): (
        Row(
            platform=Platform.SELECT,
            translation_key="cooling_mode",
            labels=_COOLING_LABELS,
        ),
    ),
    ("AirCooling", "Active"): (
        Row(
            platform=Platform.BINARY_SENSOR,
            translation_key="cooling_active",
            device_class=BinarySensorDeviceClass.RUNNING,
            # Read the way the tri-state Active family reads, so a 2 is the
            # unit standing by rather than a second kind of "on" -- the care
            # FlameStatus needed. Measured since, on the FreshJet of #23: it
            # does report a 2, with cooling selected and the compressor idle
            # at 336 W against a 311 W base load. Read as "anything non-zero"
            # this flag would have claimed the vehicle was being cooled.
            on_values=(ActiveState.ACTIVE,),
        ),
        Row(
            platform=Platform.SENSOR,
            translation_key="cooling_status",
            # And the three states by name, for the reason the heater's own
            # parameter has them: the flag above can say running or not, and
            # what an owner wants to tell apart is *not running* from
            # *standing by*. The number stays underneath, so a fourth value
            # shows up as unknown-with-a-raw-attribute rather than being
            # swallowed.
            device_class=SensorDeviceClass.ENUM,
            labels=_ACTIVE_LABELS,
            attrs=_raw,
            entity_category=EntityCategory.DIAGNOSTIC,
        ),
    ),
    # -- system ----------------------------------------------------------
    # Whether the appliance is reporting a fault at all, and which fault it
    # is. Empty on the healthy Combi 4 of #22; the flag was mapped before the
    # bus rewrite and lost in it, and the code is what a manual is looked up
    # with.
    ("ErrorReset", "ErrCode"): (
        Row(
            platform=Platform.BINARY_SENSOR,
            translation_key="error",
            device_class=BinarySensorDeviceClass.PROBLEM,
            reduce=_has_error,
        ),
        Row(
            platform=Platform.SENSOR,
            translation_key="error_code",
            # No device class and no state class: a fault code is a name, not
            # a quantity, and averaging one would mean nothing.
            reduce=_error_code,
            attrs=_error_attrs,
            entity_category=EntityCategory.DIAGNOSTIC,
        ),
    ),
    # Clearing a fault the appliance says can be cleared. ErrorReset.Req is
    # the parameter the panel's own reset writes; the button appears on the
    # device that publishes it and is available only while that device is
    # raising something resettable -- see button.py.
    ("ErrorReset", "Req"): (
        Row(
            platform=Platform.BUTTON,
            translation_key="error_reset",
            entity_category=EntityCategory.CONFIG,
        ),
    ),
    # The six timer switches are generated below, being six copies of one
    # row.
    ("System", "FlameStatus"): (
        Row(
            platform=Platform.BINARY_SENSOR,
            # Not "flame", which is Truma's word for the parameter and wrong
            # about the thing: the value follows whichever source is making
            # the heat. Measured on a Combi 6 E with the gas switched off at
            # the appliance and the 1800 W element carrying the load (#27) --
            # EnergySrc.GasLevel 0, FlameStatus 1 for seven minutes, and the
            # 1 -> 2 landing 900 ms before the shore draw fell from 1703 W to
            # 36 W. The parameter was following the element. An entity called
            # "Flame" that reads on with nothing burning is what a
            # gas-flavoured automation keys off, and its name is the
            # invitation. Named the way AirCooling.Active is, because it is
            # the same parameter family read the same way.
            translation_key="heating_active",
            device_class=BinarySensorDeviceClass.RUNNING,
            # Not "anything non-zero". The parameter is type 105, the family
            # the Active parameters belong to, and 2 is the appliance standing
            # by: measured on a Combi 6 E against an independent shore-power
            # meter (#15), it went 1 -> 2 in the same second the draw fell
            # from 1787 W to 105 W. Reporting heat while the appliance stands
            # by is worse than reporting nothing -- it is the reading an
            # automation acts on.
            on_values=(ActiveState.ACTIVE,),
        ),
        Row(
            platform=Platform.SENSOR,
            translation_key="heating_status",
            # The three states by name, now that two vehicles have measured
            # the same three. No state class, then or now: these are states
            # and not a quantity, and long-term statistics would have handed
            # somebody a daily mean of 1.4.
            device_class=SensorDeviceClass.ENUM,
            labels=_ACTIVE_LABELS,
            # And the number underneath, always. This entity exists because
            # somebody standing next to a running heater could watch the raw
            # value in a history graph, which is how the meaning was found in
            # the first place -- and a fourth value, if one shows up, has to
            # stay visible rather than being swallowed by a state it does not
            # have a name for. Cold ignition and the fan run-on are still
            # unobserved (#15).
            attrs=_raw,
            entity_category=EntityCategory.DIAGNOSTIC,
        ),
    ),
    # -- the panel's display ---------------------------------------------
    # Configuration rather than readings: the panel describes all four as
    # writable and gives its own range for each (#22). Dimming the panel at
    # night is the obvious use, and it is the one thing on the bus that is
    # about the panel rather than about the vehicle.
    ("Panel", "Intst"): (
        Row(
            platform=Platform.NUMBER,
            translation_key="panel_brightness",
            unit=PERCENTAGE,
            entity_category=EntityCategory.CONFIG,
            fallback_bounds=(10, 100),
        ),
    ),
    ("Panel", "DarkIntst"): (
        Row(
            platform=Platform.NUMBER,
            translation_key="panel_night_brightness",
            # 1 to 10 on the panel measured, which is not the percentage the
            # daytime one is, so it carries no unit rather than a wrong one.
            entity_category=EntityCategory.CONFIG,
            fallback_bounds=(1, 10),
        ),
    ),
    ("Panel", "DisplayTimeout"): (
        Row(
            platform=Platform.NUMBER,
            translation_key="panel_display_timeout",
            unit=UnitOfTime.SECONDS,
            entity_category=EntityCategory.CONFIG,
            step=10,
            fallback_bounds=(0, 600),
            # The panel describes 0 to 4294967295 here -- the width of the
            # field, not a control. Ten minutes is past any display timeout
            # worth setting; the panel measured sits at 120.
            bounds_limit=(0, 600),
        ),
    ),
    ("Panel", "Screensaver"): (
        Row(
            platform=Platform.SWITCH,
            translation_key="panel_screensaver",
            device_class=SwitchDeviceClass.SWITCH,
            entity_category=EntityCategory.CONFIG,
        ),
    ),
    # -- gas bottles -----------------------------------------------------
    # Truma LevelControl sensors, up to two of them, each its own bus device
    # (0x0603 and 0x0604 on the vehicle in #9). They publish the same topic,
    # which is what made a flat model produce one bottle's name beside the
    # other's level. Here they are two devices carrying one row.
    #
    # GasBtl.Name is the owner's own label for a bottle, set at the panel, and
    # has no row: it names the device rather than being a reading. It is read
    # where device naming is decided rather than here -- see Device.label and
    # TrumaCoordinator.device_info, which name a labelled bottle "Truma
    # LevelControl Rechts" and fall back to the instance for one that
    # publishes no label.
    ("GasBtl", "FillLevelP"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="gas_bottle_level",
            state_class=SensorStateClass.MEASUREMENT,
            unit=PERCENTAGE,
            precision=0,
        ),
    ),
    ("GasBtl", "FillLevelW"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="gas_bottle_contents",
            device_class=SensorDeviceClass.WEIGHT,
            state_class=SensorStateClass.MEASUREMENT,
            unit=UnitOfMass.KILOGRAMS,
            # Kilograms times ten on the wire: 56 while the panel showed
            # 5.6 kg for the same bottle, read off the two together.
            scale=TENTHS,
            precision=1,
        ),
    ),
    ("GasBtl", "Temperature"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="gas_bottle_temp",
            device_class=SensorDeviceClass.TEMPERATURE,
            state_class=SensorStateClass.MEASUREMENT,
            unit=UnitOfTemperature.CELSIUS,
            # Whole degrees, unlike every other temperature on this bus. The
            # bottle sensor is a Bluetooth device of its own and does not
            # share the heater's tenths.
        ),
    ),
    ("GasBtl", "RemTime"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="gas_bottle_rem_time",
            # No unit and no device class on purpose. The name says time; the
            # panel shows a percentage and a weight and no time at all, and
            # nothing measured says which this is. Calling it hours would be
            # an invention, so it is off by default and carries the raw
            # number for whoever watches it move.
            entity_category=EntityCategory.DIAGNOSTIC,
            enabled_default=False,
        ),
    ),
    # The bottle sensor's own battery, published under BluetoothDevice rather
    # than under GasBtl. In a flat reading that was ambiguous -- it could as
    # easily have been the panel's -- and filed under the device that sent it,
    # it is the sensor's, on the same device page as the level it explains.
    ("BluetoothDevice", "BattLevel"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="battery_level",
            device_class=SensorDeviceClass.BATTERY,
            state_class=SensorStateClass.MEASUREMENT,
            unit=PERCENTAGE,
            precision=0,
            entity_category=EntityCategory.DIAGNOSTIC,
        ),
    ),
    # -- the panel's own Bluetooth side ----------------------------------
    #
    # 0x0601 publishes nothing an appliance would -- no temperature, no mode,
    # just the state of the radio this integration reaches the panel over.
    # Which is exactly what is missing when a session wedges: the link is up
    # by everything the host reports and carries nothing, and the panel that
    # could say why has stopped answering, so it cannot be asked then. These
    # put its own side of the link in the recorder *before* the next one.
    #
    # The panel describes none of them with an enum, so none is offered as a
    # named state -- see the heating_status row above for the same reasoning.
    ("BleDeviceManagement", "NrFreeSlots"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="ble_free_slots",
            # The panel publishes a breakdown by device kind, not a count.
            reduce=_free_slots,
            # A count once reduced, so it graphs and averages meaningfully --
            # and the shape of the graph is the question: a panel that refuses
            # new bonds because its list is full got there gradually.
            state_class=SensorStateClass.MEASUREMENT,
            entity_category=EntityCategory.DIAGNOSTIC,
        ),
    ),
    ("BleDeviceManagement", "BleConnState"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="ble_conn_state",
            # No state class: a state code, not a quantity.
            entity_category=EntityCategory.DIAGNOSTIC,
        ),
    ),
    ("BleDeviceManagement", "State"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="ble_mgmt_state",
            # On by default like the two above, though nothing measured says
            # what its values mean yet -- RoomClimate.Active is off for that
            # reason and this is not. A value only worth having *before* the
            # failure it explains has to be recorded before anybody knows to
            # go and enable it, and measured on the van it moves (2 at one
            # session, 1 at the next), so it is not a constant either.
            entity_category=EntityCategory.DIAGNOSTIC,
        ),
    ),
    # -- what is left of the panel ---------------------------------------
    #
    # The panel's own clock, which is what its timers fire off. Measured on
    # the van: TimeAndDate.SystemTime 1789574460 while the panel displayed
    # 18:01 in Prague, so the parameter is a plain UTC epoch and the panel
    # does the timezone itself. Worth seeing because the integration writes
    # this clock at every connect (see ``build_identity_frames``) and a timer
    # firing an hour out is otherwise a mystery with nothing to look at.
    ("TimeAndDate", "SystemTime"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="panel_clock",
            device_class=SensorDeviceClass.TIMESTAMP,
            reduce=_epoch,
            entity_category=EntityCategory.DIAGNOSTIC,
        ),
    ),
    # The panel's 5 V logic rail, beside the 12 V supply above. Off by
    # default for the same reason: it is a number to read when something
    # else has already gone wrong.
    ("Eol", "Vcc5"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="logic_supply",
            device_class=SensorDeviceClass.VOLTAGE,
            state_class=SensorStateClass.MEASUREMENT,
            unit=UnitOfElectricPotential.VOLT,
            scale=0.001,
            precision=2,
            enabled_default=False,
            entity_category=EntityCategory.DIAGNOSTIC,
        ),
    ),
    # Showroom mode. The panel names its own values -- Off / On / On and
    # configured -- and in either "on" the readings are staged rather than
    # measured. Read, never written: a vehicle in demo mode reports a
    # plausible temperature from a heater that is not running. Turning it *on*
    # from Home Assistant serves nobody.
    #
    # Off by default: a showroom setting tells an owner nothing useful.
    # Diagnostics carry the raw value either way.
    ("System", "DemoMode"): (
        Row(
            platform=Platform.BINARY_SENSOR,
            translation_key="demo_mode",
            enabled_default=False,
            entity_category=EntityCategory.DIAGNOSTIC,
        ),
    ),
    # How long since anybody touched the panel, in seconds. Off by default:
    # it counts up on every update, so enabling it writes a state every poll
    # forever, and what it answers -- is somebody at the panel right now --
    # is worth that only to whoever asks for it.
    ("Panel", "UserInactiveSince"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="panel_idle",
            device_class=SensorDeviceClass.DURATION,
            unit=UnitOfTime.SECONDS,
            precision=_WHOLE_SECONDS,
            enabled_default=False,
            entity_category=EntityCategory.DIAGNOSTIC,
        ),
    ),
    # Published by the panel and by the heater, read 3 on both. Nothing
    # measured says what the values mean, so it is the raw number, off by
    # default, recorded for whoever next has a power question.
    ("PowerMgmt", "PwrMode"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="power_mode",
            enabled_default=False,
            entity_category=EntityCategory.DIAGNOSTIC,
        ),
    ),
    # Which sensor the panel is taking its room temperature from. Read 1 on
    # the van, and the panel offers external and internal probes -- so this
    # is the parameter that answers "why does the room temperature not match
    # the room", and the raw value is what there is until one is measured
    # against the other.
    # An outdoor sensor wired to the panel, in tenths of a degree -- the one a
    # Combi can have. Requested upstream (#54). A panel with none fitted
    # publishes it with ``avail`` 0 and -299, measured on a Combi 4, so it is
    # built only where a sensor exists and never shows the filler as a reading.
    # An Alde's own outdoor sensor is AirHeating.ExtTemp above.
    ("Temperature", "ExternalRaw"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="outside_temp",
            device_class=SensorDeviceClass.TEMPERATURE,
            state_class=SensorStateClass.MEASUREMENT,
            unit=UnitOfTemperature.CELSIUS,
            scale=TENTHS,
            precision=1,
            requires_avail=True,
            never_unfitted=True,
            reduce=_fitted_temperature,
        ),
    ),
    ("Temperature", "InternalSource"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="temperature_source",
            enabled_default=False,
            entity_category=EntityCategory.DIAGNOSTIC,
        ),
    ),
    # A correction the panel adds to its room temperature, in tenths of a
    # degree like every temperature on this bus. Read 0 on the van, writable
    # (no ``perm``) but published with ``avail`` 0 -- the panel's own probe
    # (InternalRaw) is absent there too, so the offset may only act on that
    # probe. Offered anyway, off by default, so it can be tried: a write the
    # panel ignores shows up as no change in the room temperature.
    ("Temperature", "Offset"): (
        Row(
            platform=Platform.NUMBER,
            translation_key="temperature_offset",
            device_class=NumberDeviceClass.TEMPERATURE,
            unit=UnitOfTemperature.CELSIUS,
            scale=TENTHS,
            step=0.1,
            fallback_bounds=(-50, 50),
            entity_category=EntityCategory.CONFIG,
            enabled_default=False,
        ),
    ),
    # The panel's own climate state. Read 4 on the van while heating, which
    # is a value none of the appliance-level Active parameters has been seen
    # at -- and the reason is that this is not one of them: the panel gives it
    # type 107 where the tri-state family is 105 (measured in
    # dumps/combi4-inetx-pro/water-boost.json). So the raw number rather than
    # a flag, and off by default until something says what its values mean.
    # Not read by the climate entity for what the appliance is doing; the
    # per-function 105 flags are (#30).
    ("RoomClimate", "Active"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="climate_state",
            enabled_default=False,
            entity_category=EntityCategory.DIAGNOSTIC,
        ),
    ),
    # Whether the appliance is asking for energy right now -- measured 1 on
    # the van with the heater running on diesel. On the appliance, not the
    # panel: it is the appliance that wants the gas or the diesel.
    ("EnergySrc", "NeedsEnergySrc"): (
        Row(
            platform=Platform.BINARY_SENSOR,
            translation_key="needs_energy",
            entity_category=EntityCategory.DIAGNOSTIC,
        ),
    ),
    # How long the appliance will keep accepting a fault reset, in seconds:
    # 60 on the van, against a WaitTime of 900 it publishes as unavailable.
    # Off by default -- it is only ever read beside the reset button.
    ("ErrorReset", "ResetTime"): (
        Row(
            platform=Platform.SENSOR,
            translation_key="fault_reset_window",
            device_class=SensorDeviceClass.DURATION,
            unit=UnitOfTime.SECONDS,
            precision=_WHOLE_SECONDS,
            enabled_default=False,
            entity_category=EntityCategory.DIAGNOSTIC,
        ),
    ),
}


# Six slots, one switch each, arming or disarming the timer set up on the
# panel. Written as a loop rather than as six entries because they differ
# only in the number, which is also how they are named -- see
# ``placeholders``.
#
# Each opts into ``requires_avail``: the panel publishes all six slots always,
# and a vehicle with one timer would otherwise get five switches that arm
# nothing. Filling a slot at the panel makes its switch appear at the next
# update. Emptying one leaves it behind, because entities are never removed --
# the switch then reads off.
for _slot in TIMER_SLOTS:
    ROWS[("TimerConfig", f"Timer{_slot}State")] = (
        Row(
            platform=Platform.SWITCH,
            translation_key="timer",
            device_class=SwitchDeviceClass.SWITCH,
            placeholders=_timer_slot,
            requires_avail=True,
        ),
    )
    # What the slot holds, readable: the timer itself is read-only over BLE
    # (perm 0), so this is where to see what a switch above arms without
    # walking to the panel. Gated on avail like the switch, for the same
    # reason.
    ROWS[("TimerConfig", f"Timer{_slot}")] = (
        Row(
            platform=Platform.SENSOR,
            translation_key="timer_schedule",
            placeholders=_timer_slot,
            requires_avail=True,
            reduce=_timer_schedule,
            attrs=_timer_attrs,
        ),
    )

# How many of the slots are armed, as the panel counts them.
ROWS[("TimerConfig", "TimerEnableCount")] = (
    Row(
        platform=Platform.SENSOR,
        translation_key="active_timers",
        state_class=SensorStateClass.MEASUREMENT,
    ),
)


# The raw view.
#
# The table is still the only way a parameter becomes a real entity. But an
# owner with hardware nobody here has seen -- another heater, another make of
# air conditioner -- had no way to see what their panel was saying short of a
# diagnostics download, and "what does your panel report?" is the first
# question every new-hardware issue asks. So every parameter the table does
# not present gets one more chance: a raw sensor, diagnostic and disabled by
# default, showing the wire value as it arrived. Enabling it is the owner's
# choice; nothing about it is ever writable.
#
# Left out of the raw view even when unmapped: the housekeeping topics, which
# are firmware, identity and pairing state rather than anything an appliance
# does, and the panel's own timer slots, which the timers already present.
RAW_SKIP_TOPICS: frozenset[str] = frozenset(
    {
        "BleDeviceManagement",
        "DeviceManagement",
        "Identify",
        "Install",
        "TimeAndDate",
        "TimerConfig",
        "Transfer",
    }
)

# Read through the climate entity rather than through a row: a setpoint, a
# reading, a mode and a fan level are one entity there, so a raw copy of each
# would only repeat it.
RAW_CLIMATE_PARAMS: frozenset[tuple[str, str]] = frozenset(
    {
        (topic, param)
        for topic in ("AirHeating", "AirCooling", "RoomClimate")
        for param in ("Active", "Mode", "Temp", "TgtTemp")
    }
    | {("AirCirculation", "FanLevel")}
)


# Commands rather than readings: written to make the panel do something
# (forget everything, search for devices, beep), and read back as nothing but
# the idle value -- System.Beep is ten zeroed pairs on the van.
RAW_COMMAND_PARAMS: frozenset[tuple[str, str]] = frozenset(
    {("System", "Beep"), ("System", "FactoryReset"), ("System", "Search")}
)


def presented_raw(topic: str, param: str) -> bool:
    """Whether a parameter gets a raw sensor rather than a row or nothing."""
    if (topic, param) in ROWS:
        return False
    if topic in RAW_SKIP_TOPICS:
        return False
    if (topic, param) in RAW_COMMAND_PARAMS:
        return False
    return (topic, param) not in RAW_CLIMATE_PARAMS


def rows_for(topic: str, param: str, platform: Platform) -> tuple[Row, ...]:
    """The rows one parameter contributes to one platform."""
    return tuple(
        row for row in ROWS.get((topic, param), ()) if row.platform == platform
    )


def energy_presets(device: Device) -> dict[str, tuple[tuple[str, int], ...]]:
    """An Alde's heat source choices, each as the EnergySrc values it means.

    For the climate entity's presets: gas and the electric element in one
    choice, named in the element's own steps as the device enumerates them.
    Empty for anything but an Alde with an electric element. A Combi has the
    same two controls as separate entities; presets have not been tried on one.

    The values are in the order to write them: the source being kept comes
    before the one being switched off, so a heater that is running is never
    left with neither in between. "Off" switches both off, which leaves the
    heater unable to heat; the warning in heat_source_missing says so while
    heating or hot water is on. It is last in the list, out of the way.
    """
    if not _is_alde(device) or not device.reports("EnergySrc", "ElectricLevel"):
        return {}
    has_gas = device.reports("EnergySrc", "GasLevel")
    values = device.allowed_values("EnergySrc", "ElectricLevel")
    steps = {
        label: ("ElectricLevel", value)
        for value, label in _ALDE_ELECTRIC_LABELS.items()
        if value and (values is None or value in values)
    }
    gas_on, gas_off = ("GasLevel", 1), ("GasLevel", 0)
    presets: dict[str, tuple[tuple[str, int], ...]] = {}
    if has_gas:
        presets["Gas"] = (gas_on, ("ElectricLevel", 0))
    for label, step in steps.items():
        presets[f"Electric {label}"] = (step, gas_off) if has_gas else (step,)
    if has_gas:
        for label, step in steps.items():
            presets[f"Gas + electric {label}"] = (gas_on, step)
    electric_off = ("ElectricLevel", 0)
    presets["Off"] = (electric_off, gas_off) if has_gas else (electric_off,)
    return presets


# RoomClimate.Mode values that heat the room (climate._MODE_TO_HVAC).
_ROOM_HEATING = (3, 4)
HEAT_SOURCES = ("GasLevel", "DieselLevel", "ElectricLevel")


def no_heat_source(device: Device) -> bool | None:
    """Whether every heat source this appliance has is switched off.

    A source the appliance marks unavailable is one it does not have. None
    while it has not said about any, or about one that could be on.
    """
    fitted = [
        device.get("EnergySrc", param)
        for param in HEAT_SOURCES
        if device.reports("EnergySrc", param)
        and device.meta("EnergySrc", param).get("avail") != 0
    ]
    if any(isinstance(value, int) and value for value in fitted):
        return False
    if not fitted or not all(isinstance(value, int) for value in fitted):
        return None
    return True


def heat_source_missing(bus: Bus, device: Device) -> bool | None:
    """Whether heat is asked for, in the room or the water, with no source on.

    With nothing asked for, no source is needed and nothing is wrong.
    """
    missing = no_heat_source(device)
    if not missing:
        return missing
    return bus.relayed("RoomClimate", "Mode") in _ROOM_HEATING or any(
        # Type 105: 1 is heating and 2 standing by, so either is switched on.
        device.get(topic, "Active") in (ActiveState.ACTIVE, ActiveState.IDLE)
        for topic in ("AirHeating", "WaterHeating")
    )


def native(row: Row, value: object) -> object:
    """Reduce a structured value, then apply a row's wire scale.

    Anything non-numeric is left alone.

    Rounded to six places, which is far finer than any scale here and exists
    only to keep binary floating point out of the state machine: 137 tenths of
    a volt is 13.7, and ``137 * 0.1`` is 13.700000000000001, which Home
    Assistant would happily record and graph.
    """
    if row.reduce is not None:
        value = row.reduce(value)
    if row.scale is None or not isinstance(value, (int, float)):
        return value
    return round(value * row.scale, 6)
