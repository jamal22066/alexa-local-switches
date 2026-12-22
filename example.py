"""Run this, then tell the Alexa app to discover devices (see README.md)."""
import logging
import time

from alexa_switches import Switches

logging.basicConfig(level=logging.INFO)


def hello():
    print("Hello! Replace this with anything Python can do.")


def desk_lamp(on):
    print("lamp", "on" if on else "off")


Switches({
    "hello world": hello,                                   # "Alexa, turn on hello world"
    "desk lamp": {"kind": "onoff", "fn": desk_lamp},        # "Alexa, turn the desk lamp on / off"
}).start()

while True:
    time.sleep(3600)
