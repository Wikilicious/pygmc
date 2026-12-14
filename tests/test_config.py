import copy
import logging
import re

import pytest

from pygmc.config import (
    RFC1201,
    RFC1801,
    RULES,
    SPEC404,
    BatteryType,
    Bool,
    Config,
    ConfigError,
    ConfigSpec,
    DeviceIdentity,
    Enum,
    FastEstimateTime,
    Field,
    FixedStr,
    Float,
    Int,
    InvertedBool,
    LabeledIntEnum,
    Mapped,
    PowerSavingMode,
    Rule,
    SaveMode,
    ThresholdMode,
    get_config_spec,
    parse_version,
)
from pygmc.config.fields import RESERVED_NAMES
from pygmc.devices.auto_get_device import device_match_list
from pygmc.devices.device_rfc1201 import DeviceRFC1201
from pygmc.devices.device_rfc1801 import DeviceRFC1801
from pygmc.devices.device_spec404 import DeviceSpec404

from .data import (
    data_gmc300s,
    data_gmc320,
    data_gmc500_plus,
    data_gmc800,
    data_gmcse,
    non_happy_data,
)

CFG_500 = data_gmc500_plus.gets_cmd_response_map[b"<GETCFG>>"]
VER_500 = "GMC-500+Re 2.22"
CFG_800 = data_gmc800.cmd_response_map[b"<GETCFG>>"]
VER_800 = "GMC-800Re1.08"
VERIFIED_500 = [Rule("GMC-500+", RFC1801, exact={"2.22"}, verified=True)]


def cfg_500(**kwargs):
    return Config(CFG_500, VER_500, **kwargs)


def _recorded(name, responses, results, spec):
    return pytest.param(
        responses[b"<GETCFG>>"],
        results["get_version"],
        results["get_config"],
        spec,
        id=name,
    )


# Recorded device replies: (config bytes, version, legacy get_config() dict, spec)
RECORDED = [
    _recorded(
        "GMC-300S", data_gmc300s.cmd_response_map, data_gmc300s.device_result_map, RFC1201
    ),
    _recorded(
        "GMC-320", data_gmc320.cmd_response_map, data_gmc320.device_result_map, RFC1201
    ),
    _recorded(
        "GMC-SE", data_gmcse.cmd_response_map, data_gmcse.device_result_map, RFC1201
    ),
    _recorded(
        "GMC-500+",
        data_gmc500_plus.gets_cmd_response_map,
        data_gmc500_plus.gets_device_result_map,
        RFC1801,
    ),
    _recorded(
        "GMC-800", data_gmc800.cmd_response_map, data_gmc800.device_result_map, SPEC404
    ),
]


# Version parsing ######################################################################


@pytest.mark.parametrize(
    "version,model,revision,text",
    [
        ("GMC-300SRe 1.14", "GMC-300S", (1, 14), "GMC-300SRe 1.14"),
        ("GMC-SE Re 1.05", "GMC-SE", (1, 5), "GMC-SE Re 1.05"),
        ("GMC-800Re1.08", "GMC-800", (1, 8), "GMC-800Re1.08"),
        ("GMC-500+Re 2.22", "GMC-500+", (2, 22), "GMC-500+Re 2.22"),
        (b"GMC-320Re 4.26", "GMC-320", (4, 26), "GMC-320Re 4.26"),
        # leftover heartbeat bytes before the reply
        (
            non_happy_data.cmd_response_map_gmc_500_plus_heartbeat_on[b"<GETVER>>"],
            "GMC-500+",
            (2, 22),
            "GMC-500+Re 2.22",
        ),
        # one digit after the dot: 2.03 or 2.30?
        ("GMC-500+Re 2.3", "GMC-500+", None, "GMC-500+Re 2.3"),
        ("hello", None, None, "hello"),
    ],
)
def test_parse_version(version, model, revision, text):
    assert parse_version(version) == DeviceIdentity(model, revision, text)


# Recorded configs ######################################################################


@pytest.mark.parametrize("raw,version,legacy,spec", RECORDED)
def test_recorded_config_matches_legacy_parser(raw, version, legacy, spec):
    cfg = Config(raw, version)
    assert cfg.spec is spec
    assert cfg.to_dict(raw=True) == legacy
    assert cfg.check() == []
    assert bytes(cfg) == raw
    assert not cfg.modified


