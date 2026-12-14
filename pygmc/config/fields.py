"""
Describe a config layout: where each value lives and how it maps to Python.

A Field says where a value starts in the config bytes (offset), how it is packed (a
struct format), how the raw value maps to a Python value (a codec) and whether it may be
edited. A ConfigSpec is a named set of fields for one config layout.
"""

import dataclasses
import enum
import keyword
import math
import numbers
import struct
from types import MappingProxyType
from typing import Optional


class ConfigError(Exception):
    """Config bytes can't be matched to a spec, or must not be written to a device."""


# Attribute names of pygmc.config.Config. A field with one of these names would be
# hidden behind the attribute, so ConfigSpec refuses them. tests/test_config.py checks
# that this set covers Config's public attributes.
RESERVED_NAMES = frozenset(
    {
        "changes",
        "check",
        "copy",
        "ensure_writable",
        "field",
        "from_device",
        "identity",
        "modified",
        "original",
        "rule",
        "spec",
        "to_dict",
        "verified",
        "version",
        "write_problems",
    }
)

_INT_CHARS = "bBhHiIlLqQ"
_FLOAT_CHARS = "efd"


def _kind(fmt):
    """Kind of value a one-value struct format holds: "int", "float", "bytes" or None."""
    char = fmt[-1:]
    if char and char in _INT_CHARS:
        return "int"
    if char and char in _FLOAT_CHARS:
        return "float"
    if char == "s":
        return "bytes"
    return None


def _int_bounds(fmt):
    """Smallest and largest int an integer struct format can hold."""
    bits = 8 * struct.calcsize(fmt)
    if fmt[-1].islower():  # signed
        return -(1 << (bits - 1)), (1 << (bits - 1)) - 1
    return 0, (1 << bits) - 1


def _range_text(low, high):
    """Describe an inclusive range for messages, e.g. "0 to 30" or "at least 0"."""
    if low is not None and high is not None:
        return f"{low} to {high}"
    if low is not None:
        return f"at least {low}"
    return f"at most {high}"


def _in_range(value, low, high):
    return (low is None or value >= low) and (high is None or value <= high)


def _min_max_args(codec):
    """Repr arguments of a codec with optional min and max."""
    args = []
    if codec.min is not None:
        args.append(f"min={codec.min!r}")
    if codec.max is not None:
        args.append(f"max={codec.max!r}")
    return ", ".join(args)


def _shortest_float32(value):
    """
    Shortest decimal that is stored as the same 32-bit float, e.g. 0.39 for 0.3899999857.

    Assigning the result back packs to identical bytes.
    """
    if not math.isfinite(value):
        return value
    packed = struct.pack("<f", value)
    for digits in range(1, 10):
        candidate = float(f"{value:.{digits}g}")
        try:
            if struct.pack("<f", candidate) == packed:
                return candidate
        except OverflowError:
            continue
    return value


class LabeledIntEnum(enum.IntEnum):
    """
    IntEnum whose members can carry a display label.

    Define members as ``NAME = value, "label"``; without a label, ``.label`` is the
    name. Use ``.label`` or ``.name`` for display: ``str()`` of an IntEnum member
    changed in Python 3.11.
    """

    def __new__(cls, value, label=None):
        """Create a member from its value and optional label."""
        member = int.__new__(cls, value)
        member._value_ = value
        member._label = label
        return member

    @property
    def label(self):
        """Human-readable label, e.g. "µSv/h"."""
        return self.name if self._label is None else self._label


class Codec:
    """
    Converts between a raw struct value and a Python value.

    ``decode`` returns a raw value it doesn't understand unchanged, and ``problem``
    explains why, so that reading never fails. ``encode`` raises TypeError or
    ValueError for a value it won't store. Messages leave out the field name: Field
    adds it.
    """

    #: Kinds of struct value the codec works with: "int", "float" or "bytes".
    kinds = ("int",)

    def decode(self, raw, fmt):
        """Python value for a raw value."""
        return raw

    def encode(self, value, fmt):
        """Raw value for a Python value."""
        return value

    def problem(self, raw, fmt):
        """Why a raw value read from a device isn't understood, or None."""
        return None

    @property
    def choices(self):
        """Allowed Python values mapped to their raw values; None if not a fixed set."""
        return None

    def _args(self):
        return ""

    def __repr__(self):
        """Show the codec and its settings, e.g. ``Int(min=0, max=30)``."""
        return f"{type(self).__name__}({self._args()})"


