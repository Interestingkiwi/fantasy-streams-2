' Runs selfhost\watchdog.ps1 with no window at all. A scheduled task that
' starts powershell.exe directly flashes a console every run, even with
' -WindowStyle Hidden; wscript has no console, and Run(..., 0) keeps the
' PowerShell window hidden from the start. See docs/SELF_HOST.md.
' Author - Jason Druckenmiller / Created - 12/12/2026
Dim fso, here, sh
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
Set sh = CreateObject("WScript.Shell")
sh.Run "powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File """ & here & "\watchdog.ps1""", 0, True
