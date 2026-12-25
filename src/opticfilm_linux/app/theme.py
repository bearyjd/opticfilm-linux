"""Qt-free palette colors, shared by the application and its palette tests."""

_PALETTES = {
    "dark": {
        "Window": "#17141c",
        "WindowText": "#fbf3e6",
        "Base": "#231e2b",
        "AlternateBase": "#2e2738",
        "Text": "#fbf3e6",
        "Button": "#43384e",
        "ButtonText": "#fbf3e6",
        "BrightText": "#2a1005",
        "Highlight": "#ffb04a",
        "HighlightedText": "#2a1005",
        "Light": "#75637f",
        "Midlight": "#43384e",
        "Mid": "#66566f",
        "Dark": "#ffb04a",
        "Shadow": "#0b090e",
        "Link": "#ffb04a",
        "LinkVisited": "#d9a5ff",
        "ToolTipBase": "#231e2b",
        "ToolTipText": "#fbf3e6",
        "PlaceholderText": "#c0b2c4",
        "Accent": "#ffb04a",
    },
    "light": {
        "Window": "#f8f3ea",
        "WindowText": "#26122f",
        "Base": "#fffdf9",
        "AlternateBase": "#f0e8da",
        "Text": "#26122f",
        "Button": "#e8dcc9",
        "ButtonText": "#26122f",
        "BrightText": "#ffffff",
        "Highlight": "#7a1f6b",
        "HighlightedText": "#ffffff",
        "Light": "#ffffff",
        "Midlight": "#e8dcc9",
        "Mid": "#bfae9f",
        "Dark": "#7a1f6b",
        "Shadow": "#a08d7c",
        "Link": "#7a1f6b",
        "LinkVisited": "#4d3fa3",
        "ToolTipBase": "#fffdf9",
        "ToolTipText": "#26122f",
        "PlaceholderText": "#66546b",
        "Accent": "#7a1f6b",
    },
}


def palette_colors(name: str, *, disabled: bool = False) -> dict[str, str]:
    """Return fresh role colors so consumers cannot mutate the shared palette."""
    colors = _PALETTES[name].copy()
    if disabled:
        for role in ("WindowText", "Text", "ButtonText"):
            colors[role] = colors["PlaceholderText"]
    return colors
