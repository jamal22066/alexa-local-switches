# Local Alexa switches

Make an Amazon Echo run your own Python code when you say "Alexa, turn on ...".

The program pretends to be Belkin WeMo switches, which an Echo finds on your home network by itself. You need no
Alexa skill, no developer account and no cloud server of your own. One file, standard library only.

| Found by the Alexa app | Ready to use |
|---|---|
| <img src="images/discovered.jpg" alt="Alexa app: automatically connected 8 devices" width="280"> | <img src="images/devices.jpg" alt="Alexa app listing the switches" width="280"> |

These are from the original home setup. "Cat printer" prints a new picture of a cat, "document scan" starts the
scanner, and "warmer" turns up the heat.

## Quick start

```sh
python3 example.py
```

In the Alexa app choose **Devices > + > Add Device > Other > Discover Devices**. Then say "Alexa, turn on hello
world".

```python
from alexa_switches import Switches

Switches({
    "coffee machine": start_coffee,                       # "turn on the coffee machine" calls start_coffee()
    "desk lamp": {"kind": "onoff", "fn": set_lamp},       # on and off call set_lamp(True) or set_lamp(False)
}).start()
```

A plain function acts like a push button and resets after a few seconds. Your function runs in the background, so it
may take as long as it needs.

## Good to know

- **No password.** Anyone on your network can press these switches, so don't connect door locks or anything unsafe.
- **Same network.** The Echo and this program must be on the same local network. Discovery does not cross a second
  router or a guest network.
- **Firewall.** Allow UDP port 1900 and TCP ports from 52000 up, one per device.
- **Discover again after adding devices.** Ports are handed out in alphabetical order, so a new name can move them.
- **Alexa can't read back results.** A switch only says "OK". Have your function send a notification instead.
- **Dimmers** ("set ... to 40") are included, but an Echo running Alexa+ did not discover them when tried in November
  2026. Plain switches worked.

## Tests

`python3 -m unittest discover tests` plays the Echo's part over the local machine. This version was tidied up from the
home setup in the pictures. It passes those tests but has not itself been paired with an Echo.

## License

[MIT](LICENSE). Alexa and Echo are trademarks of Amazon, and WeMo is a trademark of Belkin. This project is not
affiliated with either company.
