"""
Read & change the config of a GQ GMC Geiger counter.

    from pygmc.config import Config

    cfg = Config(cfg_bytes, "GMC-500+Re 2.22")  # bytes from the <GETCFG>> command
    print(cfg)                                  # table of every setting
    cfg.get_value("Speaker")                    # 1
    cfg.get_value("Speaker", meaning=True)      # 'ON'
    cfg.set_value("Speaker", "OFF")             # same as cfg.set_value("Speaker", 0)
    cfg.get_changes()                           # {'Speaker': (1, 0)}
    cfg.get_bytes()                             # every config byte, to write back

Config only holds bytes... it never talks to the device.
Where each setting lives, per device & firmware, is in specs.py
"""

from .config import Config
from .specs import (
    RFC1201,
    RFC1801,
    SPEC404,
    ConfigEntry,
    ConfigSpec,
    config_match_list,
    get_config_spec,
)
