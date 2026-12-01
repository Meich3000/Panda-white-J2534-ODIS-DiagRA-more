# Panda white &lt;J2534&gt; ODIS, DiagRA + more

[English](README.md) | **Deutsch**

Macht den **weißen comma.ai Panda** zum **J2534-Pass-Thru-Interface** für lizenzierte
**ODIS**- und **DiagRA-D**-Nutzer. Funktioniert auch mit **VC-Tool** und weiterer
J2534-Diagnosesoftware. Der Panda erscheint dann als **`PANDA_white`**, genau wie ein
PCAN-USB- oder Kvaser-Interface.

**[⬇ Aktuelles Release herunterladen](../../releases/latest)**

---

## Warum der weiße Panda?

Der weiße Panda ist ein echter Klassiker: eines der ersten offenen CAN-Interfaces von comma.ai,
robust gebaut und auch nach Jahren noch zuverlässig im Einsatz. Drei CAN-Busse, USB, komplett
quelloffen. Viele liegen ungenutzt in der Schublade, seit openpilot weitergezogen ist. Dieses
Projekt gibt dem weißen Panda ein zweites Leben als Diagnose-Interface für die Werkstatt.

## Funktionen

- Registriert sich als J2534-Gerät (04.04) **`PANDA_white`** (Herstellerfeld `Comma.AI` = Hardware-Hersteller)
- Läuft mit lizenziertem ODIS und DiagRA-D sowie VC-Tool und weiterer J2534-Software
- Verändert **keine** Datei Ihrer Diagnosesoftware, es wird nur ein J2534-Treiber ergänzt
- Echte Batteriespannung (`READ_VBATT`) vom Panda, mit Ersatzwert bei direktem CAN-Anschluss
- Busauswahl (CAN0 / CAN1 / CAN2) über eine kleine Konfigurationsdatei
- Installation / Deinstallation per Doppelklick
- Umfang: Classic CAN (ISO-TP / UDS / KWP-on-CAN übernimmt die Diagnosesoftware)

## Panda-Firmware

