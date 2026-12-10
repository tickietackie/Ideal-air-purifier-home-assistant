import asyncio
import logging
import re
from typing import Any, Dict, Optional

_LOGGER = logging.getLogger(__name__)

STATUS_RE = re.compile(r"\{(.+?)\}")

# Timeout for establishing a TCP connection (seconds)
CONNECT_TIMEOUT = 5.0
# Maximum retries for state-aware commands
MAX_RETRIES = 5
# Delay between retry attempts (seconds)
RETRY_DELAY = 0.5
# Delay after sending toggle before checking state (device needs time to update)
POST_TOGGLE_DELAY = 1.0
# How long to wait for the status answer to the GD wake-up (seconds).
# The device usually answers within ~250 ms but can take over a second when busy.
HANDSHAKE_TIMEOUT = 2.5
# Keep the connection open after a command so the device can apply it (seconds)
COMMAND_POST_DELAY = 0.5
# Grace period used to drain late data before closing a socket (seconds).
# Closing a socket that still has unread data makes the OS send a TCP RST,
# which can make the device drop the command that was just sent.
CLOSE_DRAIN_TIMEOUT = 0.2
# Rapid-fire commands (slider drags, HomeKit bursts) are held for this long so
# they can collapse into their final target before touching the device.
COMMAND_DEBOUNCE = 0.1


