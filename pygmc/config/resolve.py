"""
Pick the config spec for a device from its version string.

The config layout depends on the device model and its firmware revision, not only on
the protocol (RFC1201, RFC1801...). A Rule maps models, and optionally a revision range,
a set of revisions or any test you like, to a spec. The first rule that matches wins.
"""

import logging
import re
from typing import NamedTuple, Optional, Tuple

from .fields import ConfigError, ConfigSpec

logger = logging.getLogger("pygmc.config")

ISSUES_URL = "https://github.com/Wikilicious/pygmc/issues"

# e.g. "GMC-300SRe 1.14", "GMC-SE Re 1.05", "GMC-800Re1.08", "GMC-500+Re 2.22".
# search(), not match(): a reply can start with leftover bytes from an earlier command.
_VERSION_RE = re.compile(r"(GMC-[A-Za-z0-9+]+?)\s*Re\s*([0-9]+)\.([0-9]+)")
_REVISION_RE = re.compile(r"([0-9]+)\.([0-9]{2})")


class DeviceIdentity(NamedTuple):
    """
    A device's model and firmware revision, parsed from its <GETVER>> reply.

    model: e.g. "GMC-500+"; None if the version string wasn't recognised.
    revision: (major, minor), e.g. (2, 22) for "Re 2.22"; None if unknown or ambiguous.
    version: the version text, e.g. "GMC-500+Re 2.22".
    """

    model: Optional[str]
    revision: Optional[Tuple[int, int]]
    version: str


def format_revision(revision):
    """Revision as GQ writes it: (2, 22) -> "2.22", (1, 5) -> "1.05"."""
    if revision is None:
        return "unknown"
    return f"{revision[0]}.{revision[1]:02d}"


def parse_version(version):
    """
    Parse a <GETVER>> reply into model and revision.

    GQ always writes two digits after the dot ("1.05", "2.22"), so revisions compare as
    (major, minor) tuples. A revision with a different number of digits ("2.3") is
    ambiguous and parses as None.

    Parameters
    ----------
    version: str | bytes
        e.g. "GMC-500+Re 2.22".

    Returns
    -------
    DeviceIdentity
    """
    if isinstance(version, (bytes, bytearray)):
        version = bytes(version).decode("latin-1")
    version = str(version)
    match = _VERSION_RE.search(version)
    if match is None:
        return DeviceIdentity(None, None, version)
    model, major, minor = match.groups()
    revision = None
    if len(minor) == 2:
        revision = (int(major), int(minor))
    else:
        logger.warning(
            f"Can't tell the firmware revision from {match.group(0)!r}: "
            "expected two digits after the dot"
        )
    return DeviceIdentity(model, revision, match.group(0))


def _coerce_revision(value, what):
    """(major, minor) from "2.22" or (2, 22)."""
    if isinstance(value, str):
        match = _REVISION_RE.fullmatch(value)
        if match is None:
            raise ValueError(
                f"{what}: {value!r} is not a revision like '2.22' "
                "(two digits after the dot)"
            )
        return int(match.group(1)), int(match.group(2))
    try:
        major, minor = value
    except (TypeError, ValueError):
        raise TypeError(
            f"{what}: expected a revision like (2, 22) or '2.22', got {value!r}"
        ) from None
    for number in (major, minor):
        if isinstance(number, bool) or not isinstance(number, int):
            raise TypeError(f"{what}: revision numbers must be ints, got {value!r}")
    if major < 0 or not 0 <= minor <= 99:
        raise ValueError(f"{what}: {value!r} is not a valid revision")
    return major, minor


