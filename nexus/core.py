from __future__ import annotations


import hashlib
import psutil
import re
import shutil
import subprocess
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

import minecraft_launcher_lib as mll

from . import paths

_listeners: list = []
_lock = threading.Lock()
_session_log: Path | None = None


def start_session_log() -> Path:
    global _session_log
    _session_log = paths.LOGS / f"launcher-{datetime.now():%Y%m%d-%H%M%S}.log"
    return _session_log


def log(msg: str, source: str = "launcher") -> None:
    line = f"[{datetime.now():%H:%M:%S}] [{source}] {msg}"
    with _lock:
        if _session_log:
            try:
                with _session_log.open("a", encoding="utf-8") as f:
                    f.write(line + "\n")
            except OSError:
                pass
        for cb in list(_listeners):
            try:
                cb(line)
            except Exception:
                pass


def subscribe(cb) -> None:
    _listeners.append(cb)


# --- java ------------------------------------------------------------------

# ponytail: угадывание по номеру ломается на новых схемах версий (26.3 = Java 25),
# поэтому компонент берём из javaVersion манифеста, таблица — офлайн-фолбэк.
_JAVA_RUNTIME_TABLE = [
    (1, 26, 0, "java-runtime-epsilon"),
    (1, 20, 5, "java-runtime-delta"),
    (1, 18, 0, "java-runtime-gamma"),
    (1, 17, 0, "java-runtime-beta"),
    (0, 0, 0, "jre-legacy"),
]