class Int(Codec):
    """
    Integer, optionally limited to min..max (inclusive).

    The struct format's own range always applies, e.g. 0 to 255 for "B".
    """

    def __init__(self, min=None, max=None):
        """
        Make an integer codec.

        Parameters
        ----------
        min: int | None
            Smallest allowed value.
        max: int | None
            Largest allowed value.
        """
        if min is not None and max is not None and min > max:
            raise ValueError(f"min ({min}) is larger than max ({max})")
        self.min = min
        self.max = max

    def encode(self, value, fmt):
        """Check that value is an int in range."""
        if isinstance(value, bool) or not isinstance(value, numbers.Integral):
            raise TypeError(f"expected int, got {type(value).__name__}")
        value = int(value)
        if not _in_range(value, self.min, self.max):
            raise ValueError(
                f"{value} is out of range ({_range_text(self.min, self.max)})"
            )
        return value

    def problem(self, raw, fmt):
        """Flag a value outside min..max."""
        if not _in_range(raw, self.min, self.max):
            return f"{raw} is outside {_range_text(self.min, self.max)}"
        return None

    def _args(self):
        return _min_max_args(self)


class Float(Codec):
    """
    Finite float, optionally limited to min..max (inclusive).

    32-bit floats read as the shortest decimal that is stored the same way, e.g. 0.39
    instead of 0.3899999857, so assigning a value read back changes no bytes.
    """

    kinds = ("float",)

    def __init__(self, min=None, max=None):
        """
        Make a float codec.

        Parameters
        ----------
        min: float | None
            Smallest allowed value.
        max: float | None
            Largest allowed value.
        """
        if min is not None and max is not None and min > max:
            raise ValueError(f"min ({min}) is larger than max ({max})")
        self.min = min
        self.max = max

    def decode(self, raw, fmt):
        """Shortest decimal for 32-bit floats; other floats unchanged."""
        if fmt[-1] == "f":
            return _shortest_float32(raw)
        return raw

    def encode(self, value, fmt):
        """Check that value is a finite number in range."""
        if isinstance(value, bool) or not isinstance(value, numbers.Real):
            raise TypeError(f"expected a number, got {type(value).__name__}")
        value = float(value)
        if not math.isfinite(value):
            raise ValueError(f"{value} is not a finite number")
        if not _in_range(value, self.min, self.max):
            raise ValueError(
                f"{value} is out of range ({_range_text(self.min, self.max)})"
            )
        return value

    def problem(self, raw, fmt):
        """Flag NaN, infinity and values outside min..max."""
        if not math.isfinite(raw):
            return f"{raw} is not a finite number"
        if not _in_range(raw, self.min, self.max):
            return f"{raw} is outside {_range_text(self.min, self.max)}"
        return None

    def _args(self):
        return _min_max_args(self)


class Bool(Codec):
    """Boolean stored as 0 (False) or 1 (True). Assign True or False."""

    _raw_values = {False: 0, True: 1}

    def decode(self, raw, fmt):
        """True or False; any other raw value unchanged."""
        for value, code in self._raw_values.items():
            if raw == code:
                return value
        return raw

    def encode(self, value, fmt):
        """Accept only True or False: an int would be ambiguous for InvertedBool."""
        if not isinstance(value, bool):
            raise TypeError(f"expected bool, got {type(value).__name__}")
        return self._raw_values[value]

    def problem(self, raw, fmt):
        """Flag values other than 0 and 1."""
        if raw not in self._raw_values.values():
            return f"{raw} is not 0 or 1"
        return None

    @property
    def choices(self):
        """{False: raw, True: raw}."""
        return dict(self._raw_values)


class InvertedBool(Bool):
    """Boolean stored inverted: 0 is True, 1 is False (e.g. Power: 0=ON)."""

    _raw_values = {False: 1, True: 0}


