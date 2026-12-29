#!/usr/bin/env python3
"""Offline tests for the power state machine in IdealProAPI.

These tests use a simulated device (see ha_test_utils) so they run without
network access. They focus on the behaviours that made the HomeKit switch
misbehave:

- never report success from a stale/unreadable state,
- never send the toggle (ON flips power) unless a read confirmed the state,
- restore the last mode after power cycling.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ha_test_utils import DeviceAPI, FakeDevice, run


def test_turn_on_from_off_sends_single_toggle():
    async def scenario():
        dev = FakeDevice(power="off")
        api = DeviceAPI.build(dev)
        assert await api.async_turn_on() is True
        assert dev.power == "on"
        assert dev.commands == ["ON"]

    run(scenario())


def test_turn_on_when_already_on_sends_nothing():
    async def scenario():
        dev = FakeDevice(power="on", fan_speed="auto")
        api = DeviceAPI.build(dev)
        assert await api.async_turn_on() is True
        assert dev.commands == []

    run(scenario())


def test_turn_off_when_already_off_sends_nothing():
    async def scenario():
        dev = FakeDevice(power="off")
        api = DeviceAPI.build(dev)
        assert await api.async_turn_off() is True
        assert dev.commands == []

    run(scenario())


def test_turn_off_sends_single_toggle():
    async def scenario():
        dev = FakeDevice(power="on", fan_speed="speed_2")
        api = DeviceAPI.build(dev)
        assert await api.async_turn_off() is True
        assert dev.power == "off"
        assert dev.commands == ["ON"]

    run(scenario())


def test_turn_on_restores_last_mode():
    """Power-on must bring back the mode that was active before power-off."""
    async def scenario():
        dev = FakeDevice(power="on", fan_speed="speed_2")
        api = DeviceAPI.build(dev)
        assert await api.async_turn_off() is True
        assert dev.power == "off"
        assert dev.last_mode == "speed_2"

        assert await api.async_turn_on() is True
        assert dev.power == "on"
        assert dev.fan_speed == "speed_2"

    run(scenario())


def test_turn_on_restores_auto_mode():
    async def scenario():
        dev = FakeDevice(power="on", fan_speed="auto")
        api = DeviceAPI.build(dev)
        await api.async_turn_off()
        await api.async_turn_on()
        assert dev.fan_speed == "auto"

    run(scenario())


def _fail_reads(dev, failing):
    """Make the status reads whose 1-based number satisfies failing() unreadable."""
    reads = {"n": 0}
    original = dev.status

    def status():
        reads["n"] += 1
        return "" if failing(reads["n"]) else original()

    dev.status = status
    return reads


def test_unreadable_state_never_writes_and_fails():
    """Without a successful read nothing is sent, whatever the real state is."""
    async def scenario():
        for power in ("on", "off"):
            for turn_on in (True, False):
                dev = FakeDevice(power=power)
                reads = _fail_reads(dev, lambda n: True)
                api = DeviceAPI.build(dev)
                result = await (api.async_turn_on() if turn_on else api.async_turn_off())
                assert result is False
                assert dev.commands == []
                assert dev.power == power
                assert reads["n"] == 5

    run(scenario())


def test_failed_first_read_does_not_flip_device():
    """The state is already right, but the first read fails: send nothing."""
    async def scenario():
        dev = FakeDevice(power="off")
        _fail_reads(dev, lambda n: n == 1)
        assert await DeviceAPI.build(dev).async_turn_off() is True
        assert dev.commands == []
        assert dev.power == "off"

        dev = FakeDevice(power="on")
        _fail_reads(dev, lambda n: n == 1)
        assert await DeviceAPI.build(dev).async_turn_on() is True
        assert dev.commands == []
        assert dev.power == "on"

    run(scenario())


def test_toggle_is_sent_once_state_becomes_readable():
    async def scenario():
        dev = FakeDevice(power="off")
        _fail_reads(dev, lambda n: n <= 4)
        assert await DeviceAPI.build(dev).async_turn_on() is True
        assert dev.commands == ["ON"]
        assert dev.power == "on"

        dev = FakeDevice(power="on")
        _fail_reads(dev, lambda n: n <= 4)
        assert await DeviceAPI.build(dev).async_turn_off() is True
        assert dev.commands == ["ON"]
        assert dev.power == "off"

    run(scenario())


def test_unreadable_verify_never_toggles_twice():
    """Reads fail after the toggle: no second toggle, and no false success."""
    async def scenario():
        dev = FakeDevice(power="off")
        _fail_reads(dev, lambda n: n > 1)
        assert await DeviceAPI.build(dev).async_turn_on() is False
        assert dev.commands == ["ON"]
        assert dev.power == "on"

        dev = FakeDevice(power="on")
        _fail_reads(dev, lambda n: n > 1)
        assert await DeviceAPI.build(dev).async_turn_off() is False
        assert dev.commands == ["ON"]
        assert dev.power == "off"

    run(scenario())


def test_flaky_verify_is_reread_and_confirmed():
    async def scenario():
        dev = FakeDevice(power="on")
        _fail_reads(dev, lambda n: n in (2, 3))
        assert await DeviceAPI.build(dev).async_turn_off() is True
        assert dev.commands == ["ON"]
        assert dev.power == "off"

    run(scenario())


def test_send_error_after_delivery_does_not_toggle_again():
    """The connection breaks after the toggle arrived: re-read, don't resend."""
    async def scenario():
        dev = FakeDevice(power="on")
        api = DeviceAPI.build(dev)
        original = api._execute

        async def broken_execute(command, only_if_power=None):
            await original(command, only_if_power)
            raise ConnectionResetError

        api._execute = broken_execute
        assert await api.async_turn_off() is True
        assert dev.commands == ["ON"]
        assert dev.power == "off"

    run(scenario())


def test_turn_on_retries_when_command_is_lost():
    """If the device verifiably stays off the command is retried."""
    async def scenario():
        dev = FakeDevice(power="off")
        dev.ignore_commands.add("ON")
        api = DeviceAPI.build(dev)
        assert await api.async_turn_on() is False
        assert dev.commands == ["ON"] * 5
        assert dev.power == "off"

    run(scenario())


def test_turn_off_retries_when_command_is_lost():
    async def scenario():
        dev = FakeDevice(power="on", fan_speed="auto")
        dev.ignore_commands.add("ON")
        api = DeviceAPI.build(dev)
        assert await api.async_turn_off() is False
        assert dev.commands == ["ON"] * 5
        assert dev.power == "on"

    run(scenario())


def test_turn_on_recovers_after_flaky_first_toggle():
    """First toggle lost, second applied: overall success with two toggles."""
    async def scenario():
        dev = FakeDevice(power="off")
        seen = {"n": 0}

        def filt(command):
            if command == "ON":
                seen["n"] += 1
                return seen["n"] > 1
            return True

        dev.command_filter = filt
        api = DeviceAPI.build(dev)
        assert await api.async_turn_on() is True
        assert dev.commands == ["ON", "ON"]
        assert dev.power == "on"

    run(scenario())


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for test in tests:
        test()
        print(f"PASS {test.__name__}")
    print(f"\nAll {len(tests)} tests passed.")


if __name__ == "__main__":
    main()
