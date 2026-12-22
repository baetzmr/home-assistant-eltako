# Changes and Feature List

## Version 2.1.0-beta.4
* Panel, new start tab "Geräte": all configured devices as cards grouped by Home Assistant
  area, with their state in plain language and the last telegram. Search and filter by
  kind. A click shows address, EEP, gateway, reception, the last telegrams and a link to
  the device in Home Assistant. Display only, nothing is switched.
* "Bitte prüfen": devices that are silent for longer than usual. Smoke detectors: 25 h
  (as the "Online" sensor). Other sensors: 3x the longest gap of the last days, at least
  2 h, after one day of learning. Actuators, pushbuttons and presence trackers
  (A5-07-01) are never judged. Time while Home Assistant is stopped does not count.
* The last telegram per device is stored (`.storage/eltako_monitor`, every 15 minutes and
  on shutdown).
* Telegram list: column "Bedeutung" in plain language; all decoded fields in the details.
* Tab "Empfang": one verdict per device and counts instead of percentages, no verdict
  below 10 telegrams. "Repeater nötig" is judged by radio gateways only, because it is not
  certain that the FAM14 passes the repeater counter on to the bus. Own reset button.
* Clearing the telegram list no longer resets the reception counters.

## Version 2.1.0-beta.3
* Panel, tab "Empfang": repeater analysis. The repeater counter in the status byte of
  radio telegrams shows per device and gateway what arrives directly and what only via a
  repeater; "Repeater nötig" = no gateway received the telegram directly. A repeated copy
  of a telegram the same gateway already received is counted as a copy, not as a new event.
* Signal strength (dBm, USB300 / ESP3 gateways) per device and gateway, separately for
  direct and repeated reception.
* Own telegrams heard back (e.g. via a repeater) are marked as echo of the sent telegram,
  with the delay after sending.
* The learned FAM14 radio base id is stored (`.storage/eltako_monitor`) and known right
  after a restart. A stored id is only replaced by a different one seen consistently.
* The observations used to learn the FAM14 radio id are counted afterwards (no
  "50 %" right after the start).

## Version 2.1.0-beta.2
* Panel: a device is known if it is configured on *any* gateway. Telegrams of a device
  configured on another gateway show its name and "konfiguriert an Gateway n" instead
  of "unbekannt".
* FAM14 radio ids are learned from the traffic: the FAM14 repeats bus status telegrams
  by radio with its base id + bus position (e.g. FF-A6-49-8C = bus position 0C). After
  two consistent observations such telegrams are shown with the bus device's name.
* The same telegram received by several gateways (radio sensor via USB300 and via the
  FAM14 on the bus, bus pushbutton repeated by radio, ...) is one event. The telegram
  list shows one line per event with all receiving gateways and the delay
  ("Doppelte zusammenfassen", can be switched off).
* New tab "Empfang": per device the share of its events each gateway received and the
  average delay - shows which devices are covered twice and which reception is weak.
* New tab "Bus": bus actuators (00-00-00-nn) recognised by their status telegrams,
  compared with the configuration (reported / not yet reported / not configured).
  Works without FAM14 polls; nothing is queried, the bus is never locked.
* Names are resolved under the lock, decoding runs afterwards: the bus threads never
  wait for the panel.

## Version 2.1.0-beta.1
* New, optional admin panel **Eltako** in the sidebar (`general_settings: enable_panel: true`,
  off by default). Plain web component, no build step, no extra requirements.
  * Gateways: connection, telegrams per minute, totals, last activity, configured devices.
  * FAM14 bus (RS485 gateways): poll rate and the bus positions the FAM14 asks
    (basis for a passive bus scan), discovery replies with position, size and model.
  * Unknown senders: addresses that send telegrams but are not configured.
  * Live telegrams of all gateways (both directions) with device name and decoded
    values, filter by gateway / direction / text / unknown only, pause, details.
