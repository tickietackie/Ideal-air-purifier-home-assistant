# Ideal Pro Home Assistant Integration

**English** | [Deutsch](README.de.md)

This repository contains a custom Home Assistant integration for Ideal Pro devices, such as air purifiers. It allows users to control and monitor their Ideal Pro devices directly from Home Assistant.

## Features

*   **Smart Fan Control**: Control fan speed with presets: `Quiet`, `Auto`, `Speed 1`, `Speed 2`, `Speed 3`, and `Turbo`.
*   **Power Control**: Turn the device on or off. The integration automatically handles device state toggling.
*   **Robust State Synchronization**:
    *   **Auto-Polling**: Automatically updates device state in Home Assistant every 30 seconds.
    *   **State Recovery**: If the device is unplugged or loses power, Home Assistant will correctly mark it as `Unavailable` and recover connection automatically when it returns.
    *   **Verification**: Commands (like changing speed) are verified by checking the device's response, ensuring the action actually happened.
*   **LED Control**: Turn the LED off/on and set its brightness, either as a light or as exact levels (`off`, `1`-`9`).
*   **Auto Performance**: Set how fast the fan runs in auto mode (`0`-`9`), like "Auto Settings" in the IDEALAIRPRO app.
*   **Air Quality**: PM2.5 sensor based on the purifier's built-in particle sensor (device field `D`, reported as µg/m³ with two decimals).
*   **Easy Setup**: Configurable via Home Assistant's UI.

## Supported Devices

This integration is designed for Ideal Pro devices (e.g., air purifiers like AP30, AP40, AP60, AP80, AP140) that communicate via TCP/IP on port `8899`. It relies on a "GD" handshake for status retrieval and an "ON" command for toggling power.

## Installation

### Option 1: HACS (Recommended)

1.  Open HACS in Home Assistant.
2.  Go to **Integrations** > Top right menu (3 dots) > **Custom repositories**.
3.  Add the URL of this repository.
4.  Category: **Integration**.
5.  Click **Add** -> **Download**.
6.  Restart Home Assistant.

### Option 2: Manual Installation

1.  Using the File Editor or SSH, go to your Home Assistant `config` directory.
2.  Create a folder `custom_components/idealpro` if it doesn't exist.
3.  Copy all files from the `custom_components/idealpro/` folder in this repository to that new directory.
4.  Restart Home Assistant.

### Configuration

1.  In the Home Assistant frontend, navigate to **Settings** -> **Devices & Services**.
2.  Purifiers on your network usually show up there as **Discovered**; click **Add**.
3.  Otherwise click **+ Add Integration** and search for "Ideal Pro". Home Assistant searches the network and lists every purifier it finds. If none answers, choose **Enter IP address manually** (port 8899 is the default) or **Set up a new purifier** for one that is not on Wi-Fi yet (see below).

The integration identifies each purifier by its MAC address. If the router hands out a new IP address, Home Assistant finds the purifier again on its own, through DHCP discovery or by searching the network when the old address stops answering. Entities, history and automations are kept. **Reconfigure** offers two options:

*   **IP address**: enter a new address by hand.
*   **Wi-Fi network**: move the purifier to another Wi-Fi network, e.g. before you replace your router. The list of networks comes from the purifier's own scan, with signal strength. The purifier restarts afterwards. With a wrong password it can only be brought back through a WLAN reset and the hotspot setup below.

### Wi-Fi Setup Without the App

Ideal is shutting down the IDEALAIRPRO app and its servers. Purifiers that are already on your Wi-Fi keep working with this integration: it talks to the device locally and never uses the cloud. New or reset purifiers can be put on Wi-Fi without the app.

The purifier's Wi-Fi module is a Hi-Flying HF-LPT120 (module ID `IDEAL` after a WLAN reset, `IDEAL_NET` once the app has set it up). It has a setup hotspot, a small web interface and a configuration protocol on UDP port 48899 that needs no password. Home Assistant uses that protocol for discovery and the Wi-Fi change.

A reset purifier only listens on its own hotspot, so one step happens outside Home Assistant: something has to join the hotspot and send your Wi-Fi details. Home Assistant shows these steps under **Set up a new purifier**.

