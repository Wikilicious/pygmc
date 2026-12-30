"""
One descriptor per setting in a GMC config.

ConfigW64.speaker describes a byte. cfg.entries.speaker is a view of that
setting in one meter's working config. Cache the view, never the value...
references held across a reset or a fresh GETCFG should still work.
"""

import math
import numbers
import struct
from datetime import datetime
from types import MappingProxyType
from typing import TYPE_CHECKING, Generic, Optional, TypeVar, overload

if TYPE_CHECKING:
    from .specs.base import BaseConfigSpec

_Entry = TypeVar("_Entry", bound="BaseConfigEntry")


class BoundConfigEntry(Generic[_Entry]):
    """One setting in a working config. Binding doesn't read or validate its bytes."""

    __slots__ = ("_definition", "_config_bytes")

    def __init__(self, definition: _Entry, config_bytes: bytearray):
        """Keep the shared definition and the manager's live buffer."""
        self._definition = definition
        self._config_bytes = config_bytes

    @property
    def definition(self) -> _Entry:
        """The spec's descriptor, including type-specific details such as min_value."""
        return self._definition

    @property
    def name(self):
        """Setting name in the spec."""
        return self.definition.name

    @property
    def index(self):
        """First byte of this setting in GETCFG."""
        return self.definition.index

    @property
    def size(self):
        """Number of bytes occupied by this setting."""
        return self.definition.size

    @property
    def type_(self):
        """Struct format used to unpack the stored value."""
        return self.definition.type_

    @property
    def description(self):
        """Notes from the config spec."""
        return self.definition.description

    @property
    def writable(self):
        """Whether PyGMC supports editing this setting in memory."""
        return self.definition.writable

    @property
    def is_private(self) -> bool:
        """Whether this setting contains potentially sensitive information."""
        return self.definition.is_private

    @property
    def value(self):
        """Decoded setting. An unknown enum or flag code gives None."""
        return self.definition.get_value(self._config_bytes)

    @value.setter
    def value(self, value):
        self.definition.set_value(self._config_bytes, value)

    @property
    def raw_value(self):
        """Stored number or fixed-width bytes, before any translation."""
        return self.definition.get_raw_value(self._config_bytes)

    @raw_value.setter
    def raw_value(self, value):
        self.definition.set_raw_value(self._config_bytes, value)

    @property
    def problem(self) -> Optional[str]:
        """Explain an invalid stored value, or return None if there is no issue."""
        return self.definition.validate(self._config_bytes)

    @property
    def is_valid(self) -> bool:
        """Check only this setting, including when its decoded value is None."""
        return self.problem is None

    def __dir__(self):
        """Keep raw access out of tab completion for private settings."""
        names = list(super().__dir__())
        if self.is_private:
            names.remove("raw_value")
        return names

    def __repr__(self):
        """Show the current value alongside its definition."""
        return self.definition._format_repr(self)