@pytest.mark.parametrize("raw,version,legacy,spec", RECORDED)
def test_assigning_values_read_back_changes_no_bytes(raw, version, legacy, spec):
    cfg = Config(raw, version)
    for name, field in spec.fields.items():
        if field.writable:
            setattr(cfg, name, getattr(cfg, name))
    assert bytes(cfg) == raw


def test_typed_values_gmc300s():
    cfg = Config(data_gmc300s.cmd_response_map[b"<GETCFG>>"], "GMC-300SRe 1.14")
    assert cfg.power_on is True
    assert cfg.alarm is True
    assert cfg.speaker is False
    assert cfg.save_data_type is SaveMode.EVERY_SECOND
    assert cfg.battery_type is BatteryType.RECHARGEABLE
    assert cfg.baudrate == 57600
    assert cfg.threshold_mode is ThresholdMode.CPM
    assert cfg.calibration_usv_1 == 100.0


def test_typed_values_gmc500_plus():
    cfg = cfg_500()
    assert cfg.baudrate == 115200
    assert cfg.save_data_type is SaveMode.EVERY_MINUTE
    assert cfg.calibration_usv_0 == 0.65


def test_typed_values_gmc800():
    cfg = Config(CFG_800, VER_800)
    assert cfg.power_on is True
    assert cfg.dark_mode is True
    assert cfg.power_saving_mode is PowerSavingMode.TURN_OFF
    assert cfg.fast_estimate_time is FastEstimateTime.DYNAMIC
    assert cfg.lcd_backlight_level == 10
    assert cfg.calibration_cpm_6 == 307600


def test_float32_reads_as_shortest_decimal():
    cfg = Config(data_gmc320.cmd_response_map[b"<GETCFG>>"], "GMC-320Re 4.26")
    assert cfg.calibration_usv_0 == 0.39
    assert cfg.to_dict(raw=True)["Calibration_uSv_0"] == 0.38999998569488525


def test_to_dict_uses_field_names_and_python_values():
    values = cfg_500().to_dict()
    assert values["threshold_mode"] is ThresholdMode.CPM
    assert values["speaker"] is False
    assert list(values) == list(RFC1801.fields)


# Editing ###############################################################################


def test_edit_and_changes():
    cfg = cfg_500()
    cfg.speaker = True
    cfg.threshold_mode = "usv_h"
    cfg.calibration_usv_0 = 0.0065
    assert cfg.modified
    assert cfg.changes() == {
        "speaker": (False, True),
        "calibration_usv_0": (0.65, 0.0065),
        "threshold_mode": (ThresholdMode.CPM, ThresholdMode.USV_H),
    }
    assert cfg.calibration_usv_0 == 0.0065
    changed = {i for i, (old, new) in enumerate(zip(CFG_500, bytes(cfg))) if old != new}
    assert changed <= {2, 10, 11, 12, 13, 64}
    assert cfg.original == CFG_500


@pytest.mark.parametrize(
    "value,expected",
    [
        (ThresholdMode.MR_H, ThresholdMode.MR_H),
        (2, ThresholdMode.MR_H),
        ("Mr_H", ThresholdMode.MR_H),
        ("cpm", ThresholdMode.CPM),
    ],
)
def test_enum_accepts_member_value_or_name(value, expected):
    cfg = cfg_500()
    cfg.threshold_mode = value
    assert cfg.threshold_mode is expected


@pytest.mark.parametrize(
    "name,value,error,message",
    [
        (
            "threshold_mode",
            3,
            ValueError,
            "threshold_mode: 3 is not a valid ThresholdMode; "
            "choose CPM (0), USV_H (1), MR_H (2)",
        ),
        (
            "threshold_mode",
            True,
            TypeError,
            "threshold_mode: expected ThresholdMode, int or str, got bool",
        ),
        ("threshold_mode", "sv", ValueError, "'sv' is not a valid ThresholdMode"),
        ("threshold_mode", SaveMode.OFF, TypeError, "got SaveMode"),
        ("threshold_mode", 1.0, TypeError, "got float"),
        (
            "threshold_cpm",
            65536,
            ValueError,
            "threshold_cpm: 65536 is out of range for '>H' (0 to 65535)",
        ),
        ("threshold_cpm", -1, ValueError, "out of range for '>H'"),
        ("threshold_cpm", 1.0, TypeError, "threshold_cpm: expected int, got float"),
        ("threshold_cpm", True, TypeError, "expected int, got bool"),
        ("calibration_usv_0", float("nan"), ValueError, "nan is not a finite number"),
        ("calibration_usv_0", -0.5, ValueError, "-0.5 is out of range (at least 0)"),
        ("calibration_usv_0", 1e39, ValueError, "does not fit struct format '>f'"),
        ("calibration_usv_0", "0.5", TypeError, "expected a number, got str"),
        ("speaker", 1, TypeError, "speaker: expected bool, got int"),
    ],
)
def test_invalid_values_are_refused_and_change_nothing(name, value, error, message):
    cfg = cfg_500()
    with pytest.raises(error, match=re.escape(message)):
        setattr(cfg, name, value)
    assert not cfg.modified


