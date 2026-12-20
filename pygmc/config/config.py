import logging
import math
import numbers
import struct

from .specs import ISSUES_URL, get_config_spec, write_tested_versions

logger = logging.getLogger("pygmc.config")


class Config:
    """GMC device config."""

    def __init__(self, cfg_bytes, version, config_spec=None):
        """
        Read & change the config of a GMC device.

        The config bytes are the source of truth. Values are read from them and
        changes are written into them... nothing is sent to the device.

        Parameters
        ----------
        cfg_bytes: bytes
            Config bytes from the device <GETCFG>> command.
        version: str
            Device version from device.get_version() e.g. "GMC-500+Re 2.22"
            Picks the config spec, and keeps the config from being written to a
            different device.
        config_spec: pygmc.config.ConfigSpec | None, optional
            Spec to use instead of looking it up from version. Default None.
            e.g. try the closest spec on a firmware pygmc doesn't know yet.

        Raises
        ------
        TypeError
            cfg_bytes isn't bytes, or version isn't a str.
        ValueError
            No config spec for version, or cfg_bytes is the wrong size for the spec.
        """
        if not isinstance(cfg_bytes, (bytes, bytearray)):
            raise TypeError(
                f"cfg_bytes must be the bytes from <GETCFG>>, "
                f"got {type(cfg_bytes).__name__}"
            )
        if not isinstance(version, str):
            raise TypeError(
                f"version must be the str from device.get_version(), "
                f"got {type(version).__name__}"
            )

        if config_spec is None:
            config_spec = get_config_spec(version)
        if config_spec is None:
            raise ValueError(
                f"No config spec for version={version!r}. Pass config_spec to pick "
                f"one, and please open an issue {ISSUES_URL}"
            )

        if len(cfg_bytes) != config_spec.size:
            raise ValueError(
                f"Config spec {config_spec.name} expects {config_spec.size} bytes, "
                f"got {len(cfg_bytes)}"
            )

        self.version = version
        self.spec = config_spec
        # The source of truth... set_value() changes these bytes
        self._cfg_bytes = bytearray(cfg_bytes)
        # As read from the device... to see what changed
        self._original_bytes = bytes(cfg_bytes)

        # A value the spec doesn't allow hints at the wrong spec for this firmware
        for problem in self._get_problems():
            logger.warning(f"{version} config: {problem}")

    def _get_entry(self, name):
        if name not in self.spec.entries:
            names = ", ".join(self.spec.entries)
            raise KeyError(f"{name!r} isn't in the {self.spec.name} config: {names}")
        return self.spec.entries[name]

    def _check_value(self, name, value):
        """
        Check a value is allowed for a setting & return the value to store.

        A meaning is swapped for its stored value e.g. "OFF" -> 0

        Raises
        ------
        TypeError
            Wrong type of value.
        ValueError
            Value not allowed.
        """
        entry = self._get_entry(name)
        meanings = entry.value_to_meaning

        if meanings:
            choices = ", ".join(f"{k}={v}" for k, v in meanings.items())
        else:
            choices = "a number"

        # True/False are ambiguous... e.g. Power stores 0=ON
        if isinstance(value, bool):
            raise TypeError(f"{name} takes {choices}... not True/False")

        if meanings:
            if isinstance(value, numbers.Integral) and value in meanings:
                return int(value)
            for stored, meaning in meanings.items():
                if value == meaning:
                    return stored
                if isinstance(value, str) and value.lower() == str(meaning).lower():
                    return stored
            raise ValueError(f"{name}={value!r} is not one of {choices}")

        if entry.type_.endswith("f"):
            if not isinstance(value, numbers.Real):
                raise TypeError(f"{name} takes a number, got {value!r}")
            if not math.isfinite(value):
                raise ValueError(f"{name}={value} is not a finite number")
        elif not isinstance(value, numbers.Integral):
            raise TypeError(f"{name} takes a whole number, got {value!r}")

        if entry.min_value is not None and value < entry.min_value:
            raise ValueError(f"{name}={value} is below the minimum {entry.min_value}")
        if entry.max_value is not None and value > entry.max_value:
            raise ValueError(f"{name}={value} is above the maximum {entry.max_value}")

        try:
            struct.pack(entry.type_, value)
        except (struct.error, OverflowError) as e:
            raise ValueError(
                f"{name}={value} doesn't fit in {entry.size} byte(s): {e}"
            ) from None

        return value

    def _get_problems(self) -> list:
        """List stored values the spec doesn't allow e.g. ThresholdMode=3"""
        problems = []
        for name in self.spec.entries:
            try:
                self._check_value(name, self.get_value(name))
            except (TypeError, ValueError) as e:
                problems.append(str(e))
        return problems

    def get_value(self, name: str, meaning: bool = False):
        """
        Get the value of a setting.

        Parameters
        ----------
        name: str
            Setting name e.g. "Speaker". print(config) lists them all.
        meaning: bool, optional
            Return what the value means e.g. "ON" instead of 1. Default False.
            Settings without meanings return the value.

        Returns
        -------
        int | float | str

        Raises
        ------
        KeyError
            Unknown setting name.
        """
        entry = self._get_entry(name)
        value = struct.unpack_from(entry.type_, self._cfg_bytes, entry.index)[0]
        if meaning:
            return entry.value_to_meaning.get(value, value)
        return value

    def set_value(self, name: str, value) -> None:
        """
        Change a setting.

        Only the bytes held here change... nothing is sent to the device.

        Parameters
        ----------
        name: str
            Setting name e.g. "Speaker". print(config) lists them all.
        value: int | float | str
            New value e.g. 0, or its meaning e.g. "OFF"

        Raises
        ------
        KeyError
            Unknown setting name.
        ValueError
            Read-only setting, or a value the setting doesn't allow.
        TypeError
            Wrong type of value e.g. 1.5 for a whole-number setting.
        """
        entry = self._get_entry(name)
        if not entry.writable:
            raise ValueError(f"{name} is read-only. {entry.description}".strip())

        value = self._check_value(name, value)
        end = entry.index + entry.size
        self._cfg_bytes[entry.index : end] = struct.pack(entry.type_, value)
        logger.debug(f"Set config {name}={value}")

    def get_changes(self) -> dict:
        """
        Get the settings changed since the config was read.

        Returns
        -------
        dict
            {name: (old_value, new_value)}
        """
        changes = {}
        for name, entry in self.spec.entries.items():
            start, end = entry.index, entry.index + entry.size
            if self._cfg_bytes[start:end] == self._original_bytes[start:end]:
                continue
            old_value = struct.unpack_from(entry.type_, self._original_bytes, start)[0]
            changes[name] = (old_value, self.get_value(name))
        return changes

    def get_bytes(self) -> bytes:
        """
        Get the config bytes, with any changes, to write back to the device.

        Bytes no setting covers are kept exactly as the device sent them.

        Returns
        -------
        bytes
        """
        return bytes(self._cfg_bytes)

    def to_dict(self, meaning: bool = False) -> dict:
        """
        Get every setting as a dict.

        Parameters
        ----------
        meaning: bool, optional
            Values as meanings e.g. "ON" instead of 1. Default False.

        Returns
        -------
        dict
            {name: value}
        """
        return {name: self.get_value(name, meaning=meaning) for name in self.spec.entries}

    def check_before_write(self, version: str, force: bool = False) -> None:
        """
        Check the config is safe to write to a device. Raise an error if not.

        Parameters
        ----------
        version: str
            Version of the device about to be written to, from device.get_version()
        force: bool, optional
            Write anyway when writing was never tested on this version, or the config
            holds values its spec doesn't allow. Default False.
            A config from a different device version is always refused.

        Raises
        ------
        ValueError
            Not safe to write.
        """
        if version != self.version:
            raise ValueError(
                f"Config is from {self.version!r}... refusing to write it to {version!r}"
            )

        problems = self._get_problems()
        if version not in write_tested_versions:
            problems.append(f"writing the config was never tested on {version}")

        if problems and not force:
            raise ValueError(
                "Refusing to write the config: "
                + "; ".join(problems)
                + ". Use force=True to write anyway."
            )
        for problem in problems:
            logger.warning(f"Writing the config anyway (force=True): {problem}")

    def __str__(self):
        """Table of every setting, for print(config)."""
        changes = self.get_changes()
        lines = [
            f"{self.version} config (spec {self.spec.name}, {self.spec.size} bytes)",
            f"{'Name':<21} {'Value':<12} {'Meaning':<18} {'Writable':<8} Description",
        ]
        for name, entry in self.spec.entries.items():
            value = self.get_value(name)
            meaning = ""
            if entry.value_to_meaning:
                meaning = entry.value_to_meaning.get(value, "unknown")
            if isinstance(value, float):
                # float32 0.38999998569488525 shows as 0.39
                value = f"{value:g}"
            writable = "yes" if entry.writable else "no"
            if name in changes:
                name = f"{name} *"
            lines.append(
                f"{name:<21} {value!s:<12} {meaning!s:<18} {writable:<8} "
                f"{entry.description}".rstrip()
            )
        if changes:
            lines.append("* changed, not written to the device")
        return "\n".join(lines)

    def __repr__(self):
        """Short summary... print(config) shows every setting."""
        return (
            f"<Config {self.version!r} spec={self.spec.name} "
            f"changes={len(self.get_changes())}>"
        )