class BaseConfigEntry:
    """A single setting. Subclasses translate between stored and Python values."""

    name = None
    _details = ()
    is_private = False

    def __init__(self, index, type_, description="", writable=False):
        """
        Describe a field at a zero-based byte index.

        type_ is a struct format for one value e.g. ">H", "<f" or "32s".
        Only mark a field writable if we understand how to change it.
        """
        self.index = index
        self.type_ = type_
        self.size = struct.calcsize(type_)
        self.description = description
        self.writable = writable
        if not isinstance(index, int) or index < 0:
            raise ValueError(f"Invalid config index {index!r}")
        if not self.size or len(struct.unpack(type_, bytes(self.size))) != 1:
            raise ValueError(f"Expected one value for {type_!r} at {index}")

    def __set_name__(self, owner, name):
        """Python supplies the setting name when it creates the spec class."""
        if self.name is not None:
            raise ValueError(f"Entry {self.name!r} is already assigned")
        self.name = name

    @overload
    def __get__(self: _Entry, instance: None, owner=None) -> _Entry: ...

    @overload
    def __get__(
        self: _Entry, instance: "BaseConfigSpec", owner=None
    ) -> BoundConfigEntry[_Entry]: ...

    def __get__(self, instance, owner=None):
        """Expose the definition on a class and a lazy view on a spec instance."""
        if instance is None:
            return self
        cache = instance._bound_entries
        if self.name not in cache:
            cache[self.name] = BoundConfigEntry(self, instance._config_bytes)
        return cache[self.name]

    def __set__(self, instance, value):
        """Prevent replacing an entry by accident."""
        raise AttributeError(
            f"Cannot replace config entry {self.name!r}. "
            f"Assign to cfg.entries.{self.name}.value instead."
        )

    def __setattr__(self, name, value):
        """Freeze the field definition once Python has assigned its name."""
        if self.name is not None:
            raise AttributeError(f"{self.name}.{name} is read-only")
        object.__setattr__(self, name, value)

    def __delattr__(self, name):
        """Keep the definition intact."""
        raise AttributeError(f"Cannot delete {name!r} from a config entry")

    def get_raw_value(self, config_bytes):
        """Unpack this field from an original or working GETCFG image."""
        return struct.unpack_from(self.type_, config_bytes, self.index)[0]

    def _decode(self, raw):
        return raw

    def _encode(self, value):
        return value

    def get_value(self, config_bytes):
        """Decode just this field. Use validate() to diagnose malformed values."""
        raw = self.get_raw_value(config_bytes)
        try:
            return self._decode(raw)
        except ValueError:
            # Undocumented firmware can invalidate one field in an otherwise useful dump.
            return None

    def set_value(self, config_bytes, value):
        """Encode a decoded value and store it in the working image."""
        self._check_writable()
        self._store(config_bytes, self._encode(value))

    def set_raw_value(self, config_bytes, value):
        """Check and store a raw value without translating it."""
        self._check_writable()
        self._store(config_bytes, value)

    def validate(self, config_bytes) -> Optional[str]:
        """Return this field's validation problem, if any."""
        if self.is_private:
            return None
        try:
            raw = self.get_raw_value(config_bytes)
            self._check_raw_value(raw)
            self._decode(raw)
        except (TypeError, ValueError) as exc:
            return str(exc) or f"{self.name} at index {self.index} is invalid"
        return None

    def _check_writable(self):
        if not self.writable:
            raise ValueError(f"{self.name} is read-only. {self.description}".strip())

    def _check_raw_value(self, value):
        if self.type_.endswith("s"):
            if not isinstance(value, (bytes, bytearray)):
                raise TypeError(f"{self.name} takes bytes")
            # struct.pack("16s", ...) silently truncates. Don't do that to a URL!
            if len(value) > self.size:
                raise ValueError(f"{self.name} doesn't fit in {self.size} bytes")
        elif isinstance(value, bool):
            raise TypeError(f"{self.name} takes a number... not True/False")
        elif self.type_.endswith(("e", "f", "d")):
            if not isinstance(value, numbers.Real):
                raise TypeError(f"{self.name} takes a number, got {value!r}")
            if not math.isfinite(value):
                raise ValueError(f"{self.name}={value} is not a finite number")
        elif not isinstance(value, numbers.Integral):
            raise TypeError(f"{self.name} takes a whole number, got {value!r}")

    def _store(self, config_bytes, value):
        self._check_raw_value(value)
        # Pack first... pack_into() can zero out the setting even when packing fails.
        try:
            raw = struct.pack(self.type_, value)
        except (struct.error, OverflowError) as e:
            raise ValueError(
                f"{self.name}={value} doesn't fit in {self.size} byte(s): {e}"
            ) from None
        # A definition can also be used on its own. A short buffer must never
        # grow by silently appending this setting at the wrong offset.
        memoryview(config_bytes)[self.index : self.index + self.size] = raw

    def __repr__(self):
        """Describe the definition without a configuration image."""
        return self._format_repr()

    def _format_repr(self, entry=None):
        if self.is_private:
            return ""
        label = type(self).__name__
        fields = {"name": self.name}
        if entry is not None:
            fields["definition"] = label
            label = type(entry).__name__
            fields["value"] = entry.value
            if not self.type_.endswith("s"):
                fields["raw_value"] = entry.raw_value
            problem = entry.problem
            if problem:
                fields["problem"] = problem
        for key in self._details:
            detail = getattr(self, key)
            fields[key] = dict(detail) if isinstance(detail, MappingProxyType) else detail
        fields.update(
            index=self.index,
            size=self.size,
            type_=self.type_,
            writable=self.writable,
            description=self.description,
        )
        lines = ",\n".join(f"    {key}={value!r}" for key, value in fields.items())
        return f"{label}(\n{lines}\n)"