def test_read_only_and_unknown_fields():
    cfg = cfg_500()
    with pytest.raises(AttributeError, match="field 'baudrate' is read-only"):
        cfg.baudrate = 9600
    with pytest.raises(AttributeError, match="config 'RFC1801' has no field 'speakr'"):
        cfg.speakr = False
    with pytest.raises(AttributeError, match="has no field 'spec'"):
        cfg.spec = RFC1201
    with pytest.raises(AttributeError, match="can't delete"):
        del cfg.speaker
    assert not cfg.modified
    assert cfg.spec is RFC1801


def test_fields_missing_on_a_device():
    cfg = Config(CFG_800, VER_800)
    with pytest.raises(
        AttributeError, match="config 'Spec404' has no field 'threshold_mode'"
    ):
        _ = cfg.threshold_mode
    assert "threshold_mode" not in cfg
    assert "alarm_cpm" in cfg
    assert "alarm_cpm" in dir(cfg)
    assert "changes" in dir(cfg)


def test_field_metadata():
    cfg = cfg_500()
    field = cfg.field("threshold_mode")
    assert field.offset == 64
    assert field.key == "ThresholdMode"
    assert field.writable
    assert field.choices == {"CPM": 0, "USV_H": 1, "MR_H": 2}
    assert cfg.field("baudrate").choices[57600] == 9
    with pytest.raises(KeyError, match="no field 'nope'"):
        cfg.field("nope")


def test_unknown_value_reads_as_int_and_blocks_writes(caplog):
    raw = bytearray(CFG_500)
    raw[64] = 3
    with caplog.at_level(logging.WARNING, logger="pygmc.config"):
        cfg = Config(raw, VER_500, rules=VERIFIED_500)
    assert "threshold_mode: 3 is not a known ThresholdMode" in caplog.text
    assert cfg.threshold_mode == 3
    assert type(cfg.threshold_mode) is int
    assert cfg.check() == ["threshold_mode: 3 is not a known ThresholdMode"]
    with pytest.raises(ConfigError, match="threshold_mode: 3 is not a known"):
        cfg.ensure_writable(VER_500)
    cfg.ensure_writable(VER_500, force=True)
    cfg.threshold_mode = ThresholdMode.CPM
    cfg.ensure_writable(VER_500)


def test_copy_is_independent():
    cfg = cfg_500()
    for other in (cfg.copy(), copy.copy(cfg), copy.deepcopy(cfg)):
        assert other == cfg
        other.speaker = True
        assert other != cfg
        assert cfg.speaker is False
        assert other.original == cfg.original


def test_changes_against_other_config_or_bytes():
    cfg = cfg_500()
    edited = cfg.copy()
    edited.alarm = True
    assert edited.changes(cfg) == {"alarm": (False, True)}
    assert cfg.changes(bytes(edited)) == {"alarm": (True, False)}
    with pytest.raises(ValueError, match="can't compare"):
        cfg.changes(Config(CFG_800, VER_800))
    with pytest.raises(ValueError, match="expected 512 bytes"):
        cfg.changes(b"\x00")


def test_repr():
    cfg = cfg_500()
    assert repr(cfg) == "<Config 'RFC1801' version='GMC-500+Re 2.22' changed: none>"
    cfg.speaker = True
    assert repr(cfg).endswith("changed: speaker>")


# Construction ##########################################################################


def test_from_device():
    class Device:
        def __init__(self, cfg):
            self.cfg = cfg

        def get_version(self):
            return VER_500

        def get_config(self):
            return self.cfg

    assert Config.from_device(Device(CFG_500)).spec is RFC1801
    legacy_dict = data_gmc500_plus.gets_device_result_map["get_config"]
    with pytest.raises(TypeError, match="raw config bytes.*got dict"):
        Config.from_device(Device(legacy_dict))


