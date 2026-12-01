# Panda white &lt;J2534&gt; ODIS, DiagRA + more

**English** | [Deutsch](README.de.md)

Turns the **comma.ai white panda** into a **J2534 pass-thru interface** for licensed
**ODIS** and **DiagRA-D** users. It also works with **VC-Tool** and other J2534 diagnostic
software. The panda then shows up as **`PANDA_white`**, just like a PCAN-USB or Kvaser interface.

**[⬇ Download the latest release](../../releases/latest)**

---

## Why the white panda?

The white panda is a true classic: one of the first open CAN interfaces by comma.ai,
built like a tank and still going strong years later. Three CAN buses, USB, fully open
source. Many of them sit unused in a drawer since openpilot moved on. This project gives
the white panda a second life as a workshop diagnostic interface.

## Features

- Registers as J2534 (04.04) device **`PANDA_white`** (vendor field `Comma.AI` = hardware maker)
- Works with licensed ODIS and DiagRA-D, plus VC-Tool and other J2534 software
- Does **not** modify any file of your diagnostic software, it only adds a J2534 driver
- Bus selection (CAN0 / CAN1 via OBD relay / CAN2) in a small config file
- One-click install / uninstall
- Scope: classic CAN (ISO-TP / UDS / KWP-on-CAN is handled by your diagnostic software)

## Panda firmware

Tested firmware: **`DEV-7c844754-DEBUG`**, built from the comma.ai panda repository at commit
[`7c84475`](https://github.com/commaai/panda/commit/7c84475410b26f75dd381af2b07714f128e4a4bc).

A **DEBUG build** of the panda firmware is required. The `ALL_OUTPUT` safety mode, which allows
the panda to send diagnostic frames, is only compiled into debug builds. There are no ready-made
debug firmware downloads; build it from source as described in the
[panda repository](https://github.com/commaai/panda) (`board/` → `flash.py`, or `recover.py`
if your panda still has the factory bootloader).

Check your firmware version:

```
python -c "from panda import Panda; print(Panda().get_version())"
```

## Tested environment

| Component | Version |
|---|---|
| Panda firmware | `DEV-7c844754-DEBUG` ([comma.ai/panda @ 7c84475](https://github.com/commaai/panda/commit/7c84475410b26f75dd381af2b07714f128e4a4bc)) |
| pandacan | 0.0.9 |
| libusb1 | 3.4.0 |
| Python | 3.11.0 (64-bit) |
| Windows | 11 24H2, 11 26H2 |
| ODIS | licensed |
| DiagRA-D | 26.10.1 |

## Quick start

1. **Install Python 3** from [python.org](https://www.python.org/downloads/windows/) and tick
   **"Add python.exe to PATH"**. The driver starts its backend with `pythonw.exe`.
2. **Unzip the release** to a permanent folder (e.g. `C:\Tools\Panda-white-J2534`).
   The registry points to this folder, so don't move it after installing.
3. **Install the Python packages** in that folder (two commands, in this order):
   ```
   python -m pip install -r requirements.txt
   python -m pip install --no-deps pandacan==0.0.9
   ```
   Keep `pandacan==0.0.9` (newer versions dropped the white panda). `--no-deps` is required:
   its old dependency pins no longer build on current Python.
   Don't use `pip --user`. The backend runs Python in isolated mode and ignores user
   site-packages. If Python is installed for all users, run pip from an admin prompt.
4. **Run `install.bat`** (asks for admin rights).
5. In ODIS / DiagRA-D / your J2534 software, select the interface **`PANDA_white`** and connect.

**Bus selection:** edit `panda_j2534.cfg`.
`BUS=0` = CAN0 (default) · `BUS=1` + `OBD=1` = CAN1 via OBD relay · `BUS=2` = CAN2.
The backend reads this file only when it starts: close your software and end `pythonw.exe`
in Task Manager, then reconnect.

**Uninstall:** run `uninstall.bat`.

### Troubleshooting

- **Panda not found:** make sure the WinUSB driver is bound to the panda
  (e.g. with [Zadig](https://zadig.akeo.ie/)) and no other program is using it.
- **Panda unplugged / replugged:** end `pythonw.exe` in Task Manager, then reconnect.
- **Connects, but no control unit answers:** check the firmware. Release firmware does not
  send (see [Panda firmware](#panda-firmware)). Also check the bus selection.
- **Folder moved after installing:** run `install.bat` again from the new location.
- **Log:** `panda_j2534_backend.log` next to the DLL.

## How it works

```
Diagnostic software (ODIS, DiagRA-D, VC-Tool, ...)
        │  J2534 / D-PDU API
        ▼
panda_j2534.dll            32-bit J2534 driver (registered as PANDA_white)
        │  TCP 127.0.0.1:23746 (raw CAN)
        ▼
panda_j2534_backend.py     started automatically via pythonw
        │  USB
        ▼
comma.ai white panda  ──►  CAN bus
```

The diagnostic software does transport protocols (ISO-TP) itself and only needs raw CAN
from the driver. This keeps the driver small and robust.

## Important notes

- **Battery voltage:** the driver reports a constant **13.0 V** (the panda cannot measure it).
  Software undervoltage protection therefore does not work. **For flashing / programming,
  always use a regulated power supply.**
- For workshop and bench diagnostics only. Not for use while driving.
- The debug firmware disables the panda's built-in vehicle safety checks. Only connect it
  for diagnostic sessions.

## Build from source (optional)

The prebuilt `panda_j2534.dll` is included. To rebuild it, unpack
[TinyCC 0.9.27](https://download.savannah.gnu.org/releases/tinycc/) (win32) to `src\tcc\`, then:

```
src\build_dll.bat
python src\undecorate_exports.py panda_j2534.dll
```

The second step is needed because TinyCC exports stdcall names decorated (`_PassThruOpen@8`),
while J2534 hosts look up plain names (`PassThruOpen`). MSVC (`cl` from an x86 prompt) works too.

## Community tests

Tested it with other software or hardware? Please report it via an
[issue](../../issues/new/choose) and help this list grow.

| Software | Version | Result |
|---|---|---|
| ODIS | licensed | ✅ works |
| DiagRA-D | 26.10.1 | ✅ works |
| VC-Tool | – | ✅ works (reported) |

## Legal

- For use with **properly licensed** diagnostic software only. No third-party software is
  included, modified or distributed.
- J2534 pass-thru is a standardized interface for vehicle diagnostics and repair
  (see also the EU right to repair).
- Independent, unofficial community project. Not affiliated with, endorsed by or supported by
  comma.ai, Volkswagen AG, RA Consulting GmbH or any other vendor. All trademarks belong to their
  respective owners and are used only to describe compatibility. See [NOTICE](NOTICE).
- Provided "as is", without warranty of any kind. Use at your own risk.

## Credits & license

- [comma.ai panda](https://github.com/commaai/panda) (MIT): hardware, firmware and the CAN packet
  format adapted in the backend. Thank you, comma.ai!
- This project: [MIT License](LICENSE) · third-party notices: [NOTICE](NOTICE)
