import pytest

import pygmc

from ..mocks import MockConnection


class RecordingConnection(MockConnection):
    """MockConnection that remembers the order of writes & buffer resets."""

    def __init__(self, events):
        super().__init__(cmd_response_map={})
        self.events = events

    def write(self, cmd, log=True):
        super().write(cmd, log=log)
        self.events.append(cmd)

    def reset_buffers(self):
        self.events.append("reset_buffers")


def test_heartbeat_off_waits_before_reset(monkeypatch):
    """Test GMC gets time to handle HEARTBEAT0 before anything else. #130 #131"""
    events = []
    # Record the wait instead of actually sleeping
    monkeypatch.setattr("pygmc.devices.device.time.sleep", events.append)
    pygmc.GMC300S(port=None, connection=RecordingConnection(events))
    assert events == [b"<HEARTBEAT0>>", 0.5, "reset_buffers"]


def test_heartbeat_off_wait_sleep(monkeypatch):
    """Test faster responding devices can wait less after HEARTBEAT0."""
    events = []
    monkeypatch.setattr("pygmc.devices.device.time.sleep", events.append)
    gc = pygmc.GMC300S(port=None, connection=RecordingConnection(events))
    events.clear()
    gc._heartbeat_off(wait_sleep=0.1)
    assert events == [b"<HEARTBEAT0>>", 0.1, "reset_buffers"]


@pytest.mark.parametrize(
    "device_class",
    # One per spec: RFC1201, RFC1801, Spec404
    [pygmc.GMC300S, pygmc.GMC500Plus, pygmc.GMC800],
    ids=lambda device_class: device_class.__name__,
)
@pytest.mark.parametrize(
    "method,args,expected_events",
    [
        ("send_key", (1,), [b"<KEY1>>", 0.5]),
        ("power_off", (), ["reset_buffers", b"<POWEROFF>>", 0.5]),
        ("power_on", (), ["reset_buffers", b"<POWERON>>", 0.5]),
        ("reboot", (), [b"<REBOOT>>", 0.5]),
    ],
)
def test_no_reply_cmd_waits_after(
    monkeypatch, device_class, method, args, expected_events
):
    """Test GMC gets time to handle a cmd with no reply before the next cmd."""
    events = []
    monkeypatch.setattr("pygmc.devices.device.time.sleep", events.append)
    gc = device_class(port=None, connection=RecordingConnection(events))
    events.clear()
    getattr(gc, method)(*args)
    assert events == expected_events
