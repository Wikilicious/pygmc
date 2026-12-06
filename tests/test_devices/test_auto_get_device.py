import pytest

import pygmc

parametrize_data = [
    (x["version_example"], x["device_class"])
    for x in pygmc.devices.auto_get_device.device_match_list
    if x["version_example"]
]


@pytest.mark.parametrize("version_example,device_class", parametrize_data)
def test_matching_device_version_to_class(version_example, device_class):
    result_device_class = pygmc.devices.auto_get_device._get_matched_class_from_version(
        version_example
    )
    assert result_device_class == device_class


def test_bad_matching_device():
    # Welp... ambiguous version specs causes these bad matches
    # bugs become features... so add this test to raise attention if regex changes
    version_example = "GMC-6000"
    result_device_class = pygmc.devices.auto_get_device._get_matched_class_from_version(
        version_example
    )
    assert result_device_class == pygmc.devices.GMC600


def test_non_matching_device():
    # May change this to raise exception instead of returning None
    version_example = "GMC-420"
    result_device_class = pygmc.devices.auto_get_device._get_matched_class_from_version(
        version_example
    )
    assert result_device_class is None


@pytest.mark.parametrize("version_example,device_class", parametrize_data)
def test_get_device_class(version_example, device_class):
    result_device_class = pygmc.devices.auto_get_device.get_device_class(version_example)
    assert result_device_class == device_class


@pytest.mark.parametrize(
    "version,device_class",
    [
        # Model prefix only, no revision
        ("GMC-600+", pygmc.devices.GMC600Plus),
        ("GMC-320+V5", pygmc.devices.GMC320PlusV5),
        ("GMC-320+", pygmc.devices.GMC320Plus),
        ("GMC-800", pygmc.devices.GMC800),
        # Revision is ignored
        ("GMC-600+Re 9.99", pygmc.devices.GMC600Plus),
    ],
)
def test_get_device_class_ignores_revision(version, device_class):
    result_device_class = pygmc.devices.auto_get_device.get_device_class(version)
    assert result_device_class == device_class


def test_get_device_class_non_matching():
    result_device_class = pygmc.devices.auto_get_device.get_device_class("GMC-420")
    assert result_device_class is None


def test_get_device_class_importable_from_devices():
    from pygmc.devices import get_device_class

    assert get_device_class is pygmc.devices.auto_get_device.get_device_class


def test_get_device_class_importable_from_pygmc():
    from pygmc import get_device_class

    assert get_device_class is pygmc.devices.auto_get_device.get_device_class
