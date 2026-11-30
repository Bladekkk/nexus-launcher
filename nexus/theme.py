from __future__ import annotations

SCHEMES = {
    "Horizon": {
        "bg": "#14121f", "panel": "#1b1829", "card": "#242038",
        "accent": "#8b7cf6", "accent_hover": "#a596ff",
        "text": "#eae8f5", "muted": "#9a94b5", "border": "#332d4d",
        "ok": "#4ade80", "danger": "#f87171",
    },
    "Midnight": {
        "bg": "#0d1117", "panel": "#131a24", "card": "#1a2331",
        "accent": "#3b82f6", "accent_hover": "#60a5fa",
        "text": "#e6edf3", "muted": "#8b98a8", "border": "#26303d",
        "ok": "#4ade80", "danger": "#f87171",
    },
    "Forest": {
        "bg": "#0f1612", "panel": "#16201a", "card": "#1e2b23",
        "accent": "#34d399", "accent_hover": "#6ee7b7",
        "text": "#e4f2e9", "muted": "#8fae9c", "border": "#27372d",
        "ok": "#4ade80", "danger": "#f87171",
    },
    "Mono": {
        "bg": "#161616", "panel": "#1d1d1d", "card": "#272727",
        "accent": "#e5e5e5", "accent_hover": "#ffffff",
        "text": "#f2f2f2", "muted": "#9c9c9c", "border": "#333333",
        "ok": "#86efac", "danger": "#fca5a5",
    },
    "Night Sky": {
        "bg": "#070b18", "panel": "#0e1326", "card": "#171d36",
        "accent": "#8ab4ff", "accent_hover": "#b8d2ff",
        "text": "#e9edff", "muted": "#8b93bd", "border": "#28304f",
        "ok": "#6ee7a8", "danger": "#ff8898",
    },
}
SCHEME_NAMES = list(SCHEMES)


def palette(name: str) -> dict:
    return SCHEMES.get(name, SCHEMES["Horizon"])