1.  Reset the purifier's WLAN. The buttons depend on the model:
    *   **AP30 PRO / AP40 PRO:** with the purifier switched on and WLAN enabled, hold the **switch button** and the **WLAN button** together until the switch button flashes **pink**. Keep holding until the pink flashing stops, then let go.
    *   **AP60 PRO / AP80 PRO / AP140 PRO:** unplug the purifier, hold the **Quiet** button, plug it back in and keep holding until the air quality indicator flashes **pink**.
2.  Join the open Wi-Fi network **`IDEAL`** with your phone or computer. The purifier is reachable there at `10.10.100.254`.
3.  Send your Wi-Fi details, either way works:
    *   **Browser (phone):** open `http://10.10.100.254` (user `admin`, password `admin`).
        1.  Under **STA Setting**, press **Scan**, pick your 2.4 GHz network, enter its password and press **Save**. Confirm the reboot the page asks for. The module restarts ("Rebooting Successful!") but stays in AP mode.
        2.  Reconnect to `IDEAL` if your phone dropped off and reload the page. Under **Work Mode**, change **AP mode** to **STA mode**, press **Save** and confirm the reboot again.
    *   **Script (computer):** run the following and enter your Wi-Fi password when asked. It needs only Python 3, no extra packages:
        ```bash
        python3 tools/ideal_wifi_setup.py setup --ssid "MyWiFi"
        ```
4.  The purifier reboots and joins your network. Reconnect your phone or computer to your own Wi-Fi. Home Assistant discovers the purifier, or press **Submit** in **Set up a new purifier** to search for it.

Notes:

*   The module supports 2.4 GHz networks only, and no WEP. WPA2-PSK is the default; the script also takes `--auth WPAPSK` and `--auth OPEN`. Passwords with a comma are refused, because the module's comma-separated command syntax could split them.
*   Other script commands: `discover` lists every purifier on the current network, `info --host <ip>` shows its Wi-Fi settings (read-only; the stored password is never read), `scan --host <ip>` lists the networks the purifier can see.
*   Tested end-to-end on an AP40 PRO (module firmware 2.0.10), both with the script and with the browser steps.
*   If the `IDEAL` network does not show up after the reset, check that WLAN is enabled:
    *   **AP30 PRO / AP40 PRO:** with the purifier switched on, tap the **WLAN button**. The switch button flashes blue (WLAN on) or white (off); tap the WLAN button again while it flashes to switch WLAN on or off.
    *   **AP60 PRO / AP80 PRO / AP140 PRO:** with the purifier plugged in and switched off, hold the **Quiet** button until the air quality indicator flashes: blue means WLAN is on, white means it is off.
*   The reset steps come from the manuals: AP30/AP40 PRO and AP80 PRO (full manuals), AP60 PRO and AP140 PRO (ManualsLib). The AP40 PRO reset was tested; it only worked reliably when the buttons were held until the pink flashing stopped (the manual does not say this).
*   The WLAN reset also resets settings on the purifier itself. On an AP40 PRO, **Auto Performance** went back to `5` and the LED to level 6. If auto mode feels weaker after a reset, set **Auto Performance** to the value you want.
*   Anyone on your network can change the purifier's Wi-Fi settings through the protocol or the web interface (`admin`/`admin`). You can set your own web login under **Account** in the web interface; the UDP protocol has no password at all.

## Usage

Once configured, the following entities will appear in your Home Assistant instance (e.g., `ideal_pro`):

*   **Fan Entity** (`fan.ideal_pro_fan`):
    *   Turn on/off.
    *   Select the `Auto` preset; setting a slider speed switches to Manual.
    *   Set the fan speed with a five-step slider: `Quiet`, `Speed 1-3`, and `Turbo`.
    *   HomeKit uses its native Auto/Manual control rather than creating a switch tile for every preset.
    *   In Auto mode, the speed slider follows the device's current Auto stage.