def test_wrong_length_is_refused():
    # heartbeat data mixed into the reply: 516 bytes
    raw = non_happy_data.cmd_response_map_gmc_500_plus_heartbeat_on[b"<GETCFG>>"]
    with pytest.raises(ConfigError, match="expects 512 bytes, got 516"):
        Config(raw, VER_500)


def test_needs_version_or_spec():
    with pytest.raises(TypeError, match="version string or a spec"):
        Config(CFG_500)
    with pytest.raises(TypeError, match="must be a ConfigSpec"):
        Config(CFG_500, spec="RFC1801")


def test_explicit_spec():
    cfg = Config(CFG_500, VER_500, spec=RFC1801)
    assert cfg.rule is None
    assert not cfg.verified
    assert cfg.identity == parse_version(VER_500)
    assert Config(CFG_500, spec=RFC1801).version is None


# Writing ###############################################################################


def test_unverified_spec_refuses_writes_unless_forced(caplog):
    cfg = cfg_500()
    assert not cfg.verified
    with pytest.raises(
        ConfigError, match="'RFC1801' is not verified for 'GMC-500\\+Re 2.22'"
    ):
        cfg.ensure_writable(VER_500)
    assert cfg.write_problems(VER_500, force=True) == []
    with caplog.at_level(logging.WARNING, logger="pygmc.config"):
        cfg.ensure_writable(VER_500, force=True)
    assert "Forcing a config write" in caplog.text


def test_verified_spec_allows_writes():
    cfg = cfg_500(rules=VERIFIED_500)
    assert cfg.verified
    assert cfg.rule is VERIFIED_500[0]
    assert cfg.write_problems(VER_500) == []
    cfg.ensure_writable(VER_500)


@pytest.mark.parametrize(
    "device_version", ["GMC-500+Re 2.23", "GMC-600+Re 2.22", "GMC-300SRe 1.14", "junk"]
)
def test_config_from_another_device_is_refused_even_forced(device_version):
    cfg = cfg_500(rules=VERIFIED_500)
    with pytest.raises(ConfigError, match="but the device reports"):
        cfg.ensure_writable(device_version, force=True)


def test_config_without_version_is_refused_even_forced():
    cfg = Config(CFG_500, spec=RFC1801)
    with pytest.raises(ConfigError, match="no recognised device version"):
        cfg.ensure_writable(VER_500, force=True)


def test_explicit_spec_needs_force():
    cfg = Config(CFG_500, VER_500, spec=RFC1801)
    assert cfg.write_problems(VER_500) != []
    assert cfg.write_problems(VER_500, force=True) == []


# Codecs ################################################################################


class Color(LabeledIntEnum):
    RED = 1, "Red"
    BLUE = 2


DEMO = ConfigSpec(
    "demo",
    20,
    {
        "count": Field(0, ">H", Int(0, 1000), writable=True),
        "color": Field(2, "B", Enum(Color), writable=True),
        "baud": Field(3, "B", Mapped({0: 115200, 9: 57600}), writable=True),
        "on": Field(4, "B", Bool(), writable=True),
        "power_on": Field(5, "B", InvertedBool(), writable=True),
        "ratio": Field(6, "<f", Float(min=0, max=10), writable=True),
        "label": Field(10, "6s", FixedStr(), writable=True),
        "tag": Field(16, "4s", FixedStr(pad=b"\xff"), writable=True),
    },
)
DEMO_RAW = (
    b"\x00\x05\x01\x09\x01\x00" + bytes.fromhex("14aec73e") + b"abc\x00\x00\x00ab\xff\xff"
)


def demo(raw=DEMO_RAW):
    return Config(raw, spec=DEMO)


def test_demo_decodes():
    cfg = demo()
    assert cfg.to_dict() == {
        "count": 5,
        "color": Color.RED,
        "baud": 57600,
        "on": True,
        "power_on": True,
        "ratio": 0.39,
        "label": "abc",
        "tag": "ab",
    }
    assert cfg.check() == []


def test_labels():
    assert Color.RED.label == "Red"
    assert Color.BLUE.label == "BLUE"
    assert ThresholdMode.USV_H.label == "µSv/h"
    assert ThresholdMode(1) is ThresholdMode.USV_H


