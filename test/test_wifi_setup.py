#!/usr/bin/env python3
"""Offline tests for the Wi-Fi module client against a simulated module.

Covers custom_components/idealpro/hf_module.py (shared by the integration and
tools/ideal_wifi_setup.py) and the command line tool.

The fake module answers like the real one (firmware 2.0.10, module ID
IDEAL_NET); the replies were recorded from a purifier on 2026-12-08.

    python3 test/test_wifi_setup.py
"""

import contextlib
import importlib.util
import io
import os
import socket
import threading
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(name, *parts):
    spec = importlib.util.spec_from_file_location(name, os.path.join(REPO, *parts))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ws = _load("hf_module", "custom_components", "idealpro", "hf_module.py")
cli = _load("ideal_wifi_setup", "tools", "ideal_wifi_setup.py")

# Recorded from a purifier (SSIDs and BSSIDs replaced). Mirrors the real
# reply: header line, a duplicate SSID on two access points, a hidden network
# and an SSID that contains a comma.
SCAN_REPLY = (
    "+ok=\r\n"
    "Ch,SSID,BSSID,Security,Indicator\r\n"
    "6,Guest,aa:bb:cc:00:00:01,OPEN/NONE,100\r\n"
    "6,Home Net,aa:bb:cc:00:00:02,WPA2PSK/AES,82\r\n"
    "1,Home Net,aa:bb:cc:00:00:03,WPA2PSK/AES,40\r\n"
    "11,,aa:bb:cc:00:00:04,WPA2PSK/AES,30\r\n"
    "1,Old,Router,aa:bb:cc:00:00:05,WPAPSKWPA2PSK/TKIPAES,35\r\n"
    "3,Legacy,aa:bb:cc:00:00:06,SHARED/WEP,20\r\n"
    "\r\n"
)


class FakeModule(threading.Thread):
    """UDP server that mimics the Hi-Flying configuration protocol."""

    def __init__(self, drop_first_hello=False):
        super().__init__(daemon=True)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(0.1)
        self.port = self.sock.getsockname()[1]
        self.drop_first_hello = drop_first_hello
        self.received = []
        self.state = {"WSSSID": "IDEAL", "WSKEY": "OPEN,NONE", "WMODE": "AP"}
        self.command_mode = False
        self.rebooted = False
        self.module_id = "IDEAL_NET"
        self.reject_once = None  # a "NAME=value" write answered with +ERR once
        self.running = True

    def run(self):
        while self.running:
            try:
                data, addr = self.sock.recvfrom(1024)
            except socket.timeout:
                continue
            msg = data.decode()
            self.last_addr = addr
            self.received.append(msg)
            reply = self.handle(msg)
            if reply is not None:
                self.sock.sendto(reply.encode(), addr)

    def handle(self, msg):
        if msg == "HF-A11ASSISTHREAD":
            if self.drop_first_hello:
                self.drop_first_hello = False
                return None
            return f"10.10.100.254,289C6E6D0499,{self.module_id}"
        if msg == "+ok":
            self.command_mode = True
            return None
        if not self.command_mode or not msg.endswith("\r"):
            return None
        cmd = msg[:-1]
        if cmd == "AT+Z":
            self.rebooted = True
            return None
        if cmd == "AT+Q":
            self.command_mode = False
            return "+ok\r\n\r\n"
        if cmd == "AT+WSCAN":
            # The real module first flushes a stale "+ERR=-1" and splits the
            # table over several datagrams.
            self.sock.sendto(b"+ERR=-1\r\n", self.last_addr)
            half = len(SCAN_REPLY) // 2
            self.sock.sendto(SCAN_REPLY[:half].encode(), self.last_addr)
            time.sleep(0.05)
            return SCAN_REPLY[half:]
        if cmd == "AT+VER":
            return "+ok=2.0.10,8 (2018-04-27 1442)\r\n\r\n"
        if cmd[3:] == self.reject_once:
            self.reject_once = None
            return "+ERR=-4\r\n\r\n"
        name, _, value = cmd[3:].partition("=")
        if name not in self.state and name not in ("WSLK", "WAP", "NETP"):
            return "+ERR=-2\r\n\r\n"
        if value:
            if name == "WMODE" and value not in ("AP", "STA", "APSTA"):
                return "+ERR=-4\r\n\r\n"
            self.state[name] = value
            return "+ok\r\n\r\n"
        fixed = {
            "WSLK": "Disconnected",
            "WAP": "11BGN,IDEAL,AUTO",
            "NETP": "TCP,Server,8899,10.10.100.254",
        }
        return f"+ok={self.state.get(name, fixed.get(name))}\r\n\r\n"

    def stop(self):
        self.running = False
        self.join(1)
        self.sock.close()


