"""
One descriptor per setting in a GMC config.

ConfigW64.speaker describes a byte. cfg.entries.speaker is a copy bound to
one meter's current config. Cache the copy, never the value... even a reference
held across cfg.reset() should see the restored bytes.
"""

import math
import numbers
import struct
from copy import copy
from datetime import datetime
from types import MappingProxyType
from typing import TypeVar

_Entry = TypeVar("_Entry", bound="BaseConfigEntry")


class BaseConfigEntry:
    """A single setting. Subclasses translate between stored and Python values."""

    name = None
    _config_bytes = None
    _details = ()
    _private = False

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

    def __get__(self: _Entry, instance, owner=None) -> _Entry:
        """Bind lazily, keeping the concrete entry type for tab completion."""
        if instance is None:
            return self
        cache = instance._bound_entries
        if self.name not in cache:
            entry = copy(self)
            object.__setattr__(entry, "_config_bytes", instance._config_bytes)
            cache[self.name] = entry
        return cache[self.name]

    def __set__(self, instance, value):
        """Prevent replacing an entry by accident."""
        raise AttributeError(
            f"Cannot replace config entry {self.name!r}. "
            f"Assign to cfg.entries.{self.name}.value instead."
        )

    def __setattr__(self, name, value):
        """Freeze the field definition once Python has assigned its name."""
        if self.name is not None and name not in ("value", "raw_value"):
            raise AttributeError(f"{self.name}.{name} is read-only")
        object.__setattr__(self, name, value)

    def __delattr__(self, name):
        """Keep the definition intact."""
        raise AttributeError(f"Cannot delete {name!r} from a config entry")

    def _read_raw(self, data):
        if data is None:
            raise AttributeError("Read values on cfg.entries, not the spec class")
        return struct.unpack_from(self.type_, data, self.index)[0]

    def _decode(self, raw):
        return raw

    def _encode(self, value):
        return value

    @property
    def value(self):
        """Decoded setting. An unknown enum or flag code gives None."""
        return self._decode(self.raw_value)

    @value.setter
    def value(self, value):
        self._check_writable()
        self._store(self._encode(value))

    @property
    def raw_value(self):
        """Stored number or fixed-width bytes, before any translation."""
        return self._read_raw(self._config_bytes)

    @raw_value.setter
    def raw_value(self, value):
        self._check_writable()
        self._store(value)

    def _check_writable(self):
        if self._config_bytes is None:
            raise AttributeError("Set values on cfg.entries, not the spec class")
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

    def _store(self, value):
        self._check_raw_value(value)
        # Pack first... pack_into() can zero out the setting even when packing fails.
        try:
            raw = struct.pack(self.type_, value)
        except (struct.error, OverflowError) as e:
            raise ValueError(
                f"{self.name}={value} doesn't fit in {self.size} byte(s): {e}"
            ) from None
        self._config_bytes[self.index : self.index + self.size] = raw

    def __repr__(self):
        """Show the value and its definition when exploring a meter interactively."""
        fields = {"name": self.name}
        if self._config_bytes is not None:
            raw = self.raw_value
            fields["value"] = self._decode(raw)
            if not self.type_.endswith("s"):
                fields["raw_value"] = raw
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
        return f"{type(self).__name__}(\n{lines}\n)"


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

    The saved history timestamp has no time zone. Empty or malformed dates
    decode to None. Use raw_value to inspect the original six bytes and
    ConfigManager.validate() to distinguish malformed dates from empty ones.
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

    _private = True

    def __init__(self, index, type_, description="", writable=False, *, encoding="utf-8"):
        """Reserve the bytes, even when writable=True was passed by mistake."""
        super().__init__(index, type_, description, writable=False, encoding=encoding)

    @property
    def value(self):
        """Never even decode these bytes."""
        return ""

    @value.setter
    def value(self, value):
        raise ValueError(f"{self.name} is read-only")

    def _read_raw(self, data):
        raise AttributeError(f"{self.name} does not support raw access")

    def __dir__(self):
        """Don't suggest raw access when exploring private fields."""
        return [key for key in super().__dir__() if key != "raw_value"]

    def __str__(self):
        """Don't display private entries."""
        return ""

    __repr__ = __str__
