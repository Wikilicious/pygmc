"""Bind a GETCFG layout to a single configuration buffer."""

from types import MappingProxyType

from ..entries import BaseConfigEntry


class BaseConfigSpec:
    """A layout class describes the fields. An instance binds them to one buffer."""

    size = None
    layout_id = None
    definitions = MappingProxyType({})

    def __init_subclass__(cls):
        """Catch overlapping fields and incorrect offsets when declaring the layout."""
        super().__init_subclass__()
        entries = {}
        # Use the same precedence as Python attribute lookup, including overrides.
        for base in reversed(cls.__mro__):
            for name, field in vars(base).items():
                if isinstance(field, BaseConfigEntry):
                    entries[name] = field
                elif name in entries:
                    raise TypeError(f"{cls.__name__}.{name} hides a config entry")

        entries = dict(sorted(entries.items(), key=lambda item: item[1].index))
        previous = None
        for field in entries.values():
            if previous and field.index < previous.index + previous.size:
                raise ValueError(
                    f"{cls.__name__}: {previous.name} and {field.name} "
                    f"both use byte {field.index}"
                )
            if cls.size is not None and field.index + field.size > cls.size:
                raise ValueError(
                    f"{cls.__name__}: {field.name} doesn't fit in {cls.size} bytes"
                )
            previous = field
        cls.definitions = MappingProxyType(entries)

    def __init__(self, config_bytes):
        """Share the manager's mutable buffer. No entries are read here."""
        if not isinstance(config_bytes, bytearray):
            raise TypeError("A bound config spec needs a bytearray")
        if self.size is None or len(config_bytes) != self.size:
            raise ValueError(
                f"{type(self).__name__} expects {self.size} bytes, got {len(config_bytes)}"
            )
        object.__setattr__(self, "_config_bytes", config_bytes)
        object.__setattr__(self, "_bound_entries", {})

    def __dir__(self):
        """Tab completion should show just this meter's settings."""
        return list(self.definitions)

    def __setattr__(self, name, value):
        """A typo shouldn't silently create a new setting."""
        if name not in self.definitions:
            raise AttributeError(f"{type(self).__name__} has no setting {name!r}")
        # Let the descriptor explain how to set the value instead.
        object.__setattr__(self, name, value)

    def __delattr__(self, name):
        """Keep the layout and buffer intact."""
        raise AttributeError(f"Cannot delete {name!r} from a config spec")
