"""Client for the Wi-Fi module inside Ideal Pro air purifiers.

The purifier's Wi-Fi module is a Hi-Flying HF-LPT120. Besides the purifier's
own TCP socket (port 8899) it answers the module vendor's configuration
protocol on UDP port 48899:

    -> "HF-A11ASSISTHREAD"           <- "<ip>,<mac>,<module id>"
    -> "+ok"                         (no answer; enters command mode)
    -> "AT+<CMD>[=<args>]\\r"         <- "+ok[=<value>]\\r\\n\\r\\n" or "+ERR=<n>"

The module ID is "IDEAL" after a WLAN reset and "IDEAL_NET" once the vendor
app has set the purifier up. The protocol needs no password, so it works on
the purifier's setup hotspot ("IDEAL", module at 10.10.100.254) as well as on
the home network.

This file uses only the standard library and blocking sockets: Home
Assistant calls it in an executor, and tools/ideal_wifi_setup.py loads it
directly so the command line tool and the integration share one
implementation.
"""

import socket
import time

CONFIG_PORT = 48899
SETUP_AP_HOST = "10.10.100.254"
SETUP_AP_SSID = "IDEAL"
HELLO = b"HF-A11ASSISTHREAD"
MODULE_ID_PREFIX = "IDEAL"
AUTH_MODES = ("WPA2PSK", "WPAPSK", "OPEN")


class ModuleError(Exception):
    """The Wi-Fi module did not answer or rejected a command."""


def format_mac(raw):
    """Return "28:9c:6e:6d:04:99" for "289C6E6D0499" (or any separator style)."""
    digits = "".join(ch for ch in raw.lower() if ch in "0123456789abcdef")
    if len(digits) != 12:
        return raw.lower()
    return ":".join(digits[i:i + 2] for i in range(0, 12, 2))


def is_ideal_module(module_id):
    """True for the module IDs Ideal purifiers report."""
    return module_id.upper().startswith(MODULE_ID_PREFIX)


def _parse_hello(data):
    parts = data.decode(errors="replace").strip().split(",")
    if len(parts) < 2 or not parts[1].strip():
        return None
    return {
        "ip": parts[0].strip(),
        "mac": format_mac(parts[1]),
        "module_id": parts[2].strip() if len(parts) > 2 else "",
    }


class WifiModule:
    """Minimal blocking client for the configuration protocol."""

    def __init__(self, host, port=CONFIG_PORT, timeout=2.0, retries=3):
        self.addr = (host, port)
        self.timeout = timeout
        self.retries = retries
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.settimeout(timeout)
        self.info = None

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _drain(self):
        """Drop stale datagrams.

        The module sometimes answers the "+ok" acknowledgement with "+ERR=-1",
        and a retried request can produce a late second answer.
        """
        self.sock.settimeout(0.05)
        try:
            while True:
                self.sock.recvfrom(4096)
        except OSError:
            pass
        finally:
            self.sock.settimeout(self.timeout)

    def _request(self, payload):
        last_error = None
        for _ in range(self.retries):
            self._drain()
            self.sock.sendto(payload, self.addr)
            try:
                data, _addr = self.sock.recvfrom(4096)
                return data
            except socket.timeout as err:
                last_error = err
        raise ModuleError(
            f"no answer from {self.addr[0]}:{self.addr[1]} ({last_error})"
        )

    def enter_command_mode(self):
        """Handshake; returns {"ip", "mac", "module_id"}."""
        info = _parse_hello(self._request(HELLO))
        if info is None:
            raise ModuleError("unexpected handshake reply")
        self.info = info
        # Acknowledge; the module gives no (useful) answer to this datagram.
        self.sock.sendto(b"+ok", self.addr)
        time.sleep(0.2)
        return info

    def at(self, command):
        """Send one AT command and return the value after "+ok" / "+ok=".

        Raises ModuleError on "+ERR" or an unexpected answer.
        """
        reply = self._request((command + "\r").encode()).decode(errors="replace")
        return self._check(command, reply)

    @staticmethod
    def _check(command, reply):
        stripped = reply.strip()
        if stripped.startswith("+ok"):
            return stripped[4:] if stripped.startswith("+ok=") else ""
        raise ModuleError(f"{command.split('=')[0]} failed: {stripped!r}")

    def at_multiline(self, command, settle=1.0):
        """Send a command whose answer can span several datagrams (AT+WSCAN)."""
        self._drain()
        self.sock.sendto((command + "\r").encode(), self.addr)
        reply = ""
        deadline = time.monotonic() + self.timeout + 6.0
        while time.monotonic() < deadline:
            try:
                data, _addr = self.sock.recvfrom(4096)
            except socket.timeout:
                if reply:
                    break
                continue
            text = data.decode(errors="replace")
            if not reply and text.strip().startswith("+ERR"):
                # Stale answer to an earlier datagram; the real one follows.
                continue
            reply += text
            if reply.endswith("\r\n\r\n"):
                break
            self.sock.settimeout(settle)
        self.sock.settimeout(self.timeout)
        if not reply:
            raise ModuleError(f"no answer to {command}")
        head, _, body = reply.partition("\n")
        self._check(command, head)
        return body

    def send_only(self, command):
        """Send a command that gets no reliable answer (reboot, quit)."""
        self.sock.sendto((command + "\r").encode(), self.addr)