*   **Fan Mode Select** (`select.ideal_pro_fan_mode`, in the device's Configuration section):
    *   Pick the mode by name: `off`, `auto`, `quiet`, `speed_1`, `speed_2`, `speed_3` or `turbo`.
    *   HomeKit Bridge skips it by default, so HomeKit keeps the Auto/Manual control and the speed slider.
*   **Switch Entity** (`switch.ideal_pro`):
    *   Main power toggle: on for any running mode (including Auto), off when the purifier is off.
    *   The purifier only knows a power toggle, so it is sent only after its current state was read. If the state stays unreadable, nothing is sent.
*   **LED Light** (`light.ideal_pro_led`):
    *   Turn the LED on/off and dim it; HA brightness is mapped onto the device's levels 1-9.
*   **LED Level Select** (`select.ideal_pro_led_level`, in the device's Configuration section):
    *   Pick an exact LED level: `off` or `1`-`9`.
    *   HomeKit Bridge skips it by default, so it adds no extra switches there.
*   **Auto Performance Select** (`select.ideal_pro_auto_performance`, in the device's Configuration section):
    *   Same setting as **Auto Settings** (Quiet to Performance) in the IDEALAIRPRO app: `0` (quiet) to `9` (performance).
    *   It sets how fast the fan runs in auto stages 2 (yellow) and 3 (red), not when those stages start. On an AP40 PRO, stage 3 ran at about 3,120 rpm with `9` (the same as Turbo) and about 2,040 rpm with `5`.
*   **PM2.5 Sensor** (`sensor.ideal_pro_pm2_5`):
    *   Current PM2.5 concentration in µg/m³ from the purifier's particle sensor.
    *   Extra attributes: raw gas sensor value and full raw status.
*   **Diagnostic Sensors** (hidden under the device's Diagnostic section):
    *   `sensor.ideal_pro_fan_rpm`: motor speed in RPM.
    *   `sensor.ideal_pro_auto_stage`: stage selected by auto mode (`off`/`low`/`medium`/`high`).
    *   `sensor.ideal_pro_boost_remaining`: seconds left of the current auto boost.
    *   `sensor.ideal_pro_operating_hours`: total operating hours (useful for filter maintenance).

**Note:** If you change the device settings externally (e.g., via the physical remote or another app), Home Assistant will update its state within 30 seconds.

**Failed commands:** If the purifier does not confirm a command, the action fails with an error. An automation stops there unless that step has `continue_on_error: true`.

## For Developers / Standalone Usage

The `test/` directory contains useful scripts for testing device connectivity and API behavior without needing a full Home Assistant installation.

### Testing Tools

1.  **All offline tests** (`test/run_all.py`):
    *   Runs every unit test below in one go (no device or network needed).
    *   Run: `python3 test/run_all.py`.

2.  **Fan Control Test** (`test/test_fan.py`):
    *   Interactive tool to test all fan speeds and read status.
    *   Run: `python3 test/test_fan.py` for an interactive menu.
    *   Run: `python3 test/test_fan.py status` to see just the current status.

3.  **Power Control Test** (`test/test_power.py`):
    *   Tests reliable power toggling with verification.
    *   Run: `python3 test/test_power.py` for an interactive menu.

4.  **Parser Unit Tests** (`test/test_parse_status.py`):
    *   Validates `parse_status` against real status frames captured from a device (see `captures/`).
    *   Run: `python3 test/test_parse_status.py` (also works with `pytest test/test_parse_status.py`).

5.  **Power State Machine Tests** (`test/test_api_power.py`):
    *   Offline tests of on/off toggling against a simulated device: single-toggle
      guarantee, no write while the state is unreadable and last-mode restore.

    *   `test/test_wire.py` runs the real TCP code against a local server and
      checks that the toggle is withheld whenever the state is not certain.

6.  **Mode & Brightness Tests** (`test/test_api_modes.py`):
    *   Offline tests that mode commands power the device on first, plus
      verification/retry behavior for fan speeds and LED brightness.

7.  **Entity Tests** (`test/test_entities.py`):
    *   Offline tests for every exposed entity (switch, fan, light, selects, sensors)
      using minimal Home Assistant stubs; covers state mapping, percentage
      conversion and HomeKit-relevant behavior.

8.  **Wi-Fi Module Tests** (`test/test_wifi_setup.py`):
    *   Offline tests of `hf_module.py` and `tools/ideal_wifi_setup.py` against
      a simulated Wi-Fi module: command order, retries, error replies, the
      network scan and credential checks.

9.  **Config Flow Tests** (`test/test_config_flow.py`):
    *   Offline tests of discovery, manual setup, DHCP address updates,
      reconfigure (IP and Wi-Fi), MAC-based unique_ids and rediscovery after
      an IP change.

10. **Concurrency Tests** (`test/test_concurrency.py`):
    *   Offline tests for rapid command bursts (slider drags, HomeKit
      toggles): commands are serialized on the device connection, a burst
      collapses into its final target per control channel, the last intent
      wins in chronological order, and the power toggle is never
      flip-flopped.

### Rapid Commands

Home Assistant can fire several service calls at once. The API keeps one
pending target per control channel (power, fan speed, LED brightness, auto performance) and
applies the surviving targets in the order they were requested. The device
therefore receives the final state of a burst instead of every intermediate
step, while a state read or coordinator poll can never interleave with a
command.


### API Usage Example

The `custom_components/idealpro/api.py` file provides the core asynchronous API.

```python
import asyncio
import sys

sys.path.insert(0, "custom_components/idealpro")
from api import IdealProAPI

async def main():
    api = IdealProAPI("192.168.178.112")
    
    # Get current status
    status = await api.async_get_power_state()
    print(f"Device is: {status}")
    
    # Turn on reliably
    await api.async_turn_on()
    
    # Set Fan Speed
    await api.async_set_fan_speed_verified("auto")

if __name__ == "__main__":
    asyncio.run(main())
```

## Reverse Engineered API Documentation

The following information has been reverse-engineered from network captures and device behavior.

### Protocol Overview

*   **Protocol**: TCP
*   **Port**: 8899
*   **Handshake**: The client must send `GD` to wake up the device or request a status update. The device may push status updates spontaneously after connection or in response to commands.

### Commands

All commands are sent as ASCII strings. A `GD` handshake is recommended before sending commands.

| Action | Command | Description |
| :--- | :--- | :--- |
| **Handshake/Status** | `GD` | Requests current status. |
| **Toggle Power** | `ON` | Toggles power on/off (state dependent). |
| **Quiet Mode** | `SQ` | Sets fan to Quiet mode. |
| **Auto Mode** | `SA` | Sets fan to Auto mode. |
| **Speed 1** | `S1` | Sets fan to Speed 1. |
| **Speed 2** | `S2` | Sets fan to Speed 2. |
| **Speed 3** | `S3` | Sets fan to Speed 3. |
| **Turbo Mode** | `ST` | Sets fan to Turbo mode. |
| **Set Brightness** | `D0` - `D9` | Sets LED brightness (0=Off, 9=Max). |
| **Set Auto Performance** | `L0` - `L9` | Sets how fast auto stages 2 and 3 run (0=Quiet, 9=Performance). |

### Status Response Format

The device returns a status string enclosed in curly braces, typically comma-separated.
Example: `{A1,FO,C00000,S1,KI,L9,D1417,V0249,R0249,N00000,O00000,Y0674,Z01771,P094,W01,HD0N1,I0275,J0000,U0540,T40,X006}`

#### Parsing Key Fields:

1.  **First Token (Power & Mode)**:
    *   `A-`, `A0`: Device is **OFF**.
    *   `A1`, `A2`, `A3`: **Auto Mode** (running at speed 1, 2, or 3).
    *   `M1`, `M2`, `M3`: **Manual Mode** (Speed 1, 2, or 3).
    *   `MQ`: **Quiet Mode**.
    *   `MT`: **Turbo Mode**.

2.  **LED Brightness**:
    *   Look for a token starting with `HD` followed by a digit.
    *   Example: `HD0...` -> Brightness 0 (Off), `HD9...` -> Brightness 9 (Max).

3.  **Auto Performance**:
    *   `L0` - `L9`: the current auto performance setting.
    *   `I` and `J` follow this setting (`L9`: `I0275`, `J0000`; `L5`: `I0465`, `J0335`); their exact meaning is unknown.

## License

This project is licensed under the [MIT License](LICENSE).

This is an independent community project. It is not affiliated with, endorsed by or supported by Ideal (Krug & Priester). "Ideal" is a trademark of its respective owner.
