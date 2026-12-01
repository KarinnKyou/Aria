"""mDNS publishing: first registration, re-publish on address change (ADR 0042).

A missing dependency only logs; zeroconf is stubbed out everywhere, so nothing is
broadcast on the real network.
"""

import socket
import sys
import time
import types

import pytest

from src.backend import mdns


class FakeServiceInfo:
    def __init__(self, type_, name, addresses=None, port=0, properties=None, server=None):
        self.type = type_
        self.name = name
        self.addresses = list(addresses or [])
        self.port = port
        self.properties = properties
        self.server = server


class FakeZeroconf:
    instances: list["FakeZeroconf"] = []

    def __init__(self):
        self.registered = []
        self.updated = []
        self.closed = False
        FakeZeroconf.instances.append(self)

    def register_service(self, info):
        self.registered.append(info)

    def update_service(self, info):
        self.updated.append(info)

    def unregister_service(self, info):
        pass

    def close(self):
        self.closed = True


@pytest.fixture
def clean_env(monkeypatch):
    monkeypatch.delenv("ARIA_MDNS", raising=False)
    monkeypatch.delenv("ARIA_MDNS_REFRESH", raising=False)
    yield


@pytest.fixture
def fake_zeroconf(monkeypatch, clean_env):
    module = types.ModuleType("zeroconf")
    module.ServiceInfo = FakeServiceInfo
    module.Zeroconf = FakeZeroconf
    monkeypatch.setitem(sys.modules, "zeroconf", module)
    FakeZeroconf.instances.clear()
    yield FakeZeroconf
    FakeZeroconf.instances.clear()


def test_publishes_startup_address(fake_zeroconf, monkeypatch):
    monkeypatch.setattr(mdns, "lan_address", lambda: "198.51.100.22")
    publisher = mdns.Publisher()
    publisher.start(8420)
    try:
        assert publisher.address == "198.51.100.22"
        info = fake_zeroconf.instances[0].registered[0]
        assert info.port == 8420
        assert info.server == "aria.local."
        assert info.addresses == [socket.inet_aton("198.51.100.22")]
    finally:
        publisher.stop()
    assert fake_zeroconf.instances[0].closed is True


def test_republishes_when_address_changes(fake_zeroconf, monkeypatch):
    current = ["198.51.100.22"]
    monkeypatch.setattr(mdns, "lan_address", lambda: current[-1])
    monkeypatch.setenv("ARIA_MDNS_REFRESH", "0.05")
    publisher = mdns.Publisher()
    publisher.start(8420)
    try:
        zeroconf = fake_zeroconf.instances[0]
        assert publisher.address == "198.51.100.22"
        current.append("203.0.113.3")
        deadline = time.monotonic() + 3
        while not zeroconf.updated and time.monotonic() < deadline:
            time.sleep(0.02)
        assert zeroconf.updated, "地址变化后没有重发布"
        assert zeroconf.updated[0].addresses == [socket.inet_aton("203.0.113.3")]
        assert publisher.address == "203.0.113.3"
    finally:
        publisher.stop()


def test_missing_zeroconf_is_logged_not_raised(monkeypatch, clean_env):
    monkeypatch.setitem(sys.modules, "zeroconf", None)
    publisher = mdns.Publisher()
    publisher.start(8420)
    assert publisher.address is None
    publisher.stop()


def test_disabled_by_env(monkeypatch, clean_env):
    monkeypatch.setenv("ARIA_MDNS", "0")
    publisher = mdns.Publisher()
    publisher.start(8420)
    assert publisher.address is None


def test_no_address_is_not_fatal(monkeypatch, fake_zeroconf):
    monkeypatch.setattr(mdns, "lan_address", lambda: None)
    publisher = mdns.Publisher()
    publisher.start(8420)
    assert publisher.address is None
    publisher.stop()


def test_stop_without_start_is_safe():
    mdns.Publisher().stop()
