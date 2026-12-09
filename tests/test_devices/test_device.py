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
