"""E2E: реальный сервер + панель мониторинга. Сеть нужна (скачивание jar)."""
from __future__ import annotations

import time

from nexus import monitor, servers


def e2e(core_name: str = "vanilla", version: str = "1.21.4") -> None:
    srv = {"id": f"e2e_{core_name}", "name": "E2E", "core": core_name, "version": version,
           "min_ram": 1024, "max_ram": 1024, "port": 25612}
    lines: list[str] = []
    deadline = time.time() + 240
    try:
        servers.remove(srv)
        t0 = time.time()
        servers.start(srv, lines.append)
        print(f"start -> {time.time() - t0:.0f}s, ran={servers.is_running(srv)}")

        while time.time() < deadline and not any("Done (" in l for l in lines):
            time.sleep(0.5)
        done = [l for l in lines if "Done (" in l]
        assert done, "сервер не дошёл до 'Done':\n" + "\n".join(lines[-25:])
        print("ready:", done[0][:80])

        pid = servers.pid(srv)
        assert pid, "pid не выставлен"
        first = monitor.stats([pid])
        print("monitor tick1:", monitor.describe(first))
        assert first["procs"] >= 1, first
        assert first["mb"] > 0, first

        # прогреваем дельту CPU на живом java-процессе
        time.sleep(2.0)
        second = monitor.stats([pid])
        print("monitor tick2:", monitor.describe(second))
        assert second["procs"] >= 1
        assert second["mb"] > 100, second

        servers.command(srv, "list")
        time.sleep(2)
        assert any("players online" in l.lower() or "There are" in l for l in lines), \
            "ответ на 'list' не пришёл"

        t1 = time.time()
        servers.stop(srv)
        while time.time() - t1 < 60 and servers.is_running(srv):
            time.sleep(0.5)
        print(f"stop -> {time.time() - t1:.0f}s, running={servers.is_running(srv)}")
        assert not servers.is_running(srv), "сервер не остановился"
        assert servers.pid(srv) is None
        assert monitor.stats([pid])["procs"] == 0, "монитор видит мёртвый процесс"
        print("e2e ok")
    finally:
        servers.remove(srv)


if __name__ == "__main__":
    e2e()