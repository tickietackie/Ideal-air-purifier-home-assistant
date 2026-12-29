#!/usr/bin/env python3
"""Offline tests of the TCP layer in IdealProAPI against a local server.

The other API tests replace the network layer; these run the real one and
check what a purifier would actually receive.

    python3 test/test_wire.py
"""

import asyncio
import contextlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ha_test_utils import FakeDevice, load_component, run

api_mod = load_component("api")
# Silent-device cases would otherwise wait for the real timeouts.
api_mod.HANDSHAKE_TIMEOUT = 0.1
api_mod.CLOSE_DRAIN_TIMEOUT = 0.05


@contextlib.asynccontextmanager
async def purifier(device, answer=lambda connection: True, before_answer=None):
    """Serve a FakeDevice on a local port; yields an API connected to it."""
    connections = 0

    async def handle(reader, writer):
        nonlocal connections
        connections += 1
        number = connections
        with contextlib.suppress(ConnectionError):
            while data := await reader.read(64):
                text = data.decode()
                if text.startswith("GD"):
                    text = text[2:]
                    if before_answer:
                        before_answer(number)
                    if answer(number):
                        writer.write(device.status().encode())
                        await writer.drain()
                if text:
                    device.execute(text)
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    try:
        yield api_mod.IdealProAPI("127.0.0.1", server.sockets[0].getsockname()[1])
    finally:
        server.close()


def test_power_round_trip():
    async def scenario():
        dev = FakeDevice(power="off", last_mode="speed_2")
        async with purifier(dev) as api:
            assert await api.async_turn_on() is True
            assert (dev.power, dev.commands) == ("on", ["ON"])
            assert await api.async_turn_off() is True
            assert (dev.power, dev.commands) == ("off", ["ON", "ON"])

    run(scenario())


def test_toggle_is_withheld_if_wake_up_is_not_answered():
    """Connection 1 reads the state, connection 2 would carry the toggle."""
    async def scenario():
        dev = FakeDevice(power="on")
        async with purifier(dev, answer=lambda n: n != 2) as api:
            assert await api._execute(b"D5") is True  # connection 1
            assert await api._execute(b"ON", only_if_power="on") is False
        assert dev.commands == ["D5"]
        assert dev.power == "on"

    run(scenario())


def test_toggle_is_withheld_if_someone_used_the_remote():
    """Switched off by hand between read and toggle: must stay off."""
    async def scenario():
        dev = FakeDevice(power="on")

        def remote(connection):
            if connection == 2:
                dev.power = "off"

        async with purifier(dev, before_answer=remote) as api:
            assert await api.async_turn_off() is True
        assert dev.commands == []
        assert dev.power == "off"

    run(scenario())


def test_garbage_status_never_toggles():
    async def scenario():
        dev = FakeDevice(power="on")
        for garbage in ("{XX,1}", "{A", "hello", "{}"):
            dev.status = lambda text=garbage: text
            async with purifier(dev) as api:
                read = api._handshake_and_read
                api._handshake_and_read = lambda: read(0.1)
                assert await api.async_turn_off() is False
        assert dev.commands == []

    run(scenario())


def test_unreachable_device_fails():
    async def scenario():
        async with purifier(FakeDevice()) as api:
            pass  # server is closed again, the port refuses connections
        assert await api.async_turn_on() is False
        assert await api.async_set_brightness_verified(3) is False

    run(scenario())


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for test in tests:
        test()
        print(f"PASS {test.__name__}")
    print(f"\nAll {len(tests)} tests passed.")


if __name__ == "__main__":
    main()