class Enum(Codec):
    """
    One member of an IntEnum.

    Assign a member, its int value or its name (case ignored). A raw value with no
    member reads as a plain int.
    """

    def __init__(self, enum_cls):
        """
        Make an enum codec.

        Parameters
        ----------
        enum_cls: type[enum.IntEnum]
            The IntEnum whose members are the allowed values.
        """
        if not (isinstance(enum_cls, type) and issubclass(enum_cls, enum.IntEnum)):
            raise TypeError(f"Enum needs an IntEnum class, got {enum_cls!r}")
        self.enum_cls = enum_cls
        self._by_name = {
            name.lower(): member for name, member in enum_cls.__members__.items()
        }
        self._values = frozenset(int(member) for member in enum_cls)

    def decode(self, raw, fmt):
        """The member for raw; raw unchanged if no member has that value."""
        try:
            return self.enum_cls(raw)
        except ValueError:
            return raw

    def encode(self, value, fmt):
        """Accept a member, its value or its name."""
        cls = self.enum_cls
        if isinstance(value, cls):
            return int(value)
        if isinstance(value, (bool, enum.Enum)) or not isinstance(
            value, (numbers.Integral, str)
        ):
            raise TypeError(
                f"expected {cls.__name__}, int or str, got {type(value).__name__}"
            )
        if isinstance(value, str):
            member = self._by_name.get(value.lower())
            if member is None:
                raise ValueError(
                    f"{value!r} is not a valid {cls.__name__}; choose {self._choices_text()}"
                )
            return int(member)
        try:
            return int(cls(int(value)))
        except ValueError:
            raise ValueError(
                f"{value} is not a valid {cls.__name__}; choose {self._choices_text()}"
            ) from None

    def problem(self, raw, fmt):
        """Flag a value with no member."""
        if raw not in self._values:
            return f"{raw} is not a known {self.enum_cls.__name__}"
        return None

    @property
    def choices(self):
        """Member names mapped to their values, e.g. {"CPM": 0, "USV_H": 1}."""
        return {member.name: int(member) for member in self.enum_cls}

    def _choices_text(self):
        return ", ".join(f"{member.name} ({int(member)})" for member in self.enum_cls)

    def _args(self):
        return self.enum_cls.__name__


class Mapped(Codec):
    """
    Raw codes mapped to Python values, e.g. baud-rate codes to baud rates.

    Assign one of the mapped values. A code with no mapping reads as the raw code.
    """

    def __init__(self, mapping):
        """
        Make a mapping codec.

        Parameters
        ----------
        mapping: dict
            Raw code -> Python value. Values must be unique.
        """
        self.mapping = dict(mapping)
        self._reverse = {value: code for code, value in self.mapping.items()}
        if len(self._reverse) != len(self.mapping):
            raise ValueError("Mapped values must be unique")

    def decode(self, raw, fmt):
        """The mapped value; raw unchanged if the code isn't mapped."""
        return self.mapping.get(raw, raw)

    def encode(self, value, fmt):
        """Raw code for one of the mapped values."""
        allowed = ", ".join(str(value) for value in self._reverse)
        if isinstance(value, bool):
            raise TypeError(f"expected one of {allowed}, got bool")
        try:
            return self._reverse[value]
        except (KeyError, TypeError):
            raise ValueError(f"{value!r} is not one of {allowed}") from None

    def problem(self, raw, fmt):
        """Flag a code with no mapping."""
        if raw not in self.mapping:
            return f"{raw} is not a known code"
        return None

    @property
    def choices(self):
        """Mapped values mapped to their raw codes."""
        return dict(self._reverse)

    def _args(self):
        return repr(self.mapping)


class FixedStr(Codec):
    """
    Text in a fixed-size "Ns" field, padded at the end with ``pad`` bytes.

    Text that doesn't decode, or that has padding inside it, reads as the raw bytes.
    """

    kinds = ("bytes",)

    def __init__(self, encoding="ascii", pad=b"\x00"):
        """
        Make a fixed-size text codec.

        Parameters
        ----------
        encoding: str
            Text encoding.
        pad: bytes
            One byte that fills the field after the text.
        """
        if not isinstance(pad, bytes) or len(pad) != 1:
            raise ValueError(f"pad must be a single byte, got {pad!r}")
        self.encoding = encoding
        self.pad = pad

    def _text(self, raw):
        """Decoded text, or None if raw isn't valid text."""
        data = raw.rstrip(self.pad)
        if self.pad in data:
            return None
        try:
            return data.decode(self.encoding)
        except UnicodeDecodeError:
            return None

    def decode(self, raw, fmt):
        """The text; the raw bytes if they aren't valid text."""
        text = self._text(raw)
        return raw if text is None else text

    def encode(self, value, fmt):
        """Encoded text padded to the field size."""
        if not isinstance(value, str):
            raise TypeError(f"expected str, got {type(value).__name__}")
        try:
            data = value.encode(self.encoding)
        except UnicodeEncodeError:
            raise ValueError(
                f"{value!r} has characters that aren't {self.encoding}"
            ) from None
        size = struct.calcsize(fmt)
        if len(data) > size:
            raise ValueError(f"{value!r} is longer than {size} bytes")
        if self.pad in data:
            raise ValueError(f"{value!r} contains the padding byte {self.pad!r}")
        return data + self.pad * (size - len(data))

    def problem(self, raw, fmt):
        """Flag bytes that aren't valid text."""
        if self._text(raw) is None:
            return f"{raw!r} is not {self.encoding} text"
        return None

    def _args(self):
        return f"encoding={self.encoding!r}, pad={self.pad!r}"


