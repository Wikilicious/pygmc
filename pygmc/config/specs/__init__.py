"""
Layouts of the bytes returned by <GETCFG>>. The names are ours.

Start with the family module, then look up the layout chosen by auto_get_config.py.

    gmc300.py   300, 320 and SE    L, S1, S2, V5
    gmc500.py   500 and 600        W32, W64, W6
    gmc800.py   800                C6

Fields shared by a family live at the top of its module. Some offsets repeat
across families so changing one family's interpretation leaves the others alone.

A GMC-500+ can use different layouts depending on its firmware. Even byte 69
can be a year, an estimate time or the beginning of an SSID across models.
Please open a PyGMC issue with the GETVER reply and the setting that's off.
Don't post the whole dump... it can include a Wi-Fi password!
"""

from .base import BaseConfigSpec
from .gmc300 import Config300, ConfigL, ConfigS1, ConfigS2, ConfigV5
from .gmc500 import Config500, ConfigW6, ConfigW32, ConfigW64
from .gmc800 import ConfigC6

# Source key for the layout modules. A bracketed list credits the consecutive
# fields up to the next list or class. Inherited fields keep their sources.
# A dump shows how bytes were stored. Verify writes separately on the meter.
#
# PyGMC on GitHub, pinned to the published v0.16.0 layout definitions
# P-base   https://github.com/Wikilicious/pygmc/blob/v0.16.0/pygmc/devices/device.py#L39-L115
# P-300    https://github.com/Wikilicious/pygmc/blob/v0.16.0/pygmc/devices/device_rfc1201.py#L31-L76
# P-500    https://github.com/Wikilicious/pygmc/blob/v0.16.0/pygmc/devices/device_rfc1801.py#L32-L77
# P-800    https://github.com/Wikilicious/pygmc/blob/v0.16.0/pygmc/devices/device_spec404.py#L30-L181
# P-wifi   https://github.com/Wikilicious/pygmc/blob/v0.16.0/pygmc/documentation/GQ-RFC1801.txt#L361-L446
#          Wi-Fi field purposes only. See GQ and GeigerLog for byte positions.
# P-320raw https://github.com/Wikilicious/pygmc/blob/v0.16.0/tests/data/data_gmc320.py#L6-L12
# P-Sraw   https://github.com/Wikilicious/pygmc/blob/v0.16.0/tests/data/data_gmc300s.py#L6-L12
# P-500raw https://github.com/Wikilicious/pygmc/blob/v0.16.0/tests/data/data_gmc500_plus.py#L6-L16
#
# GQ Electronics support forum. Numbers following # are replies in that thread.
# GQ4447   https://www.gqelectronicsllc.com/forum/topic.asp?TOPIC_ID=4447
#          ZLM's earlier GMC-300E offset table (#1).
# GQ4948   https://www.gqelectronicsllc.com/forum/topic.asp?TOPIC_ID=4948
#          ZLM's map (#9), baud rates (#12, #14), corrected Wi-Fi positions
#          (#17) and EmfDev's 320+ V5 layout (#22).
# GQ10116  https://www.gqelectronicsllc.com/forum/topic.asp?TOPIC_ID=10116
#          EmfDev's six saved fields (#19), ullix's 300S Re 1.03 dump (#20)
#          and EmfDev's note about missing fields on older firmware (#22).
# GQ10394  https://www.gqelectronicsllc.com/forum/topic.asp?TOPIC_ID=10394
#          EmfDev's GMC-800 field order (#2).
# GQ10437  https://gqelectronicsllc.com/forum/topic.asp?TOPIC_ID=10437
#          EmfDev's 500/600 field order and calibration change (#5).
#
# Other GitHub projects
# GL       https://github.com/ckuethe/geigerlog/blob/master/gdev_gmc.py
#          GeigerLog's cfgKeyLo and cfgKeyHi tables, codes and array offsets.
#
# struct formats used here include B (byte), >H and >I (big-endian unsigned
# integers), >f and <f (big- and little-endian float32), and 16s (16 bytes).
