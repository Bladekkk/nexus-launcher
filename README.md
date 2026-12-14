https://files.rg-adguard.net/file/38eb9941-7e76-d6a5-3e3d-aee4cadd6171

# Nexus Launcher

Лёгкий лаунчер Minecraft с менеджером сборок и серверов. Python + customtkinter,
тёмная минималистичная тема, авторизация по нику (offline-режим), мониторинг нагрузки.

![Главная](docs/screenshots/01-home.png)

## Возможности

- **Сборки** — профили Vanilla / Forge / NeoForge / Fabric / Quilt с автоскачиванием версии и JRE.
  Java-рантайм берётся из манифеста Mojang, поэтому новые версии (26.x → Java 25) работают без правок.
- **Серверы** — создание, запуск, остановка, консоль с командами, настройки, удаление. Ядра: Vanilla, Paper, Fabric, Forge.
- **Мониторинг** — полосы CPU/RAM и живой график нагрузки, как в диспетчере задач; считаются только процессы игры и конкретного сервера (вместе с дочерними).
- **Логи** — вывод лаунчера и запусков.
- **Настройки** — оперативная память (жёстко ограничена физической RAM машины), цветовая схема, поведение при запуске.
- Всё временное — в `%APPDATA%\NexusLauncher`.

## Версии Minecraft

Поддерживаются все релизы из манифеста Mojang, включая новую схему нумерации —
**26.3** уже в списке. Проверено:

| Ядро | 26.3 |
| --- | --- |
| Vanilla | работает (Java 25, `java-runtime-epsilon`) |
| Fabric | работает |
| Quilt | работает |
| NeoForge | работает (26.3.0.118) |
| Forge | работает (26.3-66.0.0) |

## Скриншоты

| Сборки | Серверы |
| --- | --- |
| ![Сборки](docs/screenshots/02-profiles.png) | ![Серверы](docs/screenshots/03-servers.png) |

| Панель сервера | Настройки |
| --- | --- |
| ![Панель](docs/screenshots/04-server-panel.png) | ![Настройки](docs/screenshots/05-settings.png) |

![Логи](docs/screenshots/06-logs.png)

## Запуск из исходников

```bat
py -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe main.py
```

## Сборка .exe

```bat
build.bat
```

Готовый файл — `dist\NexusLauncher.exe` (один файл, без установки).

## Лицензия

[PolyForm Noncommercial 1.0.0](LICENSE.md) — использование, изменение и распространение
разрешены только в некоммерческих целях. Коммерческое использование запрещено.

## Тесты

```bat
.venv\Scripts\python.exe tests.py         :: unit + headless-смоук UI
.venv\Scripts\python.exe tests_server.py  :: E2E реального сервера + мониторинг
```
