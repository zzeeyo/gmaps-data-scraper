@echo off
setlocal EnableExtensions
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"

set "APP_DIR=%~dp0app"
set "RT_DIR=%~dp0app\.runtime"
set "GMAPS_OUTPUT_DIR=%~dp0Hasil_Scraping"
if not exist "%GMAPS_OUTPUT_DIR%" mkdir "%GMAPS_OUTPUT_DIR%"

if not exist "%APP_DIR%\app_ui.py" goto :not_extracted
if not exist "%APP_DIR%\scraper.py" goto :not_extracted

set "PYTHONW_EXE="
set "PYTHON_EXE="
set "TMP_PY=%TEMP%\gmapsdata_py_%RANDOM%.txt"

rem 1. Prioritas tertinggi: runtime portable lokal yang sudah siap
if exist "%RT_DIR%\pythonw.exe" if exist "%RT_DIR%\.setup_done" goto :launch_runtime

rem 2. Jika persiapan sebelumnya sempat terhenti di tengah, lanjutkan otomatis
if exist "%RT_DIR%\python.exe" goto :bootstrap_portable

rem 3. Prioritas berikutnya: environment lokal .venv jika sudah ada
if exist "%APP_DIR%\.venv\Scripts\pythonw.exe" set "PYTHONW_EXE=%APP_DIR%\.venv\Scripts\pythonw.exe"
if defined PYTHONW_EXE goto :launch_silent

rem 4. Cek Python 3.9+ yang sudah terpasang di Windows (jika ada)
for %%V in (315 314 313 312 311 310 39) do call :check_pyw "%LocalAppData%\Programs\Python\Python%%V\pythonw.exe"
if defined PYTHONW_EXE goto :launch_silent
for %%V in (315 314 313 312 311 310 39) do call :check_pyw "C:\Program Files\Python%%V\pythonw.exe"
if defined PYTHONW_EXE goto :launch_silent
for %%V in (315 314 313 312 311 310 39) do call :check_pyw "C:\Python%%V\pythonw.exe"
if defined PYTHONW_EXE goto :launch_silent

py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>&1
if errorlevel 1 goto :try_path_python
py -3 -c "import sys; print(sys.executable)" > "%TMP_PY%" 2>nul
set /p PYTHON_EXE=<"%TMP_PY%"
del /q "%TMP_PY%" >nul 2>&1
if defined PYTHON_EXE goto :resolve_pyw_from_py

:try_path_python
python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>&1
if errorlevel 1 goto :bootstrap_portable
python -c "import sys; print(sys.executable)" > "%TMP_PY%" 2>nul
set /p PYTHON_EXE=<"%TMP_PY%"
del /q "%TMP_PY%" >nul 2>&1
if defined PYTHON_EXE goto :resolve_pyw_from_py

goto :bootstrap_portable

:check_pyw
if defined PYTHONW_EXE goto :eof
if exist "%~1" set "PYTHONW_EXE=%~1"
goto :eof

:resolve_pyw_from_py
if not exist "%PYTHON_EXE%" goto :bootstrap_portable
for %%I in ("%PYTHON_EXE%") do set "PY_DIR=%%~dpI"
if exist "%PY_DIR%pythonw.exe" set "PYTHONW_EXE=%PY_DIR%pythonw.exe"
if defined PYTHONW_EXE goto :launch_silent
set "PYTHONW_EXE=%PYTHON_EXE%"
goto :launch_silent

:bootstrap_portable
echo ============================================================
echo   GMaps Data - Persiapan Otomatis Pertama Kali
echo ============================================================
echo Sedang menyiapkan aplikasi secara otomatis...
echo (Proses ini hanya berlangsung sekitar 30-60 detik pada penggunaan pertama.)
echo.

if not exist "%RT_DIR%" mkdir "%RT_DIR%"
if exist "%RT_DIR%\python.exe" goto :configure_pth

set "PY_URL=https://www.python.org/ftp/python/3.12.8/python-3.12.8-embed-amd64.zip"
set "PY_ZIP=%RT_DIR%\runtime.zip"

echo [1/3] Mengunduh komponen aplikasi (~11 MB)...
curl.exe -fL --retry 2 -o "%PY_ZIP%" "%PY_URL%" >nul 2>&1
if not errorlevel 1 if exist "%PY_ZIP%" goto :extract_python
powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing -Uri $env:PY_URL -OutFile $env:PY_ZIP"
if errorlevel 1 goto :bootstrap_fail
if not exist "%PY_ZIP%" goto :bootstrap_fail

