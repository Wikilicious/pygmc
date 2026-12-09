import types

import pygmc.devices.device

# Mocked devices answer instantly... skip the real wait after HEARTBEAT0.
# Every device the tests make (~165) would wait the real 0.5s otherwise.
# Swaps device.py's own `time` only. Connection tests need their real tiny sleeps.
# Here, not in a fixture, because test modules make devices at import time.
pygmc.devices.device.time = types.SimpleNamespace(sleep=lambda seconds: None)