class ConfigEntryRange(BaseConfigEntry):
    """A number with inclusive limits. Either limit can be left open."""

    _details = ("min_value", "max_value")

    def __init__(
        self,
        index,
        type_,
        description="",
        writable=False,
        *,
        min_value=None,
        max_value=None,
    ):
        """Set the limits in addition to those imposed by type_."""
        super().__init__(index, type_, description, writable)
        if min_value is not None and max_value is not None and min_value > max_value:
            raise ValueError("min_value exceeds max_value")
        self.min_value = min_value
        self.max_value = max_value

    def _check_raw_value(self, value):
        super()._check_raw_value(value)
        if self.min_value is not None and value < self.min_value:
            raise ValueError(f"{self.name}={value} is below the minimum {self.min_value}")
        if self.max_value is not None and value > self.max_value:
            raise ValueError(f"{self.name}={value} is above the maximum {self.max_value}")


class ConfigEntryEnum(BaseConfigEntry):
    """Use .value for the meaning and .raw_value for the stored code."""

    _details = ("value_to_meaning",)

    def __init__(self, index, type_, description="", writable=False, *, value_to_meaning):
        """Map valid stored codes to meanings e.g. {0: "CPM", 1: "µSv/h"}."""
        super().__init__(index, type_, description, writable)
        self.value_to_meaning = MappingProxyType(dict(value_to_meaning))

    def _decode(self, raw):
        return self.value_to_meaning.get(raw)

    def _check_raw_value(self, value):
        super()._check_raw_value(value)
        if value not in self.value_to_meaning:
            choices = ", ".join(f"{k}={v}" for k, v in self.value_to_meaning.items())
            raise ValueError(f"{self.name}={value!r} is not one of {choices}")

    def _encode(self, value):
        # A baud rate is a number too. Never guess whether it's a code or a meaning.
        for code, meaning in self.value_to_meaning.items():
            if isinstance(meaning, str):
                if isinstance(value, str) and value.casefold() == meaning.casefold():
                    return code
            elif type(value) is type(meaning) and value == meaning:
                return code
        choices = ", ".join(str(v) for v in self.value_to_meaning.values())
        raise ValueError(f"{self.name} takes one of {choices}, got {value!r}")


class ConfigEntryBool(ConfigEntryEnum):
    """True needn't be 1... on a GMC even 0 can mean ON."""

    _details = ("true_value", "false_value")

    def __init__(
        self, index, type_, description="", writable=False, *, true_value=1, false_value=0
    ):
        """Specify the codes which represent True and False."""
        if true_value == false_value:
            raise ValueError("True and False need different stored values")
        self.true_value = true_value
        self.false_value = false_value
        super().__init__(
            index,
            type_,
            description,
            writable,
            value_to_meaning={true_value: True, false_value: False},
        )

    def _encode(self, value):
        if not isinstance(value, bool):
            raise TypeError(f"{self.name} takes True/False")
        return self.true_value if value else self.false_value