def make(**kw):
    fake = FakeModule(**kw)
    fake.start()
    return fake, ws.WifiModule("127.0.0.1", port=fake.port, timeout=0.5)


def test_setup_writes_credentials_and_reboots():
    fake, module = make()
    try:
        hello = module.enter_command_mode()
        assert hello == {
            "ip": "10.10.100.254",
            "mac": "28:9c:6e:6d:04:99",
            "module_id": "IDEAL_NET",
        }
        stored = ws.configure_station(module, "Home Net", "s3cret-pass")
        assert stored == {"ssid": "Home Net", "auth": "WPA2PSK", "mode": "STA"}
        assert fake.state["WSKEY"] == "WPA2PSK,AES,s3cret-pass"
        time.sleep(0.2)
        assert fake.rebooted
        # Credentials are written before the mode switch, reboot comes last.
        cmds = [m for m in fake.received if m.startswith("AT+")]
        assert [c for c in cmds if "=" in c] == [
            "AT+WSSSID=Home Net\r",
            "AT+WSKEY=WPA2PSK,AES,s3cret-pass\r",
            "AT+WMODE=STA\r",
        ]
        assert cmds[-1] == "AT+Z\r"
    finally:
        module.close()
        fake.stop()


def test_open_network_and_no_reboot():
    fake, module = make()
    try:
        module.enter_command_mode()
        ws.configure_station(module, "Guest", "", auth="OPEN", reboot=False)
        assert fake.state["WSKEY"] == "OPEN,NONE"
        assert not fake.rebooted
    finally:
        module.close()
        fake.stop()


def test_handshake_is_retried():
    fake, module = make(drop_first_hello=True)
    try:
        assert module.enter_command_mode()["module_id"] == "IDEAL_NET"
        assert fake.received.count("HF-A11ASSISTHREAD") == 2
    finally:
        module.close()
        fake.stop()


def _change(fake, **kw):
    return ws.change_network("127.0.0.1", "Home Net", "s3cret-pass", timeout=0.3,
                             port=fake.port, **kw)


def test_change_network_refuses_another_device():
    for module_id, mac in (("HF-LPT120", None), ("IDEAL", "28:9c:6e:00:00:01")):
        fake = FakeModule()
        fake.module_id = module_id
        fake.start()
        try:
            _change(fake, mac=mac)
        except ws.ModuleError as err:
            assert "not this purifier" in str(err)
        else:
            raise AssertionError("expected ModuleError")
        finally:
            fake.stop()
        # Neither command mode nor any setting was touched.
        assert set(fake.received) == {"HF-A11ASSISTHREAD"}


def test_change_network_accepts_the_right_purifier():
    fake = FakeModule()
    fake.start()
    try:
        stored = _change(fake, mac="28:9c:6e:6d:04:99")
        time.sleep(0.2)
    finally:
        fake.stop()
    assert stored["ssid"] == "Home Net" and fake.rebooted


def test_failed_change_restores_old_settings():
    old = {"WSSSID": "Old Net", "WSKEY": "WPA2PSK,AES,old-password", "WMODE": "STA"}
    for failing in ("WSKEY=WPA2PSK,AES,s3cret-pass", "WMODE=STA"):
        fake = FakeModule()
        fake.state = dict(old)
        fake.reject_once = failing
        fake.start()
        try:
            _change(fake)
        except ws.ModuleError as err:
            assert "s3cret" not in str(err) and "old-password" not in str(err)
        else:
            raise AssertionError("expected ModuleError")
        finally:
            time.sleep(0.2)
            fake.stop()
        assert fake.state == old, fake.state
        assert not fake.rebooted and not fake.command_mode


