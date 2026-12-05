from __future__ import annotations

import shutil
import tempfile
from pathlib import Path


def test_offline_uuid() -> None:
    from nexus import core

    assert core._offline_uuid("Steve") == "5627dd98-e6be-3c21-b8a8-e92344183641"


def test_profile_dir_and_config_roundtrip() -> None:
    from nexus import core

    prof = {"id": "abc123", "name": "Test", "core": "fabric", "version": "1.21.4"}
    assert core.profile_dir(prof).name == "abc123"
    assert core.installed_version(prof) == "1.21.4"
    prof["version_id"] = "fabric-loader-0.16-1.21.4"
    assert core.installed_version(prof) == "fabric-loader-0.16-1.21.4"
    assert core.is_installed(prof) is False


def test_server_properties_roundtrip() -> None:
    from nexus import servers, paths

    tmp = Path(tempfile.mkdtemp()) / "srvprop"
    old = paths.SERVERS
    paths.SERVERS = tmp
    try:
        srv = {"id": "s1", "name": "T", "core": "vanilla", "version": "1.21.4", "port": 25565}
        servers.write_properties(srv, {"motd": "Hello", "online-mode": "false"})
        servers.write_properties(srv, {"motd": "World", "difficulty": "hard"})
        props = servers.read_properties(srv)
        assert props["motd"] == "World"
        assert props["online-mode"] == "false"
        assert props["difficulty"] == "hard"
        servers.write_properties(srv, {"server-port": "25566"})
        assert servers.read_properties(srv)["server-port"] == "25566"
    finally:
        paths.SERVERS = old
        shutil.rmtree(tmp, ignore_errors=True)


def test_log_writes_file() -> None:
    from nexus import core, paths

    tmp = Path(tempfile.mkdtemp())
    old = paths.LOGS
    paths.LOGS = tmp
    try:
        core.start_session_log()
        core.log("hello world", "test")
        files = list(tmp.glob("launcher-*.log"))
        assert files, "log file not created"
        assert "hello world" in files[0].read_text(encoding="utf-8")
    finally:
        paths.LOGS = old
        shutil.rmtree(tmp, ignore_errors=True)


def test_java_component() -> None:
    from nexus import core

    assert core._java_component("1.21.4") == "java-runtime-delta"
    assert core._java_component("1.20.1") == "java-runtime-gamma"
    assert core._java_component("1.17.1") == "java-runtime-beta"
    assert core._java_component("1.16.5") == "jre-legacy"
    assert core._java_component("1.8.9") == "jre-legacy"
    # схема версий сменилась: 26.3 — это не "1.26.3", а Java 25
    assert core._java_component("26.3") == "java-runtime-epsilon"
    assert core._version_number("26.3") == core._version_number("1.26.3")


def test_neoforge_prefix() -> None:
    from nexus import core

    # 26.3 -> сборки NeoForge "26.3.x", старое 1.21.1 -> "21.1.x"
    assert core._neoforge_prefix("26.3") == "26.3."
    assert core._neoforge_prefix("1.21.1") == "21.1."
    assert core._neoforge_prefix("1.20.6") == "20.6."


def test_ram_limit() -> None:
    from nexus import core

    total = core.total_ram_mb()
    assert total > 512, total
    assert core.ram_limit_mb() == max(1024, total - 1536)


def test_palette_fallback() -> None:
    from nexus import theme

    assert theme.palette("nope") == theme.SCHEMES["Horizon"]
    for name in theme.SCHEME_NAMES:
        assert theme.palette(name)["accent"].startswith("#")


def test_monitor_stats() -> None:
    import os
    import time

    from nexus import monitor

    pid = os.getpid()
    assert monitor.stats([pid])["procs"] == 1
    assert monitor.stats([None])["procs"] == 0
    assert monitor.stats([2 ** 30])["procs"] == 0

    monitor.stats([pid])  # прогрев: первый тик всегда 0
    deadline = time.time() + 1.5
    while time.time() < deadline:
        pass
    s = monitor.stats([pid])
    assert s["cpu"] > 0.5
    # «типичный» процент — доля всей машины, а не сумма по потокам
    assert 0 < s["pct"] <= 110, s
    assert abs(s["pct"] - s["cpu"] * 100 / monitor.SYSTEM_CORES) < 1e-6
    assert monitor.system_ram_mb() > 1024
    assert monitor.describe({"procs": 0}) == "процесс не запущен"