class Rule:
    """
    Maps device models, and optionally firmware revisions, to a config spec.

    Every condition given must hold. Revision conditions never match a device whose
    revision is unknown.
    """

    def __init__(
        self,
        models,
        spec,
        *,
        exact=None,
        since=None,
        until=None,
        when=None,
        verified=False,
        name=None,
    ):
        """
        Make a rule.

        Parameters
        ----------
        models: str | iterable of str
            Exact model names as parsed from the version string, e.g. {"GMC-500+"}.
            Some devices report a different model than the one printed on the case,
            e.g. a GMC-320+ that reports "GMC-320Re 4.26".
        spec: ConfigSpec
            The spec to use when the rule matches.
        exact: iterable of revisions | None
            Match only these revisions, e.g. {(2, 22), "2.23"}.
        since: revision | None
            Match this revision and later ones.
        until: revision | None
            Match revisions before this one, not including it.
        when: callable | None
            ``when(identity) -> bool``, for anything the other conditions can't
            express. It gets a DeviceIdentity whose revision may be None.
        verified: bool
            True only after a write-and-read-back test on that model and revision.
            Configs matched by an unverified rule can't be written without ``force``.
        name: str | None
            For logs and messages. Default: built from the conditions.
        """
        if isinstance(models, str):
            models = {models}
        self.models = frozenset(models)
        if not self.models:
            raise ValueError("a Rule needs at least one model")
        if not isinstance(spec, ConfigSpec):
            raise TypeError(f"spec must be a ConfigSpec, got {spec!r}")
        self.spec = spec
        self.exact = None
        if exact is not None:
            self.exact = frozenset(_coerce_revision(rev, "exact") for rev in exact)
        self.since = None if since is None else _coerce_revision(since, "since")
        self.until = None if until is None else _coerce_revision(until, "until")
        if self.since is not None and self.until is not None and self.since >= self.until:
            raise ValueError(
                f"since ({format_revision(self.since)}) must be before "
                f"until ({format_revision(self.until)})"
            )
        if when is not None and not callable(when):
            raise TypeError(f"when must be callable, got {when!r}")
        self.when = when
        self.verified = bool(verified)
        self.name = name or self._describe()

    def _describe(self):
        conditions = []
        if self.exact is not None:
            revisions = "/".join(format_revision(rev) for rev in sorted(self.exact))
            conditions.append(f"revision {revisions}")
        if self.since is not None:
            conditions.append(f">={format_revision(self.since)}")
        if self.until is not None:
            conditions.append(f"<{format_revision(self.until)}")
        if self.when is not None:
            conditions.append("custom test")
        models = ", ".join(sorted(self.models))
        return f"{models} ({', '.join(conditions) or 'any revision'}) -> {self.spec.name}"

    @property
    def has_revision_condition(self):
        """Whether the rule limits revisions with exact, since or until."""
        return not (self.exact is None and self.since is None and self.until is None)

    def matches(self, identity):
        """Whether the rule applies to a DeviceIdentity."""
        if identity.model not in self.models:
            return False
        if self.has_revision_condition:
            revision = identity.revision
            if revision is None:
                return False
            if self.exact is not None and revision not in self.exact:
                return False
            if self.since is not None and revision < self.since:
                return False
            if self.until is not None and revision >= self.until:
                return False
        return self.when is None or bool(self.when(identity))

    def __repr__(self):
        """Show the rule's name and whether it is verified."""
        return f"Rule({self.name!r}, verified={self.verified})"


class ResolvedSpec(NamedTuple):
    """
    What get_config_spec() found for a device.

    spec: the ConfigSpec to use.
    identity: the device's parsed version; None if no version was given.
    rule: the Rule that matched; None if a default or explicit spec was used.
    verified: whether configs may be written, i.e. the matched rule is verified.
    """

    spec: ConfigSpec
    identity: Optional[DeviceIdentity]
    rule: Optional[Rule]
    verified: bool


def get_config_spec(version, rules=None, default=None):
    """
    Find the config spec for a device.

    Parameters
    ----------
    version: str | bytes
        The device's <GETVER>> reply, e.g. "GMC-500+Re 2.22".
    rules: iterable of Rule | None
        Rules to search; the first match wins. Default: pygmc.config.specs.RULES.
    default: ConfigSpec | None
        Spec to fall back on, without writes, when no rule matches.

    Returns
    -------
    ResolvedSpec

    Raises
    ------
    ConfigError
        No rule matches and no default was given.
    """
    identity = parse_version(version)
    if rules is None:
        # Imported here: specs.py builds Rule objects, so it imports this module.
        from . import specs

        rules = specs.RULES

    for rule in rules:
        if rule.matches(identity):
            logger.debug(f"Config rule {rule.name!r} matches {identity.version!r}")
            if not rule.verified:
                logger.info(
                    f"Config spec {rule.spec.name!r} is not verified for "
                    f"{identity.version!r}: writing the config is disabled"
                )
            return ResolvedSpec(rule.spec, identity, rule, rule.verified)

    if default is not None:
        logger.warning(
            f"No config rule matches {identity.version!r}; reading it as "
            f"{default.name!r} with writing disabled. Please open an issue: {ISSUES_URL}"
        )
        return ResolvedSpec(default, identity, None, False)
    raise ConfigError(
        f"No config spec matches {identity.version!r}. Please open an issue: {ISSUES_URL}"
    )