_DEFAULT_CODECS = {"int": Int, "float": Float}


@dataclasses.dataclass(frozen=True)
class Field:
    """
    One value in the config bytes.

    Parameters
    ----------
    offset: int
        Position of the value's first byte.
    fmt: str
        struct format of exactly one value, e.g. "B", ">H", "<f" or "16s".
    codec: Codec | None
        Maps the raw value to a Python value. Default: Int() for integer formats,
        Float() for float formats.
    key: str | None
        Key in the legacy ``get_config()`` dict. Default: the field name.
    writable: bool
        Whether the value may be edited. Read-only by default.
    description: str
        Notes for people: meanings, units, caveats.
    name: str | None
        Filled in by ConfigSpec from the field's dict key; leave it out.
    """

    offset: int
    fmt: str
    codec: Optional[Codec] = None
    key: Optional[str] = None
    writable: bool = False
    description: str = ""
    name: Optional[str] = None

    def __post_init__(self):
        """Check the field and fill in the default codec."""
        if isinstance(self.offset, bool) or not isinstance(self.offset, int):
            raise TypeError(f"{self._label}: offset must be an int, got {self.offset!r}")
        if self.offset < 0:
            raise ValueError(f"{self._label}: offset must not be negative")
        try:
            values = struct.unpack(self.fmt, bytes(struct.calcsize(self.fmt)))
        except (struct.error, TypeError):
            raise ValueError(
                f"{self._label}: invalid struct format {self.fmt!r}"
            ) from None
        if len(values) != 1:
            raise ValueError(
                f"{self._label}: struct format {self.fmt!r} must hold exactly one value"
            )
        kind = _kind(self.fmt)
        if self.codec is None:
            default = _DEFAULT_CODECS.get(kind)
            if default is None:
                raise ValueError(
                    f"{self._label}: struct format {self.fmt!r} needs a codec"
                )
            object.__setattr__(self, "codec", default())
        elif not isinstance(self.codec, Codec):
            raise TypeError(f"{self._label}: codec must be a Codec, got {self.codec!r}")
        if kind not in self.codec.kinds:
            raise TypeError(
                f"{self._label}: {type(self.codec).__name__} can't be used with "
                f"struct format {self.fmt!r}"
            )
        if kind == "int":
            try:
                for raw in (self.codec.choices or {}).values():
                    self._check_fits(raw)
            except ValueError as exc:
                raise ValueError(f"{self._label}: codec value {exc}") from None

    @property
    def _label(self):
        return self.name or f"field at offset {self.offset!r}"

    @property
    def size(self):
        """Size in bytes."""
        return struct.calcsize(self.fmt)

    @property
    def end(self):
        """Offset just past the value's last byte."""
        return self.offset + self.size

    @property
    def choices(self):
        """Allowed Python values mapped to raw values; None if not a fixed set."""
        return self.codec.choices

    def _check_fits(self, raw):
        if _kind(self.fmt) == "int":
            low, high = _int_bounds(self.fmt)
            if not low <= raw <= high:
                raise ValueError(
                    f"{raw} is out of range for {self.fmt!r} ({low} to {high})"
                )

    def unpack(self, buf):
        """Raw struct value from the config bytes."""
        return struct.unpack_from(self.fmt, buf, self.offset)[0]

    def decode(self, buf):
        """Python value from the config bytes."""
        return self.codec.decode(self.unpack(buf), self.fmt)

    def encode(self, value):
        """
        Packed bytes for a Python value.

        Raises
        ------
        TypeError
            The value has the wrong type.
        ValueError
            The value isn't allowed or doesn't fit the struct format.
        """
        try:
            raw = self.codec.encode(value, self.fmt)
            self._check_fits(raw)
        except TypeError as exc:
            raise TypeError(f"{self._label}: {exc}") from None
        except ValueError as exc:
            raise ValueError(f"{self._label}: {exc}") from None
        try:
            packed = struct.pack(self.fmt, raw)
        except (struct.error, OverflowError):
            raise ValueError(
                f"{self._label}: {value!r} does not fit struct format {self.fmt!r}"
            ) from None
        return packed

    def problem(self, buf):
        """Why the value in the config bytes isn't understood, or None."""
        problem = self.codec.problem(self.unpack(buf), self.fmt)
        return None if problem is None else f"{self._label}: {problem}"


