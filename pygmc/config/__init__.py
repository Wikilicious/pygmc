"""
Typed, editable access to a GMC device's config.

The config layout depends on the device model and firmware revision. get_config_spec()
picks the layout (a ConfigSpec) from the device's version string, and Config wraps the
raw config bytes with typed attributes::

    from pygmc.config import Config, ThresholdMode

    cfg = Config(cfg_bytes, "GMC-500+Re 2.22")
    cfg.threshold_mode                       # <ThresholdMode.CPM: 0>
    cfg.threshold_mode = ThresholdMode.USV_H
    cfg.changes()                            # {'threshold_mode': (CPM, USV_H)}
    bytes(cfg)                               # all 512 bytes, ready to write back
"""

from .config import Config
from .fields import (
    Bool,
    Codec,
    ConfigError,
    ConfigSpec,
    Enum,
    Field,
    FixedStr,
    Float,
    Int,
    InvertedBool,
    LabeledIntEnum,
    Mapped,
)
from .resolve import (
    DeviceIdentity,
    ResolvedSpec,
    Rule,
    format_revision,
    get_config_spec,
    parse_version,
)
from .specs import (
    RFC1201,
    RFC1801,
    RULES,
    SPEC404,
    BatteryType,
    FastEstimateTime,
    PowerSavingMode,
    SaveMode,
    ThresholdMode,
)

__all__ = [
    "RFC1201",
    "RFC1801",
    "RULES",
    "SPEC404",
    "BatteryType",
    "Bool",
    "Codec",
    "Config",
    "ConfigError",
    "ConfigSpec",
    "DeviceIdentity",
    "Enum",
    "FastEstimateTime",
    "Field",
    "FixedStr",
    "Float",
    "Int",
    "InvertedBool",
    "LabeledIntEnum",
    "Mapped",
    "PowerSavingMode",
    "ResolvedSpec",
    "Rule",
    "SaveMode",
    "ThresholdMode",
    "format_revision",
    "get_config_spec",
    "parse_version",
]
