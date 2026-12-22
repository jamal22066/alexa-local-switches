"""Speaks the Echo's side of the protocol over loopback. Run: python3 -m unittest discover tests"""
import queue
import sys
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from alexa_switches import Switches  # noqa: E402

PORT = 52900


def soap(port, action, state=None, brightness=None):
    body = "" if state is None else f"<BinaryState>{state}</BinaryState>"
    body += "" if brightness is None else f"<brightness>{brightness}</brightness>"
    r = urllib.request.Request(f"http://127.0.0.1:{port}/upnp/control/basicevent1", data=body.encode(),
                               headers={"SOAPACTION": f'"urn:Belkin:service:basicevent:1#{action}"'})
    return urllib.request.urlopen(r, timeout=3).read().decode()


class Protocol(unittest.TestCase):
    def setUp(self):
        self.calls = queue.Queue()
        put = self.calls.put
        # ports are given out in alphabetical order of the names
        self.s = Switches({"a & b": lambda: put("a"), "lamp": {"kind": "onoff", "fn": put},
                           "level": {"kind": "dimmer", "fn": put}}, port_base=PORT).start(discovery=False)

    def tearDown(self):
        self.s.stop()

    def test_description_escapes_the_name(self):
        xml = urllib.request.urlopen(f"http://127.0.0.1:{PORT}/setup.xml", timeout=3).read().decode()
        self.assertIn("<friendlyName>a &amp; b</friendlyName>", xml)

    def test_switch_fires_on_only(self):
        self.assertIn("<BinaryState>1</BinaryState>", soap(PORT, "SetBinaryState", 1))
        self.assertEqual(self.calls.get(timeout=2), "a")
        soap(PORT, "SetBinaryState", 0)
        soap(PORT, "GetBinaryState")
        with self.assertRaises(queue.Empty):
            self.calls.get(timeout=0.3)

    def test_onoff_and_dimmer_pass_their_value(self):
        for state, want in ((1, True), (0, False)):
            soap(PORT + 1, "SetBinaryState", state)
            self.assertIs(self.calls.get(timeout=2), want)
        soap(PORT + 2, "SetBinaryState", 1, brightness=70)
        self.assertEqual(self.calls.get(timeout=2), 70)

    def test_discovery_reply_points_at_the_device(self):
        self.assertIn(f":{PORT}/setup.xml\r\n", self.s._reply("a & b", PORT))


if __name__ == "__main__":
    unittest.main()