def test_demo_encodes():
    cfg = demo()
    cfg.count = 1000
    cfg.color = "blue"
    cfg.baud = 115200
    cfg.on = False
    cfg.power_on = False
    cfg.ratio = 10
    cfg.label = "hello"
    cfg.tag = "abcd"
    raw = bytes(cfg)
    assert raw[0:6] == b"\x03\xe8\x02\x00\x00\x01"
    assert raw[10:20] == b"hello\x00abcd"
    assert cfg.ratio == 10.0


@pytest.mark.parametrize(
    "name,value,error,message",
    [
        ("count", 1001, ValueError, "count: 1001 is out of range (0 to 1000)"),
        ("baud", 9600, ValueError, "baud: 9600 is not one of 115200, 57600"),
        ("baud", True, TypeError, "got bool"),
        ("ratio", 10.5, ValueError, "out of range (0 to 10)"),
        ("label", "toolong", ValueError, "is longer than 6 bytes"),
        ("label", "héllo", ValueError, "has characters that aren't ascii"),
        ("label", "a\x00b", ValueError, "contains the padding byte"),
        ("label", 5, TypeError, "expected str, got int"),
        ("power_on", 0, TypeError, "expected bool, got int"),
    ],
)
def test_demo_refuses(name, value, error, message):
    cfg = demo()
    with pytest.raises(error, match=re.escape(message)):
        setattr(cfg, name, value)
    assert not cfg.modified


def test_demo_problems():
    raw = bytearray(DEMO_RAW)
    raw[0:2] = b"\x07\xd0"  # count 2000
    raw[2] = 7  # no Color 7
    raw[3] = 4  # no baud code 4
    raw[4] = 2  # not a bool
    raw[6:10] = bytes.fromhex("0000c07f")  # NaN
    raw[10:16] = b"a\x00b\x00\x00\x00"  # padding inside the text
    raw[16:20] = b"\x80\xff\xff\xff"  # not ascii
    cfg = demo(bytes(raw))
    assert cfg.check() == [
        "count: 2000 is outside 0 to 1000",
        "color: 7 is not a known Color",
        "baud: 4 is not a known code",
        "on: 2 is not 0 or 1",
        "ratio: nan is not a finite number",
        "label: b'a\\x00b\\x00\\x00\\x00' is not ascii text",
        "tag: b'\\x80\\xff\\xff\\xff' is not ascii text",
    ]
    assert cfg.color == 7
    assert cfg.baud == 4
    assert cfg.on == 2
    assert cfg.label == b"a\x00b\x00\x00\x00"


# Specs #################################################################################


def test_overlapping_fields_are_refused():
    with pytest.raises(
        ValueError, match="'a' \\(bytes 0-1\\) and 'b' \\(bytes 1-1\\) overlap"
    ):
        ConfigSpec("bad", 8, {"a": Field(0, ">H"), "b": Field(1, "B")})


def test_field_past_the_end_is_refused():
    with pytest.raises(ValueError, match="ends past the 2-byte config"):
        ConfigSpec("bad", 2, {"a": Field(1, ">H")})


@pytest.mark.parametrize("name", ["copy", "spec", "_hidden", "not valid", "class"])
def test_bad_field_names_are_refused(name):
    with pytest.raises(ValueError, match="field name"):
        ConfigSpec("bad", 4, {name: Field(0, "B")})


def test_shared_legacy_key_is_refused():
    with pytest.raises(ValueError, match="share the legacy key 'X'"):
        ConfigSpec("bad", 4, {"a": Field(0, "B", key="X"), "b": Field(1, "B", key="X")})


def test_reserved_names_cover_config_attributes():
    public = {name for name in dir(Config) if not name.startswith("_")}
    assert public <= RESERVED_NAMES


@pytest.mark.parametrize(
    "make,error,message",
    [
        (lambda: Field(0, "B", Float()), TypeError, "Float can't be used"),
        (lambda: Field(0, "<f", Bool()), TypeError, "Bool can't be used"),
        (lambda: Field(0, "4s"), ValueError, "needs a codec"),
        (lambda: Field(0, "2B"), ValueError, "exactly one value"),
        (lambda: Field(0, "Z"), ValueError, "invalid struct format"),
        (lambda: Field(-1, "B"), ValueError, "must not be negative"),
        (lambda: Field(0, "B", Mapped({300: 1})), ValueError, "300 is out of range"),
        (lambda: Field(0, "B", codec="Int"), TypeError, "must be a Codec"),
        (lambda: Enum(dict), TypeError, "needs an IntEnum"),
        (lambda: Mapped({0: 1, 1: 1}), ValueError, "must be unique"),
        (lambda: Int(5, 1), ValueError, "larger than max"),
    ],
)
def test_field_checks(make, error, message):
    with pytest.raises(error, match=message):
        make()


