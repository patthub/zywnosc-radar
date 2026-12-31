"""Dopisuje zywnosc-radar do konfiguracji programu, nie ruszając reszty pliku.

Użycie: uv run podlacz.py claude-desktop | gemini | copilot
"""
import json
import os
import shutil
import sys
import time
from pathlib import Path

HOME = Path.home()
if sys.platform == "win32":
    CLAUDE = Path(os.environ.get("APPDATA", HOME)) / "Claude"
else:
    CLAUDE = HOME / "Library" / "Application Support" / "Claude"
CONFIGS = {
    "claude-desktop": CLAUDE / "claude_desktop_config.json",
    "gemini": HOME / ".gemini" / "settings.json",
    "copilot": Path(os.environ.get("COPILOT_HOME", HOME / ".copilot")) / "mcp-config.json",
}


def add_server(path, entry, name="zywnosc-radar"):
    """Zwraca ścieżkę kopii zapasowej albo None. Błędny JSON przerywa pracę bez zapisu."""
    raw = path.read_text(encoding="utf-8") if path.exists() else ""
    config = json.loads(raw) if raw.strip() else {}
    if config.get("mcpServers", {}).get(name) == entry:
        return None
    config.setdefault("mcpServers", {})[name] = entry
    path.parent.mkdir(parents=True, exist_ok=True)
    backup = None
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if raw:
        backup = path.with_name(f"{path.name}.kopia-{time.strftime('%Y%m%d-%H%M%S')}")
        shutil.copy2(path, backup)
        shutil.copymode(path, tmp)
    os.replace(tmp, path)
    return backup


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in CONFIGS:
        sys.exit(__doc__)
    uv = shutil.which("uv")
    if not uv:
        sys.exit("Nie znaleziono uv w PATH.")
    client, path = sys.argv[1], CONFIGS[sys.argv[1]]
    entry = {"command": uv, "args": ["run", "--directory", str(Path(__file__).resolve().parent), "server.py"]}
    if client == "copilot":
        entry |= {"type": "stdio", "tools": ["*"]}
    try:
        backup = add_server(path, entry)
    except json.JSONDecodeError as e:
        sys.exit(f"{path} nie jest poprawnym JSON ({e}). Nic nie zmieniono.")
    print(f"Gotowe: {path}" + (f"\nKopia poprzedniej wersji: {backup}" if backup else ""))
    print("Zamknij program całkowicie i uruchom go ponownie.")
