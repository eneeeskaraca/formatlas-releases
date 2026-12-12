@echo off
setlocal
echo Formatlas - Windows Gezgini sag tik menusu
echo [1] Ekle veya guncelle
echo [2] Kaldir
choice /C 12 /N /M "Secim: "
if errorlevel 3 exit /b 1
if errorlevel 2 (
    start "" /wait "%~dp0Formatlas.exe" --explorer-menu-disable
) else if errorlevel 1 (
    start "" /wait "%~dp0Formatlas.exe" --explorer-menu-enable
) else (
    exit /b 0
)
if errorlevel 1 (
    echo Islem tamamlanamadi.
    pause
    exit /b 1
)
echo Islem tamamlandi.
pause
