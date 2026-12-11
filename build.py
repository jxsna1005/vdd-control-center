#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""打包控制中心为 exe。逻辑放 Python 里，避免 bat 文件的中文编码问题。"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
PY = sys.executable


def run(cmd):
    print(">>>", " ".join(cmd), flush=True)
    return subprocess.run(cmd, cwd=HERE).returncode


# 1. 确保 PyInstaller 可用
try:
    import PyInstaller  # noqa: F401
    has = True
except ImportError:
    has = False
if not has:
    print("[1/3] Installing PyInstaller...")
    if run([PY, "-m", "pip", "install", "pyinstaller"]) != 0:
        print("[FAILED] pip install pyinstaller failed. Check network.")
        sys.exit(1)

# 2. 打包（中文 exe 名在 Python 里指定，无编码问题）
print("[2/3] Building exe (takes 1-3 min)...")
cmd = [
    PY, "-m", "PyInstaller",
    "-F",                       # 单文件
    "-w",                       # 无控制台窗口
    "-n", "VDD控制中心",          # exe 名称
    "--clean",
    "--noconfirm",
    "--add-data", "vdd_admin.ps1;.",
    "--add-data", "elevate-helper.ps1;.",
    "--hidden-import", "PIL.ImageTk",
    "vdd_control_center.py",
]
rc = run(cmd)
if rc != 0:
    print("[FAILED] PyInstaller failed. See errors above.")
    sys.exit(1)

# 3. 结果
exe = os.path.join(HERE, "dist", "VDD控制中心.exe")
print("[3/3] Result:", exe, "exists=", os.path.exists(exe))
if os.path.exists(exe):
    print("SIZE: %.1f MB" % (os.path.getsize(exe) / 1024 / 1024))
print("DONE")
