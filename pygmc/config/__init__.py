"""
Explore a GMC configuration in memory.

    from pygmc.config import ConfigManager, get_config_spec

    version = "GMC-500+Re 2.22"
    spec = get_config_spec(version)
    if spec is None:
        raise ValueError(f"Unknown layout for {version!r}")
    cfg = ConfigManager(spec, config_bytes)  # read spec.size bytes from GETCFG
    print(cfg)
    speaker = cfg.entries.speaker         # try cfg.entries.<TAB>
    speaker.value = True
    print(cfg.get_changes())
    print(cfg.validate_changes())         # checks just the edited settings
    prepared = cfg.prepare_write(fresh_bytes)  # merge edits into a fresh GETCFG
    print(prepared.requires_erase())      # would WCFG need an erase first?
    cfg.reset()                           # restores all settings, including speaker
    cfg.replace_config_bytes(fresh_bytes)  # new baseline, same speaker reference

If you already know the layout, use ConfigManager(ConfigW64, config_bytes).
A BoundConfigEntry exposes its spec field as .definition.
Use .problem to check a single setting. The binary images include private
data. Don't share them!
"""

from .auto_get_config import get_config_spec
from .config import ConfigManager
from .entries import (
    BaseConfigEntry,
    BoundConfigEntry,
    ConfigEntryBool,
    ConfigEntryDateTime,
    ConfigEntryEnum,
    ConfigEntryRange,
    ConfigEntrySPIAddress,
    ConfigEntryText,
    ConfigEntryTextUnwise,
)
from .specs import (
    BaseConfigSpec,
    ConfigC6,
    ConfigL,
    ConfigS1,
    ConfigS2,
    ConfigV5,
    ConfigW6,
    ConfigW32,
    ConfigW64,
)
