# Änderungen gegenüber dem Original (grimmpp)

Dieser Fork basiert auf **[grimmpp/home-assistant-eltako](https://github.com/grimmpp/home-assistant-eltako)**,
Stand Tag **`v1.5.10-bugfix-covers`** (Commit `58505a9`, Dezember 2025). Der `main`-Branch
des Originals enthält bereits Inhalte der Version 2.0-alpha, die mit diesem Stand nicht kompatibel sind.

- **Branch:** `baetzmr-patches`
- **Kompletter Diff:** [v1.5.10-bugfix-covers...baetzmr:baetzmr-patches](https://github.com/grimmpp/home-assistant-eltako/compare/v1.5.10-bugfix-covers...baetzmr:baetzmr-patches)
- **Umfang:** 13 Integrationsdateien, davon eine neu, rund +680 / −260 Zeilen (ohne reine Whitespace-Änderungen)
- **Domain bleibt `eltako`:** Eine bestehende YAML-Konfiguration, Config-Entries und Entities werden 1:1 übernommen.

Getestet im Dauerbetrieb mit HA Core 2026.x (Python 3.14), einem **FGW14-USB** (RS485-Bus)
und einem **USB300** (EnOcean-Funk) parallel.

---

## v2.0: Bibliothek eltako14bus 2.x

Ab v2.0 nutzt der Fork `eltako14bus` 2.x statt 0.0.61 (beta.1/beta.2: 2.0.6, ab beta.3: 2.0.9). Die Architektur des Forks bleibt
gleich. Entities, Unique-IDs und der Config-Eintrag sind identisch zu v1.6.x, ein Wechsel
zwischen v1.6.4 und v2.0 geht ohne Migration (siehe `ROLLBACK.md`).

| Thema | v1.6.x | v2.0 |
|---|---|---|
| Bibliothek | `eltako14bus` 0.0.61 + `esp2-gateway-adapter` + `enocean` | `eltako14bus` 2.0.9 |
| USB300 / LAN | `esp2-gateway-adapter` (Fix 2 nötig) | ESP3-Transport von eltakobus |
| `pyserial-asyncio` | indirekt über den Adapter | nicht mehr nötig (`serial_compat.py`) |
| A5-10-06 (Heizung) | Bibliothek | eigene, byte-identische v1-Klasse (`eep_compat.py`) |
| F6-05-02 (Rauchmelder) | `eep_smoke.py` | unverändert `eep_smoke.py` |
| A5-04-03 Temperatur | ~1,4 °C zu hoch (Formelfehler) | nach EEP-Spezifikation |
| A5-10-03 Sollwert | 8 °C zu niedrig | mit Bereichs-Offset 8–30 °C |

**Was eltakobus 2.x ändert und wie v2.0 damit umgeht** (geprüft mit 2.0.6 und 2.0.9):
- **ESP3-Speicherleck:** Jedes empfangene Paket (rund 260 Byte) und jede `RET_OK`-Antwort
  auf ein gesendetes Telegramm landet in einer unbegrenzten Queue, die niemand liest.
  `gateway.py` ersetzt sie durch eine verwerfende bzw. begrenzte Queue.
- **Log-Meldungen:** `RET_OK` ohne Nutzdaten und EVENT-Pakete erzeugen in 2.0.6 bis 2.0.9 je eine
  Warnung, also eine pro gesendetem Telegramm. Ein Filter unterdrückt genau diese zwei.
  Antworten mit Fehlercode bleiben sichtbar.
- **Sendefehler:** `send()` wirft einen `ValueError`, wenn ein Telegramm nicht nach ESP3
  umgewandelt werden kann. Solche Fehler werden jetzt geloggt statt verschluckt.
- **A5-10-06:** In 2.x sind Enum-Namen, Konstruktor und die Bytes auf dem Bus anders
  (DB3 0x70/0x30/0x50/0x10, Status 0x80). Der Fork sendet weiterhin exakt die Telegramme
  von v1.6.x. Geprüft mit 96 Kodier- und 5 Dekodierfällen.
- **`repr()`** der neuen Enums wirft in 2.0.6 einen `UnboundLocalError` (in 2.0.7 behoben). Nicht betroffen,
  da die Enums über `eep_compat.py` nicht verwendet werden.
- **Busy-Loop** (`time.sleep(.00001)`) und `write_timeout=0.1` sind auch in 2.0.9 noch
  drin. Ab 2.0.0-beta.2 wendet die Integration die Korrekturen selbst an
  (`library_patches.py`), das Patch-Skript ist dafür nicht mehr nötig.
- **Event-Namen:** `str(AddressExpression)` liefert in 2.x Großbuchstaben. Damit Automationen
  und Recorder-Einträge passen, schreibt `get_bus_event_type()` die Base-ID seit beta.4 wieder
  klein wie in v1 (`eltako.gw_ff-b0-e9-00.…`).
- **Fremde Funktelegramme:** Telegramme mit anderer RORG als F6/D5/A5/D2 (z. B. Teach-in D4)
  landen in 2.0.9 im Antwort-Konverter und erzeugen „Ignoring ESP3 response conversion error:
  'RadioTelegram' object has no attribute 'return_code'“. Die Integration kann sie ohnehin
  nicht verwenden; der ESP3-Logfilter blendet die Meldung seit beta.5 aus.

**Weitere Korrekturen in v2.0** (betreffen auch v1.6.x):
- Beim Wiederherstellen nach einem Neustart wurde der angezeigte Wert (z. B. km/h) als
  Rohwert (m/s) übernommen. Die Windgeschwindigkeit der FWS61 stand dadurch bis zum
  nächsten Telegramm auf dem 3,6-Fachen. Jetzt wird in die Rohwert-Einheit zurückgerechnet.
- Zugriff auf `device_registry.devices` als Mapping entfernt (in HA 2026.12 veraltet,
  funktioniert ab 2027.9 nicht mehr).
- Dienst `send_message`: VLD-Profile und Werte außerhalb des gültigen Bereichs werden
  sauber als Fehler gemeldet.
- Testsuite: `test_gateway.py` ersetzte `_init_bus` und `asyncio.get_event_loop` global und
  verfälschte damit alle folgenden Tests.

**Geprüft:**
- Testsuite unter Python 3.13 (HA 2026.2) und Python 3.14 (HA 2026.12): keine neuen Fehler
  gegenüber v1.6.3.
- Echtes HA 2026.12.0 mit simuliertem FGW14 und USB300: Setup, Telegramme, Schalten,
  Neuladen und Herunterfahren. Alle 317 Zustände sind identisch zu v1.6.3, außer der
  korrigierten A5-04-03-Temperatur. Auf dem FGW14 sendet v2.0 byte-identisch zu v1.6.3.
- Update v1.6.4 → v2.0 und Rollback v2.0 → v1.6.4 mit Paketinstallation durch HA:
  jeweils nach einem Start korrekt.

## v2.1: Telegramm-Monitor (Panel „Eltako“)

Optionales Admin-Panel in der Seitenleiste, standardmäßig aus:

```yaml
eltako:
  general_settings:
    enable_panel: true
```

- **Gateways:** Verbindung, Telegramme pro Minute, Summen, letzte Aktivität, konfigurierte Geräte.
- **FAM14-Bus:** Poll-Rate und die Bus-Positionen, die der FAM14 abfragt (Grundlage für einen
  passiven Busscan), dazu Discovery-Antworten mit Position, Kanalzahl und Modell.
- **Unbekannte Absender:** Adressen, die Telegramme schicken, aber nicht konfiguriert sind.
- **Live-Telegramme** beider Gateways in beide Richtungen, mit Gerätename und dekodierten Werten,
  Filter, Pause und Detailansicht.
- **Ab beta.2:** Geräte gelten als bekannt, wenn sie an irgendeinem Gateway konfiguriert sind.
  Dasselbe Telegramm an mehreren Gateways wird zu einem Ereignis zusammengefasst (mit Versatz).
  Die FAM14-Funk-ID (Base-ID + Bus-Position) wird aus dem Verkehr gelernt.
- **Tab „Empfang“:** pro Gerät, welcher Anteil seiner Telegramme an welchem Gateway ankommt.
- **Tab „Bus“:** Aktoren am 14er-Bus, erkannt an ihren Statusmeldungen, abgeglichen mit der
  Konfiguration. Funktioniert auch ohne FAM14-Polls, der Bus wird nie gesperrt.
- **Ab beta.3 – Repeater:** Der Wiederholungszähler im Status-Byte zeigt pro Gerät und Gateway,
  was direkt und was nur über einen Repeater ankommt („Repeater nötig“ / „zusätzlich“ /
  „nicht beteiligt“), dazu die Signalstärke in dBm (USB300). Eigene, zurückgehörte Telegramme
  sind als Echo gekennzeichnet. Die FAM14-Funk-ID wird gespeichert.
- **Ab beta.4 – Tab „Geräte“:** Alle Geräte als Karten nach Bereich, mit Zustand im Klartext und
  letzter Meldung. „Bitte prüfen“ zeigt Geräte, die länger still sind als üblich (Rauchmelder
  25 h, andere Sensoren gelernt; Aktoren, Taster und Tracker nie). Nur Anzeige, kein Schalten.
  Der Tab „Empfang“ nennt Anzahlen statt Prozente und urteilt erst ab 10 Telegrammen.

Technik: `monitor.py` hält die letzten 1000 Telegramme im Speicher (nichts in der Datenbank).
Im Bus-Thread wird nur unter einem Lock gezählt und angehängt, ohne I/O und ohne Dekodierung.
Der Aufruf ist doppelt gekapselt, ein Fehler im Monitor kann kein Telegramm kosten.
Dekodiert wird erst im Event-Loop, wenn das Panel die Daten anfordert.

Nebenbei behoben: Bus-Steuertelegramme mit Bus-Position statt 4-Byte-Adresse (z. B.
Discovery-Antwort) erzeugten bisher „Fehler bei empfangenem Telegramm“ mit Traceback.

## Inhalt

1. [Neue Geräte](#1-neue-geräte)
2. [Rollläden / Jalousien (cover.py)](#2-rollläden--jalousien-coverpy)
3. [Gateway: Stabilität und Thread-Sicherheit](#3-gateway-stabilität-und-thread-sicherheit)
4. [Adressbezogene Event-Verteilung](#4-adressbezogene-event-verteilung)
5. [Kompatibilität mit aktuellen HA-Versionen](#5-kompatibilität-mit-aktuellen-ha-versionen)
6. [Kleinere Fehlerbehebungen](#6-kleinere-fehlerbehebungen)
7. [Bibliotheks-Patches (patch_libraries.sh)](#7-bibliotheks-patches-patch_librariessh)
8. [Verhaltensänderungen, die man kennen sollte](#8-verhaltensänderungen-die-man-kennen-sollte)
9. [Bekannte offene Punkte](#9-bekannte-offene-punkte)
10. [Übersicht nach Datei](#10-übersicht-nach-datei)

---

## 1. Neue Geräte

### AFRISO ASD20 Funk-Rauchmelder (EEP F6-05-02) – *neu*

`eltakobus` kennt das Profil F6-05-02 nicht. Die neue Datei `eep_smoke.py` registriert es als
Ableitung von F6-02-01, denn mechanisch ist es ein RPS-Telegramm. Danach funktioniert
`EEP.find('F6-05-02')`. In `schema.py` ist F6-05-02 als erlaubtes Binary-Sensor-EEP eingetragen.

Pro Rauchmelder entstehen **drei Binary-Sensoren**:

| Entity | device_class | Verhalten |
|---|---|---|
| `<Name> Alarm` | `smoke` | Datenbyte `0x10` schaltet ein. Aus geht der Sensor bei `0x00` oder automatisch nach **30 s** ohne erneutes Alarm-Telegramm. |
| `<Name> Batterie schwach` | `battery` | `0x30` schaltet ein, `0x00` schaltet aus |
| `<Name> Online` | `connectivity` | Jedes Telegramm schaltet ein. Aus geht der Sensor nach **25 h** ohne Telegramm (der Melder sendet regelmäßig ein Lebenszeichen). |

```yaml
binary_sensor:
  - id: ff-xx-xx-xx       # Funk-ID des Rauchmelders
    eep: F6-05-02
    name: Rauchmelder Flur
```

### Piotek-Tracker / Präsenzmelder (EEP A5-07-01) – *neu*

Für A5-07-01-Geräte entstehen jetzt **zwei Entities**:

| Entity | Verhalten |
|---|---|
| `<Name> Anwesenheit` | Ein 4BS-Telegramm (org `0x07`) schaltet ein. Aus geht der Sensor nach **90 s** ohne weiteres Telegramm. Der Timer wird bei jedem Telegramm neu gestartet. |
| `<Name> Button` | Reagiert nur auf RPS-Telegramme (org `0x05`): `0x70` = gedrückt, `0x00` = losgelassen |

Beide Entities verarbeiten Telegramme thread-sicher im HA-Event-Loop (`hass.add_job`).

> ⚠️ Diese Weiche gilt für **alle** Geräte mit `eep: A5-07-01`, siehe [Abschnitt 8](#8-verhaltensänderungen-die-man-kennen-sollte).

---

## 2. Rollläden / Jalousien (cover.py)

Die Cover-Logik wurde für FSB14/FSB61-Aktoren weitgehend neu geschrieben.

**Telegrammbasierte Position statt Interpolation:** Während der Fahrt zeigt die Entity nur
„öffnet“ bzw. „schließt“. Die genaue Prozentposition kommt erst mit dem Stopp-Telegramm des
Aktors (Laufzeit und Richtung) bzw. mit `0x50` (zu) oder `0x70` (auf). Eine Live-Interpolation
wurde getestet und wegen zu großer Ungenauigkeit verworfen.

**Optimistischer Endzustand:** Der Aktor meldet die Endlage erst, wenn die gesendete Laufzeit
inklusive Sicherheitsaufschlag abgelaufen ist, also einige Sekunden nach dem Erreichen des
Anschlags. Damit „schließt“ nicht so lange stehen bleibt, setzt die Integration den Endzustand
optimistisch, sobald die erwartete Fahrzeit plus 0,5 s vorbei ist. Das reale Telegramm kommt
danach trotzdem und hat das letzte Wort. Ein neuer Befehl, ein Stopp oder ein echtes
Telegramm macht einen noch laufenden Timer wirkungslos. Dafür sorgt eine Sequenznummer, die
ohne Thread-übergreifendes Abbrechen auskommt. Das funktioniert auch bei Fahrten, die über
einen Wandtaster gestartet wurden.

**Dynamische Laufzeit:** Statt immer `time_opens + 1` wird nur die Restfahrzeit von der
aktuellen Position bis zum Anschlag gesendet, plus ein Sicherheitsaufschlag von mindestens 3 s
bzw. 10 % der Gesamtlaufzeit. Die Obergrenze bleibt `time_opens + 1`.

**Startbestätigung (ab 1.6.2):** Jeder Fahrbefehl muss vom Aktor innerhalb von 3 s mit seinem
Start-Telegramm (`0x01` auf / `0x02` ab) bestätigt werden. Erst danach wird der optimistische
Endzustand scharf geschaltet. Fehlt die Bestätigung, wird ein Befehl in eine Endlage einmal
wiederholt. Ein Befehl in eine Zwischenposition wird nicht wiederholt, weil er sonst zu weit
fahren könnte, wenn nur die Bestätigung verloren ging. Bleibt die Bestätigung aus, wird der
Fahrzustand zurückgesetzt und eine Warnung geloggt. HA zeigt also nie eine Fahrt an, die der
Aktor nicht quittiert hat.

**Laufzeit in 100-ms-Schritten (ab 1.6.3):** Fahrbefehle übertragen die Laufzeit in
Zehntelsekunden (DB3/DB2 = Laufzeit in 0,1 s, DB1 = Befehl, DB0 = `0x0A`) statt in ganzen
Sekunden. `eltakobus` 0.0.61 kann dieses Format nicht erzeugen, deshalb baut `cover.py` das
Telegramm selbst.
- **Zwischenpositionen** werden nicht mehr auf ganze Sekunden gerundet. Bei 30 s Fahrzeit lag
  der Fehler bisher bei bis zu ±1,7 % pro Fahrt, jetzt bei höchstens ±0,17 %.
- **Neigung (Tilt)** wird als ein Befehl mit Laufzeit gesendet, der Aktor stoppt selbst. Das
  `asyncio.sleep` mit anschließendem Stopp-Telegramm entfällt und damit die Ungenauigkeit durch
  Event-Loop- und Bus-Latenzen. Die Tilt-Position kommt aus dem Stopp-Telegramm des Aktors.
  Bleibt es aus, wird der Fahrzustand nach Laufzeit + 5 s zurückgesetzt. Bei unbekannter
  Tilt-Position startet die Berechnung an der Endlage gegenüber der Fahrtrichtung.
- **Echo-Erkennung:** Im 100-ms-Format ist ein Befehl byte-gleich mit dem Stopp-Telegramm des
  Aktors. Ein identisches Telegramm gilt deshalb nur dann als Echo des eigenen Befehls, wenn es
  früher eintrifft, als der Aktor die Fahrt überhaupt beendet haben kann (Hälfte der Laufzeit,
  höchstens 1 s). Relevant ist das nur, wenn Sender-ID und Geräte-ID gleich sind.
- Der Stopp-Befehl bleibt im Sekunden-Format.
- Zurück zum alten Verhalten: `EltakoCover._RUNTIME_IN_100MS = False`.

**Weitere Änderungen:**
- Die Zielpositionen 0 % und 100 % laufen über `open_cover` / `close_cover`, inklusive
  optimistischem Endzustand.
- Ist die Position unbekannt, fährt der Rollladen ganz auf oder zu, statt mit `None` zu rechnen
  (vorher ein `TypeError`).
- Das Stopp-Telegramm setzt den Fahrzustand immer zurück, auch wenn keine Laufzeiten konfiguriert sind.
- Beim Wiederherstellen nach einem Neustart bleibt die gespeicherte Position erhalten. Vorher
  wurde sie hart auf 0 oder 100 gesetzt. Ein beim Neustart hängengebliebenes „öffnet/schließt“
  wird zurückgesetzt.
- Neigung (Tilt): `set_cover_tilt_position` ist jetzt async und nutzt `asyncio.sleep` statt
  `time.sleep`. Vorher wurde ein Executor-Thread blockiert. Die Tilt-Position wird nur noch
  gesetzt, wenn `time_tilts` konfiguriert ist.
- Neue Attribute: `measured_time_opens` / `measured_time_closes` (die Fahrzeit der letzten
  Fahrt laut Aktor-Telegramm) sowie `configured_time_opens` / `configured_time_closes`.
- `open_cover`, `close_cover` und `stop_cover` setzen den Fahrzustand jetzt **immer**, nicht
  nur bei `fast_status_change: true`.

---

## 3. Gateway: Stabilität und Thread-Sicherheit

**Kein Absturz des Empfangs-Threads mehr:** `_callback_receive_message_from_serial_bus` ist
komplett in `try/except` gekapselt. Telegramme ohne Adresse (ACKs, Base-ID-Antworten und
andere reine `ESP2Message`-Objekte) werden per `getattr(message, "address", None)` übersprungen.
Vorher brachte ein solches Telegramm mit einem `AttributeError` den USB300-Lesethread zum
Absturz, und das Gateway war bis zum Neustart taub.

**Thread-sicherer Zugriff auf den Event-Loop:** Die Callbacks der seriellen Schnittstelle
laufen in einem eigenen Thread. Alle Aufrufe in den HA-Event-Loop laufen jetzt über
`asyncio.run_coroutine_threadsafe(...)` bzw. `loop.call_soon_threadsafe(...)` statt
`hass.create_task(...)`. Das betrifft Senden, Nachrichtenzähler, „letzte Nachricht“ und den
Verbindungsstatus. Neuere HA-Versionen werten `create_task` aus fremden Threads als Fehler.

**Nicht blockierender Start und Entladen:**
- Der Bus wird nicht mehr im Konstruktor initialisiert, sondern in `async_setup()` über
  `hass.async_add_executor_job(self._init_bus)`. Das Öffnen der seriellen Schnittstelle
  blockiert den Event-Loop nicht mehr.
- `unload()` ruft kein `bus.join()` mehr auf. Das blockierte den Event-Loop beim Entladen
  und beim Herunterfahren.
- `async_unload_entry` entlädt zuerst sauber alle Plattformen (`async_unload_platforms`) und
  stoppt erst danach das Gateway.
- Der Reconnect-Button führt `gateway.reconnect()` im Executor aus.

**Sauberes Herunterfahren (ab 1.6.3):** Kommt beim Herunterfahren von HA noch ein spätes
Telegramm vom USB300 an, führte das bisher zu `RuntimeError: Event loop is closed` im Log.
- Ein Listener auf `EVENT_HOMEASSISTANT_STOP` entlädt das Gateway, bevor der Event-Loop
  geschlossen wird.
- Alle Übergaben aus dem Lesethread an den Event-Loop laufen über zwei Helfer
  (`_run_coroutine_in_loop`, `_call_soon_in_loop`). Sie prüfen vorher `is_closed()` und das
  Stopp-Flag und fangen ein `RuntimeError` ab, falls der Loop genau dazwischen schließt. Das gilt
  für Empfang, Senden, Nachrichtenzähler, „letzte Nachricht“ und jetzt auch für
  `_fire_connection_state_changed_event`, das die Bibliothek direkt aus ihrem Thread aufruft.
- Solche Telegramme werden nur noch auf DEBUG-Ebene geloggt.
- Der Event-Loop wird aus `hass.loop` übernommen statt über `asyncio.get_event_loop()`.

**Senden robuster:** Ein Fehler beim Senden verwirft nur das betroffene Telegramm und loggt
es. `msg.serialize().hex()` wird nur berechnet, wenn Debug-Logging aktiv ist.

---

## 4. Adressbezogene Event-Verteilung

Im Original ging **jedes** empfangene Telegramm per Dispatcher an **alle** Entities eines
Gateways, und jede Entity prüfte selbst, ob die Adresse zu ihr passt. Bei großen
Installationen sind das tausende Callbacks pro Minute.

Jetzt verteilt das Gateway Telegramme auf ein adressbezogenes Signal
(`<signal>.<adresse>`). Jede Entity registriert sich nur für ihre eigenen
`listen_to_addresses`. Die Adressprüfung in `_message_received_callback` entfällt.

Zusätzlich: `should_poll = False` für alle Eltako-Entities. Die Integration ist rein
push-basiert, das Polling war wirkungslos und kostete nur Rechenzeit.

Betroffen sind `gateway.py`, `device.py` und `climate.py` (Klima-Callback unterscheidet jetzt
sauber zwischen Aktor und Thermostat).

---

## 5. Kompatibilität mit aktuellen HA-Versionen

- **`via_device` → `via_device_id`:** HA meldet `via_device=(DOMAIN, identifier)` als
  veraltet (wird ab 2027.8 entfernt). Das Gateway merkt sich jetzt seine eigene Device-ID aus
  `async_get_or_create` (neue Property `gateway.device_id`). Die Geräte verweisen per
  `via_device_id` darauf. Bei den Gateway-eigenen Entities (Verbindungsstatus, Zähler,
  Info-Felder, Reconnect-Button) wurde der Selbstverweis entfernt.
- **`LOGGER.warn` → `LOGGER.warning`** in allen Dateien (`warn` ist veraltet). Dabei wurden
  einige kaputte Log-Meldungen repariert, z. B. f-Strings ohne `f` oder `%s` ohne Argument.
- **Klima-Controller:** Der Update-Task wird nicht mehr im Konstruktor mit
  `asyncio.ensure_future` gestartet, sondern in `async_added_to_hass`. Beim Entfernen der
  Entity wird er sauber abgebrochen (`async_will_remove_from_hass`).
- **Nachrichtenzähler (`Received Messages per Session`):** StateClass `TOTAL_INCREASING` →
  `MEASUREMENT`, ungültige Unit-Felder wurden entfernt. Der Zähler beginnt pro Sitzung bei 0,
  was mit `TOTAL_INCREASING` zu falschen Statistiken führte.
- **Klima-Controller – `native_*`-Temperaturen (HA 2026.11):** `_attr_current_temperature`,
  `_attr_target_temperature` und `_attr_temperature_unit` heißen jetzt `_attr_native_*`, auch
  die Lesezugriffe nutzen `native_current_temperature` / `native_target_temperature`. Die alten
  Namen fallen mit HA 2027.11 weg. `async_set_temperature` stürzt nicht mehr mit `TypeError`
  ab, wenn noch keine Ist-Temperatur bekannt ist. **Mindestversion: HA 2026.11.0** (`hacs.json`).

---

## 6. Kleinere Fehlerbehebungen

- **FWS61-Wetterstation (ab 1.6.1):** A5-13-Telegramme mit einem anderen Identifier als `0x01`/`0x02`
  und Teach-in-Telegramme werden vor dem Dekodieren verworfen. Vorher erzeugte ein Telegramm mit
  Identifier `0x0` mehrere „Could not decode message“-Meldungen gleichzeitig.
- **`config_helpers.py`:** Veränderliche Standardargumente (`=[]`) durch `None` ersetzt.
  `general_settings` wird jetzt auf eine Kopie der Standardwerte gemergt, statt sie zu ersetzen
  oder zu verändern. Fehlende Schlüssel in der Konfiguration führen so nicht mehr zu einem `KeyError`.
- **Validierung:** Gateway-eigene Entities (Reconnect-Button, Info-Sensoren) werden nicht mehr
  als Aktoren validiert. Das hatte falsche Warnungen „wrong sender/device id“ erzeugt.
  `dev_id_validation_by_transmitter` akzeptiert bei Transceivern jede ID.
- **Licht:** Fehlt beim Wiederherstellen der Helligkeitswert, wird bei eingeschaltetem Licht
  255 angenommen. Ein Fehler beim Wiederherstellen bricht den Start der Entity nicht mehr ab.
  Dimmer-Telegramme mit unerwartetem `org` werden ignoriert, statt Fehler auszulösen.
- **Binary-Sensor:** Ein Fehler beim Debug-Logging (`json.dumps` auf nicht serialisierbare
  Werte) verwirft kein erfolgreich dekodiertes Telegramm mehr.
- **Verbindungsstatus-Sensor:** Registriert keinen unnötigen Bus-Listener mehr und stellt nur
  den letzten Zustand wieder her.

---

## 7. Bibliotheks-Patches (patch_libraries.sh)

**Ab 2.0.0-beta.2 in der Integration eingebaut:** Fix 1–4 wendet die Integration beim Laden
selbst an ([`library_patches.py`](custom_components/eltako/library_patches.py)), ohne Dateien
in site-packages zu ändern. Damit gelten sie sofort nach jedem Core-Update, und es gibt kein
Zeitfenster mehr, in dem die ungepatchte Bibliothek schon geladen ist (Symptom: USB300-Thread
stirbt mit `AttributeError: 'RadioPacket' object has no attribute 'response'`, obwohl die Datei
auf der Platte bereits gepatcht ist). Für USB300/LAN fängt die Integration außerdem jede
Exception eines einzelnen ESP3-Pakets ab, damit der Empfangs-Thread weiterläuft. Das Skript
wird nur noch für 2.0.0-beta.1 und älter gebraucht. Läuft es weiter, schadet das nicht. Fix 5 bleibt
Sache des Skripts.

**Reihenfolge der Abhängigkeiten (ab 1.6.4):** Home Assistant installiert jede
Abhängigkeit aus `manifest.json` einzeln mit `uv pip install --upgrade`. Kommt
`esp2-gateway-adapter` nach `eltako14bus==0.0.61`, hebt `--upgrade` dessen
Abhängigkeit `eltako14bus>=0.0.46` sofort wieder auf die neueste Version (2.x) an.
Der erste Start nach einem Core-Update lief dadurch mit der falschen Bibliothek, erst
der nächste Neustart korrigierte das. Seit 1.6.4 steht `eltako14bus==0.0.61` deshalb
an letzter Stelle. Getestet mit HA 2026.12: Nach einem Start ist 0.0.61 aktiv.

**Skript für v1 und v2 (ab 1.6.4):** Fix 2 (`esp2_gateway_adapter`) und Fix 3
(`enocean`) sind optional. Fehlt die Bibliothek (unter v2.x normal), überspringt das
Skript den Fix, statt einen Fehler zu melden.

Einige Fehler liegen nicht in der Integration, sondern in den von HA installierten
Bibliotheken `eltakobus`, `esp2_gateway_adapter` und `enocean`. Der Marketplace kann sie nicht
ausliefern, und HA setzt sie bei jedem Core-Update zurück. Das Skript
[`scripts/patch_libraries.sh`](scripts/patch_libraries.sh) spielt sie automatisch wieder ein:

| Fix | Bibliothek | Wirkung |
|---|---|---|
| 1 | eltakobus | Behebt den **Busy-Loop**, der dauerhaft hohe CPU-Last erzeugt (10 µs → 10 ms Sleep) |
| 2 | esp2_gateway_adapter | `hasattr`-Guard: **USB300-Empfangsthread stürzt nicht mehr ab** |
| 3 | enocean | Unterdrückt die `XMLParsedAsHTMLWarning` (kosmetisch) |
| 4 | eltakobus | `write_timeout` 0,1 s → 0,5 s, **weniger Sende-Timeouts** |
| 5 | – | Optional, nur ohne Marketplace: stellt Integrationsdateien aus Master-Kopien wieder her (Standard: aus) |

Einrichtung, Voraussetzungen und Ablauf nach einem Core-Update: **[scripts/README.md](scripts/README.md)**

> **Empfehlung:** Ab 2.0.0-beta.2 nicht mehr nötig (siehe oben). Für ältere Versionen gilt:
> Ohne Fix 1 und Fix 2 laufen USB300-Gateways instabil, und die CPU-Last ist deutlich erhöht.

---

## 8. Verhaltensänderungen, die man kennen sollte

- **A5-07-01 wird immer als Piotek-Tracker behandelt.** Jedes Gerät mit `eep: A5-07-01` bekommt
  die zwei Entities „Anwesenheit“ (90-s-Auto-Off) und „Button“ statt des bisherigen einzelnen
  Occupancy-Sensors. Für andere Präsenzmelder mit diesem EEP passt das unter Umständen nicht.
  Die Entity-IDs ändern sich, und die alte Entity wird verwaist.
- **Cover-Fahrzustand unabhängig von `fast_status_change`:** Auf/Zu/Stopp setzen „öffnet“ bzw.
  „schließt“ sofort, auch bei `fast_status_change: false`. Nur Zwischenpositionen und Tilt
  richten sich weiter nach der Einstellung.
- **Rauchmelder-Entities** werden auf Deutsch benannt („Alarm“, „Batterie schwach“, „Online“),
  ebenso die Tracker-Entities.
- Einige neue Log-Meldungen sind auf Deutsch.

---

## 9. Bekannte offene Punkte

- **FSB14-Wendeautomatik:** Ist am FSB14 die Wendeautomatik aktiv, dreht der Aktor nach dem
  Schließen kurz zurück und meldet diese Laufzeit. Die Position steht danach auf 1–3 % statt 0 %
  (upstream Issue #221).
- **`hvac_action` des Klima-Controllers** wird nie gesetzt. Das Idle-Bit im ausgehenden
  A5-10-06-Telegramm ist deshalb immer `False` (upstream Issue #220).
- **FSB14-Endlage:** Der Aktor sendet das Endlagen-Telegramm etwa 4 s nach Erreichen des
  Anschlags. Das ist Hardware-Verhalten. Der optimistische Endzustand überbrückt diese Zeit.
- Die Bibliotheks-Patches sollten langfristig in Forks der Bibliotheken wandern, siehe
  [scripts/README.md](scripts/README.md#langfristig).

---

## 10. Übersicht nach Datei

| Datei | Änderung |
|---|---|
| `eep_smoke.py` | **neu**: registriert EEP F6-05-02 |
| `binary_sensor.py` | ASD20-Rauchmelder, Piotek-Tracker, robustes Debug-Logging, `via_device` entfernt |
| `cover.py` | telegrammbasierte Position, optimistischer Endzustand, Startbestätigung, dynamische Laufzeit, Laufzeit in 100 ms, Tilt ohne Sleep, Mess-Attribute |
| `gateway.py` | Empfangs-Thread-Schutz, adressbezogenes Dispatching, thread-sichere und shutdown-sichere Loop-Aufrufe, `EVENT_HOMEASSISTANT_STOP`, nicht blockierender Start und Unload, `device_id` |
| `brand/icon.png`, `brand/icon@2x.png` | **neu**: lokales Integrations-Icon (HA ≥ 2026.3), übernommen aus upstream v2.2.4 (MIT) |
| `device.py` | adressbezogene Listener, `should_poll=False`, `via_device_id` |
| `sensor.py` | Validierung ohne Gateway-Entities, StateClass Nachrichtenzähler, `via_device` entfernt, FWS61-Filter für A5-13 |
| `climate.py` | Update-Task im HA-Lebenszyklus, Aktor/Thermostat-Unterscheidung |
| `light.py` | Helligkeit beim Wiederherstellen, unerwartetes `org` ignorieren, `warning` |
| `button.py` | Reconnect im Executor, kein Bus-Listener, keine Validierung |
| `eltako_integration_init.py` | Plattformen sauber entladen, Log-Meldungen repariert |
| `config_helpers.py` | veränderliche Standardargumente, Merge der `general_settings` |
| `schema.py` | F6-05-02 als Binary-Sensor-EEP |
| `switch.py` | `warn` → `warning` |
| `manifest.json`, `hacs.json` | eigene Version und Repo-URLs für den Marketplace |
