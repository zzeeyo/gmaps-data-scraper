Option Explicit

' Helper peluncur senyap (tanpa jendela CMD) untuk shortcut Desktop GMaps Data.
' Berada di dalam folder app\ agar folder utama pembeli tetap bersih (hanya 1 launcher).

Dim fso, shell, appDir, rootDir, appUi, rootBat, localAppData
Dim pyCmd, versions, ver, candidate, found

Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

appDir = fso.GetParentFolderName(WScript.ScriptFullName)
rootDir = fso.GetParentFolderName(appDir)
appUi = fso.BuildPath(appDir, "app_ui.py")
rootBat = fso.BuildPath(rootDir, "Mulai_GMapsData.bat")
localAppData = shell.ExpandEnvironmentStrings("%LocalAppData%")

If Not fso.FileExists(appUi) Then
    MsgBox "File aplikasi tidak ditemukan. Pastikan folder hasil ekstrak lengkap.", _
           vbExclamation, "GMaps Data"
    WScript.Quit 1
End If

pyCmd = ""
found = False

candidate = fso.BuildPath(appDir, ".runtime\pythonw.exe")
If fso.FileExists(candidate) And fso.FileExists(fso.BuildPath(appDir, ".runtime\.setup_done")) Then
    pyCmd = """" & candidate & """"
    found = True
End If

If Not found Then
    candidate = fso.BuildPath(appDir, ".venv\Scripts\pythonw.exe")
    If fso.FileExists(candidate) Then
        pyCmd = """" & candidate & """"
        found = True
    End If
End If

If Not found Then
    versions = Array("315", "314", "313", "312", "311", "310", "39")
    For Each ver In versions
        candidate = localAppData & "\Programs\Python\Python" & ver & "\pythonw.exe"
        If fso.FileExists(candidate) Then
            pyCmd = """" & candidate & """"
            found = True
            Exit For
        End If
        candidate = "C:\Program Files\Python" & ver & "\pythonw.exe"
        If fso.FileExists(candidate) Then
            pyCmd = """" & candidate & """"
            found = True
            Exit For
        End If
        candidate = "C:\Python" & ver & "\pythonw.exe"
        If fso.FileExists(candidate) Then
            pyCmd = """" & candidate & """"
            found = True
            Exit For
        End If
    Next
End If

If Not found Then
    If fso.FileExists(rootBat) Then
        shell.CurrentDirectory = rootDir
        shell.Run """" & rootBat & """", 1, False
        WScript.Quit 0
    Else
        MsgBox "Silakan jalankan Mulai_GMapsData.bat di folder utama aplikasi.", _
               vbCritical, "GMaps Data"
        WScript.Quit 1
    End If
End If

shell.CurrentDirectory = rootDir
shell.Run pyCmd & " """ & appUi & """", 0, False
