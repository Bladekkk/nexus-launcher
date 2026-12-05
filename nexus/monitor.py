"""Снимок потребления процесса (и его дочерних) — CPU и RAM."""
from __future__ import annotations

import psutil

# psutil.cpu_percent считает дельту между вызовами на одном объекте Process,
# поэтому объекты надо держать живыми между тиками.
_cache: dict[int, psutil.Process] = {}
# Процессы, привязанные только что: их CPU-дельта ещё не набралась,
# первый замер дал бы мусор (сотни процентов на пустом окне).
_fresh: set[int] = set()
# Кеш списка дочерних pid: children(recursive=True) стоит ~4мс и звался каждый тик.
_kids: dict[int, list[int]] = {}
_child_tick = 0
# «Типичный» процент: psutil отдаёт сумму по потокам, а мониторы показывают
# долю от всей машины. База — физические ядра: mc ставит потоков по числу
# физических ядер, и на логических доля выглядела заниженной вдвое.
# ponytail: физические ядра — статичное допущение (SMT всегда включён у типовых ПК);
# если понадобится честный SMT — считать базу как cpu_count().
SYSTEM_CORES = psutil.cpu_count(logical=False) or psutil.cpu_count() or 1


def _track(pid: int) -> psutil.Process | None:
    p = _cache.get(pid)
    if p is None:
        try:
            p = _cache[pid] = psutil.Process(pid)
            p.cpu_percent(None)  # базовая точка
            _fresh.add(pid)
        except psutil.Error:
            return None
    return p


def stats(pids) -> dict:
    procs: dict[int, psutil.Process] = {}
    global _child_tick
    _child_tick += 1
    rescan = _child_tick % 5 == 1  # ponytail: children() ~4мс, дёргало UI; скан раз в 5 тиков
    for pid in pids:
        p = _track(pid) if pid else None
        if p is None:
            continue
        procs[p.pid] = p
        kids = _kids.get(pid)
        if kids is None or rescan:
            try:
                kids = _kids[pid] = [c.pid for c in p.children(recursive=True)]
            except psutil.Error:
                kids = []
        for kpid in kids:
            cp = _track(kpid)
            if cp is not None:
                procs[cp.pid] = cp

    cpu_cores = mem_mb = 0.0
    alive = 0
    for pid, pr in procs.items():
        try:
            mem_mb += pr.memory_info().rss / (1024 * 1024)
            alive += 1
        except psutil.Error:
            _cache.pop(pid, None)
            _fresh.discard(pid)
            continue
        if pid in _fresh:
            _fresh.discard(pid)  # первый тик — только RAM
            continue
        try:
            cpu_cores += pr.cpu_percent(None) / 100.0
        except psutil.Error:
            _cache.pop(pid, None)
    return {"cpu": cpu_cores, "pct": min(100.0, cpu_cores / SYSTEM_CORES * 100.0),
            "mb": mem_mb, "procs": alive}


def system_ram_mb() -> float:
    return psutil.virtual_memory().total / (1024 * 1024)


def describe(s: dict) -> str:
    if not s["procs"]:
        return "процесс не запущен"
    return f"CPU {s['pct']:.0f}% · {s['mb']:.0f} МБ"
