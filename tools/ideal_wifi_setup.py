#!/usr/bin/env python3
"""Put an Ideal Pro air purifier on a Wi-Fi network without the IDEALAIRPRO app.

The purifier's Wi-Fi module (Hi-Flying HF-LPT120) answers the module vendor's
configuration protocol on UDP port 48899, so the Wi-Fi credentials can be set
locally. No cloud server is needed. The protocol code lives in
custom_components/idealpro/hf_module.py and is shared with the Home Assistant
integration; run this script from a checkout of the repository.

Typical first-time setup:

  1. Reset the purifier's WLAN until it flashes pink:
     AP30/AP40 PRO: switched on, hold the switch button and the WLAN button;
     keep holding until the pink flashing stops, then let go.
     AP60/AP80/AP140 PRO: unplug, hold Quiet, plug back in, keep holding.
  2. Join the open Wi-Fi network "IDEAL" with this computer.
  3. Run:  python3 tools/ideal_wifi_setup.py setup --ssid "MyWiFi"
     (the password is asked for interactively).

The purifier reboots and joins your network; Home Assistant then discovers
it (or add it with its IP address).

Other commands:

  discover          list purifiers that answer on the current network
  info --host IP    show mode, network and firmware (read-only)
  scan --host IP    list the Wi-Fi networks the purifier can see
  setup --host IP   move an already connected purifier to another network

Uses only the Python standard library (Python 3.8+).
"""

import argparse
import getpass
import importlib.util
import os
import sys

_MODULE_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "custom_components",
    "idealpro",
    "hf_module.py",
)


def _load_hf_module():
    # Load the file directly: putting the component folder on sys.path would
    # let its select.py shadow the standard library module of that name.
    spec = importlib.util.spec_from_file_location("idealpro_hf_module", _MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


hf = _load_hf_module()


def cmd_discover(args):
    modules = hf.discover(timeout=args.timeout)
    if not modules:
        print("No module answered. Is this computer on the same network?")
        return 1
    for m in modules:
        note = "" if hf.is_ideal_module(m["module_id"]) else "  (not an Ideal purifier?)"
        print(f"{m['ip']:16} {m['mac']:17} {m['module_id']}{note}")
    return 0


def cmd_info(args):
    with hf.WifiModule(args.host) as module:
        hello = module.enter_command_mode()
        print(f"Module {hello['module_id']} at {hello['ip']} (MAC {hello['mac']})")
        for name, value in hf.read_info(module).items():
            print(f"  {name:14} {value}")
        module.send_only("AT+Q")
    return 0


def cmd_scan(args):
    networks = hf.scan_networks(args.host)
    if not networks:
        print("The purifier sees no networks.")
        return 1
    for n in networks:
        usable = "" if hf.security_for(n) else "  (WEP, not supported)"
        security = f"{n['auth']}/{n['encryption']}"
        print(f"{n['signal']:4}%  ch {n['channel']:>2}  {security:14} {n['ssid']}{usable}")
    return 0


def cmd_setup(args):
    password = args.password
    if args.auth != "OPEN" and password is None:
        password = getpass.getpass(f"Password for {args.ssid!r}: ")
    password = password or ""
    problems = hf.validate_credentials(args.ssid, password, args.auth)
    if problems:
        for p in problems:
            print(f"Error: {p}", file=sys.stderr)
        return 2

    with hf.WifiModule(args.host) as module:
        hello = module.enter_command_mode()
        print(f"Connected to {hello['module_id']} at {hello['ip']} (MAC {hello['mac']})")
        stored = hf.configure_station(
            module, args.ssid, password, args.auth, args.encryption,
            reboot=not args.no_reboot,
        )
    print(f"Stored network {stored['ssid']!r} ({stored['auth']}), mode {stored['mode']}.")
    if args.no_reboot:
        print("Not rebooted; the new settings apply after the next power cycle.")
    else:
        print(
            "The purifier is rebooting and will join that network in about "
            "30 seconds.\nHome Assistant discovers it automatically; otherwise "
            f"find its IP address in your router (MAC {hello['mac']})."
        )
    return 0


def build_parser():
    parser = argparse.ArgumentParser(
        description="Wi-Fi setup for Ideal Pro air purifiers without the app."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("discover", help="find purifiers on the current network")
    p.add_argument("--timeout", type=float, default=2.0)
    p.set_defaults(func=cmd_discover)

    p = sub.add_parser("info", help="show the module's Wi-Fi settings (read-only)")
    p.add_argument("--host", default=hf.SETUP_AP_HOST)
    p.set_defaults(func=cmd_info)

    p = sub.add_parser("scan", help="list the networks the purifier can see")
    p.add_argument("--host", default=hf.SETUP_AP_HOST)
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("setup", help="connect the purifier to a Wi-Fi network")
    p.add_argument("--host", default=hf.SETUP_AP_HOST,
                   help=f"module address (default {hf.SETUP_AP_HOST}, its setup hotspot)")
    p.add_argument("--ssid", required=True, help="name of your Wi-Fi network (2.4 GHz)")
    p.add_argument("--password", help="Wi-Fi password (asked for when omitted)")
    p.add_argument("--auth", choices=hf.AUTH_MODES, default="WPA2PSK")
    p.add_argument("--encryption", choices=("AES", "TKIP"), default="AES")
    p.add_argument("--no-reboot", action="store_true",
                   help="store the settings without rebooting the module")
    p.set_defaults(func=cmd_setup)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (hf.ModuleError, OSError) as err:
        label = "Error" if isinstance(err, hf.ModuleError) else "Network error"
        print(f"{label}: {err}", file=sys.stderr)
        if getattr(args, "host", None) == hf.SETUP_AP_HOST:
            print(
                f'Is this computer connected to the purifier\'s Wi-Fi "{hf.SETUP_AP_SSID}"? '
                "Reset the purifier's WLAN first if that network is missing.",
                file=sys.stderr,
            )
        return 1


if __name__ == "__main__":
    sys.exit(main())