def test_server_query_slp() -> None:
    import json
    import socket
    import threading

    from nexus import servers

    def varint(n: int) -> bytes:
        out = b""
        while True:
            b = n & 0x7F
            n >>= 7
            out += bytes([b | (0x80 if n else 0)])
            if not n:
                return out

    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]

    def serve() -> None:
        conn, _ = srv.accept()
        conn.recv(65536)
        body = json.dumps({"players": {"online": 3, "max": 20}}).encode()
        pkt = varint(0) + varint(len(body)) + body
        conn.sendall(varint(len(pkt)) + pkt)
        conn.close()

    threading.Thread(target=serve, daemon=True).start()
    assert servers.query({"port": port}) == {"online": 3, "max": 20}
    assert servers.query({"port": 1}) is None
    srv.close()

    assert servers._TPS_RE.search("TPS from last 1m, 5m, 15m: 20.0, 19.9, 19.8").group(1) == "20.0"
    assert servers._TPS_RE.search(
        "TPS from last 1m, 5m, 15m: *19.98, 20.0, 20.0").group(1) == "19.98"


def test_updater_compare() -> None:
    from nexus import updater

    assert updater._nums("v0.1.2") == (0, 1, 2)
    assert updater._nums("v0.1.10") > updater._nums("v0.1.9")
    assert updater.is_newer("v0.2.0", "v0.1.2")
    assert not updater.is_newer("v0.1.2", "v0.1.2")
    assert not updater.is_newer("v0.1.1", "v0.1.2")
    assert updater.APP_VERSION.startswith("v")


def test_tunnel_security_and_signaling() -> None:
    from launcher_tunnel import security, signaling

    security.set_key(security.generate_key())
    assert len(security.fingerprint()) == 16

    sample_sdp = "v=0\r\no=- 1 1 IN IP4 0.0.0.0\r\ns=-\r\n"
    invite = signaling.pack_invite("my-server", sample_sdp)
    out = signaling.unpack_invite(invite)
    assert out["role"] == "host"
    assert out["label"] == "my-server"
    assert out["sdp"] == sample_sdp
    assert len(invite) < 800  # сжатие: компактное приглашение

    response = signaling.pack_response(
        "friend",
        sample_sdp + "a=candidate:1 1 UDP 1 1.2.3.4 12345 typ host\r\n",
    )
    out2 = signaling.unpack_response(response)
    assert out2["role"] == "guest"
    assert out2["label"] == "friend"

    # changing key breaks verification
    security.set_key(security.generate_key())
    try:
        signaling.unpack_invite(invite)
    except ValueError:
        pass
    else:
        raise AssertionError("expected security error after key change")


def demo() -> str:
    """Headless self-check: build the main window, tear it down."""
    from nexus import ui

    app = ui.App()
    app.update_idletasks()
    for page in ("home", "profiles", "logs", "servers", "settings"):
        app.show(page)
        app.update_idletasks()
    app.destroy()
    return "ok"


def test_tunnel_webrtc_roundtrip() -> None:
    import time

    from launcher_tunnel.peer import Peer

    got = {"host": [], "guest": []}
    host = Peer(on_message=lambda d: got["host"].append(d))
    guest = Peer(on_message=lambda d: got["guest"].append(d))
    try:
        offer = host.create_offer()
        answer = guest.handle_invite(offer)
        host.handle_response(answer)
        assert host.connected and guest.connected
        host.send(b"ping")
        guest.send(b"pong")
        deadline = time.time() + 5
        while time.time() < deadline and (not got["host"] or not got["guest"]):
            time.sleep(0.05)
        assert got["guest"] == [b"ping"]
        assert got["host"] == [b"pong"]
    finally:
        host.close()
        guest.close()


if __name__ == "__main__":
    from nexus import paths

    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS {name}")
    try:
        print("demo:", demo())
    except Exception as exc:
        print(f"demo failed (expected on headless / display servers): {exc}")
    print("root:", paths.ROOT)