<#
.SYNOPSIS
    Legt Verknuepfungen fuer SnagitTool an: Desktop und Windows-Autostart.

.DESCRIPTION
    Desktop:   startet SnagitTool mit Capture-Fenster. Laeuft es schon, wird nur das
               vorhandene Capture-Fenster nach vorn geholt.
    Autostart: startet SnagitTool beim Anmelden still im Infobereich (--tray).
    Beide Verknuepfungen nutzen pythonw.exe, es erscheint also kein Konsolenfenster.

    Optionen:
      -Only Desktop|Startup|All   nur eine der Verknuepfungen bearbeiten (Standard: All)
      -Remove                     Verknuepfungen entfernen statt anlegen

    Beispiele:
      .\install_shortcuts.ps1
      .\install_shortcuts.ps1 -Remove
      .\install_shortcuts.ps1 -Only Startup -Remove
#>
param(
    [switch]$Remove,
    [ValidateSet("All", "Desktop", "Startup")]
    [string]$Only = "All"
)

$root = $PSScriptRoot
$pythonw = Join-Path $root ".venv\Scripts\pythonw.exe"
$icon = Join-Path $root "assets\snagittool.ico"

$shortcuts = @(
    @{
        Name = "Desktop"
        Path = Join-Path ([Environment]::GetFolderPath("Desktop")) "SnagitTool.lnk"
        Arguments = "-m snagit_tool"
        Description = "SnagitTool starten"
    },
    @{
        Name = "Startup"
        Path = Join-Path ([Environment]::GetFolderPath("Startup")) "SnagitTool.lnk"
        Arguments = "-m snagit_tool --tray"
        Description = "SnagitTool beim Anmelden im Infobereich starten"
    }
) | Where-Object { $Only -eq "All" -or $_.Name -eq $Only }

if ($Remove) {
    foreach ($item in $shortcuts) {
        if (Test-Path $item.Path) {
            Remove-Item $item.Path
            Write-Host "Entfernt: $($item.Path)"
        }
    }
    return
}

if (-not (Test-Path $pythonw)) {
    throw "pythonw.exe nicht gefunden: $pythonw. Zuerst die virtuelle Umgebung einrichten (siehe README)."
}

$shell = New-Object -ComObject WScript.Shell
foreach ($item in $shortcuts) {
    $link = $shell.CreateShortcut($item.Path)
    $link.TargetPath = $pythonw
    $link.Arguments = $item.Arguments
    $link.WorkingDirectory = $root
    $link.IconLocation = "$icon,0"
    $link.Description = $item.Description
    $link.WindowStyle = 1  # normal: pythonw hat kein Konsolenfenster, das man verstecken müsste
    $link.Save()
    Write-Host "Angelegt: $($item.Path)"
}
