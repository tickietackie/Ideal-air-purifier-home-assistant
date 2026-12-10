#!/usr/bin/env python3
"""
Unit tests for IdealProAPI.parse_status.

The test vectors below are real status frames captured from a device (see
captures/*.txt). They can be run with pytest or directly:

    python3 test/test_parse_status.py
"""

import os
import sys

# Add custom_components/idealpro to path to import the api module
# Appended, not prepended: the component's select.py would otherwise shadow
# the stdlib select module that asyncio imports.
sys.path.append(
    os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "custom_components",
        "idealpro",
    ),
)

from api import IdealProAPI

API = IdealProAPI("127.0.0.1")

# --- Real capture frames -------------------------------------------------
STATUS_OFF = (
    "{A-,FO,C00000,S0,KI,L9,D1430,V0283,R0281,N00000,O00000,Y0674,"
    "Z01770,P094,W01,HD0N1,I0275,J0000,U0540,T40,X006}"
)
STATUS_AUTO_2 = (
    "{A2,FO,C00000,S2,KI,L9,D1424,V0296,R0281,N00000,O00333,Y0673,"
    "Z01770,P094,W03,HD1N1,I0275,J0000,U1500,T40,X006}"
)
STATUS_MANUAL_1 = (
    "{M1,FO,C00000,S2,KI,L9,D1424,V0295,R0281,N00000,O00329,Y0673,"
    "Z01770,P094,W03,HD1N1,I0275,J0000,U2220,T40,X006}"
)
STATUS_MANUAL_3 = (
    "{M3,FO,C00000,S2,KI,L9,D1410,V0296,R0281,N00000,O00320,Y0674,"
    "Z01770,P094,W05,HD1N1,I0275,J0000,U2100,T40,X006}"
)
STATUS_TURBO = (
    "{MT,FO,C00000,S2,KI,L9,D1437,V0295,R0281,N00000,O00313,Y0674,"
    "Z01770,P094,W10,HD1N1,I0275,J0000,U3120,T40,X006}"
)
STATUS_ON_LED9 = (
    "{A1,FO,C00000,S1,KI,L9,D1437,V0288,R0281,N00000,O00000,Y0674,"
    "Z01770,P094,W01,HD9N1,I0275,J0000,U0540,T40,X006}"
)


def test_power_off():
    status = API.parse_status(STATUS_OFF)
    assert status["power"] == "off"
    assert status["fan_speed"] == "off"
    assert status["speed_level"] == 0
    assert status["led_level"] == 0


def test_auto_mode():
    status = API.parse_status(STATUS_AUTO_2)
    assert status["power"] == "on"
    assert status["fan_speed"] == "auto"
    assert status["speed_level"] == 3  # A2 = Auto currently running at speed 2
    assert status["led_level"] == 1


def test_auto_live_speed_stages():
    for stage, level in ((1, 2), (2, 3), (3, 4)):
        status = API.parse_status(f"{{A{stage},FO,C00000,S2,KI,L9}}")
        assert status["fan_speed"] == "auto"
        assert status["speed_level"] == level


def test_manual_modes():
    manual_1 = API.parse_status(STATUS_MANUAL_1)
    manual_3 = API.parse_status(STATUS_MANUAL_3)
    assert manual_1["fan_speed"] == "speed_1"
    assert manual_1["speed_level"] == 2
    assert manual_3["fan_speed"] == "speed_3"
    assert manual_3["speed_level"] == 4


def test_turbo_mode():
    status = API.parse_status(STATUS_TURBO)
    assert status["power"] == "on"
    assert status["fan_speed"] == "turbo"
    assert status["speed_level"] == 5


def test_quiet_mode():
    status = API.parse_status("{MQ,FO,C00000,S1,KI,L9,HD5N1}")
    assert status["power"] == "on"
    assert status["fan_speed"] == "quiet"
    assert status["speed_level"] == 1
    assert status["led_level"] == 5


def test_led_levels():
    assert API.parse_status(STATUS_ON_LED9)["led_level"] == 9
    assert API.parse_status(STATUS_OFF)["led_level"] == 0


def test_auto_level():
    assert API.parse_status(STATUS_OFF)["auto_level"] == 9
    # Recorded right after a WLAN reset, which puts the setting back to 5.
    reset = API.parse_status("{A1,FO,C00000,S1,KI,L5,D1422,HD6N1,I0465,J0335}")
    assert reset["auto_level"] == 5
    assert "auto_level" not in API.parse_status("{A1,FO,S1,Lx,HD6N1}")
    assert "auto_level" not in API.parse_status("{A1,FO,S1,HD6N1}")


def test_pm25():
    assert API.parse_status(STATUS_AUTO_2)["pm25"] == 14.24
    assert API.parse_status(STATUS_OFF)["pm25"] == 14.3
    # deodorant test spike observed live: D1718 -> 17.18 µg/m³
    spike = API.parse_status("{A1,FO,C00000,S1,KI,L9,D1718,V0335,HD6N1}")
    assert spike["pm25"] == 17.18


def test_tokens_and_body():
    status = API.parse_status(STATUS_AUTO_2)
    assert status["body"] == STATUS_AUTO_2.strip("{}")
    assert status["raw"] == STATUS_AUTO_2
    assert status["HD"] == "1N1"
    assert status["W"] == "03"
    assert status["D"] == "1424"


def test_last_block_wins():
    raw = STATUS_OFF + "\n" + STATUS_AUTO_2
    status = API.parse_status(raw)
    assert status["power"] == "on"
    assert status["fan_speed"] == "auto"


def test_unknown_input():
    for raw in ("", "garbage", "{}", "  "):
        status = API.parse_status(raw)
        assert status["power"] == "unknown", raw
        assert status["fan_speed"] == "unknown", raw
        assert status["speed_level"] is None, raw


def test_fan_speed_command_mapping():
    assert API.FAN_SPEED_COMMANDS == {
        "quiet": b"SQ",
        "auto": b"SA",
        "speed_1": b"S1",
        "speed_2": b"S2",
        "speed_3": b"S3",
        "turbo": b"ST",
    }


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for test in tests:
        test()
        print(f"PASS {test.__name__}")
    print(f"\nAll {len(tests)} tests passed.")


if __name__ == "__main__":
    main()
