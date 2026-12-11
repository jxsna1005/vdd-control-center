@echo off
cd /d "%~dp0"
chcp 936 >nul
title 虚拟屏监视器 - 安装依赖
echo.
echo ==========================================
echo    虚拟屏监视器 - 第一步：安装运行环境
echo ==========================================
echo.
echo 本脚本只需运行一次，请保持网络畅通。
echo.

python --version >nul 2>&1
if errorlevel 1 (
    echo [未检测到 Python]
    echo.
    echo 请先安装 Python 3.9 或更高版本：
    echo   1. 打开 https://www.python.org/downloads/
    echo   2. 下载 Windows 安装包并运行
    echo   3. 安装时务必勾选 Add Python to PATH
    echo   4. 装好后重新双击本脚本
    echo.
    pause
    exit /b 1
)

echo [1/2] 正在安装依赖库，请稍候...
python -m pip install --upgrade pip
python -m pip install windows-capture pillow mss numpy
if errorlevel 1 (
    echo.
    echo [安装失败] 请检查网络连接后重新运行本脚本。
    pause
    exit /b 1
)

echo.
echo [2/2] 正在检查安装结果...
python -c "import windows_capture, PIL, mss, numpy; print('Dependencies OK')"
if errorlevel 1 (
    echo [检查失败] 请重新运行本脚本。
    pause
    exit /b 1
)

echo.
echo ==========================================
echo    环境安装完成
echo ==========================================
echo.
echo 接下来请双击 一键打包.bat 生成可以直接运行的软件。
echo.
pause