:extract_python
echo       Mengekstrak komponen aplikasi...
tar -xf "%PY_ZIP%" -C "%RT_DIR%" >nul 2>&1
if not errorlevel 1 if exist "%RT_DIR%\python.exe" goto :cleanup_py_zip
powershell -NoProfile -ExecutionPolicy Bypass -Command "Expand-Archive -LiteralPath $env:PY_ZIP -DestinationPath $env:RT_DIR -Force"
if errorlevel 1 goto :bootstrap_fail
if not exist "%RT_DIR%\python.exe" goto :bootstrap_fail

:cleanup_py_zip
del /q "%PY_ZIP%" >nul 2>&1

:configure_pth
"%RT_DIR%\python.exe" -c "import os, pathlib; pathlib.Path(os.environ['RT_DIR'], 'python312._pth').write_text('python312.zip\n.\n..\nLib\\site-packages\nimport site\n', encoding='utf-8')"
if errorlevel 1 goto :bootstrap_fail

"%RT_DIR%\python.exe" -m pip --version >nul 2>&1
if not errorlevel 1 goto :install_portable_deps

echo [2/3] Menyiapkan pengelola modul aplikasi...
set "PIP_URL=https://bootstrap.pypa.io/get-pip.py"
set "PIP_PY=%RT_DIR%\get-pip.py"
curl.exe -fL --retry 2 -o "%PIP_PY%" "%PIP_URL%" >nul 2>&1
if not errorlevel 1 if exist "%PIP_PY%" goto :run_get_pip
powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing -Uri $env:PIP_URL -OutFile $env:PIP_PY"
if errorlevel 1 goto :bootstrap_fail

:run_get_pip
"%RT_DIR%\python.exe" "%PIP_PY%" --no-warn-script-location >nul 2>&1
if errorlevel 1 goto :bootstrap_fail
del /q "%PIP_PY%" >nul 2>&1

:install_portable_deps
"%RT_DIR%\python.exe" -c "import playwright, openpyxl" >nul 2>&1
if not errorlevel 1 goto :finish_bootstrap

echo [3/3] Memasang modul utama aplikasi...
"%RT_DIR%\python.exe" -m pip install --no-warn-script-location -r "%APP_DIR%\requirements.txt"
if errorlevel 1 goto :bootstrap_fail

:finish_bootstrap
"%RT_DIR%\python.exe" -c "import os, pathlib; pathlib.Path(os.environ['RT_DIR'], '.setup_done').write_text('ok', encoding='utf-8')"

rem Buat shortcut Desktop otomatis agar pemakaian berikutnya cukup klik dua kali tanpa CMD
set "SHORTCUT_TARGET=%APP_DIR%\launcher.vbs"
if not exist "%SHORTCUT_TARGET%" set "SHORTCUT_TARGET=%~dp0Mulai_GMapsData.bat"
set "APP_HOME=%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$d=[Environment]::GetFolderPath('Desktop'); $s=(New-Object -COM WScript.Shell).CreateShortcut((Join-Path $d 'GMaps Data.lnk')); $s.TargetPath=$env:SHORTCUT_TARGET; $s.WorkingDirectory=$env:APP_HOME; $s.Description='GMaps Data Indonesia'; $s.Save()" >nul 2>&1

echo.
echo [OK] Persiapan selesai. Membuka GMaps Data di peramban...

:launch_runtime
set "PYTHONW_EXE=%RT_DIR%\pythonw.exe"
if not exist "%PYTHONW_EXE%" set "PYTHONW_EXE=%RT_DIR%\python.exe"

:launch_silent
start "" "%PYTHONW_EXE%" "%APP_DIR%\app_ui.py"
exit /b 0

:not_extracted
echo [GALAT] Folder "app" tidak ditemukan.
echo Harap ekstrak berkas ZIP terlebih dahulu (klik kanan berkas ZIP, lalu pilih "Extract All..."),
echo kemudian klik dua kali berkas "Mulai_GMapsData.bat" di folder hasil ekstraksi.
echo.
pause
exit /b 1

:bootstrap_fail
echo.
echo [GALAT] Persiapan otomatis gagal.
echo Pastikan koneksi internet aktif, lalu klik dua kali lagi berkas "Mulai_GMapsData.bat".
echo.
pause
exit /b 1
