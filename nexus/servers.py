from __future__ import annotations

import json
import shutil
import subprocess
import threading
import urllib.request
from pathlib import Path

from . import core, paths

CORES = ["vanilla", "paper", "fabric", "forge"]
_UA = "NexusLauncher/1.0"

_procs: dict[str, subprocess.Popen] = {}
_lock = threading.Lock()


def server_dir(server: dict) -> Path:
    return paths.SERVERS / server["id"]


def _get_json(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": _UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def _download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    core.log(f"скачивание {dest.name}...", "server")
    req = urllib.request.Request(url, headers={"User-Agent": _UA})
    try:
        with urllib.request.urlopen(req, timeout=120) as r, dest.open("wb") as f:
            shutil.copyfileobj(r, f)
    except Exception as exc:
        # ponytail: без VPN часть хостов (CDN Paper) отдаёт 403 — сообщаем понятно, не гадаем
        raise RuntimeError(f"не удалось скачать {dest.name}: {exc}") from exc


def paper_supports(version: str) -> bool:
    try:
        url = ("https://fill.papermc.io/v3/projects/paper/versions/"
               f"{version}/builds")
        return bool(_get_json(url))
    except Exception:
        return True


def prepare(server: dict) -> None:
    """Скачать/установить сервер и принять eula. launch-аргументы кешируются в server['launch']."""
    d = server_dir(server)
    d.mkdir(parents=True, exist_ok=True)
    (d / "eula.txt").write_text("eula=true\n", encoding="utf-8")
    ver, name = server["version"], server["name"]

    if not server.get("launch"):
        if server["core"] == "vanilla":
            manifest = _get_json("https://launchermeta.mojang.com/mc/game/version_manifest_v2.json")
            url = next(v["url"] for v in manifest["versions"] if v["id"] == ver)
            _download(_get_json(url)["downloads"]["server"]["url"], d / "server.jar")
            server["launch"] = ["-jar", "server.jar", "nogui"]
        elif server["core"] == "paper":
            builds = _get_json(f"https://fill.papermc.io/v3/projects/paper/versions/{ver}/builds")
            build = next((b for b in builds if b.get("channel") == "STABLE"), builds[0])
            _download(build["downloads"]["server:default"]["url"], d / "server.jar")
            server["launch"] = ["-jar", "server.jar", "nogui"]
        elif server["core"] == "fabric":
            loader = _get_json(f"https://meta.fabricmc.net/v2/versions/loader/{ver}")[0]["loader"]["version"]
            installer = _get_json("https://meta.fabricmc.net/v2/versions/installer")[0]["version"]
            _download(f"https://meta.fabricmc.net/v2/versions/loader/{ver}/{loader}/{installer}/server/jar",
                      d / "server.jar")
            server["launch"] = ["-jar", "server.jar", "nogui"]
        elif server["core"] == "forge":
            import minecraft_launcher_lib as mll
            forge_ver = mll.forge.find_forge_version(ver)
            if not forge_ver:
                raise RuntimeError(f"Forge для {ver} не найден")
            jar = d / f"forge-{forge_ver}-installer.jar"
            _download(f"https://maven.minecraftforge.net/net/minecraftforge/forge/{forge_ver}/"
                      f"forge-{forge_ver}-installer.jar", jar)
            core.log("установка Forge server...", "server")
            r = subprocess.run([core.ensure_java(ver), "-jar", str(jar), "--installServer"],
                               cwd=str(d), capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
            if r.returncode != 0:
                raise RuntimeError(f"Forge installer: {(r.stdout + r.stderr)[-600:]}")
            server["launch"] = [f"@libraries/net/minecraftforge/forge/{forge_ver}/win_args.txt",
                                "nogui"]
        else:
            raise RuntimeError(f"Неизвестное ядро: {server['core']}")

    props = d / "server.properties"
    if not props.exists():
        props.write_text(f"motd={name}\nlevel-name=world\nonline-mode=true\n"
                         f"max-players=20\nserver-port={server.get('port', 25565)}\n",
                         encoding="utf-8")


def is_running(server: dict) -> bool:
    p = _procs.get(server["id"])
    return p is not None and p.poll() is None


def pid(server: dict) -> int | None:
    p = _procs.get(server["id"])
    return p.pid if p is not None and p.poll() is None else None


def start(server: dict, on_line) -> None:
    if is_running(server):
        raise RuntimeError("Сервер уже запущен")
    prepare(server)
    max_ram = min(server.get("max_ram", 2048), core.ram_limit_mb())
    min_ram = min(server.get("min_ram", 1024), max_ram)
    cmd = [core.ensure_java(server["version"]),
           f"-Xms{min_ram}M", f"-Xmx{max_ram}M",
           *server["launch"]]
    core.log(f"запуск сервера {server['name']}: {' '.join(cmd)}", "server")
    p = subprocess.Popen(cmd, cwd=str(server_dir(server)), stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         encoding="utf-8", errors="replace",
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    _procs[server["id"]] = p

    def pump() -> None:
        for line in p.stdout:  # type: ignore[union-attr]
            on_line(line.rstrip())
        on_line(f"[сервер остановлен, код {p.wait()}]")
        _procs.pop(server["id"], None)

    threading.Thread(target=pump, daemon=True).start()


def command(server: dict, text: str) -> None:
    p = _procs.get(server["id"])
    if p and p.stdin:
        with _lock:
            p.stdin.write(text + "\n")
            p.stdin.flush()


def stop(server: dict) -> None:
    p = _procs.get(server["id"])
    if not p:
        return
    try:
        command(server, "stop")
    except OSError:
        p.terminate()


def kill(server: dict) -> None:
    p = _procs.get(server["id"])
    if p and p.poll() is None:
        p.terminate()


def remove(server: dict) -> None:
    stop(server)
    shutil.rmtree(server_dir(server), ignore_errors=True)


def read_properties(server: dict) -> dict:
    p = server_dir(server) / "server.properties"
    data = {}
    if p.exists():
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                data[k.strip()] = v.strip()
    return data


def write_properties(server: dict, updates: dict) -> None:
    p = server_dir(server) / "server.properties"
    p.parent.mkdir(parents=True, exist_ok=True)
    lines = p.read_text(encoding="utf-8").splitlines() if p.exists() else []
    seen = set()
    out = []
    for line in lines:
        if "=" in line and not line.lstrip().startswith("#"):
            k = line.split("=", 1)[0].strip()
            if k in updates:
                out.append(f"{k}={updates[k]}")
                seen.add(k)
                continue
        out.append(line)
    out.extend(f"{k}={v}" for k, v in updates.items() if k not in seen)
    p.write_text("\n".join(out) + "\n", encoding="utf-8")

def mod_configs(server: dict) -> list[Path]:
    # ponytail: only TOML and JSON; most mods use one of these
    d = server_dir(server)
    out: list[Path] = []
    for sub in ('mods', 'config'):
        base = d / sub
        if base.is_dir():
            out.extend(base.rglob('*.toml'))
            out.extend(base.rglob('*.json'))
    return out