Getestete Firmware: **`DEV-7c844754-DEBUG`**, gebaut aus dem comma.ai-panda-Repository, Commit
[`7c84475`](https://github.com/commaai/panda/commit/7c84475410b26f75dd381af2b07714f128e4a4bc).

Ein **DEBUG-Build** der Panda-Firmware ist nötig. Der Sicherheitsmodus `ALL_OUTPUT`, mit dem der
Panda Diagnose-Botschaften senden darf, ist nur in Debug-Builds enthalten. Fertige Debug-Firmware
zum Download gibt es nicht; die Firmware wird aus dem Quellcode gebaut, wie im
[panda-Repository](https://github.com/commaai/panda) beschrieben (`board/` → `flash.py`, bzw.
`recover.py`, falls der Panda noch den Werks-Bootloader hat).

Firmware-Version prüfen:

```
python -c "from panda import Panda; print(Panda().get_version())"
```

## Getestete Umgebung

| Komponente | Version |
|---|---|
| Panda-Firmware | `DEV-7c844754-DEBUG` ([comma.ai/panda @ 7c84475](https://github.com/commaai/panda/commit/7c84475410b26f75dd381af2b07714f128e4a4bc)) |
| pandacan | 0.0.9 |
| libusb1 | 3.4.0 |
| Python | 3.11.0 (64 Bit) |
| Windows | 11 24H2, 11 26H2 |
| ODIS | lizenziert |
| DiagRA-D | 26.10.1 |
| Flashen / Programmieren über ODIS | verifiziert, stabil (v1.0.0) |

## Schnellstart

1. **Python 3 installieren** von [python.org](https://www.python.org/downloads/windows/) und dabei
   **„Add python.exe to PATH"** anhaken. Der Treiber startet sein Backend mit `pythonw.exe`.
2. **Release-ZIP entpacken** in einen festen Ordner (z. B. `C:\Tools\Panda-white-J2534`).
   Die Registry zeigt auf diesen Ordner, nach der Installation also nicht mehr verschieben.
3. **Python-Pakete installieren** in diesem Ordner (zwei Befehle, in dieser Reihenfolge):
   ```
   python -m pip install -r requirements.txt
   python -m pip install --no-deps pandacan==0.0.9
   ```
   Bei `pandacan==0.0.9` bleiben (neuere Versionen unterstützen den weißen Panda nicht mehr).
   `--no-deps` ist nötig, weil die alten Abhängigkeits-Vorgaben auf aktuellem Python nicht
   mehr bauen. Kein `pip --user` verwenden: Das Backend startet Python im isolierten Modus
   und ignoriert Benutzer-site-packages. Ist Python für alle Benutzer installiert, pip aus
   einer Administrator-Eingabeaufforderung starten.
4. **`install.bat` ausführen** (fragt nach Administratorrechten).
5. In ODIS / DiagRA-D / Ihrer J2534-Software das Interface **`PANDA_white`** wählen und verbinden.

**Busauswahl:** `panda_j2534.cfg` bearbeiten.
`BUS=0` = CAN0 (Standard) · `BUS=1` = CAN1 · `BUS=2` = CAN2.
Das Backend liest die Datei nur beim Start: Software schließen, `pythonw.exe` im
Task-Manager beenden, dann neu verbinden.

**Aktualisieren:** Neues Release entpacken, Pakete installieren (Schritt 3) und `install.bat` im
neuen Ordner ausführen. Es beendet ein laufendes Backend der alten Version und registriert den
Treiber neu.

**Deinstallieren:** `uninstall.bat` ausführen.

### Fehlersuche

- **Panda wird nicht gefunden:** Prüfen, ob der WinUSB-Treiber dem Panda zugeordnet ist
  (z. B. mit [Zadig](https://zadig.akeo.ie/)) und kein anderes Programm den Panda belegt.
- **Panda ab- und wieder angesteckt:** `pythonw.exe` im Task-Manager beenden, dann neu verbinden.
- **Verbindung steht, aber kein Steuergerät antwortet:** Firmware prüfen. Release-Firmware
  sendet nicht (siehe [Panda-Firmware](#panda-firmware)). Außerdem die Busauswahl prüfen.
- **Ordner nach der Installation verschoben:** `install.bat` am neuen Ort erneut ausführen.
- **Log:** `panda_j2534_backend.log` neben der DLL.

## Funktionsweise

```
Diagnosesoftware (ODIS, DiagRA-D, VC-Tool, ...)
        │  J2534 / D-PDU API
        ▼
panda_j2534.dll            32-Bit-J2534-Treiber (registriert als PANDA_white)
        │  TCP 127.0.0.1:23746 (rohes CAN)
        ▼
panda_j2534_backend.py     startet automatisch über pythonw
        │  USB
        ▼
comma.ai white panda  ──►  CAN-Bus
```

Die Diagnosesoftware erledigt die Transportprotokolle (ISO-TP) selbst und braucht vom Treiber
nur rohes CAN. Dadurch bleibt der Treiber klein und robust.

## Wichtige Hinweise

- **Batteriespannung:** Der Treiber meldet die Spannung, die der Panda an seinem
  Versorgungseingang (OBD-Pin 16) misst. Liegt sie unter `VBATT_MIN_MV` (Standard 6 V), z. B. wenn
  der Panda direkt an den CAN-Leitungen ohne 12 V an Pin 16 hängt, meldet er `VBATT_FALLBACK_MV`
  (Standard 13,0 V), ebenso wenn der Panda per USB nicht lesbar ist. Beide Werte stehen in
  `panda_j2534.cfg`. Mit dem Ersatzwert kann ein
  Unterspannungsschutz der Software nicht greifen. **Zum Flashen / Programmieren immer ein
  geregeltes Netzteil verwenden.**
- Nur für Werkstatt- und Prüfstandsdiagnose. Nicht während der Fahrt verwenden.
- Die Debug-Firmware schaltet die eingebauten Fahrzeug-Sicherheitsprüfungen des Pandas ab.
  Den Panda nur für Diagnosesitzungen anschließen.

## Aus dem Quellcode bauen (optional)

Die fertige `panda_j2534.dll` liegt bei. Zum Neubauen
[TinyCC 0.9.27](https://download.savannah.gnu.org/releases/tinycc/) (win32) nach `src\tcc\`
entpacken, dann:

```
src\build_dll.bat
python src\undecorate_exports.py panda_j2534.dll
```

Der zweite Schritt ist nötig, weil TinyCC stdcall-Exporte dekoriert ablegt (`_PassThruOpen@8`),
J2534-Programme aber die einfachen Namen suchen (`PassThruOpen`). MSVC (`cl` aus einer
x86-Eingabeaufforderung) funktioniert ebenfalls.

## Selbsttest

```
python -m unittest discover -s tests -v
```

Prüft das Backend (ohne Panda) und die DLL gegen ein simuliertes Backend (vorher `pythonw.exe`
beenden, Port 23746 muss frei sein). Mit angeschlossenem Panda und installiertem Treiber ein
Live-Test der J2534-Aufrufe:

```
%WINDIR%\SysWOW64\WindowsPowerShell\v1.0\powershell.exe -NoProfile -ExecutionPolicy Bypass -File tests\dll_harness.ps1 -Action live
```

## Community-Tests

Mit anderer Software oder Hardware getestet? Bitte per
[Issue](../../issues/new/choose) melden und die Liste mitwachsen lassen.

| Software | Version | Ergebnis |
|---|---|---|
| ODIS | lizenziert | ✅ funktioniert |
| DiagRA-D | 26.10.1 | ✅ funktioniert |
| VC-Tool | – | ✅ funktioniert (gemeldet) |

## Rechtliches

- Das Paket enthält weder ODIS noch DiagRA-D noch Panda-Firmware. Teile der
  CAN-Paketverarbeitung basieren auf MIT-lizenziertem Code von comma.ai; die Lizenzhinweise
  stehen in [NOTICE](NOTICE).
- Der Treiber registriert ein zusätzliches J2534-Pass-Thru-Interface. Für ODIS und DiagRA-D wird
  eine eigene gültige Lizenz benötigt.
- Unabhängiges, inoffizielles Community-Projekt. Keine Verbindung zu comma.ai, Volkswagen AG,
  RA Consulting GmbH oder anderen Herstellern, weder unterstützt noch autorisiert. Alle Marken
  gehören ihren jeweiligen Inhabern und werden nur zur Beschreibung der Kompatibilität genannt.
  Siehe [NOTICE](NOTICE).
- Bereitstellung „wie besehen", ohne jede Gewährleistung. Nutzung auf eigene Verantwortung.

## Dank & Lizenz

- [comma.ai panda](https://github.com/commaai/panda) (MIT): Hardware, Firmware und das im Backend
  übernommene CAN-Paketformat. Danke, comma.ai!
- Dieses Projekt: [MIT-Lizenz](LICENSE) · Hinweise zu Drittanbietern: [NOTICE](NOTICE)