* `monitor.py`: ring buffer of the last 1000 telegrams, counters in 10-s buckets, pushed
  to the panel at most 4x per second. Recording only takes a lock (no I/O, no decoding)
  and is isolated in the bus thread: a monitor error can never cost a telegram.
* Fix: Eltako bus control telegrams with a bus position instead of a 4-byte address
  (e.g. discovery reply) logged "Fehler bei empfangenem Telegramm" with a traceback.
  They are no longer dispatched as device telegrams.

## Version 2.0.0-beta.5
* Log: the ESP3 log filter also drops "Ignoring ESP3 response conversion error:
  'RadioTelegram' object has no attribute 'return_code'". `eltako14bus` 2.0.9
  routes radio telegrams with a RORG other than F6/D5/A5/D2 (e.g. teach-in D4,
  usually foreign devices in range) to its response converter. The integration
  cannot use these telegrams anyway; error responses are still logged.
* Docs: fallback version is v1.6.5 (`ROLLBACK.md`); `FORK_CHANGES.md` updated
  (library fixes built in since beta.2, event names, foreign telegrams).

## Version 2.0.0-beta.4
* Fix: HA event types are v1-compatible again. With `eltako14bus` 2.x,
  `str(AddressExpression)` returns upper case, so events built from the gateway
  base ID changed from `eltako.gw_ff-b0-e9-00.…` to `eltako.gw_FF-B0-E9-00.…`.
  * Automations triggering on the old event type no longer fired.
  * With MariaDB/MySQL (case-insensitive collation) the recorder failed with
    `Duplicate entry … for key 'ix_event_types_event_type'` and lost the commit.
* `get_bus_event_type()` now always writes a base ID in lower case, as in v1.
  Gateway numbers (`gw_1`) and the source/data parts are unchanged.

## Version 2.0.0-beta.3
* Library update `eltako14bus` 2.0.6 -> 2.0.9. No change to the integration code
  apart from comments; entities, unique IDs and the config entry stay identical.
* What 2.0.7 - 2.0.9 bring (relevant for this fork):
  * `repr()` of library enums no longer raises `UnboundLocalError` (2.0.7).
  * `None` for the ESP2 message delay / ESP3 reconnect timeout selects the
    library default (2.0.9). Not used here: `message_delay` defaults to 0.01.
  * Optional bounded ESP3 transmit queue (2.0.9). Default stays unbounded.
  * New / corrected profiles (A5-20-01, A5-20-04, A5-12 encoding, A5-10-06 range
    validation on encode). Not used by this setup; A5-10-06 is sent via
    `eep_compat.py`.
* Still present in 2.0.9 and therefore still handled by the integration: reader
  busy loop and `write_timeout` 0.1 s (`library_patches.py`), unbounded ESP3
  receive/response queues and the two benign ESP3 log warnings (`gateway.py`).
* Checked: all telegrams the integration sends (A5-38-08, F6-02-01, H5-3F-7F,
  A5-10-06) and the decoding of all used profiles are byte-identical to 2.0.6.

## Version 2.0.0-beta.2
* Library fixes built into the integration (`library_patches.py`), applied at
  import time without modifying site-packages, so they are active right after
  every Core update without an extra restart:
  * eltakobus: RS485 reader loop sleeps 10 ms instead of 10 µs (CPU load),
    `write_timeout` 0.1 s -> 0.5 s.
  * The esp2_gateway_adapter / enocean fixes of v1.6.5 are inactive here
    (libraries not used by v2.x).
* `scripts/patch_libraries.sh` is only needed for Fix 5 and older versions.

## Version 2.0.0-beta.1
Library switch to `eltako14bus` 2.0.6. Entities, unique IDs and the config
entry are unchanged: going back to v1.6.4 needs no migration (see ROLLBACK.md).
* `eltako14bus==2.0.6` replaces 0.0.61; `esp2-gateway-adapter` and `enocean`
  are no longer required. USB300 / LAN use the ESP3 transport of eltakobus.