def test_error_reply_raises():
    fake, module = make()
    try:
        module.enter_command_mode()
        try:
            module.at("AT+WMODE=BOGUS")
        except ws.ModuleError as err:
            assert "+ERR" in str(err)
        else:
            raise AssertionError("expected ModuleError")
    finally:
        module.close()
        fake.stop()


def test_no_answer_raises():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))  # bound but silent
    port = sock.getsockname()[1]
    try:
        with ws.WifiModule("127.0.0.1", port=port, timeout=0.1, retries=2) as m:
            try:
                m.enter_command_mode()
            except ws.ModuleError:
                pass
            else:
                raise AssertionError("expected ModuleError")
    finally:
        sock.close()


def test_info_never_reads_password():
    fake, module = make()
    try:
        module.enter_command_mode()
        info = ws.read_info(module)
        assert info["firmware"].startswith("2.0.10")
        assert info["mode"] == "AP"
        assert not any(m.startswith("AT+WSKEY") for m in fake.received)
    finally:
        module.close()
        fake.stop()


def test_validate_credentials():
    assert ws.validate_credentials("Home", "password1", "WPA2PSK") == []
    assert ws.validate_credentials("Home", "", "OPEN") == []
    assert ws.validate_credentials("", "password1", "WPA2PSK")
    assert ws.validate_credentials("x" * 33, "password1", "WPA2PSK")
    assert ws.validate_credentials("Home", "short", "WPA2PSK")
    assert ws.validate_credentials("Home", "pass,word1", "WPA2PSK")
    assert ws.validate_credentials("Home", "password1", "OPEN")
    assert ws.validate_credentials("Ho\nme", "password1", "WPA2PSK")


def test_scan_reads_split_reply_and_skips_stale_error():
    fake, module = make()
    try:
        module.enter_command_mode()
        networks = ws.parse_scan(module.at_multiline("AT+WSCAN", settle=0.3))
    finally:
        module.close()
        fake.stop()
    assert [n["ssid"] for n in networks] == ["Guest", "Home Net", "Old,Router", "Legacy"]
    home = networks[1]
    assert home["signal"] == 82 and home["channel"] == "6"  # strongest AP kept
    assert ws.security_for(networks[0]) == ("OPEN", "NONE")
    assert ws.security_for(home) == ("WPA2PSK", "AES")
    assert ws.security_for(networks[2]) == ("WPA2PSK", "AES")
    assert ws.security_for(networks[3]) is None  # WEP


def test_security_for_wpa1_tkip():
    assert ws.security_for({"auth": "WPAPSK", "encryption": "TKIP"}) == ("WPAPSK", "TKIP")


def test_format_mac_and_module_id():
    assert ws.format_mac("289C6E6D0499") == "28:9c:6e:6d:04:99"
    assert ws.format_mac("28-9C-6E-6D-04-99") == "28:9c:6e:6d:04:99"
    assert ws.is_ideal_module("IDEAL") and ws.is_ideal_module("IDEAL_NET")
    assert not ws.is_ideal_module("HF-LPT120")


def test_hello_returns_none_when_silent():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    try:
        assert ws.hello("127.0.0.1", timeout=0.1, retries=1, port=sock.getsockname()[1]) is None
    finally:
        sock.close()


def test_change_network_rejects_bad_password_before_sending():
    try:
        ws.change_network("127.0.0.1", "Home", "short")
    except ws.ModuleError as err:
        assert "8-63" in str(err)
    else:
        raise AssertionError("expected ModuleError")


def test_cli_hints_at_hotspot_when_unreachable():
    err = io.StringIO()
    original = cli.hf.WifiModule

    class Silent(original):
        def __init__(self, host, **kw):
            super().__init__(host, timeout=0.05, retries=1, **kw)
            self.addr = ("127.0.0.1", 9)  # discard port: no answer

    cli.hf.WifiModule = Silent
    try:
        with contextlib.redirect_stderr(err):
            assert cli.main(["info"]) == 1
    finally:
        cli.hf.WifiModule = original
    assert '"IDEAL"' in err.getvalue()


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print(f"ok  {t.__name__}")
    print(f"All {len(tests)} Wi-Fi setup tests passed.")