def test_derive():
    base = ConfigSpec(
        "base", 8, {"a": Field(0, "B"), "b": Field(1, "B"), "c": Field(2, "B")}
    )
    new = base.derive("new", change={"b": Field(4, ">H"), "d": Field(6, "B")}, remove="c")
    assert list(new.fields) == ["a", "b", "d"]
    assert new.fields["b"].offset == 4
    assert new.fields["b"].name == "b"
    assert new.size == 8
    assert list(base.fields) == ["a", "b", "c"]
    assert base.fields["b"].offset == 1
    assert base.derive("bigger", size=16).size == 16
    with pytest.raises(ValueError, match="no fields \\['x'\\] to remove"):
        base.derive("bad", remove={"x"})
    with pytest.raises(ValueError, match="both changed and removed"):
        base.derive("bad", change={"a": Field(0, "B")}, remove={"a"})


def test_spec_check_wrong_length():
    assert RFC1801.check(b"\x00" * 10) == ["expected 512 bytes, got 10"]


# Rules #################################################################################

SPEC_A = RFC1801.derive("A")
SPEC_B = RFC1801.derive("B")
SPEC_C = RFC1801.derive("C")
DEMO_RULES = [
    Rule("GMC-500+", SPEC_A, exact={"2.22", (2, 23)}),
    Rule("GMC-500+", SPEC_B, since="2.40", until="2.60"),
    Rule(
        "GMC-500+",
        SPEC_C,
        when=lambda identity: identity.revision is not None and identity.revision[0] == 3,
    ),
    Rule({"GMC-500+", "GMC-600+"}, RFC1801),
]


@pytest.mark.parametrize(
    "version,expected",
    [
        ("GMC-500+Re 2.22", "A"),
        ("GMC-500+Re 2.23", "A"),
        ("GMC-500+Re 2.24", "RFC1801"),
        ("GMC-500+Re 2.39", "RFC1801"),
        ("GMC-500+Re 2.40", "B"),  # since: included
        ("GMC-500+Re 2.59", "B"),
        ("GMC-500+Re 2.60", "RFC1801"),  # until: not included
        ("GMC-500+Re 3.01", "C"),
        ("GMC-500+Re 2.3", "RFC1801"),  # unknown revision: only revision-free rules
        ("GMC-600+Re 2.22", "RFC1801"),  # rules are per model
    ],
)
def test_rule_matching(version, expected):
    assert get_config_spec(version, rules=DEMO_RULES).spec.name == expected


def test_first_matching_rule_wins():
    rules = [Rule("GMC-500+", SPEC_A), Rule("GMC-500+", SPEC_B)]
    assert get_config_spec(VER_500, rules=rules).spec is SPEC_A


def test_rule_names():
    assert DEMO_RULES[1].name == "GMC-500+ (>=2.40, <2.60) -> B"
    assert DEMO_RULES[3].name == "GMC-500+, GMC-600+ (any revision) -> RFC1801"
    assert (
        repr(DEMO_RULES[0])
        == "Rule('GMC-500+ (revision 2.22/2.23) -> A', verified=False)"
    )


@pytest.mark.parametrize(
    "kwargs,error,message",
    [
        ({"since": "2.60", "until": "2.40"}, ValueError, "must be before"),
        ({"exact": {"2.4"}}, ValueError, "two digits after the dot"),
        ({"since": (2,)}, TypeError, "expected a revision"),
        ({"since": (2, 100)}, ValueError, "not a valid revision"),
        ({"when": "yes"}, TypeError, "must be callable"),
    ],
)
def test_rule_checks(kwargs, error, message):
    with pytest.raises(error, match=message):
        Rule("GMC-500+", SPEC_A, **kwargs)


