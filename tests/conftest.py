"""Test fixtures. Every test runs with real sockets blocked, so tests make 0 network calls."""
import socket

import pytest


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*a, **k):
        raise AssertionError("real network call attempted in a test")
    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)


class FakeResp:
    def __init__(self, status=200, payload=None, headers=None):
        self.status_code = status
        self._payload = payload if payload is not None else {"features": []}
        self.headers = headers or {}

    def json(self):
        return self._payload


class FakeSession:
    """Plays back a list of responses or exceptions, records calls."""
    def __init__(self, script):
        self.script = list(script)
        self.gets = []
        self.posts = []

    def get(self, url, timeout=None):
        self.gets.append((url, timeout))
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def post(self, url, json=None, timeout=None):
        self.posts.append((url, json))
        return FakeResp(200)


def feature(eid, t_ms, upd_ms, mag, place="X", lon=1.0, lat=2.0, depth=3.0):
    return {"id": eid,
            "properties": {"time": t_ms, "updated": upd_ms, "mag": mag,
                           "place": place, "url": f"https://example.test/{eid}"},
            "geometry": {"coordinates": [lon, lat, depth]}}