def _check_field_name(spec_name, name):
    if not isinstance(name, str) or not name.isidentifier() or keyword.iskeyword(name):
        raise ValueError(f"spec {spec_name!r}: {name!r} is not a valid field name")
    if name.startswith("_"):
        raise ValueError(
            f"spec {spec_name!r}: field names can't start with '_': {name!r}"
        )
    if name in RESERVED_NAMES:
        raise ValueError(
            f"spec {spec_name!r}: field name {name!r} clashes with a Config attribute"
        )


class ConfigSpec:
    """
    A named config layout: its size in bytes and its fields.

    Specs don't change once made; derive() makes a variant, e.g. for a firmware
    revision that moved, added or dropped a field.
    """

    def __init__(self, name, size, fields):
        """
        Make a spec.

        Parameters
        ----------
        name: str
            Name for messages, e.g. "RFC1801".
        size: int
            Config size in bytes, e.g. 256 or 512.
        fields: dict[str, Field]
            Field name -> Field. Names become Config attributes.

        Raises
        ------
        ValueError
            A field name is invalid or reserved, two fields overlap, a field ends past
            ``size``, or two fields share a legacy key.
        """
        if isinstance(size, bool) or not isinstance(size, int):
            raise TypeError(f"spec {name!r}: size must be an int, got {size!r}")
        if size <= 0:
            raise ValueError(f"spec {name!r}: size must be positive, got {size}")
        named = {}
        for field_name, field in fields.items():
            if not isinstance(field, Field):
                raise TypeError(
                    f"spec {name!r}: {field_name!r} must be a Field, got {field!r}"
                )
            _check_field_name(name, field_name)
            named[field_name] = dataclasses.replace(field, name=field_name)
        self._name = name
        self._size = size
        self._fields = MappingProxyType(named)
        self._check_layout()
        self._check_keys()

    @property
    def name(self):
        """Name for messages."""
        return self._name

    @property
    def size(self):
        """Config size in bytes."""
        return self._size

    @property
    def fields(self):
        """Read-only mapping of field name -> Field."""
        return self._fields

    def _check_layout(self):
        ordered = sorted(self._fields.values(), key=lambda field: field.offset)
        for field in ordered:
            if field.end > self._size:
                raise ValueError(
                    f"spec {self._name!r}: field {field.name!r} "
                    f"(bytes {field.offset}-{field.end - 1}) ends past the "
                    f"{self._size}-byte config"
                )
        for before, after in zip(ordered, ordered[1:]):
            if after.offset < before.end:
                raise ValueError(
                    f"spec {self._name!r}: fields {before.name!r} "
                    f"(bytes {before.offset}-{before.end - 1}) and {after.name!r} "
                    f"(bytes {after.offset}-{after.end - 1}) overlap"
                )

    def _check_keys(self):
        seen = {}
        for field in self._fields.values():
            key = field.key or field.name
            if key in seen:
                raise ValueError(
                    f"spec {self._name!r}: fields {seen[key]!r} and {field.name!r} "
                    f"share the legacy key {key!r}"
                )
            seen[key] = field.name

    def derive(self, name, change=None, remove=(), size=None):
        """
        Make a new spec based on this one.

        Parameters
        ----------
        name: str
            Name of the new spec.
        change: dict[str, Field] | None
            Fields to add or replace. A replaced field keeps its position.
        remove: str | iterable of str
            Names of fields to drop.
        size: int | None
            Config size of the new spec. Default: this spec's size.

        Returns
        -------
        ConfigSpec
        """
        change = dict(change or {})
        remove = (remove,) if isinstance(remove, str) else tuple(remove)
        unknown = sorted(set(remove) - set(self._fields))
        if unknown:
            raise ValueError(f"spec {self._name!r} has no fields {unknown} to remove")
        both = sorted(set(remove) & set(change))
        if both:
            raise ValueError(f"fields {both} are both changed and removed")
        fields = {
            field_name: field
            for field_name, field in self._fields.items()
            if field_name not in remove
        }
        fields.update(change)
        return ConfigSpec(name, self._size if size is None else size, fields)

    def check(self, raw):
        """
        Problems with config bytes under this spec.

        A wrong length, or values the spec doesn't understand: unknown enum values,
        numbers out of range, text that doesn't decode.

        Returns
        -------
        list[str]
            Empty if every field's value is understood.
        """
        if len(raw) != self._size:
            return [f"expected {self._size} bytes, got {len(raw)}"]
        problems = (field.problem(raw) for field in self._fields.values())
        return [problem for problem in problems if problem is not None]

    def __repr__(self):
        """Show the name, size and number of fields."""
        return (
            f"ConfigSpec({self._name!r}, size={self._size}, {len(self._fields)} fields)"
        )
