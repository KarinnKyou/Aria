"""Publish `aria.local` pointing at this machine's LAN address.

The ESP32 does not hardcode an IP: moving between networks (hotspot, home, office)
changes the address but not the name. mDNS is a discovery convenience, not a startup
requirement — a missing dependency, no resolvable address, or a failed registration only
logs, and the backend starts anyway (ADR 0042).

A laptop roams between the hotspot and home WiFi, so the default egress address changes
with it. Registering once at startup would leave `aria.local` on the stale address and
the ESP32 unable to connect. A background thread therefore watches the address and
re-publishes on change (`ARIA_MDNS_REFRESH` seconds, default 5, 0 disables).
"""

from __future__ import annotations

import logging
import os
import socket
import threading

log = logging.getLogger("uvicorn.error")

HOST_NAME = "aria.local."
SERVICE_TYPE = "_http._tcp.local."
SERVICE_NAME = f"Aria.{SERVICE_TYPE}"
DEFAULT_REFRESH_S = 5.0
ROUTE_PROBES = (("223.5.5.5", 80), ("8.8.8.8", 80))


def _usable(address: str) -> bool:
    return bool(address) and not address.startswith(("127.", "169.254."))


def lan_address() -> str | None:
    for target in ROUTE_PROBES:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.settimeout(0.5)
                probe.connect(target)
                candidate = probe.getsockname()[0]
        except OSError:
            continue
        if _usable(candidate):
            return candidate
    try:
        for candidate in socket.gethostbyname_ex(socket.gethostname())[2]:
            if _usable(candidate):
                return candidate
    except OSError:
        pass
    return None


def _refresh_seconds() -> float:
    raw = os.environ.get("ARIA_MDNS_REFRESH", "")
    try:
        seconds = float(raw) if raw.strip() else DEFAULT_REFRESH_S
    except ValueError:
        return DEFAULT_REFRESH_S
    return 0.0 if seconds <= 0 else seconds


class Publisher:
    """One publisher per process; calling start again is a no-op."""

    def __init__(self) -> None:
        self._zeroconf = None
        self._info = None
        self._address: str | None = None
        self._port = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def address(self) -> str | None:
        return self._address

    def _build(self, ServiceInfo, address: str, port: int):
        return ServiceInfo(
            SERVICE_TYPE,
            SERVICE_NAME,
            addresses=[socket.inet_aton(address)],
            port=port,
            properties={"path": "/"},
            server=HOST_NAME,
        )

    def start(self, port: int) -> None:
        if os.environ.get("ARIA_MDNS", "1") == "0":
            log.info("mDNS: ARIA_MDNS=0，不发布 %s", HOST_NAME.rstrip("."))
            return
        if self._zeroconf is not None:
            return
        try:
            from zeroconf import ServiceInfo, Zeroconf
        except Exception as exc:  # noqa: BLE001
            log.warning("mDNS: 未安装 zeroconf（%s），不发布 %s",
                        exc, HOST_NAME.rstrip("."))
            return

        address = lan_address()
        if address is None:
            log.warning("mDNS: 取不到本机局域网地址，不发布 %s", HOST_NAME.rstrip("."))
            return

        zeroconf = None
        try:
            info = self._build(ServiceInfo, address, port)
            zeroconf = Zeroconf()
            zeroconf.register_service(info)
        except Exception as exc:  # noqa: BLE001
            log.warning("mDNS: 发布 %s 失败：%s", HOST_NAME.rstrip("."), exc)
            if zeroconf is not None:
                try:
                    zeroconf.close()
                except Exception:  # noqa: BLE001
                    pass
            return

        self._zeroconf = zeroconf
        self._info = info
        self._address = address
        self._port = port
        log.info("mDNS: %s -> %s:%d", HOST_NAME.rstrip("."), address, port)

        seconds = _refresh_seconds()
        if seconds <= 0:
            log.info("mDNS: ARIA_MDNS_REFRESH=0，不做地址跟踪")
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._watch, args=(ServiceInfo, seconds),
            name="aria-mdns", daemon=True,
        )
        self._thread.start()

    def _watch(self, ServiceInfo, seconds: float) -> None:
        while not self._stop.wait(seconds):
            address = lan_address()
            if address is None or address == self._address or self._zeroconf is None:
                continue
            try:
                info = self._build(ServiceInfo, address, self._port)
                self._zeroconf.update_service(info)
            except Exception as exc:  # noqa: BLE001
                log.warning("mDNS: 地址变化后重发布失败（%s -> %s）：%s",
                            self._address, address, exc)
                continue
            log.info("mDNS: %s -> %s:%d（地址从 %s 变化后重发布）",
                     HOST_NAME.rstrip("."), address, self._port, self._address)
            self._info = info
            self._address = address

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        self._thread = None
        if thread is not None:
            thread.join(timeout=2.0)
        if self._zeroconf is None:
            return
        zeroconf, info = self._zeroconf, self._info
        self._zeroconf = self._info = self._address = None
        try:
            zeroconf.unregister_service(info)
        except Exception as exc:  # noqa: BLE001
            log.warning("mDNS: 注销 %s 失败：%s", HOST_NAME.rstrip("."), exc)
        try:
            zeroconf.close()
        except Exception as exc:  # noqa: BLE001
            log.warning("mDNS: 关闭 zeroconf 失败：%s", exc)


publisher = Publisher()