* `pyserial-asyncio` is no longer required (HA: "stops working in 2027.2").
  eltakobus imports it but the integration never uses it; a placeholder is
  registered if it is missing (`serial_compat.py`).
* ESP3: unbounded queues of eltakobus 2.0.6 limited (raw packets ~260 bytes per
  telegram, RET_OK responses per sent telegram); benign ESP3 warnings for
  RET_OK and EVENT packets filtered; errors of background send tasks logged.
* A5-10-06 (heating actuators) and F6-05-02 (smoke detectors) keep the v1
  profiles byte-identically (`eep_compat.py`); eltakobus 2.x changed A5-10-06
  on the wire.
* Corrected values from eltakobus 2.x: A5-04-03 temperature (10-bit per EEP
  spec, v1 was ~1.4 °C too high), A5-10-03 set point (+8 °C range offset).
* Restored sensor values are converted back to the native unit (wind speed was
  shown x 3.6 after every restart until the next telegram).
* `send_message` service: unsupported profiles (VLD) and out-of-range values are
  logged as errors instead of crashing / sending garbage.
* No more `device_registry.devices` mapping access (deprecated, breaks in HA
  2027.9).

## Version 1.6.4
* Order of requirements: `eltako14bus==0.0.61` is installed last. Home Assistant
  installs every requirement separately with `--upgrade`; installing
  `esp2-gateway-adapter` afterwards lifted `eltako14bus` to the newest 2.x
  version, so the first start after a Core update (or after going back from
  v2.x) ran with the wrong library until the next restart.
* `scripts/patch_libraries.sh` works with v1.6.x and v2.x: libraries that the
  installed version does not use are skipped instead of reported as errors.

## Version 1.5.10 Bugfix Covers
* Initialization problem through unknown initial position 

## Version 1.5.9 Fix to make it compatible to 2025.10
* Fixed loading configuration since changes of 2025.10

## Version 1.5.8
* Fixed dependency incompatibility with HA 2024.9

## Version 1.5.7
* Tested new devices: FB55EB, FWZ12
* Added EEP F6-01-01 and tested FMH1W

## Version 1.5.6 Added EEP A5-10-03 for current and target temperature
* Only for sensors available

## Version 1.5.5 Added message-delay for GWs as config parameter
* Added argument `message_delay` to config distance of bulk messages being translated in the gateway so that buffer overflows can be prevented.

## Version 1.5.4 Cover motion fixed
* changed min movement time from 0 to 1 so that covers won't move completely up or down.

## Version 1.5.3 Added auto-reconnect for GWs as config parameter
* Added argument `auto_reconnect` to disable auto-reconnect for all Gateways

## Version 1.5.2 BugFix for LAN Gateway Connection 
* Added argument port for LAN Gateway. Default port = 5100

## Version 1.5.1 Added into HACS list
* Added Eltako Intgration into list of HACS

