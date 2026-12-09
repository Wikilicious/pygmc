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


class HeartbeatOnConnection(MockConnection):
    """MockConnection of a GMC left with heartbeat ON. CPS bytes pile up in the buffer."""

    def __init__(self, cmd_response_map):
        super().__init__(cmd_response_map)
        self.heartbeat_on = True
        # CPS=5 the GMC wrote unasked... before any cmd
        self.buffer = b"\x00\x05"

    def write(self, cmd, log=True):
        super().write(cmd, log=log)
        if self.heartbeat_on:
            # Another CPS lands before the GMC gets to the cmd... HEARTBEAT0 too
            self.buffer += b"\x00\x05"
        if cmd == b"<HEARTBEAT0>>":
            self.heartbeat_on = False
        self.buffer += self._cmd_response_map.get(cmd, b"")

    def reset_buffers(self):
        self.buffer = b""

    def read_until(self, expected=b"", size=None):
        result, self.buffer = self.buffer[:size], self.buffer[size:]
        return result


@pytest.mark.parametrize(
    "device_class",
    [
        pygmc.GMC300,
        pygmc.GMC300S,
        pygmc.GMC300EPlus,
        pygmc.GMC320,
        pygmc.GMC320S,
        pygmc.GMC320Plus,
        pygmc.GMC320PlusV5,
        pygmc.GMC500,
        pygmc.GMC500Plus,
        pygmc.GMC600,
        pygmc.GMC600Plus,
        pygmc.GMC800,
        pygmc.GMCSE,
    ],
    ids=lambda device_class: device_class.__name__,
)
def test_init_issues_no_command(monkeypatch, device_class):
    """Test making a device doesn't write, wait or reset buffers."""
    events = []
    monkeypatch.setattr("pygmc.devices.device.time.sleep", events.append)
    device_class(port=None, connection=RecordingConnection(events))
    assert events == []


def test_heartbeat_off_waits_before_reset(monkeypatch):
    """Test GMC gets time to handle HEARTBEAT0 before anything else. #130 #131"""
    events = []
    # Record the wait instead of actually sleeping
    monkeypatch.setattr("pygmc.devices.device.time.sleep", events.append)
    gc = pygmc.GMC300S(port=None, connection=RecordingConnection(events))
    events.clear()
    gc.heartbeat_off()
    assert events == [b"<HEARTBEAT0>>", 0.5, "reset_buffers"]


def test_heartbeat_off_wait_sleep(monkeypatch):
    """Test faster responding devices can wait less after HEARTBEAT0."""
    events = []
    monkeypatch.setattr("pygmc.devices.device.time.sleep", events.append)
    gc = pygmc.GMC300S(port=None, connection=RecordingConnection(events))
    events.clear()
    gc.heartbeat_off(wait_sleep=0.1)
    assert events == [b"<HEARTBEAT0>>", 0.1, "reset_buffers"]


def test_heartbeat_off_fixes_replies():
    """Test replies read right again after heartbeat_off. See docs troubleshooting."""
    gc = pygmc.GMC300S(
        port=None, connection=HeartbeatOnConnection({b"<GETCPM>>": b"\x00\x17"})
    )
    # Heartbeat ON: the CPS gets read as the CPM... a nonsensical value
    assert gc.get_cpm() == 5
    gc.heartbeat_off()
    assert gc.get_cpm() == 23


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
