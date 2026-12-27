"""Manage a copy of <GETCFG>> without talking to the device."""

import logging
from typing import Generic, Optional, Type, TypeVar, Union, cast

from .auto_get_config import ISSUES_URL, get_config_spec
from .specs import BaseConfigSpec

logger = logging.getLogger("pygmc.config")
_Spec = TypeVar("_Spec", bound=BaseConfigSpec)

# Add (full GETVER, spec) pairs only after writing and checking the readback
# on a real device. Guessing a layout doesn't qualify as a write test!
_WRITE_TESTED = set()


class ConfigManager(Generic[_Spec]):
    """Own the original bytes and a working copy shared by all bound entries."""

    def __init__(
        self,
        config_bytes: Union[bytes, bytearray],
        version: str,
        spec: Optional[Type[_Spec]] = None,
    ):
        """
        Work with the settings in a GMC config.

        Parameters
        ----------
        config_bytes: bytes | bytearray
            Complete reply to <GETCFG>>. Keep this private!
        version: str
            Full <GETVER>> response e.g. "GMC-500+Re 2.22".
        spec: type[BaseConfigSpec] | None, optional
            Layout class e.g. ConfigW64. Omit to resolve from version.
            Pass a class explicitly to override a guess or help editor completion.

        Notes
        -----
        Only the layout and buffer size are checked here. Use validate() to
        check every stored value or explore settings lazily via entries.
        """
        if not isinstance(config_bytes, (bytes, bytearray)):
            raise TypeError("config_bytes must be bytes or a bytearray from <GETCFG>>")
        if not isinstance(version, str):
            raise TypeError("version must be the string from <GETVER>>")

        if spec is None:
            spec = cast(Optional[Type[_Spec]], get_config_spec(version))
        if spec is None:
            raise ValueError(
                f"No config spec for version={version!r}. Pass spec explicitly "
                f"and please open an issue {ISSUES_URL}"
            )
        if not isinstance(spec, type) or not issubclass(spec, BaseConfigSpec):
            raise TypeError("spec must be a BaseConfigSpec subclass")

        self._version = version
        self._original_config_bytes = bytes(config_bytes)
        self._config_bytes = bytearray(self._original_config_bytes)
        self._entries = spec(self._config_bytes)

    @property
    def version(self) -> str:
        """Exact version string for checking before writing."""
        return self._version

    @property
    def entries(self) -> _Spec:
        """The settings on this meter. Try cfg.entries.<TAB>."""
        return self._entries

    @property
    def spec(self) -> Type[_Spec]:
        """The layout class, useful for inspecting definitions without reading values."""
        return type(self._entries)

    @property
    def original_config_bytes(self) -> bytes:
        """Unmodified binary image, including any private data."""
        return self._original_config_bytes

    def get_bytes(self) -> bytes:
        """Return the full working image. Includes credentials... don't log it!"""
        return bytes(self._config_bytes)

    def reset(self) -> None:
        """Discard all changes. References to entries still see the same buffer."""
        self._config_bytes[:] = self.original_config_bytes

    def has_changes(self) -> bool:
        """Compare the entire image without decoding a single setting."""
        return self._config_bytes != self.original_config_bytes

    def get_changes(self) -> dict:
        """Map each changed setting to its (original, current) decoded values."""
        changes = {}
        for name, field in self.spec._entries.items():
            if field._private:
                continue
            start, end = field.index, field.index + field.size
            if self._config_bytes[start:end] == self.original_config_bytes[start:end]:
                continue
            old = field._decode(field._read_raw(self.original_config_bytes))
            changes[name] = (old, getattr(self.entries, name).value)
        return changes

    def to_dict(self) -> dict:
        """Get decoded values in byte order. Private settings are blank."""
        return {name: getattr(self.entries, name).value for name in self.spec._entries}

    def validate(self) -> list:
        """Return all problems with stored codes and ranges. An empty list means OK."""
        problems = []
        for field in self.spec._entries.values():
            if field._private:
                continue
            try:
                field._check_raw_value(field._read_raw(self._config_bytes))
            except (TypeError, ValueError) as e:
                problems.append(str(e))
        return problems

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

        problems = self.validate()
        if (version, self.spec) not in _WRITE_TESTED:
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
        """Show settings and mark edits with an asterisk."""
        changes = self.get_changes()
        lines = [
            f"{self.version} config ({self.spec.__name__}, {self.spec.size} bytes)",
            f"{'Name':<31} {'Value':<22} {'Raw':<12} {'Writable':<8} Description",
        ]
        for name, field in self.spec._entries.items():
            if field._private:
                continue
            entry = getattr(self.entries, name)
            raw = entry.raw_value
            value = entry._decode(raw)
            if value is None:
                value = "unknown"
            elif isinstance(value, float):
                # float32 0.38999998569488525 shows as 0.39
                value = f"{value:g}"
                raw = value
            if isinstance(raw, bytes):
                raw = ""  # Don't fill the screen with NUL padding.
            writable = "yes" if entry.writable else "no"
            if name in changes:
                name = f"{name} *"
            lines.append(
                f"{name:<31} {value!s:<22} {raw!s:<12} {writable:<8} "
                f"{entry.description}".rstrip()
            )
        if changes:
            lines.append("* changed, not written to the device")
        return "\n".join(lines)

    def __repr__(self):
        """Summarize the config without binding or decoding any fields."""
        return (
            f"ConfigManager(version={self.version!r}, spec={self.spec.__name__}, "
            f"size={self.spec.size}, entries={len(self.spec._entries)}, "
            f"has_changes={self.has_changes()})"
        )