## Version 1.5 MGW LAN Support
* Added support for [MGW Gateway](https://www.piotek.de/PioTek-MGW-POE) (ESP3 over LAN)

## Version 1.4.4 
* Thread sync clean up
* Lazy loading for ESP3 libs to prevent dependency issues

## Version 1.4.3 Compatibility to HA 2024.5
* 🐞 Incompatibility with HA 2024.5 fixed. (Cleaned up event loop synchronization)

## Version 1.4.2 Added EEPs A5-30-01 and A5-30-03
* Added EEPs (A5-30-01 preferred) for digital input which is used in water sensor (FSM60B)

## Version 1.4.1 Support for sending arbitrary messages
* Added Service for sending arbitrary EnOcean (ESP2) messages. Intended to be used in conjunction with [Home Assistant Automations](https://www.home-assistant.io/getting-started/automation/).
* 🐞 Fix for TargetTemperatureSensor (EEP: A5-10-06 and A5-10-12)
* 🐞 Fix for unknown cover positions and intermediate state + unit-tests added.
* Unit-Tests added and improved for EEP A5-04-01, A5-04-02, A5-10-06, A5-10-12, A5-13-01, and F6-10-00.
* EEP A5-04-03 added for Eltako FFT60 (temperature and humidity)
* EEP A5-06-01 added for light sensor (currently twilight and daylight are combined in one illumination sensor/entity)
* Bug fixes in EEPs (in [eltako14bus library](https://github.com/grimmpp/eltako14bus))

## Version 1.4.0 ESP3 Support (USB300)
* Docs about gateway usage added.
* Added EEPs F6-02-01 and F6-02-02 as sender EEP for lights so that regular switch commands can be sent from Home Assistant.
* &#x26A0; Changed default behavior of switches and lights to 'direct pushbutton top on' and 'left rocker' for sender EEP F6-02-01/-02
* Logging prettified.
* Added library for ESP3 (USB300 Support) => [esp2_gateway_adapter](https://github.com/grimmpp/esp2_gateway_adapter)
* Better support for Teach-In Button

## Version 1.3.8 Fixes and Smaller Improvements
* Fixed window handle F6-10-00 in binary sensor
* Added better tests for binary sensors
* Fixed covers which behaved differently after introducing recovery state feature.
* Added additional values (battery voltage, illumination, temperature) for A5-08-01 as sensor
* Occupancy Sensor of A5-08-01 added as binary sensor
* Improved ESP3 adapter for USB300 support. Sending telegrams works now but actuators are not accepting commands for e.g. lights - EEP: A5-38-08 😥
* Teach-In buttons for lights, covers, and climate are available.
* Static 'Event Id' of switches (EEP: F6-02-01 and F6-02-02) is displayed on entity page.
* Docs about how to use logging added.
* Updated docs about how to trigger automations with wall-mounted switches.

## Version 1.3.7 Restore Device States after HA Restart
* Trial to remove import warnings 
  Reported Issue: https://github.com/grimmpp/home-assistant-eltako/issues/61
* &#x1F41E; Removed entity_id bug from GatewayConnectionState &#x1F41E; => Requires removing and adding gateway again ❗
* Added state cache of device entities. When restarting HA entities like temperature sensors will show previous state/value after restart. 
  Reported Feature: https://github.com/grimmpp/home-assistant-eltako/issues/63

## Version 1.3.6 Dependencies fixed for 1.3.5
* &#x1F41E; Wrong dependency in manifest &#x1F41E; 

## Version 1.3.5 Prevent Message overflow for FGW14-USB
* Added info field for which button of a wall-mounted switch was pushed down
* Added static info filed for device id 
* Fixes for ESP3 to ESP2 messages converter (Still not stable)
* Message delay added to eltako14bus so that buffer overflow in FGW14-USB gets prevented. (When sending many messages, messages get lot.)

## Version 1.3.4 Improved FTS14EM and Gateway Support
*  &#x1F41E; ESP3 Serial Communicator bug fix  &#x1F41E; 
*  Support for FTS14EM sending switches (EEP: F6-02-01, F6-02-02) and contacts (EEP: D5-00-01) telegram. (There are different FTS14EM versions sending different message types. Depending on that you need to choose the correct EEP)
*  Added sender_eep A5-38-08 support for swtiches
*  Filter for EltakoPoll messages inserted so that those messages won't span the whole Home Assistant bus.
*  Gateway reconnect button added.
*  Info fields added for Gateway (Id, Base Id, Serialo Port Path, Connected State, Last Received Message Timestamp, Received Message Count)

## Version 1.3.3 Added Temp and Humidity (EEP A5-04-01) and Occupancy Sensor (EEP A5-07-01)
* Added support for EEP A5-04-01 and A5-07-01
* Wrapper for ESP3 serial communication added. (It can automatically reconnect as well.) (Experimental Support)
* Converter for ESP3 to ESP2 messages added

## Version 1.3.2 Correction of Window Handle Positions (EEP F6-10-00)
*  &#x1F41E; Fixed Bug &#x1F41E;: Window handle status was not evaluated correctly

## Version 1.3.0 Reliable Serial Communication
* Switched to new **serial communication which automatically reconnect** in case of temporary connection/serial port loss.
  E.g. USB cable can be disconnected and plugged back in again and it will automatically reconnect without manual HA restart.

## Version 1.2.4 GUI for Automatic Generation of Configuration
* Device and sensor discovery and automatic generation of configuration improved and GUI added (See [docs](./eltakodevice_discovery/readme.md))
* &#x1F41E; Fixed Bug &#x1F41E;: Device names fixed.
* Improved config flow
* Support for serial over ethernet added

## Version 1.2.3 Improvements in Device Discovery
* &#x1F41E; Fixed Bug &#x1F41E;: Entity grouping for devices were broken.
* Eltako FMZ14 is working and tested ([Multifunction Time Relay](https://www.eltako.com/fileadmin/downloads/en/_bedienung/FMZ14_30014009-2_gb.pdf))
* Adjusted and extended [device discovery](./eltakodevice_discovery/readme.md) to multi-gateway support
* Windows support for device discovery added
* Device discovery detects base id of FAM14 automatically
* Device discovery detects a few registered sensors and puts them into the auto generated configuration.

## Version 1.2.2 Support for Multiple Gateways
* Full support for gateway [Eltako FAM-USB](https://www.eltako.com/en/product/professional-standard-en/three-phase-energy-meters-and-one-phase-energy-meters/fam-usb/)
* Target temperature synchronization between climate panel in Home Assistant and thermostat implemented.
* BaseId validation for gateways introduced. It will show warnings as output logs.
* Device Id can be displayed in device name optionally.
* Home Assistant eventing prepared to support more than one gateway
* Introduced ids for gateways.
* Manual installation of multiple gateways/hubs implemented. 
* **&#x26A0; Breaking Changes &#x26A0;**
  * All devices get a new identifier. Unfortunately, all devices need to be deleted and recreated. History of data gets lost!!!
  * Configuration: 'id' in 'gateway' is mandatory. See [docs](./docs/update_home_assistant_configuration.md)
  * Events in Home Assistant for switch telegrams have got different event_ids. This affects automations reacting on old event ids. See [docs](./docs/rocker_switch/readme.md)

## Version 1.1.3
* Added read-only support for gateway [Eltako FAM-USB](https://www.eltako.com/en/product/professional-standard-en/three-phase-energy-meters-and-one-phase-energy-meters/fam-usb/)

## Version 1.1.2
* Docs for configuration added
* USB port for serial communication can be configured in gateway section.
* Configuration keys were made consistent. Replaced '-' through '_'. This change may require adaptation to existing configurations.

## version 1.1.1 - BugFix
* Problems with general-settings in configuration file.

## version 1.1.0 - Heating and Cooling
* Change file introduced
* **Climate Panel introduced** incl. support for actors like FAE14, FHK14, F4HK14, F2L14, FHK61, FME14 and EEP A5-10-06 as well as control panels like FTAF55ED.
* Docs for Climate Panel/Heating and Cooling
* Refactoring
  * Introduced many explicit types.
  * Logging improved
* Prepared config for other gateway types. (Currently supported Eltako fam14 and fgw14-usb)
* Support of different gateways e.g. enOcean USB300 with different protocol version (ESP3)
* Added teach-in buttons for climate and temperature controller
* Added Air Quality Sensor with EEP A5-09-0C for e.g. FLGTF
* Integrate Eltako FUTH ([Wireless thermo clock/hygrostat](https://www.eltako.com/fileadmin/downloads/en/_bedienung/FUTH65D_12-24VUC_30065741-1_gb.pdf))
  * Temperature synchronization with FUTH and Home Assistant Climate (temperature controller) not yet properly working.
* Fast status change added. You can set per configuration is you want to wait for actuator response or if you directly want to see the status change in HA.

## Version 1.0.0 Baseline