def test_rule_needs_models_and_spec():
    with pytest.raises(ValueError, match="at least one model"):
        Rule([], SPEC_A)
    with pytest.raises(TypeError, match="must be a ConfigSpec"):
        Rule("GMC-500+", "RFC1801")
    assert Rule("GMC-500+", SPEC_A).models == frozenset({"GMC-500+"})


def test_no_matching_rule():
    with pytest.raises(ConfigError, match="No config spec matches 'GMC-900Re 1.00'"):
        get_config_spec("GMC-900Re 1.00")
    with pytest.raises(ConfigError, match="open an issue"):
        get_config_spec("hello")


def test_default_spec_when_no_rule_matches(caplog):
    with caplog.at_level(logging.WARNING, logger="pygmc.config"):
        resolved = get_config_spec("GMC-900Re 1.00", default=RFC1801)
    assert resolved.spec is RFC1801
    assert resolved.rule is None
    assert not resolved.verified
    assert "writing disabled" in caplog.text


# RULES sanity ##########################################################################


def _accepts(rule, revision):
    """Whether a rule's exact/since/until accept a revision (ignores models, when)."""
    return (
        (rule.exact is None or revision in rule.exact)
        and (rule.since is None or revision >= rule.since)
        and (rule.until is None or revision < rule.until)
    )


def _covers(outer, inner):
    """Whether every revision inner accepts, outer accepts too."""
    if not outer.has_revision_condition:
        return True
    if inner.exact is not None:
        return all(_accepts(outer, revision) for revision in inner.exact)
    if outer.exact is not None:
        return False
    low_ok = outer.since is None or (
        inner.since is not None and inner.since >= outer.since
    )
    high_ok = outer.until is None or (
        inner.until is not None and inner.until <= outer.until
    )
    return low_ok and high_ok


def _shadowed(rules):
    """(earlier, later) pairs where the earlier rule always matches first."""
    return [
        (earlier, later)
        for i, later in enumerate(rules)
        for earlier in rules[:i]
        if earlier.when is None
        and later.models <= earlier.models
        and _covers(earlier, later)
    ]


def _overlap(a, b):
    """Whether some revision is accepted by both rules."""
    if a.exact is not None:
        return any(_accepts(b, revision) for revision in a.exact if _accepts(a, revision))
    if b.exact is not None:
        return _overlap(b, a)
    low = max((rule.since for rule in (a, b) if rule.since is not None), default=None)
    high = min((rule.until for rule in (a, b) if rule.until is not None), default=None)
    return low is None or high is None or low < high


def test_every_rule_can_match():
    assert _shadowed(RULES) == []
    assert _shadowed(DEMO_RULES) == []


def test_shadowed_rule_is_detected():
    family = Rule("GMC-500+", RFC1801)
    narrow = Rule("GMC-500+", SPEC_A, since="2.40", until="2.50")
    wide = Rule("GMC-500+", SPEC_B, since="2.30")
    assert _shadowed([family, narrow]) == [(family, narrow)]
    assert _shadowed([wide, narrow]) == [(wide, narrow)]
    assert _shadowed([narrow, wide, family]) == []


def test_verified_rules_do_not_overlap():
    verified = [rule for rule in RULES if rule.verified and rule.when is None]
    for i, a in enumerate(verified):
        for b in verified[i + 1 :]:
            assert not (a.models & b.models and _overlap(a, b)), (a, b)


def test_overlap_helper():
    def rule(**kwargs):
        return Rule("GMC-500+", SPEC_A, **kwargs)

    assert _overlap(rule(since="2.40", until="2.60"), rule(since="2.50"))
    assert not _overlap(rule(since="2.40", until="2.60"), rule(since="2.60"))
    assert _overlap(rule(exact={"2.45"}), rule(since="2.40", until="2.60"))
    assert not _overlap(rule(exact={"2.22"}), rule(exact={"2.23"}))
    assert _overlap(rule(), rule(exact={"2.22"}))


PROTOCOL_SPECS = {DeviceRFC1201: RFC1201, DeviceRFC1801: RFC1801, DeviceSpec404: SPEC404}


@pytest.mark.parametrize(
    "entry", device_match_list, ids=lambda entry: entry["match_regex"]
)
def test_every_known_device_has_a_config_spec(entry):
    model = entry["match_regex"].replace("\\", "")
    resolved = get_config_spec(f"{model}Re 1.00")
    assert resolved.identity.model == model
    assert resolved.spec is PROTOCOL_SPECS[entry["protocol_class"]]
    assert not resolved.verified
