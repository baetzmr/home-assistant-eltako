# v2.0 testen und schnell zurück auf v1.6.5

v2.0 tauscht die Bibliothek `eltako14bus` von 0.0.61 auf 2.x (ab 2.0.0-beta.3: 2.0.9). An der Konfiguration ändert
sich nichts, auch nicht an den Entities: Unique-IDs, Entity-IDs, Gerätezuordnung und der
Config-Eintrag sind identisch. Mit der Konfiguration aus `fgw14.yaml` und `usb300.yaml`
erzeugen v1.6.3 und v2.0.0-beta.1 dieselben 272 Entities. Ein Wechsel in beide
Richtungen braucht deshalb keine Migration und keine Nacharbeit an Automationen oder
Dashboards.

> **Warum v1.6.4 und nicht v1.6.3 als Rückfallversion?** Home Assistant installiert jede
> Abhängigkeit aus `manifest.json` einzeln mit `--upgrade`. Bei v1.6.3 hebt die
> Installation von `esp2-gateway-adapter` die Bibliothek `eltako14bus` sofort wieder auf
> die neueste 2.x an. Nach einem Rollback auf v1.6.3 läuft der **erste Start mit der falschen
> Bibliothek**, erst der zweite Start ist korrekt. v1.6.4 hat genau denselben Code, nur die
> Abhängigkeiten stehen in der richtigen Reihenfolge. Nach **einem** Start ist alles korrekt.
> Getestet mit HA 2026.12.0. v1.6.5 baut darauf auf und wendet die Bibliotheks-Fixes selbst
> an (`library_patches.py`), deshalb ist v1.6.5 die empfohlene Rückfallversion.

---

## Vor dem Test (einmalig)

1. **v1.6.5 installieren** (Marketplace) und `ha core restart`. Am Verhalten ändert sich
   nichts, aber v1.6.5 ist danach die geprüfte Rückfallversion.
2. **Proxmox-Snapshot der HA-VM** auf fitlet3 anlegen (GUI: VM → Snapshots → Take Snapshot,
   z. B. `vor-eltako-v2`, ohne RAM). Das ist der schnellste Weg zurück, falls HA gar nicht
   mehr sauber startet.
3. Optional ein HA-Backup (Einstellungen → System → Backups).

## v2.0 (Beta) installieren

1. Im Marketplace bei der Eltako-Integration Beta-Versionen zulassen und die neueste Beta-Version
   installieren (aktuell **2.0.0-beta.5**).
2. `ha core restart`. HA installiert dabei `eltako14bus` 2.0.9.
3. Im Container (wie bisher): `bash /config/patch_libraries.sh`, dann `ha core restart`.
   Ab beta.2 wendet die Integration Fix 1 und 4 (Busy-Loop, `write_timeout`) selbst an, das Skript schadet aber nicht. Fix 2 und 3 werden mit
   „nicht installiert – übersprungen“ gemeldet, das ist unter v2 normal.
4. Prüfen:
   - `/config/patch_run.log` zeigt `eltako14bus: 2.0.9`.
   - Beide Gateways sind verbunden (`binary_sensor.eltako_gw1_…_gateway_connection_state`
     und `…gw2…` = an).
   - Ein Licht am FGW14, die Zirkulationspumpe am USB300 und ein Rollo schalten.
   - Tracker, Türkontakt, Rauchmelder und FWS61 aktualisieren sich.
   - Die CPU-Last der HA-VM ist so niedrig wie unter v1.6.3.

**Erwartete Änderung:** Der Klimasensor ETHS Gästebad (A5-04-03) zeigt etwa 1,4 °C weniger
an als unter v1.6.x. Das ist die Korrektur nach EEP-Spezifikation, kein Fehler.

## Zurück auf v1.6.5 – Weg A: Marketplace (Daten bleiben, ca. 3 Minuten)

1. Im Marketplace bei der Eltako-Integration die Version **1.6.5** auswählen und installieren.
2. `ha core restart`. HA installiert `esp2-gateway-adapter`, `enocean` und
   `eltako14bus==0.0.61`. Dafür braucht HA Internetzugang zu PyPI.
3. `bash /config/patch_libraries.sh`, dann `ha core restart`. Ab v1.6.5 wendet die
   Integration Fix 1–4 selbst an; das Skript ist nur noch für Fix 5 nötig, schadet aber nicht.
4. Prüfen: `/config/patch_run.log` zeigt `eltako14bus: 0.0.61`.

Der ETHS-Sensor zeigt danach wieder den alten, um etwa 1,4 °C zu hohen Wert.

## Zurück – Weg B: Proxmox-Snapshot (alles, ca. 1 Minute)

Falls HA nicht mehr startet oder kein Internet da ist: auf fitlet3 VM → Snapshots →
`vor-eltako-v2` → Rollback. **Achtung:** Damit wird die gesamte VM zurückgesetzt,
inklusive der MariaDB-Recorder-Daten. Die Historie seit dem Snapshot geht verloren.

## Was beim Wechsel nicht angefasst wird

- Config-Eintrag (Version 1, keine Migration)
- Entity-Registry und Device-Registry (identische Unique-IDs und Identifier)
- `configuration.yaml` und die Eltako-YAML-Dateien
- Automationen, Skripte, Dashboards