def hello(host, timeout=1.5, retries=2, port=CONFIG_PORT):
    """Return {"ip", "mac", "module_id"} of the module at host, or None."""
    try:
        with WifiModule(host, port=port, timeout=timeout, retries=retries) as m:
            return _parse_hello(m._request(HELLO))
    except (ModuleError, OSError):
        return None


def discover(timeout=2.0, port=CONFIG_PORT, target="255.255.255.255"):
    """Broadcast the handshake and return every module that answers."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.settimeout(0.3)
    found = {}
    try:
        sock.sendto(HELLO, (target, port))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                data, addr = sock.recvfrom(1024)
            except socket.timeout:
                continue
            info = _parse_hello(data)
            if info is not None:
                found[info["mac"]] = info
    finally:
        sock.close()
    return list(found.values())


def parse_scan(body):
    """Parse the AT+WSCAN table into a list of networks, strongest first.

    The table looks like "Ch,SSID,BSSID,Security,Indicator" followed by one
    line per access point, e.g. "6,MyWiFi,aa:bb:..,WPA2PSK/AES,80".
    Hidden networks (empty SSID) are skipped; for an SSID seen on several
    access points the strongest one is kept.
    """
    networks = {}
    for line in body.splitlines():
        fields = line.strip().split(",")
        if len(fields) < 5 or fields[0].strip().lower() == "ch":
            continue
        # An SSID may itself contain commas: the last three fields are fixed.
        channel = fields[0].strip()
        ssid = ",".join(fields[1:-3])
        security = fields[-2].strip()
        try:
            signal = int(fields[-1].strip())
        except ValueError:
            continue
        if not ssid:
            continue
        auth, _, encryption = security.partition("/")
        network = {
            "ssid": ssid,
            "channel": channel,
            "auth": auth,
            "encryption": encryption,
            "signal": signal,
        }
        if ssid not in networks or networks[ssid]["signal"] < signal:
            networks[ssid] = network
    return sorted(networks.values(), key=lambda n: -n["signal"])


def security_for(network):
    """Map a scanned network to (auth, encryption) for AT+WSKEY.

    Returns None for networks the purifier should not join (WEP).
    """
    auth = network.get("auth", "").upper()
    encryption = network.get("encryption", "").upper()
    if auth in ("", "OPEN") and encryption in ("", "NONE"):
        return ("OPEN", "NONE")
    if "WEP" in auth or "WEP" in encryption or auth == "SHARED":
        return None
    mode = "WPA2PSK" if "WPA2" in auth else "WPAPSK"
    return (mode, "AES" if "AES" in encryption else "TKIP")


def validate_credentials(ssid, password, auth):
    """Return a list of problems; empty when the values can be sent."""
    problems = []
    if not ssid or len(ssid.encode()) > 32:
        problems.append("the SSID must be 1-32 bytes long")
    if auth == "OPEN":
        if password:
            problems.append("an open network takes no password")
    else:
        if not 8 <= len(password) <= 63:
            problems.append("a WPA password must be 8-63 characters long")
        if "," in password:
            problems.append(
                "the module's AT syntax cannot carry a comma in the password"
            )
    for value in (ssid, password):
        if any(ch in value for ch in "\r\n"):
            problems.append("line breaks are not allowed")
            break
    return problems


def configure_station(module, ssid, password, auth="WPA2PSK", encryption="AES",
                      reboot=True):
    """Store the Wi-Fi credentials, switch to station mode and reboot.

    If a step fails, the previous settings are written back.
    Returns the settings read back from the module before the reboot.
    """
    key = "OPEN,NONE" if auth == "OPEN" else f"{auth},{encryption},{password}"
    # Read first: nothing is written unless the old settings can be restored.
    previous = [(name, module.at(f"AT+{name}")) for name in ("WSSSID", "WSKEY", "WMODE")]
    try:
        module.at(f"AT+WSSSID={ssid}")
        module.at(f"AT+WSKEY={key}")
        module.at("AT+WMODE=STA")
        stored = {
            "ssid": module.at("AT+WSSSID"),
            "auth": module.at("AT+WSKEY").split(",")[0],
            "mode": module.at("AT+WMODE"),
        }
        if stored["ssid"] != ssid or stored["mode"] != "STA":
            raise ModuleError(f"settings did not stick: {stored}")
    except (ModuleError, OSError):
        # Half-written settings would cut the purifier off at its next restart.
        for name, value in previous:
            try:
                module.at(f"AT+{name}={value}")
            except (ModuleError, OSError):
                pass
        raise
    if reboot:
        module.send_only("AT+Z")
    return stored


def read_info(module):
    """Read-only status; never returns the stored Wi-Fi password."""
    result = {}
    for name, command in (
        ("firmware", "AT+VER"),
        ("mode", "AT+WMODE"),
        ("network", "AT+WSSSID"),
        ("link", "AT+WSLK"),
        ("signal", "AT+WSLQ"),
        ("address", "AT+WANN"),
        ("setup_hotspot", "AT+WAP"),
        ("device_socket", "AT+NETP"),
    ):
        try:
            result[name] = module.at(command)
        except ModuleError as err:
            result[name] = f"? ({err})"
    return result


# --- One-shot helpers (open, do one job, leave command mode) -----------------


def scan_networks(host, timeout=3.0):
    """Return the networks the purifier can see (see parse_scan)."""
    with WifiModule(host, timeout=timeout) as module:
        module.enter_command_mode()
        try:
            return parse_scan(module.at_multiline("AT+WSCAN"))
        finally:
            module.send_only("AT+Q")


def current_network(host, timeout=2.0):
    """Return the SSID the purifier is set to join, or None."""
    try:
        with WifiModule(host, timeout=timeout) as module:
            module.enter_command_mode()
            try:
                return module.at("AT+WSSSID") or None
            finally:
                module.send_only("AT+Q")
    except (ModuleError, OSError):
        return None


def change_network(host, ssid, password, auth="WPA2PSK", encryption="AES",
                   mac=None, timeout=2.0, port=CONFIG_PORT):
    """Point the purifier at another network and reboot it.

    Refuses if the device at host is no Ideal purifier or not the one with the
    given MAC: after an IP change the credentials would go to another device.
    """
    problems = validate_credentials(ssid, password, auth)
    if problems:
        raise ModuleError("; ".join(problems))
    with WifiModule(host, port=port, timeout=timeout) as module:
        info = _parse_hello(module._request(HELLO))
        if (
            info is None
            or not is_ideal_module(info["module_id"])
            or (mac and info["mac"] != mac)
        ):
            raise ModuleError(f"the device at {host} is not this purifier")
        module.enter_command_mode()
        try:
            return configure_station(module, ssid, password, auth, encryption)
        except (ModuleError, OSError):
            module.send_only("AT+Q")
            raise