def total_ram_mb() -> int:
    """Physical memory of the machine in MB."""
    try:
        import ctypes

        class _Mem(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong),
                        ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong),
                        ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

        m = _Mem()
        m.dwLength = ctypes.sizeof(_Mem)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return int(m.ullTotalPhys // (1024 * 1024))
    except Exception:
        return 8192  # ponytail: unknown hardware -> assume 8 GB


def ram_limit_mb() -> int:
    """Max value allowed for RAM sliders: physical RAM minus ~1.5 GB for the OS."""
    return max(1024, total_ram_mb() - 1536)



def _version_number(ver: str) -> tuple[int, ...]:
    """'1.21.4' -> (1, 21, 4), '26.3' -> (1, 26, 3): сравниваем одним ключом."""
    parts = tuple(int(p) for p in re.findall(r"\d+", ver)[:3])
    if parts and parts[0] > 1:
        return (1,) + parts
    return parts + (0,) * (3 - len(parts))


def _java_component(mc_version: str) -> str:
    key = _version_number(mc_version)
    for a, b, c, comp in _JAVA_RUNTIME_TABLE:
        if key >= (a, b, c):
            return comp
    return "jre-legacy"


def _java_from_manifest(mc_version: str) -> str | None:
    """Компонент Java по данным Mojang — источник истины вместо угадывания."""
    try:
        info = mll.runtime.get_version_runtime_information(mc_version, str(paths.GAME))
    except Exception:
        return None
    return (info or {}).get("name")


def ensure_java(mc_version: str) -> str:
    comp = _java_from_manifest(mc_version) or _java_component(mc_version)
    exe = mll.runtime.get_executable_path(comp, str(paths.GAME))
    if exe and Path(exe).exists():
        return exe
    log(f"скачивание Java ({comp})...", "java")
    try:
        mll.runtime.install_jvm_runtime(comp, str(paths.GAME))
        exe = mll.runtime.get_executable_path(comp, str(paths.GAME))
        if exe and Path(exe).exists():
            return exe
    except Exception as exc:
        log(f"Java {comp} недоступна: {exc}", "java")
    system = [j for j in mll.java_utils.find_system_java_versions_information() if j.get("java_path")]
    if system:
        # ponytail: любая системная Java вместо подходящей по major — разбор по версии, если начнёт падать
        log(f"использую системную Java: {system[0]['path']}", "java")
        return system[0]["java_path"]
    raise RuntimeError("Java не найдена. Установите JRE 17 или новее.")


# --- profiles --------------------------------------------------------------

CORE_SUPPORTS_MODS = {"forge", "neoforge", "fabric", "quilt"}
CORES = ["vanilla", "fabric", "forge", "neoforge", "quilt"]


def profile_dir(profile: dict) -> Path:
    return paths.GAME / "profiles" / profile["id"]


def installed_version(profile: dict) -> str:
    if profile.get("version_id"):
        return profile["version_id"]
    if profile["core"] != "vanilla":
        # ponytail: старый профиль без version_id запускался как ваниль — резолвим лоадер с диска
        found = _loader_id(profile["core"], profile["version"], "")
        if found:
            return found
    return profile["version"]


def is_installed(profile: dict) -> bool:
    versions = paths.GAME / "versions"
    if profile.get("version_id"):
        return (versions / profile["version_id"]).exists()
    if profile["core"] == "vanilla":
        return (versions / profile["version"]).exists()
    # не-vanilla без version_id: если лоадер уже на диске — считаем установленным
    return bool(_loader_id(profile["core"], profile["version"], ""))


def _cb(stage: str) -> dict:
    return {
        "setStatus": lambda s: log(f"{stage}: {s}", "install"),
        "setProgress": lambda p: None,
        "setMax": lambda m: None,
    }


def _loader_id(loader: str, mc_version: str, fallback: str) -> str:
    versions_dir = paths.GAME / "versions"
    found = [p.name for p in versions_dir.iterdir() if p.is_dir()] if versions_dir.exists() else []
    # папки лоадеров хранят версию игры в разных формах:
    #   fabric-loader-0.20.1-1.21.4  (MC-версия как есть)
    #   neoforge-21.1.268            (NeoForge: ведущая "1" отброшена)
    # матчим обе формы, но только как отдельный сегмент, чтобы 26.3 не путался с 1.26.3
    forms = {mc_version}
    nums = [int(n) for n in re.findall(r"\d+", mc_version)[:3]]
    if len(nums) > 1 and nums[0] == 1:
        forms.add(".".join(str(n) for n in nums[1:]))
    matches = []
    for v in found:
        if loader not in v.lower():
            continue
        for form in forms:
            if re.search(rf"(?<![\d.]){re.escape(form)}(?=[.\-]|$)", v):
                matches.append(v)
                break
    return max(matches, key=len) if matches else fallback


def _neoforge_prefix(mc_version: str) -> str:
    """NeoForge 20.x -> "20.2.", 26.3 -> "26.3.".

    ponytail: minecraft-launcher-lib приводит 26.3 к "1.26.3" и не находит ни одной
    сборки, поэтому префикс считаем сами.
    """
    nums = [int(n) for n in re.findall(r"\d+", mc_version)[:3]]
    if len(nums) > 1 and nums[0] == 1:  # 1.21.1 -> NeoForge "21.1."
        nums = nums[1:]
    if len(nums) < 2:
        return ""
    return ".".join(str(n) for n in nums[:2]) + "."


def _neoforge_version(mc_version: str) -> str | None:
    prefix = _neoforge_prefix(mc_version)
    if not prefix:
        return None
    xml = mll.utils.get_requests_response_cache(
        "https://maven.neoforged.net/releases/net/neoforged/neoforge/maven-metadata.xml").text
    versions = [v for v in re.findall(r"<version>([^<]+)</version>", xml) if v.startswith(prefix)]
    stable = [v for v in versions if "beta" not in v]
    return (stable or versions)[-1] if versions else None


_support_cache: dict[tuple[str, str], bool] = {}


def core_supports(core: str, mc_version: str) -> bool:
    """Есть ли у ядра сборка под эту версию игры (проверка до установки)."""
    if core == "vanilla":
        return True
    key = (core, mc_version)
    if key in _support_cache:
        return _support_cache[key]
    try:
        if core == "neoforge":
            ok = bool(_neoforge_version(mc_version))
        elif core == "fabric":
            ok = mll.fabric.is_minecraft_version_supported(mc_version)
        elif core == "quilt":
            ok = mll.quilt.is_minecraft_version_supported(mc_version)
        elif core == "forge":
            ok = bool(mll.forge.find_forge_version(mc_version))
        else:
            ok = False
    except Exception:
        # ponytail: сеть отвалилась — не блокируем создание, установка покажет
        return True
    _support_cache[key] = ok
    return ok


def _install_neoforge(mc_version: str, java: str) -> str:
    ver = _neoforge_version(mc_version)
    if not ver:
        raise RuntimeError(f"NeoForge для {mc_version} не найден")
    jar = paths.ROOT / "cache" / f"neoforge-{ver}-installer.jar"
    jar.parent.mkdir(parents=True, exist_ok=True)
    if not jar.exists():
        log(f"скачивание NeoForge {ver}...", "install")
        mll.install.download_file(
            f"https://maven.neoforged.net/releases/net/neoforged/neoforge/{ver}/neoforge-{ver}-installer.jar",
            str(jar))
    log(f"запуск установщика NeoForge {ver}...", "install")
    # ponytail: установщику нужен launcher_profiles.json, иначе "There is no
    # minecraft launcher profile" и код возврата 1.
    mll.vanilla_launcher.create_empty_vanilla_launcher_profiles_file(str(paths.GAME))
    r = subprocess.run([java, "-jar", str(jar), "--install-client", str(paths.GAME)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"NeoForge installer: {(r.stdout + r.stderr)[-600:]}")
    vid = _loader_id("neoforge", mc_version, "")
    if not vid:
        # ponytail: раньше fallback=mc_version молча запускал ванильный клиент — лучше явная ошибка
        raise RuntimeError(f"NeoForge {ver} установился, но версия клиента не найдена в {paths.GAME / 'versions'}")
    return vid


def install(profile: dict) -> None:
    core, ver = profile["core"], profile["version"]
    if core == "vanilla":
        log(f"установка Vanilla {ver}...", "install")
        mll.install.install_minecraft_version(ver, str(paths.GAME), _cb("vanilla"))
        return
    if core == "neoforge":
        mll.install.install_minecraft_version(ver, str(paths.GAME), _cb("neoforge"))
        profile["version_id"] = _install_neoforge(ver, ensure_java(ver))
    elif core == "fabric":
        log(f"установка Fabric {ver}...", "install")
        mll.fabric.install_fabric(ver, str(paths.GAME), callback=_cb("fabric"), java=ensure_java(ver))
        profile["version_id"] = _loader_id("fabric", ver, ver)
    elif core == "quilt":
        log(f"установка Quilt {ver}...", "install")
        mll.quilt.install_quilt(ver, str(paths.GAME), callback=_cb("quilt"), java=ensure_java(ver))
        profile["version_id"] = _loader_id("quilt", ver, ver)
    elif core == "forge":
        forge_ver = mll.forge.find_forge_version(ver)
        if not forge_ver:
            raise RuntimeError(f"Forge для {ver} не найден")
        log(f"установка Forge {forge_ver}...", "install")
        mll.forge.install_forge_version(forge_ver, str(paths.GAME), callback=_cb("forge"), java=ensure_java(ver))
        profile["version_id"] = mll.forge.forge_to_installed_version(forge_ver)
    else:
        raise RuntimeError(f"Неизвестное ядро: {core}")
    log(f"готово: {installed_version(profile)}", "install")


# --- launch ----------------------------------------------------------------

_process: subprocess.Popen | None = None


def running() -> bool:
    return _process is not None and _process.poll() is None


def find_running_game() -> int | None:
    # ponytail: matches java + game dir prefix; a foreign JVM running the same MC install would be a false positive
    try:
        for proc in psutil.process_iter(["pid", "cmdline"]):
            try:
                cmd = " ".join(proc.info["cmdline"] or [])
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
            if "java" in cmd.lower() and "minecraft" in cmd.lower() and str(paths.GAME) in cmd:
                return proc.pid
    except Exception:
        return None
    return None


def _offline_uuid(nick: str) -> str:
    h = bytearray(hashlib.md5(f"OfflinePlayer:{nick}".encode()).digest())
    h[6] = (h[6] & 0x0F) | 0x30
    h[8] = (h[8] & 0x3F) | 0x80
    return str(uuid.UUID(bytes=bytes(h)))


def launch(profile: dict, nick: str, min_ram: int, max_ram: int) -> None:
    global _process
    if running() or find_running_game() is not None:
        raise RuntimeError("Игра уже запущена")
    max_ram = min(max_ram, ram_limit_mb())
    min_ram = min(min_ram, max_ram)
    prof_dir = profile_dir(profile)
    for sub in ("mods", "resourcepacks", "saves", "config"):
        (prof_dir / sub).mkdir(parents=True, exist_ok=True)
    opts = {
        "username": nick,
        "uuid": _offline_uuid(nick),
        "token": "0",
        "executablePath": ensure_java(profile["version"]),
        "gameDirectory": str(prof_dir),
        "launcherName": "NexusLauncher",
        "launcherVersion": "1.0",
        "jvmArguments": [f"-Xms{min_ram}M", f"-Xmx{max_ram}M"],
        "enableLoggingConfig": True,
    }
    cmd = mll.command.get_minecraft_command(installed_version(profile), str(paths.GAME), opts)
    log(" ".join(f'"{c}"' if " " in c else c for c in cmd), "launch")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    _process = subprocess.Popen(
        cmd, cwd=str(prof_dir), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", creationflags=flags)
    threading.Thread(target=_pipe, args=(_process,), daemon=True).start()


_pid_cache: tuple[float, int | None] = (0.0, None)


def game_pid() -> int | None:
    # ponytail: returns pid if we spawned it OR if we detect a foreign java process running this game dir
    if running():
        return _process.pid
    # process_iter по ~250 процессам стоит ~9мс и звался из UI каждые 2с — кеш на 3с
    global _pid_cache
    now = time.monotonic()
    if now - _pid_cache[0] < 3:
        return _pid_cache[1]
    _pid_cache = (now, find_running_game())
    return _pid_cache[1]



def _pipe(p: subprocess.Popen) -> None:
    for line in p.stdout:  # type: ignore[union-attr]
        log(line.rstrip(), "game")
    log(f"игра завершилась (код {p.wait()})", "game")


def stop_game() -> None:
    pid = game_pid()
    if pid is None:
        return
    global _process
    try:
        if running():
            _process.terminate()
            _process = None
        else:
            psutil.Process(pid).terminate()
    except Exception:
        pass


def open_folder(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.Popen(["explorer", str(path)])


def delete_profile(profile: dict) -> None:
    shutil.rmtree(profile_dir(profile), ignore_errors=True)