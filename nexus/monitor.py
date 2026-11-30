"""Снимок потребления процесса (и его дочерних) — CPU и RAM."""
from __future__ import annotations

import psutil

# psutil.cpu_percent считает дельту между вызовами на одном объекте Process,
# поэтому объекты надо держать живыми между тиками.
_cache: dict[int, psutil.Process] = {}
# Процессы, привязанные только что: их CPU-дельта ещё не набралась,
# первый замер дал бы мусор (сотни процентов на пустом окне).
_fresh: set[int] = set()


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
    for pid in pids:
        p = _track(pid) if pid else None
        if p is None:
            continue
        procs[p.pid] = p
        try:
            for child in p.children(recursive=True):
                cp = _track(child.pid)
                if cp is not None:
                    procs[cp.pid] = cp
        except psutil.Error:
            pass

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
    return {"cpu": cpu_cores, "mb": mem_mb, "procs": alive}


def describe(s: dict) -> str:
    if not s["procs"]:
        return "процесс не запущен"
    return f"CPU {s['cpu'] * 100:.0f}% · {s['cpu']:.2f} ядра · {s['mb']:.0f} МБ"