class ConfigEntryDateTime(BaseConfigEntry):
    """
    Six binary bytes for year, month, day, hour, minute and second.

    The saved_datetime entry groups GQ's Save_DateTimeYear through
    Save_DateTimeSecond into one timestamp without a time zone. Use
    device.get_datetime() for the live clock.

    Empty or malformed dates decode to None. Use raw_value to inspect the
    six bytes and entry.problem to distinguish malformed dates from empty ones.
    """

    _details = ("year_offset",)
    _empty = (bytes(6), b"\xff" * 6)

    def __init__(
        self, index, type_="6s", description="", writable=False, *, year_offset=2000
    ):
        """Add year_offset to the first byte, e.g. 23 means 2023."""
        super().__init__(index, type_, description, writable)
        if self.size != 6 or not type_.endswith("s"):
            raise ValueError("DateTime needs a six-byte string format e.g. '6s'")
        if type(year_offset) is not int or not 0 <= year_offset <= 9999:
            raise ValueError("year_offset must be an integer from 0 to 9999")
        self.year_offset = year_offset

    def _decode(self, raw):
        try:
            return datetime(self.year_offset + raw[0], *raw[1:])
        except ValueError:
            return None

    def _check_raw_value(self, value):
        super()._check_raw_value(value)
        if len(value) != self.size:
            raise ValueError(f"{self.name} needs exactly six bytes")
        if value not in self._empty and self._decode(value) is None:
            raise ValueError(
                f"{self.name} at index {self.index} has an invalid date or time"
            )

    def _encode(self, value):
        if not isinstance(value, datetime):
            raise TypeError(f"{self.name} takes a datetime")
        if value.tzinfo is not None or value.microsecond:
            raise ValueError(f"{self.name} needs a naive datetime with whole seconds")
        year = value.year - self.year_offset
        if not 0 <= year <= 255:
            raise ValueError(f"{self.name} cannot store year {value.year}")
        return bytes(
            (year, value.month, value.day, value.hour, value.minute, value.second)
        )


class ConfigEntrySPIAddress(BaseConfigEntry):
    """A read-only, three-byte SPI history address stored in big-endian order."""

    def __init__(self, index, description):
        """Leave the original three bytes available through raw_value."""
        # struct doesn't have a three-byte integer.
        super().__init__(index, "3s", description)

    def _decode(self, raw):
        return int.from_bytes(raw, "big")


class ConfigEntryText(BaseConfigEntry):
    """Fixed-size text, padded with zero bytes."""

    _details = ("encoding",)

    def __init__(self, index, type_, description="", writable=False, *, encoding="utf-8"):
        """Use a struct string type e.g. "16s" for a 16-byte field."""
        super().__init__(index, type_, description, writable)
        if not type_.endswith("s"):
            raise ValueError("Text needs a fixed-width string format e.g. '16s'")
        self.encoding = encoding

    def _decode(self, raw):
        # Erased EEPROM can be full of 0xFF. Decode before looking for NUL
        # since a zero byte can be part of a multi-byte character.
        if raw == b"\xff" * self.size:
            return ""
        return raw.decode(self.encoding, errors="replace").split("\x00", 1)[0]

    def _encode(self, value):
        if not isinstance(value, str):
            raise TypeError(f"{self.name} takes a string")
        if "\x00" in value:
            raise ValueError(f"{self.name} can't contain NUL")
        return value.encode(self.encoding)


class ConfigEntryTextUnwise(ConfigEntryText):
    """It would be unwise to print a Wi-Fi password in a bug report."""

    is_private = True

    def __init__(self, index, type_, description="", writable=False, *, encoding="utf-8"):
        """Reserve the bytes, even when writable=True was passed by mistake."""
        super().__init__(index, type_, description, writable=False, encoding=encoding)

    def get_value(self, config_bytes):
        """Never even decode these bytes."""
        return ""

    def get_raw_value(self, config_bytes):
        """Refuse raw access even through the definition."""
        raise AttributeError(f"{self.name} does not support raw access")
