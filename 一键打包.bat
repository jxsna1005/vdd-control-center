@echo off
cd /d "%~dp0"
chcp 936 >nul
title 虚拟屏监视器 - 生成软件
echo.
echo ==========================================
echo    虚拟屏监视器 - 第二步：生成软件
echo ==========================================
echo.
echo 请确认已先运行 一键安装.bat。
echo 打包过程约 1-3 分钟，期间窗口可能无响应，属正常现象。
echo.

python -c "import windows_capture, PIL, mss, numpy" >nul 2>&1
if errorlevel 1 (
    echo [依赖未就绪] 请先双击运行 一键安装.bat。
    pause
    exit /b 1
)

python -m pip show pyinstaller >nul 2>&1
if errorlevel 1 (
    echo [1/3] 正在安装打包工具...
    python -m pip install pyinstaller
    if errorlevel 1 (
        echo [安装失败] 请检查网络后重试。
        pause
        exit /b 1
    )
)

echo [2/3] 正在生成 exe 文件，请耐心等待...
python -m PyInstaller -F -w -n VDDMonitor --clean --noconfirm vdd_monitor.py
if errorlevel 1 (
    echo.
    echo [打包失败] 请把窗口中的报错信息截图发给管理员。
    pause
    exit /b 1
)

echo.
echo [3/3] 打开生成目录...
if exist "dist\VDDMonitor.exe" (
    echo.
    echo ==========================================
    echo    打包成功
    echo ==========================================
    echo.
    echo 软件位置：dist\VDDMonitor.exe
    echo.
    echo 这个文件可以单独复制到其他 Windows 电脑使用，
    echo 对方无需安装 Python 或任何依赖。
    echo 文件名可自行改为中文，不影响使用。
    echo.
    start "" explorer "dist"
) else (
    echo [未找到 exe] 打包可能未成功，请检查 dist 目录。
)

echo.
pause
