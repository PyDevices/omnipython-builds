# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""webrepl, with our micropython-lib patches, names the address it serves on
without asking WLAN when Ethernet already has one: on an ESP32 with no radio,
network.WLAN() waits about 19 s and then raises.

The test takes net/webrepl/webrepl.py from the micropython-lib checkout under
micropython/ (or $MICROPYTHON), applies patches/micropython-lib/ to a copy,
and runs it on CPython over a fake network module. It skips without a
checkout, unless OMNIPYTHON_REQUIRE_MICROPYTHON is set, as CI does.

    PYTHONPATH=tests python3 -m unittest test_webrepl_address -v
"""

import importlib.util
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
MICROPYTHON = Path(os.environ.get("MICROPYTHON", HERE / "micropython"))
LIB = MICROPYTHON / "lib" / "micropython-lib"
WEBREPL = "micropython/net/webrepl/webrepl.py"


def _patched_webrepl(tmp):
    """webrepl.py from the checkout's commit, with our patches applied."""
    commit = subprocess.run(["git", "-C", str(LIB), "rev-parse", "HEAD"], capture_output=True, text=True,
                            check=True).stdout.strip()
    work = Path(tmp) / "mpl"
    subprocess.run(["git", "init", "-q", str(work)], check=True)
    text = subprocess.run(["git", "-C", str(LIB), "show", "%s:%s" % (commit, WEBREPL)], capture_output=True,
                          text=True, check=True).stdout
    (work / WEBREPL).parent.mkdir(parents=True, exist_ok=True)
    (work / WEBREPL).write_text(text)
    for patch in sorted((HERE / "patches" / "micropython-lib").glob("*.patch")):
        if WEBREPL in patch.read_text():
            subprocess.run(["git", "-C", str(work), "apply", "--include=" + WEBREPL, str(patch)], check=True)
    return work / WEBREPL


class _Iface:
    def __init__(self, ip, active=True):
        self.ip = ip
        self.on = active

    def active(self):
        return self.on

    def ifconfig(self):
        return (self.ip, "255.255.255.0", self.ip, self.ip)


def _network(lan=None, sta=None, wlan_error=None):
    """A fake network module. lan: an _Iface, an exception to raise, or None for no LAN."""
    calls = []

    class WLAN:
        IF_STA = 0
        IF_AP = 1

        def __new__(cls, i):
            calls.append(i)
            if wlan_error is not None:
                raise wlan_error
            return sta if i == WLAN.IF_STA and sta is not None else _Iface("0.0.0.0", active=False)

    net = types.SimpleNamespace(WLAN=WLAN, calls=calls)
    if isinstance(lan, Exception):
        def LAN():
            raise lan
        net.LAN = LAN
    elif lan is not None:
        net.LAN = lambda: lan
    return net


@unittest.skipUnless(LIB.is_dir() or os.environ.get("OMNIPYTHON_REQUIRE_MICROPYTHON"),
                     "no micropython checkout")
class WebreplAddressTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.path = _patched_webrepl(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _addresses(self, net):
        fakes = {"network": net, "websocket": types.ModuleType("websocket"),
                 "_webrepl": types.ModuleType("_webrepl"),
                 "micropython": types.SimpleNamespace(const=lambda x: x)}
        with mock.patch.dict(sys.modules, fakes):
            spec = importlib.util.spec_from_file_location("webrepl_under_test", self.path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module._addresses()

    def test_ethernet_up_on_a_board_without_a_radio(self):
        net = _network(lan=_Iface("192.168.137.50"), wlan_error=RuntimeError("Wifi Unknown Error"))
        self.assertEqual(self._addresses(net), ["192.168.137.50"])
        self.assertEqual(net.calls, [])

    def test_wifi_board_whose_config_lists_no_wlan(self):
        # The board config isn't read: a station that's up is named.
        net = _network(lan=TypeError("phy_addr required"), sta=_Iface("10.0.0.7"))
        with mock.patch.dict(sys.modules, {"board_peripherals": types.SimpleNamespace(PERIPHERALS=frozenset())}):
            self.assertEqual(self._addresses(net), ["10.0.0.7"])

    def test_ethernet_down_names_the_station(self):
        net = _network(lan=_Iface("0.0.0.0"), sta=_Iface("10.0.0.9"))
        self.assertEqual(self._addresses(net), ["10.0.0.9"])

    def test_wlan_that_raises_is_caught(self):
        net = _network(wlan_error=OSError(1))
        self.assertEqual(self._addresses(net), [])
        self.assertEqual(net.calls, [1, 0])


if __name__ == "__main__":
    unittest.main()
