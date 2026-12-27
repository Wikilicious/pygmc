"""Resolve GETVER to a config layout independently of device selection."""

import logging
import re
from typing import Optional, Type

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

logger = logging.getLogger("pygmc.config")
ISSUES_URL = "https://github.com/Wikilicious/pygmc/issues"

# Like device_match_list, first match wins. Each row contains a complete model
# pattern, an inclusive minimum revision (None for any) and a layout. Insert a
# more specific revision before its family, e.g. "2.49G" before "2.49".
# Source keys refer to the comments in specs/__init__.py.
_LAYOUTS = (
    # [P-Sraw, GQ10116] 1.03 has a timestamp at 70. The 1.14 dump suggests
    # RTC correction and alarm volume there. Split the gap halfway until we
    # get more dumps. Assume the same change on the 320S.
    (r"GMC-3[02]0S", "1.09", ConfigS2),
    (r"GMC-3[02]0S", None, ConfigS1),
    # [P-320raw, GQ4948 #24] A 320+ can identify as GMC-320. 5.xx suggests V5.
    (r"GMC-320S?\+?V5", None, ConfigV5),
    (r"GMC-320\+?", "5.00", ConfigV5),
    (r"GMC-320\+?(?:V[34])?", None, ConfigL),
    (r"GMC-300(?:E\+?)?(?:V[34])?", None, ConfigL),
    (r"GMC-SE", None, ConfigL),
    # [GQ10437 #5] Shared layout from Re 2.31, six calibration points from 2.44.
    (r"GMC-[56]00\+?", "2.44", ConfigW6),
    # [P-500raw, https://www.gqelectronicsllc.com/forum/topic.asp?TOPIC_ID=10077]
    # A 500+ before 2.00 had a 32-byte password. 2.22 has 64-byte slots.
    # Best guess before 2.31, particularly on the 600+.
    (r"GMC-[56]00\+?", "2.00", ConfigW64),
    (r"GMC-[56]00\+?", None, ConfigW32),
    (r"GMC-800", None, ConfigC6),
)


def _revision_key(revision: str):
    """Compare numeric components first, then letters. 2.49 < 2.49G < 2.50."""
    match = re.fullmatch(r"(\d+)\.(\d+)([a-zA-Z]*)", revision)
    if match:
        major, minor, suffix = match.groups()
        return int(major), int(minor), suffix.casefold()
    return None


def get_config_spec(version: str) -> Optional[Type[BaseConfigSpec]]:
    """
    Pick a best-effort layout class from GETVER, independently of device selection.

    Use spec.size to read <GETCFG>>, then ConfigManager(raw, version, spec).
    Extend the nearest known layout within the same model. Pass a spec explicitly
    to override a guess or decode a dump without a complete GETVER reply.

    Returns
    -------
    type[BaseConfigSpec] | None
        None for an unknown model or a missing or malformed revision.

    Examples
    --------
    >>> get_config_spec("GMC-500+Re 2.43").layout_id
    'W64'
    >>> get_config_spec("GMC-500+Re 2.44").layout_id
    'W6'
    >>> get_config_spec("GMC-500+Re 2.49G").calibration_cpm_1.index
    379
    >>> get_config_spec("GMC-800Re1.08").calibration_cpm_1.index
    73
    >>> get_config_spec("GMC-SE Re 1.05").layout_id
    'L'
    """
    # Like Discovery._get_model_rev_from_version(), allow spaces on either
    # side of Re. Keep the full reply on ConfigManager for the check before writing.
    model, _, revision = version.strip(" \t\r\n\x00").partition("Re")
    model = "".join(model.split()).upper()
    # Some examples from GQ omit the dash, e.g. GMC500+Re 1.10.
    model = re.sub(r"^GMC(?=\d)", "GMC-", model)
    key = _revision_key(revision.strip())
    if key is not None:
        for pattern, minimum, spec in _LAYOUTS:
            # No prefix matches... a GMC-600 Pro isn't a GMC-600.
            if not re.fullmatch(pattern, model):
                continue
            if minimum is None or key >= _revision_key(minimum):
                logger.debug(f"version={version} uses config layout={spec.layout_id}")
                return spec

    logger.warning(
        f"No config spec for version={version!r}. Please open an issue {ISSUES_URL}"
    )
    return None
