Option Explicit
Dim fso, shell, baseDir, appScript, nativeExe
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
nativeExe = fso.BuildPath(baseDir, ChrW(&H66F3) & ChrW(&H5C14) & ChrW(&H6C90) & ChrW(&H65E5) & ChrW(&H5E38) & ChrW(&H52A9) & ChrW(&H624B) & ".exe")
appScript = fso.BuildPath(baseDir, "app.py")

shell.CurrentDirectory = baseDir
If fso.FileExists(nativeExe) Then
    shell.Run """" & nativeExe & """", 1, False
    WScript.Quit 0
End If

If Not fso.FileExists(appScript) Then
    MsgBox "app.py not found in: " & baseDir, vbCritical, "Elyms Daily Reminder"
    WScript.Quit 1
End If

On Error Resume Next
shell.Run "pythonw.exe """ & appScript & """", 0, False
If Err.Number <> 0 Then
    Err.Clear
    shell.Run "pyw.exe """ & appScript & """", 0, False
End If
On Error GoTo 0
