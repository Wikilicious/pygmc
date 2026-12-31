"""Select a config layout from a GETVER reply."""

import pytest

from pygmc.config import (
    ConfigC6,
    ConfigL,
    ConfigManager,
    ConfigS1,
    ConfigS2,
    ConfigV5,
    ConfigW6,
    ConfigW32,
    ConfigW64,
    get_config_spec,
)
from pygmc.config.specs import Config300, Config500
from pygmc.devices.auto_get_device import device_match_list
from pygmc.devices.device_rfc1201 import DeviceRFC1201
from pygmc.devices.device_rfc1801 import DeviceRFC1801
from pygmc.devices.device_spec404 import DeviceSpec404


@pytest.mark.parametrize(
    "device", device_match_list, ids=[d["match_regex"] for d in device_match_list]
)
def test_every_known_device_has_a_layout(device):
    """Match each model in device discovery to its protocol's layout family."""
    version = device["version_example"]
    if not version:
        version = device["match_regex"].replace("\\", "") + "Re 1.00"
    family = {
        DeviceRFC1201: Config300,
        DeviceRFC1801: Config500,
        DeviceSpec404: ConfigC6,
    }
    spec = get_config_spec(version)
    assert spec is not None
    assert issubclass(spec, family[device["protocol_class"]])


@pytest.mark.parametrize(
    "version,spec",
    [
        ("GMC-300SRe 1.08", ConfigS1),
        ("GMC-300SRe 1.09", ConfigS2),
        ("GMC-320SRe 1.15", ConfigS2),
        ("GMC-300E+Re 4.00", ConfigL),
        ("GMC-320+Re 4.99", ConfigL),
        ("GMC-320Re 5.00", ConfigV5),
        ("GMC-320+V5Re 1.00", ConfigV5),
        ("GMC-500+Re 1.99", ConfigW32),
        ("GMC-500+Re 2.00", ConfigW64),
        ("GMC-500+Re 2.9", ConfigW64),
        ("GMC-500+Re 2.43Z", ConfigW64),
        ("GMC-500+Re 2.44", ConfigW6),
        ("GMC-500+Re 2.100", ConfigW6),
        ("GMC-600+Re 2.49G", ConfigW6),
        ("GMC500+ Re 2.44a\x00\r\n", ConfigW6),
        ("GMC-800Re1.08", ConfigC6),
        ("GMC-SE Re 1.05", ConfigL),
    ],
)
def test_revision_matching(version, spec):
    """
    Check which layout applies on either side of each firmware cutoff.

    Revision components are numbers, so 2.9 precedes 2.44 and 2.100 follows it.
    Also accept letter suffixes, irregular spacing and trailing NULs in GETVER.
    """
    assert get_config_spec(version) is spec


@pytest.mark.parametrize(
    "version",
    [
        "GMC-999Re 1.00",
        "GMC-500+",
        "GMC-500+Re 2",
        "GMC-500+Re 2.44.1",
        "GMC-600 ProRe 2.50",
    ],
)
def test_unresolved_version_still_allows_explicit_layout(version, caplog):
    """Warn on an unknown GETVER and allow a caller to supply a layout for the dump."""
    assert get_config_spec(version) is None
    assert "No config spec" in caplog.text
    raw = bytearray(ConfigW64.size)
    raw[2] = 1
    assert ConfigManager(ConfigW64, raw).entries.speaker.value is True
