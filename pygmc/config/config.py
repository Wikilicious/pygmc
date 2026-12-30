"""Manage a copy of <GETCFG>> without talking to the device."""

from typing import Generic, Type, TypeVar, Union

from .specs import BaseConfigSpec

_Spec = TypeVar("_Spec", bound=BaseConfigSpec)


def _snapshot(config_bytes):
    # bytes(256) is valid Python, but an integer isn't a GETCFG reply.
    if not isinstance(config_bytes, (bytes, bytearray)):
        raise TypeError("config_bytes must be bytes or a bytearray from <GETCFG>>")
    return bytes(config_bytes)


class ConfigManager(Generic[_Spec]):
    """Own the original bytes and a working copy shared by all bound entries."""

    # IPython can complete cfg.entries.<TAB> without evaluating a property.
    entries: _Spec

    def __init__(self, spec: Type[_Spec], config_bytes: Union[bytes, bytearray]):
        """
        Work with the settings in a GMC config.

        Parameters
        ----------
        spec: type[BaseConfigSpec]
            Layout class, e.g. ConfigW64. Use get_config_spec() separately
            if you need to select a layout from a GETVER reply.
        config_bytes: bytes | bytearray
            Complete reply to <GETCFG>>. Keep this private!

        Notes
        -----
        Only the layout and buffer size are checked here. Use validate() to
        check every stored value or explore settings lazily via entries.
        """
        if not isinstance(spec, type) or not issubclass(spec, BaseConfigSpec):
            raise TypeError("spec must be a BaseConfigSpec subclass")

        self._original_config_bytes = _snapshot(config_bytes)
        self._config_bytes = bytearray(self._original_config_bytes)
        self.entries = spec(self._config_bytes)

    def __setattr__(self, name, value):
        """Keep entries bound to this manager's working buffer."""
        if name == "entries" and name in vars(self):
            raise AttributeError("entries is read-only")
        super().__setattr__(name, value)

    def __delattr__(self, name):
        """Prevent detaching the settings from this manager."""
        if name == "entries":
            raise AttributeError("entries is read-only")
        super().__delattr__(name)

    @property
    def spec(self) -> Type[_Spec]:
        """The layout class, useful for inspecting definitions without reading values."""
        return type(self.entries)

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

    def replace_config_bytes(self, config_bytes: Union[bytes, bytearray]) -> None:
        """
        Accept a fresh GETCFG from the same firmware and discard pending edits.

        The new image becomes the baseline for reset(), get_changes() and
        requires_erase(). The caller checks the firmware and decides whether
        to discard edits. Use a new manager for a different layout, even if
        the image size is the same.
        """
        original = _snapshot(config_bytes)
        if len(original) != self.spec.size:
            raise ValueError(
                f"{self.spec.__name__} expects {self.spec.size} bytes, got {len(original)}"
            )
        # Keep the bytearray referenced by the spec and any already bound entries.
        self._config_bytes[:] = original
        self._original_config_bytes = original

    def has_changes(self) -> bool:
        """Compare the entire image without decoding a single setting."""
        return self._config_bytes != self.original_config_bytes

    def prepare_write(
        self, fresh_config_bytes: Union[bytes, bytearray]
    ) -> "ConfigManager[_Spec]":
        """
        Apply pending edits to a fresh GETCFG reply from the same device.

        Return a separate manager with the fresh bytes as its baseline.
        Edits already present on the device drop out of get_changes().
        Use the returned manager for has_changes() and requires_erase().

        The caller verifies the firmware. This method sends no commands
        and leaves this manager and its bound entries untouched.

        Raises
        ------
        ValueError
            The reply has the wrong size or the device and the caller
            changed the same setting to different values.
        """
        prepared = ConfigManager(self.spec, fresh_config_bytes)
        conflicts = []
        for field in self._changed_fields():
            # Combining edits to different bytes of one CPM value could
            # produce a third value that neither side requested.
            span = slice(field.index, field.index + field.size)
            fresh = prepared.original_config_bytes[span]
            requested = self._config_bytes[span]
            if fresh == self.original_config_bytes[span]:
                prepared._config_bytes[span] = requested
            elif fresh != requested:
                conflicts.append(field.name)

        if conflicts:
            raise ValueError(f"Conflicting config changes for {', '.join(conflicts)}")
        return prepared

    def requires_erase(self) -> bool:
        """
        Predict whether the pending changes need an erase before WCFG.

        Return True if any bit is 0 in the original GETCFG image and 1 in
        the working copy. Return False if the images match or the edits
        only clear bits. This check sends no commands.

        Notes
        -----
        `GQ-RFC1801 section 9 <https://www.gqelectronicsllc.com/download/GQ-RFC1801.txt>`_
        says changing a byte from 0 to 1 requires an erase. WCFG writes one
        byte at a time. PyGMC interprets the restriction as applying to each
        bit in that byte, consistent with NOR flash programming.

        GQ-RFC1201 omits this restriction. Our GMC-300S Re 1.14 observations
        support the bit-level interpretation. Other firmware may impose
        additional write restrictions.
        """
        # new & ~old leaves just the bits that would go from 0 to 1.
        return any(
            new & ~old for old, new in zip(self.original_config_bytes, self._config_bytes)
        )

    def _changed_fields(self):
        # Compare the stored bytes first. Two undocumented codes can both decode to None.
        for field in self.spec.definitions.values():
            if field.is_private:
                continue
            start, end = field.index, field.index + field.size
            if self._config_bytes[start:end] != self.original_config_bytes[start:end]:
                yield field

    def get_changes(self) -> dict:
        """Map each changed setting to its (original, current) decoded values."""
        return {
            field.name: (
                field.get_value(self.original_config_bytes),
                field.get_value(self._config_bytes),
            )
            for field in self._changed_fields()
        }

    def to_dict(self) -> dict:
        """Get decoded values in byte order. Private settings are blank."""
        return {
            name: field.get_value(self._config_bytes)
            for name, field in self.spec.definitions.items()
        }

    def validate(self) -> list:
        """Return all problems with stored codes and ranges. An empty list means OK."""
        return self._validate(self.spec.definitions.values())

    def validate_changes(self) -> list:
        """Check only edited settings, ignoring problems in untouched firmware data."""
        return self._validate(self._changed_fields())

    def _validate(self, fields):
        problems = []
        for field in fields:
            problem = field.validate(self._config_bytes)
            if problem is not None:
                problems.append(problem)
        return problems

    def __str__(self):
        """Show settings and mark edits with an asterisk."""
        changes = {field.name for field in self._changed_fields()}
        lines = [
            f"{self.spec.__name__} config ({self.spec.size} bytes)",
            f"{'Name':<31} {'Value':<22} {'Raw':<12} {'Writable':<8} Description",
        ]
        for name, field in self.spec.definitions.items():
            if field.is_private:
                continue
            raw = field.get_raw_value(self._config_bytes)
            value = field.get_value(self._config_bytes)
            if value is None:
                value = "unknown"
            elif isinstance(value, float):
                # float32 0.38999998569488525 shows as 0.39
                value = f"{value:g}"
                raw = value
            if isinstance(raw, bytes):
                raw = ""  # Don't fill the screen with NUL padding.
            writable = "yes" if field.writable else "no"
            if name in changes:
                name = f"{name} *"
            lines.append(
                f"{name:<31} {value!s:<22} {raw!s:<12} {writable:<8} "
                f"{field.description}".rstrip()
            )
        if changes:
            lines.append("* changed, not written to the device")
        return "\n".join(lines)

    def __repr__(self):
        """Summarize the config without binding or decoding any fields."""
        return (
            f"ConfigManager(spec={self.spec.__name__}, "
            f"size={self.spec.size}, entries={len(self.spec.definitions)}, "
            f"has_changes={self.has_changes()})"
        )
