# Nexus Launcher

Лёгкий лаунчер Minecraft с менеджером сборок и серверов. Python + customtkinter,
тёмная минималистичная тема, авторизация по нику (offline-режим), мониторинг нагрузки.

![Главная](docs/screenshots/01-home.png)

## Возможности

- **Сборки** — профили Vanilla / Forge / NeoForge / Fabric / Quilt с автоскачиванием версии и JRE.
- **Серверы** — создание, запуск, остановка, консоль с командами, настройки, удаление. Ядра: Vanilla, Paper, Fabric, Forge.
- **Мониторинг** — полосы CPU/RAM и живой график нагрузки, как в диспетчере задач; считаются только процессы игры и конкретного сервера (вместе с дочерними).
- **Логи** — вывод лаунчера и запусков.
- **Настройки** — оперативная память (жёстко ограничена физической RAM машины), цветовая схема, поведение при запуске.
- Всё временное — в `%APPDATA%\NexusLauncher`.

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

## Тесты

```bat
.venv\Scripts\python.exe tests.py         :: unit + headless-смоук UI
.venv\Scripts\python.exe tests_server.py  :: E2E реального сервера + мониторинг
```