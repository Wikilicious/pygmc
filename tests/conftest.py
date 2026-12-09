import types

import pygmc.devices.device

# Mocked devices answer instantly... skip the real wait after cmds with no reply.
# e.g. HEARTBEAT0, KEY, POWEROFF... would wait the real 0.5s otherwise.
# Swaps device.py's own `time` only. Connection tests need their real tiny sleeps.
pygmc.devices.device.time = types.SimpleNamespace(sleep=lambda seconds: None)
