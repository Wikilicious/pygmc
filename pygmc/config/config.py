"""The Config class: a typed, editable view of a device's raw config bytes."""

import logging

from .fields import ConfigError, ConfigSpec
from .resolve import ResolvedSpec, get_config_spec, parse_version

logger = logging.getLogger("pygmc.config")


class Config:
    """
    Typed, editable view of a device's config bytes.

    The bytes (``_cfg_bytes``) are the only copy of the values: reading an attribute
    decodes it from them, and assigning one checks the value and packs it into them.
    Bytes that no field covers stay as read, so the whole config can be written back.

    Examples
    --------
    >>> cfg = Config(device.get_config(), device.get_version())
    >>> cfg.threshold_mode
    <ThresholdMode.CPM: 0>
    >>> cfg.speaker = True
    >>> cfg.changes()
    {'speaker': (False, True)}
    """

    def __init__(self, cfg_bytes, version=None, *, spec=None, rules=None, default=None):
        """
        Wrap a device's config bytes.

        Parameters
        ----------
        cfg_bytes: bytes
            The device's <GETCFG>> reply.
        version: str | bytes | None
            The device's <GETVER>> reply, e.g. "GMC-500+Re 2.22". It picks the spec,
            and before a write it confirms the config came from the same device.
        spec: ConfigSpec | None
            Use this spec instead of looking one up, e.g. to try a firmware with no
            rule yet. Writing then needs ``force=True``.
        rules: iterable of Rule | None
            Rules to look the spec up in. Default: pygmc.config.specs.RULES.
        default: ConfigSpec | None
            Spec to fall back on, without writes, when no rule matches.

        Raises
        ------
        TypeError
            cfg_bytes isn't bytes, or neither version nor spec was given.
        ConfigError
            No spec matches the version, or cfg_bytes has the wrong length.
        """
        if not isinstance(cfg_bytes, (bytes, bytearray, memoryview)):
            raise TypeError(
                "expected the raw config bytes (the <GETCFG>> reply), "
                f"got {type(cfg_bytes).__name__}"
            )
        if spec is not None:
            if not isinstance(spec, ConfigSpec):
                raise TypeError(f"spec must be a ConfigSpec, got {spec!r}")
            identity = None if version is None else parse_version(version)
            resolved = ResolvedSpec(spec, identity, None, False)
        elif version is not None:
            resolved = get_config_spec(version, rules=rules, default=default)
        else:
            raise TypeError("Config needs the device's version string or a spec")

        raw = bytes(cfg_bytes)
        if len(raw) != resolved.spec.size:
            raise ConfigError(
                f"config spec {resolved.spec.name!r} expects {resolved.spec.size} "
                f"bytes, got {len(raw)}"
            )
        object.__setattr__(self, "_resolved", resolved)
        object.__setattr__(self, "_original", raw)
        object.__setattr__(self, "_cfg_bytes", bytearray(raw))
        for problem in resolved.spec.check(raw):
            logger.warning(
                f"{problem} (config spec {resolved.spec.name!r}); "
                "writing is refused until it's understood"
            )

    @classmethod
    def from_device(cls, device, **kwargs):
        """
        Read the config from a device.

        Calls ``device.get_version()`` and ``device.get_config()``; the latter must
        return the raw config bytes. Keyword arguments go to Config().
        """
        version = device.get_version()
        return cls(device.get_config(), version, **kwargs)

    # What the config is ##############################################################

    @property
    def spec(self):
        """The ConfigSpec that decodes the bytes."""
        return self._resolved.spec

    @property
    def identity(self):
        """The device's parsed version (DeviceIdentity), or None."""
        return self._resolved.identity

    @property
    def version(self):
        """The device's version string, e.g. "GMC-500+Re 2.22", or None."""
        identity = self._resolved.identity
        return None if identity is None else identity.version

    @property
    def rule(self):
        """The Rule that picked the spec; None for an explicit or default spec."""
        return self._resolved.rule

    @property
    def verified(self):
        """Whether the spec is verified for this device, so writes are allowed."""
        return self._resolved.verified

    @property
    def original(self):
        """The config bytes as read from the device. Never changes."""
        return self._original

    @property
    def modified(self):
        """Whether any byte differs from the bytes as read."""
        return self._cfg_bytes != self._original

    # Fields ##########################################################################

    def _get_field(self, name):
        field = self._resolved.spec.fields.get(name)
        if field is None:
            raise AttributeError(
                f"config {self._resolved.spec.name!r} has no field {name!r}"
            )
        return field

    def __getattr__(self, name):
        """Decode a field's value from the config bytes."""
        # Only called when normal lookup fails. Internal names must not recurse.
        if name.startswith("_"):
            raise AttributeError(name)
        return self._get_field(name).decode(self._cfg_bytes)

    def __setattr__(self, name, value):
        """Check a field's new value and pack it into the config bytes."""
        field = self._get_field(name)
        if not field.writable:
            raise AttributeError(
                f"field {name!r} is read-only in config {self._resolved.spec.name!r}"
            )
        self._cfg_bytes[field.offset : field.end] = field.encode(value)

    def __delattr__(self, name):
        """Fields can't be deleted."""
        raise AttributeError(f"can't delete {name!r} from a config")

    def __contains__(self, name):
        """Whether the spec has a field called ``name``."""
        return name in self._resolved.spec.fields

    def __dir__(self):
        """Attributes plus field names, for tab completion."""
        return sorted(set(super().__dir__()) | set(self._resolved.spec.fields))

    def field(self, name):
        """The Field called ``name``: offset, format, choices, writable, description."""
        try:
            return self._resolved.spec.fields[name]
        except KeyError:
            raise KeyError(
                f"config {self._resolved.spec.name!r} has no field {name!r}"
            ) from None

    def to_dict(self, raw=False):
        """
        All field values.

        Parameters
        ----------
        raw: bool
            False: field names and Python values. True: the legacy ``get_config()``
            dict, with legacy keys and raw struct values.

        Returns
        -------
        dict
        """
        fields = self._resolved.spec.fields.values()
        if raw:
            return {
                field.key or field.name: field.unpack(self._cfg_bytes) for field in fields
            }
        return {field.name: field.decode(self._cfg_bytes) for field in fields}

    def changes(self, other=None):
        """
        Fields whose values differ, as ``{name: (old, new)}``.

        Parameters
        ----------
        other: Config | bytes | None
            What to compare with: ``old`` comes from it, ``new`` from this config.
            Default: the bytes as read. Bytes no field covers aren't compared.

        Returns
        -------
        dict
        """
        spec = self._resolved.spec
        if other is None:
            base = self._original
        elif isinstance(other, Config):
            if other.spec is not spec:
                raise ValueError(
                    f"can't compare config {spec.name!r} with config {other.spec.name!r}"
                )
            base = bytes(other)
        else:
            base = bytes(other)
            if len(base) != spec.size:
                raise ValueError(f"expected {spec.size} bytes, got {len(base)}")
        current = self._cfg_bytes
        return {
            name: (field.decode(base), field.decode(current))
            for name, field in spec.fields.items()
            if base[field.offset : field.end] != current[field.offset : field.end]
        }

    def check(self):
        """Values the spec doesn't understand, as messages; empty if none."""
        return self._resolved.spec.check(self._cfg_bytes)

    # Writing #########################################################################

    def _write_problems(self, device_version):
        """(problems force can't skip, problems force skips)."""
        hard = []
        identity = self._resolved.identity
        device = parse_version(device_version)
        if identity is None or identity.model is None:
            hard.append(
                "the config has no recognised device version, so it can't be matched "
                "to the device"
            )
        elif (identity.model, identity.revision) != (device.model, device.revision):
            hard.append(
                f"the config was read from {identity.version!r} but the device "
                f"reports {device.version!r}"
            )
        soft = []
        if not self._resolved.verified:
            soft.append(
                f"config spec {self._resolved.spec.name!r} is not verified for "
                f"{self.version!r}: no write-and-read-back test has been done on that "
                "model and revision"
            )
        soft.extend(self.check())
        return hard, soft

    def write_problems(self, device_version, force=False):
        """
        Reasons not to write this config to a device; an empty list means none.

        Parameters
        ----------
        device_version: str | bytes
            The <GETVER>> reply of the device about to be written.
        force: bool
            Skip the unverified-spec and not-understood-value checks. Use it only to
            verify a firmware revision on hardware. A config from a different device
            is never allowed.

        Returns
        -------
        list[str]
        """
        hard, soft = self._write_problems(device_version)
        return hard if force else hard + soft

    def ensure_writable(self, device_version, force=False):
        """
        Raise ConfigError unless this config may be written to the device.

        Parameters
        ----------
        device_version: str | bytes
            The <GETVER>> reply of the device about to be written.
        force: bool
            See write_problems(). A forced write logs a warning.

        Raises
        ------
        ConfigError
            With every reason the write is refused.
        """
        hard, soft = self._write_problems(device_version)
        problems = hard if force else hard + soft
        if problems:
            raise ConfigError("refusing to write the config: " + "; ".join(problems))
        if soft:
            logger.warning(f"Forcing a config write despite: {'; '.join(soft)}")

    # Plumbing ########################################################################

    def copy(self):
        """Independent copy, with the same original bytes and edits."""
        new = object.__new__(type(self))
        object.__setattr__(new, "_resolved", self._resolved)
        object.__setattr__(new, "_original", self._original)
        object.__setattr__(new, "_cfg_bytes", bytearray(self._cfg_bytes))
        return new

    def __copy__(self):
        """Same as copy(): the config bytes must not be shared."""
        return self.copy()

    def __deepcopy__(self, memo):
        """Same as copy(): specs and rules don't change, so they can be shared."""
        return self.copy()

    def __bytes__(self):
        """The current config bytes: what a write sends."""
        return bytes(self._cfg_bytes)

    def __eq__(self, other):
        """Same spec and same bytes."""
        if not isinstance(other, Config):
            return NotImplemented
        return other.spec is self.spec and other._cfg_bytes == self._cfg_bytes

    __hash__ = None  # mutable

    def __repr__(self):
        """Show the spec, the version and the changed fields."""
        changed = ", ".join(self.changes()) or "none"
        return (
            f"<Config {self._resolved.spec.name!r} version={self.version!r} "
            f"changed: {changed}>"
        )
