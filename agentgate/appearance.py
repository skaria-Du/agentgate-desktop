"""Semantic palettes and local appearance preference (no credentials)."""
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

STYLES = {
    "paper": "瓷白 · Apple 风格",
    "graphite": "石墨 · 深色",
    "paper-green": "苔绿 · 原版",
}
BASE = {
    "ink": "#162823", "muted": "#4C655D", "chrome": "#ECF0EB",
    "paper": "#FFFDF7", "line": "#C9D4CC", "tint": "#F3F5EC",
    "nav": "#152E28", "nav_text": "#EFF8EE", "nav_mute": "#B8D1C5",
    "choose": "#285349", "accent": "#135A44", "hover": "#0B4634",
    "focus": "#2B795F", "warning": "#78480F", "warn_bg": "#F8EDD6",
    "disabled": "#E4EBE4", "disabled_text": "#515E56", "alt_hover": "#E7EFE7",
    "secondary_border": "#A8BCA8", "brand": "#BADAAC", "rail_scroll": "#608579",
    "scroll": "#AEC3B6", "selection": "#BBDCCB", "on_selection": "#162823",
    "positive": "#135A44", "pos_bg": "#DFEEE2", "danger": "#813A34", "danger_bg": "#F6EAE4",
}
PALETTES = {
    "paper-green": BASE,
    "paper": BASE | {
        "ink": "#202536", "muted": "#4B5669", "chrome": "#F2F3F6",
        "paper": "#FFFFFF", "line": "#D9DDE9", "tint": "#F1F4FA",
        "nav": "#E7ECF5", "nav_text": "#17263F", "nav_mute": "#414F66",
        "choose": "#254B94", "accent": "#2158B9", "hover": "#1D4795",
        "focus": "#255AA8", "warning": "#70410D", "warn_bg": "#FFF2D8",
        "disabled": "#E6E9F1", "disabled_text": "#505A6E", "alt_hover": "#EDF2FC",
        "secondary_border": "#B5BFD2", "brand": "#2459B0", "rail_scroll": "#A5AFBF",
        "scroll": "#BBC5D4", "selection": "#D5E5FF", "on_selection": "#17263F",
        "positive": "#155740", "pos_bg": "#E2F3EA", "danger": "#862E3C", "danger_bg": "#FBEBEE",
    },
    "graphite": BASE | {
        "ink": "#EDF0F8", "muted": "#BDC7DC", "chrome": "#111620",
        "paper": "#1D2533", "line": "#3E4D66", "tint": "#283347",
        "nav": "#151D2A", "nav_text": "#F1F4FB", "nav_mute": "#B9C7DD",
        "choose": "#33548A", "accent": "#325A98", "hover": "#24467E",
        "focus": "#9BC2FF", "warning": "#FCE0A6", "warn_bg": "#4D371B",
        "disabled": "#354359", "disabled_text": "#CBD5E5", "alt_hover": "#30415A",
        "secondary_border": "#647791", "brand": "#AACBFF", "rail_scroll": "#7B91B1",
        "scroll": "#8399B8", "selection": "#445E87", "on_selection": "#FFFFFF",
        "positive": "#BDECD6", "pos_bg": "#234739", "danger": "#FFD3DA", "danger_bg": "#542D3B",
    },
}
DEFAULT = "paper"


def get_theme(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        name = data.get("theme") if isinstance(data, dict) else None
    except (OSError, ValueError):
        return DEFAULT
    return name if isinstance(name, str) and name in PALETTES else DEFAULT


def save_theme(path, theme):
    if theme not in PALETTES:
        raise ValueError("unknown theme")
    path = Path(path)
    named = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False, encoding="utf-8", mode="w") as file:
            named = Path(file.name)
            json.dump({"theme": theme}, file)
        named.replace(path)
    finally:
        if named is not None:
            named.unlink(missing_ok=True)