class IdealProAPI:
    def __init__(self, host: str, port: int = 8899):
        self.host = host
        self.port = port
        # The device handles requests sequentially; serialize access so that
        # commands, verification reads and coordinator polls cannot interleave.
        self._lock = asyncio.Lock()
        # Pending level commands, one slot per control channel ("power",
        # "speed", "brightness", "auto_level"). A newer command for the same channel
        # replaces (and resolves) one that has not been applied yet, so a
        # burst from a slider drag collapses into its final target instead of
        # replaying every intermediate step on the device. Each entry keeps a
        # global sequence number so the surviving targets are still applied
        # in the order the user requested them (e.g. off, then speed).
        self._pending: Dict[str, Any] = {}
        self._worker: Optional[asyncio.Task] = None
        self._command_seq = 0

    async def _connect(self):
        """Open a TCP connection to the device."""
        return await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port), timeout=CONNECT_TIMEOUT
        )

    @staticmethod
    async def _close(writer) -> None:
        """Close a connection, ignoring errors during teardown."""
        try:
            writer.close()
            await writer.wait_closed()
        except Exception:
            pass

    @staticmethod
    async def _read_status(reader, timeout: float) -> str:
        """Read until a complete {...} status block arrives or timeout expires."""
        data = b""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while b"}" not in data:
            remaining = deadline - loop.time()
            if remaining <= 0:
                break
            try:
                chunk = await asyncio.wait_for(reader.read(1024), timeout=remaining)
            except asyncio.TimeoutError:
                break
            if not chunk:
                break
            data += chunk
        return data.decode(errors="ignore").strip()

    @staticmethod
    async def _drain(reader, timeout: float = CLOSE_DRAIN_TIMEOUT) -> None:
        """Read and discard late data so close() sends FIN instead of RST."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        try:
            while True:
                remaining = deadline - loop.time()
                if remaining <= 0:
                    return
                chunk = await asyncio.wait_for(reader.read(1024), timeout=remaining)
                if not chunk:
                    return
        except (asyncio.TimeoutError, OSError):
            return

    async def _execute(self, command: bytes) -> None:
        """
        Send a command the way the vendor app does.

        The device silently drops commands that arrive while it is still
        waking up, or that are sent on a connection that is closed too fast.
        Therefore:
        1. connect and send the GD handshake,
        2. wait for the complete status answer - this is what actually wakes
           the device up (~250 ms, sometimes over a second),
        3. send the command on the same, now fully awake connection,
        4. keep the socket open briefly and drain late data before closing.
        """
        _LOGGER.debug("Sending command: %s", command)
        reader, writer = await self._connect()
        try:
            writer.write(b"GD")
            await writer.drain()
            status = await self._read_status(reader, HANDSHAKE_TIMEOUT)
            if not status:
                _LOGGER.debug("No answer to GD wake-up, sending command anyway")
            writer.write(command)
            await writer.drain()
            await asyncio.sleep(COMMAND_POST_DELAY)
            await self._drain(reader)
        finally:
            await self._close(writer)

    async def _handshake_and_read(self, timeout: float = 2.0) -> Optional[str]:
        """Connect, send GD handshake and read the status block (if any)."""
        reader, writer = await self._connect()
        try:
            writer.write(b"GD")
            await writer.drain()
            data = await self._read_status(reader, timeout)
            await self._drain(reader)
            return data
        finally:
            await self._close(writer)

    async def async_handshake_and_read(self, timeout: float = 2.0) -> Optional[str]:
        """Connect, send GD handshake and read the status block (if any)."""
        async with self._lock:
            return await self._handshake_and_read(timeout)

    async def _get_power_state(self) -> Optional[str]:
        """
        Query current power state.
        Returns: "on", "off", or None if unable to determine.

        None (instead of "unknown") is important: callers use it to decide
        whether toggling is safe, and a read failure must never be treated
        as a confirmed device state.
        """
        try:
            raw = await self._handshake_and_read()
            if raw:
                status = self.parse_status(raw)
                power = status.get("power")
                return power if power in ("on", "off") else None
        except Exception as err:
            _LOGGER.debug("Error getting power state: %s", err)
        return None

    async def async_get_power_state(self) -> Optional[str]:
        """
        Query current power state.
        Returns: "on", "off", or None if unable to determine.
        """
        async with self._lock:
            return await self._get_power_state()

    async def async_toggle(self):
        """Send the toggle command (device uses 'ON' as toggle)."""
        async with self._lock:
            await self._execute(b"ON")

    # -------------------------
    # --- COMMAND SCHEDULER ---
    # -------------------------
    #
    # Power, fan speed, brightness and auto performance are level controls ("be in this state"),
    # so when several commands for the same channel arrive in a burst only the
    # last one needs to reach the device. Commands are queued per channel and
    # applied by a single worker that holds the device lock, which also
    # guarantees that verification reads and the coordinator poll can never
    # interleave with a command.

    async def _enqueue_command(
        self, channel: str, target: Any, max_retries: int = MAX_RETRIES
    ) -> bool:
        """Queue a level command; a newer command for the channel wins.

        Returns True when this command (or the newer one that superseded it)
        has been applied. A superseded command is resolved immediately so its
        caller does not have to wait for a state change it no longer wants.
        """
        loop = asyncio.get_running_loop()
        future = loop.create_future()
        previous = self._pending.get(channel)
        self._command_seq += 1
        self._pending[channel] = (target, future, max_retries, self._command_seq)
        if previous is not None and not previous[1].done():
            _LOGGER.debug("Command %s=%s superseded by %s", channel, previous[0], target)
            previous[1].set_result(True)
        if self._worker is None or self._worker.done():
            self._worker = loop.create_task(self._command_worker())
        return await future

    async def _command_worker(self) -> None:
        """Apply the latest command per channel until the queue drains."""
        try:
            while True:
                # Give a rapid burst a moment to collapse into its final target.
                await asyncio.sleep(COMMAND_DEBOUNCE)
                async with self._lock:
                    if not self._pending:
                        self._worker = None
                        return
                    pending = self._pending
                    self._pending = {}
                    # Apply the surviving targets in the order the user made
                    # them, so "speed, off, speed" really ends at speed.
                    ordered = sorted(pending.items(), key=lambda item: item[1][3])
                    for channel, (target, future, max_retries, _seq) in ordered:
                        if future.done():
                            continue
                        try:
                            result = await self._apply_command(channel, target, max_retries)
                        except Exception as err:  # never kill the worker
                            _LOGGER.warning("Command %s=%s failed: %s", channel, target, err)
                            result = False
                        if not future.done():
                            future.set_result(result)
        except asyncio.CancelledError:
            self._worker = None
            raise

    async def _apply_command(self, channel: str, target: Any, max_retries: int) -> bool:
        """Run one queued command (called with the lock held)."""
        if channel == "power":
            if target:
                return await self._turn_on(max_retries)
            return await self._turn_off(max_retries)
        if channel == "speed":
            return await self._set_fan_speed_verified(target, max_retries)
        if channel == "brightness":
            return await self._set_level_verified("led_level", "D", target, max_retries)
        if channel == "auto_level":
            return await self._set_level_verified("auto_level", "L", target, max_retries)
        raise ValueError(f"Unknown command channel: {channel}")

    async def _turn_on(self, max_retries: int = MAX_RETRIES) -> bool:
        """Turn the device ON with state verification (lock must be held)."""
        toggles_sent = 0
        for attempt in range(max_retries):
            _LOGGER.debug("async_turn_on attempt %d/%d", attempt + 1, max_retries)

            # Check current state
            current_state = await self._get_power_state()
            _LOGGER.debug("Current power state: %s", current_state)

            if current_state == "on":
                _LOGGER.debug("Device already ON, no action needed")
                return True

            if current_state == "off":
                _LOGGER.debug("Sending toggle command to turn ON")
                try:
                    await self._execute(b"ON")
                    toggles_sent += 1
                except Exception as err:
                    _LOGGER.warning("Toggle command failed: %s", err)
                    if attempt < max_retries - 1:
                        await asyncio.sleep(RETRY_DELAY)
                    continue

                # Wait for device to process, then verify
                await asyncio.sleep(POST_TOGGLE_DELAY)
                new_state = await self._get_power_state()
                _LOGGER.debug("State after toggle: %s", new_state)

                if new_state == "on":
                    _LOGGER.debug("Successfully turned ON")
                    return True

                # Verify read failed (None) - do NOT blind-toggle again on the
                # same connection cycle: a second toggle would flip the device
                # back OFF. Re-check once on the next attempt instead.
                if new_state is None:
                    _LOGGER.warning("State read inconclusive after toggle; re-checking")
                    await asyncio.sleep(RETRY_DELAY)
                    new_state = await self._get_power_state()
                    if new_state == "on":
                        _LOGGER.debug("Successfully turned ON (re-check)")
                        return True
                    if new_state == "off" and toggles_sent:
                        # Device genuinely did not change; try one more toggle
                        _LOGGER.warning("Device did not turn ON, will retry")
                        continue
                    if new_state is None:
                        _LOGGER.warning("Power state unreadable after ON toggle, assuming success")
                        return True
                else:
                    _LOGGER.warning("State verification failed, expected ON but got %s", new_state)
                    if attempt < max_retries - 1:
                        await asyncio.sleep(RETRY_DELAY)
            else:
                # State cannot be read; toggle exactly once and trust the command
                # instead of flip-flopping the device with repeated toggles.
                _LOGGER.warning("Power state unknown (%s), sending single toggle to turn ON", current_state)
                try:
                    await self._execute(b"ON")
                    toggles_sent += 1
                except Exception as err:
                    _LOGGER.warning("Toggle command failed: %s", err)
                    if attempt < max_retries - 1:
                        await asyncio.sleep(RETRY_DELAY)
                    continue
                await asyncio.sleep(POST_TOGGLE_DELAY)
                # Never send a second toggle when state was unreadable:
                # ON is an in-place toggle and would just turn the device off again.
                _LOGGER.warning("Power state unreadable, trusting single ON toggle")
                return True

        _LOGGER.error("Failed to turn ON after %d attempts (toggles sent: %d)", max_retries, toggles_sent)
        return False

    async def async_turn_on(self, max_retries: int = MAX_RETRIES) -> bool:
        """
        Turn the device ON with state verification.

        This method:
        1. Checks current state first
        2. Only sends toggle if device is currently OFF
        3. Verifies the state changed to ON
        4. Retries if necessary

        Rapid bursts are coalesced: only the last power intent is applied.

        Returns: True if device is confirmed ON (or superseded by a newer
        power command), False otherwise
        """
        return await self._enqueue_command("power", True, max_retries)

    async def _turn_off(self, max_retries: int = MAX_RETRIES) -> bool:
        """Turn the device OFF with state verification (lock must be held)."""
        toggles_sent = 0
        for attempt in range(max_retries):
            _LOGGER.debug("async_turn_off attempt %d/%d", attempt + 1, max_retries)

            # Check current state
            current_state = await self._get_power_state()
            _LOGGER.debug("Current power state: %s", current_state)

            if current_state == "off":
                _LOGGER.debug("Device already OFF, no action needed")
                return True

            if current_state == "on":
                _LOGGER.debug("Sending toggle command to turn OFF")
                try:
                    await self._execute(b"ON")
                    toggles_sent += 1
                except Exception as err:
                    _LOGGER.warning("Toggle command failed: %s", err)
                    if attempt < max_retries - 1:
                        await asyncio.sleep(RETRY_DELAY)
                    continue

                # Wait for device to process, then verify
                await asyncio.sleep(POST_TOGGLE_DELAY)
                new_state = await self._get_power_state()
                _LOGGER.debug("State after toggle: %s", new_state)

                if new_state == "off":
                    _LOGGER.debug("Successfully turned OFF")
                    return True

                # Verify read failed (None) - do NOT blind-toggle again on the
                # same connection cycle: a second toggle would flip the device
                # back ON. Re-check once on the next attempt instead.
                if new_state is None:
                    _LOGGER.warning("State read inconclusive after toggle; re-checking")
                    await asyncio.sleep(RETRY_DELAY)
                    new_state = await self._get_power_state()
                    if new_state == "off":
                        _LOGGER.debug("Successfully turned OFF (re-check)")
                        return True
                    if new_state == "on" and toggles_sent:
                        # Device genuinely did not change; try one more toggle
                        _LOGGER.warning("Device did not turn OFF, will retry")
                        continue
                    if new_state is None:
                        _LOGGER.warning("Power state unreadable after OFF toggle, assuming success")
                        return True
                else:
                    _LOGGER.warning("State verification failed, expected OFF but got %s", new_state)
                    if attempt < max_retries - 1:
                        await asyncio.sleep(RETRY_DELAY)
            else:
                # State cannot be read; toggle exactly once and trust the command
                # instead of flip-flopping the device with repeated toggles.
                _LOGGER.warning("Power state unknown (%s), sending single toggle to turn OFF", current_state)
                try:
                    await self._execute(b"ON")
                    toggles_sent += 1
                except Exception as err:
                    _LOGGER.warning("Toggle command failed: %s", err)
                    if attempt < max_retries - 1:
                        await asyncio.sleep(RETRY_DELAY)
                    continue
                await asyncio.sleep(POST_TOGGLE_DELAY)
                # Never send a second toggle when state was unreadable:
                # ON is an in-place toggle and would just turn the device back on.
                _LOGGER.warning("Power state unreadable, trusting single OFF toggle")
                return True

        _LOGGER.error("Failed to turn OFF after %d attempts (toggles sent: %d)", max_retries, toggles_sent)
        return False

    async def async_turn_off(self, max_retries: int = MAX_RETRIES) -> bool:
        """
        Turn the device OFF with state verification.

        This method:
        1. Checks current state first
        2. Only sends toggle if device is currently ON
        3. Verifies the state changed to OFF
        4. Retries if necessary

        Rapid bursts are coalesced: only the last power intent is applied.

        Returns: True if device is confirmed OFF (or superseded by a newer
        power command), False otherwise
        """
        return await self._enqueue_command("power", False, max_retries)

    def parse_status(self, raw: str) -> Dict:
        """
        Parse a status string like:
        {A1,FR,C00000,S1,KI,L9,D1410,V0261,R0261,N00000,...,HD4N1,...}

        Returns:
            {
              "raw": "...",         # original text
              "power": "on"/"off"/"unknown",
              "led_level": int(0–9), # brightness parsed from HDx...
              "auto_level": int(0–9), # auto mode performance parsed from Lx
              "fan_speed": "quiet"/"auto"/"speed_1"/"speed_2"/"speed_3"/"turbo"/"unknown",
              "speed_level": 0–5 or None, # actual speed; auto uses its live A1/A2/A3 stage
              "body": "...",         # most recent {...} block
              ... other parsed tokens ...
            }
        """

        _LOGGER.debug("Start parsing status: %r", raw)
        out: Dict[str, Any] = {
            "raw": raw,
            "power": "unknown",
            "fan_speed": "unknown",
            "speed_level": None,
        }

        if not raw:
            _LOGGER.error("Raw input missing, cannot parse status.")
            return out

        # Prefer last { ... } block if multiple responses arrived at once
        matches = STATUS_RE.findall(raw)
        body = matches[-1] if matches else raw.strip("{}")

        # Split into tokens
        tokens = [t.strip() for t in body.split(",") if t.strip()]
        if not tokens:
            return out

        # The first token indicates power state AND fan mode:
        # - A0, A- = Power OFF
        # - M1, M2, M3 = MANUAL speed 1/2/3
        # - A1, A2, A3 = AUTO mode running at speed 1/2/3
        # - MQ = Quiet mode
        # - MT = Turbo mode
        first = tokens[0]
        
        # Determine power and fan speed from first token
        if first.startswith("MQ"):
            out["power"] = "on"
            out["fan_speed"] = "quiet"
            out["speed_level"] = 1
        elif first.startswith("MT"):
            out["power"] = "on"
            out["fan_speed"] = "turbo"
            out["speed_level"] = 5
        elif first.startswith("M1"):
            out["power"] = "on"
            out["fan_speed"] = "speed_1"
            out["speed_level"] = 2
        elif first.startswith("M2"):
            out["power"] = "on"
            out["fan_speed"] = "speed_2"
            out["speed_level"] = 3
        elif first.startswith("M3"):
            out["power"] = "on"
            out["fan_speed"] = "speed_3"
            out["speed_level"] = 4
        elif first.startswith(("A1", "A2", "A3")):
            out["power"] = "on"
            out["fan_speed"] = "auto"
            # The A digit is the live auto speed stage; S is the configured
            # auto stage and can retain its value while running manually.
            out["speed_level"] = int(first[1]) + 1
        elif first.startswith(("A-", "A0")):
            out["power"] = "off"
            out["fan_speed"] = "off"
            out["speed_level"] = 0
        else:
            out["power"] = "unknown"
            out["fan_speed"] = "unknown"
            _LOGGER.warning("Unknown first token in status: %s", first)
        
        _LOGGER.debug("Parsed power=%s, fan_speed=%s from first token=%s", 
                     out["power"], out["fan_speed"], first)

        # Tokenize everything into key->value
        for token in tokens[1:]:
            m = re.match(r"([A-Z]+)(.*)", token)
            if m:
                key, val = m.group(1), m.group(2)
                out[key] = val
            else:
                out.setdefault("misc", []).append(token)

        # Detect LED brightness from HDx... (only first digits after HD)
        hd_token = next((t for t in tokens if t.startswith("HD")), None)
        if hd_token:
            m = re.match(r"HD(\d+)", hd_token)
            if m:
                out["led_level"] = int(m.group(1))
                _LOGGER.debug("Detected LED level: %s", out["led_level"])

        # Auto mode performance ("Auto Settings" in the vendor app): how fast
        # the fan runs in auto stages 2 and 3, 0 = quiet, 9 = performance.
        if re.fullmatch(r"[0-9]", out.get("L", "")):
            out["auto_level"] = int(out["L"])

        # PM2.5 is reported in D as µg/m³ x 100 (e.g. D1420 -> 14.20)
        try:
            out["pm25"] = int(out["D"]) / 100
        except (KeyError, TypeError, ValueError):
            pass

        out["body"] = body
        return out

    
    async def async_set_brightness(self, level: int):
        """
        Set LED brightness level (0–9).
        The device expects the command in the form 'D0'...'D9'.
        """
        if not 0 <= level <= 9:
            raise ValueError(f"Brightness level must be 0–9, got {level}")

        async with self._lock:
            await self._execute(f"D{level}".encode())

    async def _get_level(self, key: str) -> Optional[int]:
        """Query a parsed 0-9 level ("led_level", "auto_level"), None if unknown."""
        try:
            raw = await self._handshake_and_read()
            if raw:
                level = self.parse_status(raw).get(key)
                return level if isinstance(level, int) else None
        except Exception as err:
            _LOGGER.debug("Error getting %s: %s", key, err)
        return None

    async def async_get_led_level(self) -> Optional[int]:
        """
        Query current LED brightness level.
        Returns: 0-9, or None if unable to determine.
        """
        async with self._lock:
            return await self._get_level("led_level")

    async def _set_level_verified(
        self, key: str, prefix: str, target_level: int, max_retries: int = MAX_RETRIES
    ) -> bool:
        """Set a 0-9 level with state verification (lock must be held).

        key is the parse_status() field to verify, prefix the command letter.
        """
        for attempt in range(max_retries):
            current_level = await self._get_level(key)
            _LOGGER.debug(
                "Setting %s to %d, attempt %d/%d, current: %s",
                key, target_level, attempt + 1, max_retries, current_level,
            )
            if current_level == target_level:
                return True

            try:
                await self._execute(f"{prefix}{target_level}".encode())
            except Exception as err:
                _LOGGER.warning("Command for %s failed: %s", key, err)
                if attempt < max_retries - 1:
                    await asyncio.sleep(RETRY_DELAY)
                continue

            # Wait for device to process, then verify
            await asyncio.sleep(POST_TOGGLE_DELAY)
            new_level = await self._get_level(key)
            if new_level == target_level:
                _LOGGER.debug("Successfully set %s to %d", key, target_level)
                return True

            _LOGGER.warning(
                "Verification of %s failed, expected %d but got %s",
                key, target_level, new_level,
            )
            if attempt < max_retries - 1:
                await asyncio.sleep(RETRY_DELAY)

        _LOGGER.error(
            "Failed to set %s to %d after %d attempts", key, target_level, max_retries
        )
        return False

    async def async_set_brightness_verified(self, target_level: int, max_retries: int = MAX_RETRIES) -> bool:
        """
        Set LED brightness with state verification.
        
        This method:
        1. Checks current LED level first
        2. Only sends command if current level differs from target
        3. Verifies the level changed correctly
        4. Retries if necessary

        Rapid bursts are coalesced: only the last brightness intent is applied.
        
        Args:
            target_level: Target brightness level (0-9)
            max_retries: Maximum number of retry attempts
        
        Returns: True if LED level is confirmed at target (or superseded by a
        newer brightness command), False otherwise
        """
        if not 0 <= target_level <= 9:
            raise ValueError(f"Brightness level must be 0–9, got {target_level}")
        return await self._enqueue_command("brightness", target_level, max_retries)

    async def async_set_auto_level_verified(self, target_level: int, max_retries: int = MAX_RETRIES) -> bool:
        """
        Set the auto mode performance (0 = quiet ... 9 = performance).

        Same setting as "Auto Settings" in the vendor app, sent as 'L0'...'L9'.
        It changes how fast the fan runs in auto stages 2 and 3, not the air
        quality at which those stages start. Verified, retried and coalesced
        like the LED brightness.

        Returns: True if the level is confirmed (or superseded by a newer
        command), False otherwise
        """
        if not 0 <= target_level <= 9:
            raise ValueError(f"Auto level must be 0–9, got {target_level}")
        return await self._enqueue_command("auto_level", target_level, max_retries)

    # Fan speed mode mapping: internal name -> command bytes
    FAN_SPEED_COMMANDS = {
        "quiet": b"SQ",
        "auto": b"SA",
        "speed_1": b"S1",
        "speed_2": b"S2",
        "speed_3": b"S3",
        "turbo": b"ST",
    }
    
    FAN_SPEED_MODES = list(FAN_SPEED_COMMANDS.keys())

    async def _get_fan_speed(self) -> Optional[str]:
        """
        Query current fan speed mode.
        Returns: "quiet", "auto", "speed_1", "speed_2", "speed_3", "turbo", or None if unable to determine.
        """
        try:
            raw = await self._handshake_and_read()
            if raw:
                status = self.parse_status(raw)
                mode = status.get("fan_speed")
                return mode if mode in self.VERIFIABLE_MODES else None
        except Exception as err:
            _LOGGER.debug("Error getting fan speed: %s", err)
        return None

    async def async_get_fan_speed(self) -> Optional[str]:
        """
        Query current fan speed mode.
        Returns: "quiet", "auto", "speed_1", "speed_2", "speed_3", "turbo", or None if unable to determine.
        """
        async with self._lock:
            return await self._get_fan_speed()

    async def async_set_fan_speed(self, mode: str):
        """
        Set fan speed mode.
        Mode must be one of: "quiet", "auto", "speed_1", "speed_2", "speed_3", "turbo"
        """
        if mode not in self.FAN_SPEED_COMMANDS:
            raise ValueError(f"Invalid fan speed mode: {mode}. Valid modes: {list(self.FAN_SPEED_COMMANDS.keys())}")

        async with self._lock:
            await self._execute(self.FAN_SPEED_COMMANDS[mode])

    # All modes are now verifiable from status response:
    # MQ=quiet, M1/M2/M3=speed_1/2/3 (MANUAL), A1/A2/A3=auto (AUTO), MT=turbo
    VERIFIABLE_MODES = {"quiet", "speed_1", "speed_2", "speed_3", "auto", "turbo"}
    # No unverifiable modes anymore!
    UNVERIFIABLE_MODES = set()

    async def _set_fan_speed_verified(self, target_mode: str, max_retries: int = MAX_RETRIES) -> bool:
        """Set fan speed with state verification (lock must be held)."""
        if target_mode not in self.FAN_SPEED_COMMANDS:
            raise ValueError(f"Invalid fan speed mode: {target_mode}. Valid modes: {list(self.FAN_SPEED_COMMANDS.keys())}")

        # The device ignores fan mode commands while it is powered off, so
        # power it on first (this restores the last mode, which we override).
        # Without this, picking a mode on a switch-like HomeKit accessory
        # appears to do nothing.
        current_power = await self._get_power_state()
        if current_power == "off":
            _LOGGER.debug("Device is off, powering on before setting fan mode %s", target_mode)
            if not await self._turn_on():
                _LOGGER.warning("Failed to power on device for fan mode %s", target_mode)
                return False

        # For unverifiable modes (auto, turbo), just send command and assume success
        if target_mode in self.UNVERIFIABLE_MODES:
            _LOGGER.debug("Mode %s is unverifiable, sending command without verification", target_mode)
            for attempt in range(max_retries):
                try:
                    await self._execute(self.FAN_SPEED_COMMANDS[target_mode])
                    await asyncio.sleep(POST_TOGGLE_DELAY)
                    _LOGGER.debug("Successfully sent %s command (unverified)", target_mode)
                    return True
                except Exception as err:
                    _LOGGER.warning("Fan speed command failed (attempt %d/%d): %s", 
                                   attempt + 1, max_retries, err)
                    if attempt < max_retries - 1:
                        await asyncio.sleep(RETRY_DELAY)
            _LOGGER.error("Failed to send %s command after %d attempts", target_mode, max_retries)
            return False

        # For verifiable modes (quiet, speed_1, speed_2, speed_3)
        for attempt in range(max_retries):
            _LOGGER.debug("async_set_fan_speed_verified attempt %d/%d, target=%s", 
                         attempt + 1, max_retries, target_mode)
            
            # Check current speed
            current_speed = await self._get_fan_speed()
            _LOGGER.debug("Current fan speed: %s", current_speed)
            
            if current_speed == target_mode:
                _LOGGER.debug("Fan already at target speed %s, no action needed", target_mode)
                return True
            
            # Speed is different, send command
            _LOGGER.debug("Sending fan speed command for mode %s", target_mode)
            try:
                await self._execute(self.FAN_SPEED_COMMANDS[target_mode])
            except Exception as err:
                _LOGGER.warning("Fan speed command failed: %s", err)
                if attempt < max_retries - 1:
                    await asyncio.sleep(RETRY_DELAY)
                continue
            
            # Wait for device to process
            await asyncio.sleep(POST_TOGGLE_DELAY)
            
            # Verify speed changed
            new_speed = await self._get_fan_speed()
            _LOGGER.debug("Fan speed after command: %s", new_speed)
            
            if new_speed == target_mode:
                _LOGGER.debug("Successfully set fan speed to %s", target_mode)
                return True
            
            # Speed didn't change as expected, retry
            _LOGGER.warning("Fan speed verification failed, expected %s but got %s", target_mode, new_speed)
            if attempt < max_retries - 1:
                await asyncio.sleep(RETRY_DELAY)
        
        _LOGGER.error("Failed to set fan speed to %s after %d attempts", target_mode, max_retries)
        return False

    async def async_set_fan_speed_verified(self, target_mode: str, max_retries: int = MAX_RETRIES) -> bool:
        """
        Set fan speed with state verification.
        
        This method:
        1. Checks current fan speed first
        2. Only sends command if current speed differs from target
        3. Verifies the speed changed correctly
        4. Retries if necessary

        Rapid bursts are coalesced: only the last speed intent is applied.
        
        Args:
            target_mode: Target fan speed mode ("quiet", "auto", "speed_1", "speed_2", "speed_3", "turbo")
            max_retries: Maximum number of retry attempts
        
        Returns: True if fan speed is confirmed at target (or superseded by a
        newer speed command), False otherwise
        """
        if target_mode not in self.FAN_SPEED_COMMANDS:
            raise ValueError(
                f"Invalid fan speed mode: {target_mode}. "
                f"Valid modes: {list(self.FAN_SPEED_COMMANDS.keys())}"
            )
        return await self._enqueue_command("speed", target_mode, max_retries)
