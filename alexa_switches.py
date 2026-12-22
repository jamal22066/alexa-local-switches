"""Trigger your own Python functions from an Amazon Echo, on your own network.

Emulates Belkin WeMo switches. The Echo finds them by itself: no cloud account, no Alexa skill, no login.

    from alexa_switches import Switches
    Switches({"coffee machine": start_coffee}).start()      # "Alexa, turn on the coffee machine"

A device is a function or {"kind": ..., "fn": ...}:
  switch   fn()          called on "turn on"; the switch then resets itself, so it can be triggered again
  onoff    fn(on: bool)  called on both "turn on" and "turn off"
  dimmer   fn(0..100)    called on "set ... to N". Newer Echo software may not discover this kind.

There is NO password: anyone on your network can press these switches. That is how WeMo works.
"""
from __future__ import annotations

import hashlib
import logging
import re
import socket
import struct
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable
from xml.sax.saxutils import escape

log = logging.getLogger("alexa_switches")

SSDP_ADDR, SSDP_PORT = "239.255.255.250", 1900
SEARCH_TARGETS = {"urn:belkin:device:**", "ssdp:all", "upnp:rootdevice",
                  "urn:belkin:device:controllee:1", "urn:belkin:device:dimmer:1"}
_BINARY = re.compile(r"<BinaryState>\s*(\d+)")
_BRIGHT = re.compile(r"<brightness>\s*(\d+)")

_SETUP_XML = (
    '<?xml version="1.0"?>\n<root xmlns="urn:Belkin:device-1-0"><device>'
    "<deviceType>urn:Belkin:device:{devtype}:1</deviceType>"
    "<friendlyName>{name}</friendlyName>"
    "<manufacturer>Belkin International Inc.</manufacturer>"
    "<modelName>{model}</modelName><modelNumber>3.1415</modelNumber>"
    "<UDN>uuid:Socket-1_0-{serial}</UDN><serialNumber>{serial}</serialNumber>"
    "<binaryState>0</binaryState><serviceList><service>"
    "<serviceType>urn:Belkin:service:basicevent:1</serviceType>"
    "<serviceId>urn:Belkin:serviceId:basicevent1</serviceId>"
    "<controlURL>/upnp/control/basicevent1</controlURL>"
    "<eventSubURL>/upnp/event/basicevent1</eventSubURL>"
    "<SCPDURL>/eventservice.xml</SCPDURL>"
    "</service></serviceList></device></root>"
)
_SOAP_SWITCH = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
    's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
    '<u:{action}Response xmlns:u="urn:Belkin:service:basicevent:1">'
    "<BinaryState>{state}</BinaryState></u:{action}Response></s:Body></s:Envelope>"
)
_SOAP_DIMMER = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
    's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
    '<u:{action}Response xmlns:u="urn:Belkin:service:basicevent:1">'
    "<BinaryState>{state}</BinaryState><brightness>{bri}</brightness>"
    "</u:{action}Response></s:Body></s:Envelope>"
)


