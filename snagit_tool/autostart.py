"""Start mit Windows: die Verknüpfung im Autostart-Ordner an- und abschalten.

Die Verknüpfung selbst legt `install_shortcuts.ps1` an, damit es nur einen Weg gibt.
"""

import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "install_shortcuts.ps1"
TIMEOUT_SECONDS = 30
CREATE_NO_WINDOW = 0x08000000


def startup_shortcut() -> Path:
    appdata = os.environ.get("APPDATA", "")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "SnagitTool.lnk"


def is_enabled() -> bool:
    return startup_shortcut().is_file()


def set_enabled(enabled: bool) -> str | None:
    """Schaltet den Autostart an oder aus. Gibt eine Fehlermeldung zurück, None bei Erfolg."""
    if not SCRIPT.is_file():
        return f"Das Skript {SCRIPT.name} wurde nicht gefunden."
    command = [
        "powershell.exe",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(SCRIPT),
        "-Only",
        "Startup",
    ]
    if not enabled:
        command.append("-Remove")
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SECONDS,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as error:
        return f"Der Autostart konnte nicht geändert werden: {error}"
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        return f"Der Autostart konnte nicht geändert werden. {detail}".strip()
    if is_enabled() != enabled:
        return "Der Autostart-Eintrag hat sich nicht geändert."
    return None