def lan_ip() -> str:
    """Best-effort primary LAN IP (the one Alexa must connect back to). No packets are sent for UDP."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def serial_for(name: str) -> str:
    return hashlib.md5(name.encode()).hexdigest()[:12]


def _normalize(devices: dict) -> dict:
    """Accept {name: callable} (switch) or {name: {'kind','fn'}} and return {name: {'kind','fn'}}."""
    out = {}
    for name, spec in devices.items():
        if callable(spec):
            out[name] = {"kind": "switch", "fn": spec}
        else:
            out[name] = {"kind": spec.get("kind", "switch"), "fn": spec["fn"]}
    return out


def _run(name: str, fn: Callable, arg=None) -> None:
    try:
        fn() if arg is None else fn(arg)
        log.info("action done: %s%s", name, "" if arg is None else f" -> {arg}")
    except Exception as e:  # never let a voice action crash the server thread
        log.warning("action %s failed: %s", name, e)


def _handler(name: str, kind: str, fn: Callable):
    serial = serial_for(name)
    state = {"on": 0, "bri": 70}

    def _reset():
        state["on"] = 0  # momentary switch: drop back to off so "turn on X" re-triggers

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            log.debug("wemo[%s] " + fmt, name, *args)

        def _send(self, body: bytes) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/xml; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path.endswith("/setup.xml"):
                devtype = "dimmer" if kind == "dimmer" else "controllee"
                model = "Dimmer" if kind == "dimmer" else "Socket"
                self._send(_SETUP_XML.format(devtype=devtype, model=model, name=escape(name), serial=serial).encode())
            else:
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

        def _resp(self, action: str) -> None:
            if kind == "dimmer":
                self._send(_SOAP_DIMMER.format(action=action, state=state["on"], bri=state["bri"]).encode())
            else:
                self._send(_SOAP_SWITCH.format(action=action, state=state["on"]).encode())

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0) or 0)
            body = self.rfile.read(length).decode("utf-8", "replace") if length else ""
            soapaction = self.headers.get("SOAPACTION", "")
            if "GetBinaryState" in soapaction:
                self._resp("GetBinaryState")
                return
            if "SetBinaryState" not in soapaction:
                self._resp("SetBinaryState")
                return
            if kind == "dimmer":
                bm = _BRIGHT.search(body)
                if bm:                                   # "set X to N" -> brightness N
                    level = max(0, min(100, int(bm.group(1))))
                    state["bri"], state["on"] = level, 1
                    log.info("dimmer: %s -> %d", name, level)
                    threading.Thread(target=_run, args=(name, fn, level), daemon=True).start()
                else:                                    # plain on/off, no level -> no action
                    m = _BINARY.search(body)
                    state["on"] = 1 if (m and m.group(1) == "1") else 0
                self._resp("SetBinaryState")
                return
            if kind == "onoff":                          # stateful: fires on BOTH on and off
                m = _BINARY.search(body)
                on = 1 if (m and m.group(1) == "1") else 0
                state["on"] = on
                log.info("onoff: %s -> %d", name, on)
                threading.Thread(target=_run, args=(name, fn, bool(on)), daemon=True).start()
                self._resp("SetBinaryState")
                return
            # switch (momentary)
            m = _BINARY.search(body)
            state["on"] = 1 if (m and m.group(1) == "1") else 0
            if state["on"] == 1:
                log.info("trigger: %s", name)
                threading.Thread(target=_run, args=(name, fn), daemon=True).start()
                t = threading.Timer(4.0, _reset)
                t.daemon = True
                t.start()
            self._resp("SetBinaryState")

    return Handler


class Switches:
    def __init__(self, devices: dict, port_base: int = 52000):
        self.devices = dict(sorted(_normalize(devices).items()))
        self.port_base = port_base
        self.ip = lan_ip()
        self.servers: list[tuple[str, int, ThreadingHTTPServer]] = []
        self._ssdp: socket.socket | None = None
        self._stop = threading.Event()

    def start(self, discovery: bool = True) -> "Switches":
        for i, (name, spec) in enumerate(self.devices.items()):
            port = self.port_base + i
            httpd = ThreadingHTTPServer(("", port), _handler(name, spec["kind"], spec["fn"]))
            httpd.daemon_threads = True
            threading.Thread(target=httpd.serve_forever, name=f"wemo-http-{port}", daemon=True).start()
            self.servers.append((name, port, httpd))
        if discovery:
            self._ssdp = self._open_ssdp()
            threading.Thread(target=self._ssdp_loop, name="wemo-ssdp", daemon=True).start()
        log.info("%d WeMo device(s) on %s ports %d-%d: %s", len(self.servers), self.ip,
                 self.port_base, self.port_base + len(self.servers) - 1,
                 ", ".join(f"{n}[{s['kind']}]" for n, s in self.devices.items()))
        return self

    def _open_ssdp(self) -> socket.socket | None:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except (AttributeError, OSError):
                pass
            s.bind(("", SSDP_PORT))
            mreq = struct.pack("4s4s", socket.inet_aton(SSDP_ADDR), socket.inet_aton("0.0.0.0"))
            s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
            s.settimeout(1.0)
            return s
        except OSError as e:
            log.error("SSDP bind failed (%s): voice discovery won't work", e)
            return None

    def _ssdp_loop(self) -> None:
        while not self._stop.is_set() and self._ssdp is not None:
            try:
                data, addr = self._ssdp.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                break
            text = data.decode("utf-8", "replace")
            if "M-SEARCH" not in text.upper():
                continue
            st = _header(text, "ST")
            if st is not None and st.lower() not in SEARCH_TARGETS:
                continue
            for name, port, _ in self.servers:
                try:
                    self._ssdp.sendto(self._reply(name, port).encode(), addr)
                except OSError:
                    pass

    def _reply(self, name: str, port: int) -> str:
        serial = serial_for(name)
        return (
            "HTTP/1.1 200 OK\r\n"
            "CACHE-CONTROL: max-age=86400\r\n"
            "EXT:\r\n"
            f"LOCATION: http://{self.ip}:{port}/setup.xml\r\n"
            'OPT: "http://schemas.upnp.org/upnp/1/0/"; ns=01\r\n'
            f"01-NLS: {serial}\r\n"
            "SERVER: Unspecified, UPnP/1.0, Unspecified\r\n"
            "X-User-Agent: redsonic\r\n"
            "ST: urn:Belkin:device:**\r\n"
            f"USN: uuid:Socket-1_0-{serial}::urn:Belkin:device:**\r\n\r\n"
        )

    def stop(self) -> None:
        self._stop.set()
        for _, _, httpd in self.servers:
            try:
                httpd.shutdown()
                httpd.server_close()
            except Exception:
                pass
        if self._ssdp is not None:
            try:
                self._ssdp.close()
            except OSError:
                pass


def _header(text: str, key: str) -> str | None:
    for line in text.split("\r\n"):
        if line.upper().startswith(key.upper() + ":"):
            return line.split(":", 1)[1].strip()
    return None
