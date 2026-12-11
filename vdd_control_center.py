#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
VDD 虚拟屏控制中心 v2.0
========================================
三个功能合一的 GUI：
  1) 按 Windows 版本挑选并下载/安装合适的虚拟显示驱动
  2) 开关虚拟屏 + 设定分辨率/刷新率
  3) 打开虚拟屏监视器（实时画面，可放大/缩小/最小化/全屏/置顶）

设计要点（来自实测）：
  - 驱动命名管道 \\.\pipe\MTTVirtualDisplayPipe 只有 SETDISPLAYCOUNT / RELOAD_DRIVER，
    没有 SETRESOLUTION；设定分辨率 = 改 vdd_settings.xml + RELOAD_DRIVER + Windows API 切换。
  - SETDISPLAYCOUNT 0 会被驱动强制改回 1；真正的"关闭"是禁用设备节点（需管理员）。
  - 唤醒 = 启用设备(管理员) + SETDISPLAYCOUNT 1(管道)。
  - 抓屏复用 vdd_monitor.py 的 CaptureBackend。
依赖：tkinter, pillow, numpy, mss, windows-capture（运行 一键安装.bat 已装齐）。
"""

import os
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
import urllib.request
import zipfile
from tkinter import ttk, messagebox, filedialog

# ---------- 抓屏后端复用 ----------
try:
    from vdd_monitor import CaptureBackend, enum_displays, overlay_cursor, inject_click
    from PIL import Image, ImageTk
except Exception as _e:  # pragma: no cover
    CaptureBackend = None
    enum_displays = None
    overlay_cursor = None
    inject_click = None
    Image = None
    ImageTk = None
    _IMPORT_ERR = str(_e)
else:
    _IMPORT_ERR = None

IS_WIN = sys.platform == "win32"
CREATE_NO_WINDOW = 0x08000000 if IS_WIN else 0

PIPE = "MTTVirtualDisplayPipe"
DEV_ID = r"ROOT\DISPLAY\0001"
XML_PATH = r"C:\VirtualDisplayDriver\vdd_settings.xml"
DRIVER_DIR_NAME = "drivers"

# 驱动版本表：URL / 类型 / 说明
DRIVERS = {
    "24.12.24": {
        "url": "https://github.com/VirtualDrivers/Virtual-Display-Driver/releases/download/24.12.24/Signed-Driver-v24.12.24-x64.zip",
        "file": "Signed-Driver-v24.12.24-x64.zip",
        "kind": "zip",
        "note": "稳定版，Win10/Win11 通吃（本机实测可用，推荐）",
    },
    "25.5.2": {
        "url": "https://github.com/VirtualDrivers/Virtual-Display-Driver/releases/download/25.5.2/Virtual.Display.Driver-v25.05.03-setup-x64.exe",
        "file": "Virtual.Display.Driver-v25.05.03-setup-x64.exe",
        "kind": "exe",
        "note": "带一键安装包；部分 Win10 机器配置阶段有崩溃风险",
    },
    "26.12.3": {
        "url": "https://github.com/VirtualDrivers/Virtual-Display-Driver/releases/download/26.12.3/VirtualDriverControl-2.0.1-x64.exe",
        "file": "VirtualDriverControl-2.0.1-x64.exe",
        "kind": "exe",
        "note": "最新版，需 Win11 24H2 (IddCx 1.11)，支持 HDR/D3D12",
    },
}


# ============================================================
# 路径 / 通用工具
# ============================================================
def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def debug(msg):
    """把关键步骤写到项目目录，便于排障（提权链路以前完全不可见）。"""
    try:
        p = os.path.join(app_dir(), "gui_debug.log")
        with open(p, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


def res_path(name):
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, name)


def ps(script, timeout=20):
    """执行 PowerShell，返回 stdout。静默窗口。"""
    cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=timeout, creationflags=CREATE_NO_WINDOW,
                           encoding="utf-8", errors="replace")
        return (r.stdout or "") + (r.stderr or "")
    except Exception as e:
        return "ERR:" + str(e)


def windows_build():
    if not IS_WIN:
        return 0, "非 Windows"
    out = ps("(Get-ItemProperty 'HKLM:\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion').CurrentBuild")
    m = re.search(r"(\d{4,5})", out)
    build = int(m.group(1)) if m else 0
    disp = ps("(Get-ItemProperty 'HKLM:\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion').DisplayVersion").strip()
    return build, disp


def recommend_version(build):
    # 核心教训：老系统必须用老驱动。24.12.24 用 IddCx 1.2 扩展，通吃。
    # 只有 Win11 24H2 (26100+) 才上 26.12.3 解锁新特性。
    return "26.12.3" if build >= 26100 else "24.12.24"


def pipe_send(command, expect_reply=False, timeout=3):
    """往命名管道发 UTF-16LE 命令（与 VDDControl 协议一致）。"""
    if not IS_WIN:
        return False, "仅 Windows 支持"
    script = r'''
$c = [System.IO.Pipes.NamedPipeClientStream]::new(".", "%s", [System.IO.Pipes.PipeDirection]::InOut)
try {
  $c.Connect(2500)
  $b = [Text.Encoding]::Unicode.GetBytes("%s")
  $c.Write($b,0,$b.Length); $c.Flush()
  $ok = "OK"
  %s
} catch { $ok = "ERR:" + $_.Exception.Message }
finally { $c.Close() }
$ok
''' % (PIPE, command,
       ('Start-Sleep -Milliseconds 300; $buf=New-Object byte[] 256; $n=$c.Read($buf,0,256); "REPLY:" + [Text.Encoding]::ASCII.GetString($buf,0,$n)' if expect_reply else ''))
    out = ps(script, timeout=timeout)
    ok = "OK" in out
    return ok, out.strip()


def parse_status():
    """读取设备/监视器/配置的真实状态。"""
    st = {}
    # 设备节点状态
    out = ps("Get-PnpDevice -InstanceId '%s' -ErrorAction SilentlyContinue | ForEach-Object { \"DEV=$($_.Status)|$($_.Problem)\" }" % DEV_ID)
    m = re.search(r"DEV=(\w+)\|(\w+)", out)
    st["device"] = m.group(1) if m else "NOT_FOUND"
    st["problem"] = m.group(2) if m else "-"
    # 监视器 active 列表
    out = ps("Get-CimInstance -Namespace root\\wmi -ClassName WmiMonitorBasicDisplayParams -ErrorAction SilentlyContinue | ForEach-Object { $n=($_.InstanceName -split '\\\\')[1]; \"MON=$n|$($_.Active)\" }")
    mons = []
    for line in out.splitlines():
        mm = re.search(r"MON=(.+?)\|(True|False)", line)
        if mm:
            mons.append((mm.group(1), mm.group(2) == "True"))
    st["monitors"] = mons
    st["virtual_active"] = any(("MTT" in n.upper() or "VDD" in n.upper()) and a for n, a in mons)
    # 配置 count + 分辨率
    try:
        txt = open(XML_PATH, encoding="utf-8", errors="ignore").read()
        cm = re.search(r"<count>(\d+)</count>", txt)
        st["count"] = cm.group(1) if cm else "?"
        res = re.findall(r"<width>(\d+)</width>\s*<height>(\d+)</height>", txt)
        st["resolutions"] = ["%sx%s" % r for r in res]
    except Exception:
        st["count"] = "?"
        st["resolutions"] = []
    # 已装驱动版本
    out = ps("Get-CimInstance Win32_PnPSignedDriver -ErrorAction SilentlyContinue | Where-Object { $_.DeviceName -match 'Virtual Display' } | ForEach-Object { \"DRV=$($_.DriverVersion)\" } | Select-Object -First 1")
    dm = re.search(r"DRV=([\d.]+)", out)
    st["drvver"] = dm.group(1) if dm else "未安装"
    return st


def status_text(st):
    dev = st["device"]
    problem = st["problem"]
    if dev == "NOT_FOUND":
        dev_s = "未安装 / 设备不存在"
    elif dev == "OK":
        dev_s = "正常 (OK)"
    elif problem == "CM_PROB_DISABLED":
        dev_s = "已禁用"
    else:
        dev_s = "%s / %s" % (dev, problem)
    vmon = "有" if st["virtual_active"] else "无"
    return "设备: %s   |   驱动版本: %s   |   虚拟屏: %s   |   配置 count=%s   |   分辨率模式: %s" % (
        dev_s, st["drvver"], vmon, st["count"], ", ".join(st["resolutions"][:4]) or "-")


def query_device_state():
    """直接读设备真实状态（普通权限即可），作为提权结果的可靠判据。"""
    out = ps("Get-PnpDevice -InstanceId '%s' -ErrorAction SilentlyContinue | "
             "ForEach-Object { \"$($_.Status)|$($_.Problem)\" }" % DEV_ID)
    m = re.search(r"(OK|Disabled|Error|Degraded|Unknown|NotPresent)\|(\w+)", out)
    if not m:
        return "NOT_FOUND", "-"
    return m.group(1), m.group(2)


def state_reached(action):
    """设备状态是否已经满足 action 的目标。"""
    st, prob = query_device_state()
    if action == "enable":
        # 已启用：Status=OK 且没有 CM_PROB_DISABLED 之类问题
        return st == "OK" and "DISABLED" not in prob.upper(), (st, prob)
    if action == "disable":
        return st == "Disabled" or "CM_PROB_DISABLED" in prob.upper(), (st, prob)
    return False, (st, prob)


def task_exists(action):
    """计划任务是否存在（存在则可用 schtasks /run 免 UAC 触发）。"""
    task = "VDD_Enable" if action == "enable" else "VDD_Disable"
    try:
        r = subprocess.run(["schtasks", "/query", "/tn", task],
                           capture_output=True, text=True, timeout=15,
                           creationflags=CREATE_NO_WINDOW,
                           encoding="utf-8", errors="replace")
        return r.returncode == 0
    except Exception:
        return False


def trigger_task(action):
    """用计划任务触发 enable/disable（无需 UAC）。返回 (触发成功, 详情)。"""
    task = "VDD_Enable" if action == "enable" else "VDD_Disable"
    log = os.path.join(app_dir(), "vdd_task.log")
    try:
        if os.path.exists(log):
            os.remove(log)
    except Exception:
        pass
    try:
        r = subprocess.run(["schtasks", "/run", "/tn", task],
                           capture_output=True, text=True, timeout=30,
                           creationflags=CREATE_NO_WINDOW,
                           encoding="utf-8", errors="replace")
        if r.returncode != 0:
            return False, "计划任务触发失败: %s" % ((r.stderr or r.stdout) or "").strip()[:200]
        return True, "task"
    except Exception as e:
        return False, "计划任务异常: %s" % e


def run_admin(action, inf_path=None):
    """触发 enable/disable/install 并轮询结果。返回 (done, message)。

    重写要点（来自实测故障）：
      - 优先用计划任务（schtasks /run，免 UAC）——远程环境下最可靠。
      - 任务不存在时回退 UAC 提权（Start-Process -Verb RunAs，与手动脚本同路径）。
      - 成功判据为"设备真实状态"，日志只作附带参考。
    """
    import tempfile
    use_task = action in ("enable", "disable") and task_exists(action)
    if use_task:
        log = os.path.join(app_dir(), "vdd_task.log")
    else:
        log = os.path.join(tempfile.gettempdir(), "vdd_gui_admin_%d.txt" % int(time.time() * 1000))
    try:
        if os.path.exists(log):
            os.remove(log)
    except Exception:
        pass
    helper = res_path("vdd_admin.ps1")
    debug("run_admin action=%s helper=%s exists=%s use_task=%s" %
          (action, helper, os.path.exists(helper), use_task))

    if use_task:
        ok_launch, detail = trigger_task(action)
        debug("task trigger: %s" % detail)
        if not ok_launch:
            debug("task failed, fallback to UAC")
            ok_launch, detail = elevate(action, log, inf_path)
    else:
        ok_launch, detail = elevate(action, log, inf_path)
    if not ok_launch:
        debug("elevate failed: %s" % detail)
        return False, detail

    # 提权已发起：轮询设备真实状态；install 只能看日志。
    deadline = time.time() + 45
    seen = []
    while time.time() < deadline:
        if action in ("enable", "disable"):
            reached, st = state_reached(action)
            if reached:
                debug("state reached for %s: %s" % (action, st))
                return True, "设备状态已确认: %s/%s" % st
            if not seen or seen[-1] != st:
                seen.append(st)
                debug("waiting %s state=%s/%s" % (action, st[0], st[1]))
        else:
            try:
                if os.path.exists(log):
                    txt = open(log, encoding="utf-8", errors="ignore").read()
                    m = re.search(r"DONE:(OK|FAIL):\s*(.*)", txt)
                    if m:
                        debug("install log result: %s" % m.group(0))
                        return m.group(1) == "OK", m.group(2).strip()
            except Exception:
                pass
        time.sleep(0.5)

    logtxt = ""
    try:
        if os.path.exists(log):
            logtxt = open(log, encoding="utf-8", errors="ignore").read()[-400:]
    except Exception:
        pass
    debug("TIMEOUT action=%s seen=%s log=%s" % (action, seen, logtxt))
    return False, ("超时 45 秒。最后设备状态: %s；日志: %s。"
                   "（请确认 UAC 已点“是”，且安全软件未拦截 powershell.exe）" %
                   (seen[-1] if seen else ("未知", "未知"), logtxt or "未生成"))


_ELEVATE_LOCK = threading.Lock()


def elevate(action, log, inf_path=None):
    """用 Start-Process -Verb RunAs 提权（与 disable-vdd-screen.ps1 同一条路径）。

    实测：ShellExecuteW(runas) 在本机/远程环境下会返回 rc=5(拒绝访问)，不稳定；
    而 Start-Process -Verb RunAs 可稳定弹出 UAC。提权由 elevate-helper.ps1 发起，
    本函数只负责触发并读取其输出，不等待提权进程结束。
    """
    if not IS_WIN:
        return False, "仅 Windows 支持"
    wrapper = res_path("elevate-helper.ps1")
    cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
           "-File", wrapper, "-Action", action, "-LogPath", log]
    if inf_path:
        cmd += ["-InfPath", inf_path]
    try:
        # 加锁：避免多个按钮并发发起提权（并发时系统可能直接拒绝）
        with _ELEVATE_LOCK:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=60,
                               creationflags=CREATE_NO_WINDOW,
                               encoding="utf-8", errors="replace")
        out = ((r.stdout or "") + (r.stderr or "")).strip()
        debug("elevate result: rc=%s out=%s" % (r.returncode, out[:200]))
        if "ELEVATE_REQUESTED" in out:
            return True, "已请求提权"
        if "ELEVATE_DENIED" in out:
            return False, ("提权被拒绝（UAC 未确认或被安全软件拦截）。"
                           "请在弹出的 UAC 窗口点“是”。详情: %s" % out[-200:])
        return False, "提权请求异常: %s" % (out[-200:] or ("rc=%s" % r.returncode))
    except Exception as e:
        return False, "提权异常: %s" % e


# ============================================================
# Windows 分辨率切换（ctypes ChangeDisplaySettingsEx）
# ============================================================
def enum_display_devices():
    """返回 [(设备名, 描述)]，设备名形如 \\\\.\\DISPLAY2。"""
    if not IS_WIN:
        return []
    import ctypes
    from ctypes import wintypes
    u32 = ctypes.windll.user32

    class DISPLAY_DEVICE(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("DeviceName", wintypes.WCHAR * 32),
            ("DeviceString", wintypes.WCHAR * 128),
            ("StateFlags", wintypes.DWORD),
            ("DeviceID", wintypes.WCHAR * 128),
            ("DeviceKey", wintypes.WCHAR * 128),
        ]

    out = []
    i = 0
    while True:
        d = DISPLAY_DEVICE()
        d.cb = ctypes.sizeof(d)
        if not u32.EnumDisplayDevicesW(None, i, ctypes.byref(d), 0):
            break
        out.append((d.DeviceName, d.DeviceString))
        i += 1
        if i > 30:
            break
    return out


def set_display_mode(dev_name, width, height, refresh=0):
    """用 ChangeDisplaySettingsEx 直接切换某屏分辨率。返回 (ok, msg)。"""
    if not IS_WIN:
        return False, "仅 Windows 支持"
    import ctypes
    from ctypes import wintypes
    u32 = ctypes.windll.user32

    class DEVMODEW(ctypes.Structure):
        _fields_ = [
            ("dmDeviceName", wintypes.WCHAR * 32),
            ("dmSpecVersion", wintypes.WORD),
            ("dmDriverVersion", wintypes.WORD),
            ("dmSize", wintypes.WORD),
            ("dmDriverExtra", wintypes.WORD),
            ("dmFields", wintypes.DWORD),
            ("dmPositionX", wintypes.LONG),
            ("dmPositionY", wintypes.LONG),
            ("dmDisplayOrientation", wintypes.DWORD),
            ("dmDisplayFixedOutput", wintypes.DWORD),
            ("dmColor", wintypes.SHORT),
            ("dmDuplex", wintypes.SHORT),
            ("dmYResolution", wintypes.SHORT),
            ("dmTTOption", wintypes.SHORT),
            ("dmCollate", wintypes.SHORT),
            ("dmFormName", wintypes.WCHAR * 32),
            ("dmLogPixels", wintypes.WORD),
            ("dmBitsPerPel", wintypes.DWORD),
            ("dmPelsWidth", wintypes.DWORD),
            ("dmPelsHeight", wintypes.DWORD),
            ("dmDisplayFlags", wintypes.DWORD),
            ("dmDisplayFrequency", wintypes.DWORD),
            ("dmICMMethod", wintypes.DWORD),
            ("dmICMIntent", wintypes.DWORD),
            ("dmMediaType", wintypes.DWORD),
            ("dmDitherType", wintypes.DWORD),
            ("dmReserved1", wintypes.DWORD),
            ("dmReserved2", wintypes.DWORD),
            ("dmPanningWidth", wintypes.DWORD),
            ("dmPanningHeight", wintypes.DWORD),
        ]

    try:
        dm = DEVMODEW()
        dm.dmSize = ctypes.sizeof(dm)
        if not u32.EnumDisplaySettingsW(dev_name, -1, ctypes.byref(dm)):
            return False, "无法读取该屏当前显示模式"
        DM_PELSWIDTH = 0x00080000
        DM_PELSHEIGHT = 0x00100000
        DM_DISPLAYFREQUENCY = 0x00400000
        dm.dmFields |= DM_PELSWIDTH | DM_PELSHEIGHT
        dm.dmPelsWidth = int(width)
        dm.dmPelsHeight = int(height)
        if refresh:
            dm.dmFields |= DM_DISPLAYFREQUENCY
            dm.dmDisplayFrequency = int(refresh)
        CDS_UPDATEREGISTRY = 0x00000001
        CDS_GLOBAL = 0x00000008
        rc = u32.ChangeDisplaySettingsExW(dev_name, ctypes.byref(dm), 0,
                                          CDS_UPDATEREGISTRY | CDS_GLOBAL, 0)
        codes = {0: "成功", 1: "需重启生效", -1: "模式不被支持", -2: "该屏驱动拒绝",
                 -3: "失败", -4: "无效参数"}
        return rc == 0, "切换结果: %s (code=%d)" % (codes.get(rc, "未知"), rc)
    except Exception as e:
        return False, "API 调用异常: %s" % e


def find_virtual_display_name():
    """精确定位 MikeTheTech VDD 的屏，明确排除 GameViewer(UU远程) 的虚拟适配器。"""
    for name, desc in enum_display_devices():
        d = desc.strip().lower()
        # 排除 UU 远程 / GameViewer 的虚拟适配器（它也叫 Virtual Display Adapter）
        if "gameviewer" in d or "uu" == d or "parsec" in d:
            continue
        # 我们的驱动描述精确为 "Virtual Display Driver"，或含 MTT/MikeTheTech
        if d == "virtual display driver" or "mtt" in d or "mikethetech" in d:
            return name
    return None


def virtual_screen_pos():
    """返回 VDD 虚拟屏在桌面中的位置 (left, top)；排除 GameViewer。"""
    if not IS_WIN:
        return None
    import ctypes
    from ctypes import wintypes
    u32 = ctypes.windll.user32

    class DISPLAY_DEVICE(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("DeviceName", wintypes.WCHAR * 32),
                    ("DeviceString", wintypes.WCHAR * 128), ("StateFlags", wintypes.DWORD),
                    ("DeviceID", wintypes.WCHAR * 128), ("DeviceKey", wintypes.WCHAR * 128)]

    class DEVMODEW(ctypes.Structure):
        _fields_ = [("dmDeviceName", wintypes.WCHAR * 32), ("dmSpecVersion", wintypes.WORD),
                    ("dmDriverVersion", wintypes.WORD), ("dmSize", wintypes.WORD),
                    ("dmDriverExtra", wintypes.WORD), ("dmFields", wintypes.DWORD),
                    ("dmPositionX", wintypes.LONG), ("dmPositionY", wintypes.LONG),
                    ("dmDisplayOrientation", wintypes.DWORD), ("dmDisplayFixedOutput", wintypes.DWORD),
                    ("dmColor", wintypes.SHORT), ("dmDuplex", wintypes.SHORT),
                    ("dmYResolution", wintypes.SHORT), ("dmTTOption", wintypes.SHORT),
                    ("dmCollate", wintypes.SHORT), ("dmFormName", wintypes.WCHAR * 32),
                    ("dmLogPixels", wintypes.WORD), ("dmBitsPerPel", wintypes.DWORD),
                    ("dmPelsWidth", wintypes.DWORD), ("dmPelsHeight", wintypes.DWORD),
                    ("dmDisplayFlags", wintypes.DWORD), ("dmDisplayFrequency", wintypes.DWORD),
                    ("dmICMMethod", wintypes.DWORD), ("dmICMIntent", wintypes.DWORD),
                    ("dmMediaType", wintypes.DWORD), ("dmDitherType", wintypes.DWORD),
                    ("dmReserved1", wintypes.DWORD), ("dmReserved2", wintypes.DWORD),
                    ("dmPanningWidth", wintypes.DWORD), ("dmPanningHeight", wintypes.DWORD)]

    i = 0
    while i < 40:
        d = DISPLAY_DEVICE()
        d.cb = ctypes.sizeof(d)
        if not u32.EnumDisplayDevicesW(None, i, ctypes.byref(d), 0):
            break
        desc = d.DeviceString.strip().lower()
        active = bool(d.StateFlags & 0x1)
        if active and (desc == "virtual display driver" or "mtt" in desc or "mikethetech" in desc):
            dm = DEVMODEW()
            dm.dmSize = ctypes.sizeof(dm)
            if u32.EnumDisplaySettingsExW(d.DeviceName, -1, ctypes.byref(dm), 0):
                return (dm.dmPositionX, dm.dmPositionY)
        i += 1
    return None


# ============================================================
# 下载对话框（带进度，不卡主线程）
# ============================================================
class DownloadDialog(tk.Toplevel):
    def __init__(self, parent, url, dest, title):
        super().__init__(parent)
        self.title(title)
        self.geometry("460x150")
        self.resizable(False, False)
        self.url, self.dest = url, dest
        self.pct = tk.IntVar(value=0)
        self.msg = tk.StringVar(value="准备下载…")
        self.cancelled = False

        f = ttk.Frame(self, padding=16)
        f.pack(fill="both", expand=True)
        ttk.Label(f, textvariable=self.msg).pack(anchor="w", pady=(0, 10))
        self.bar = ttk.Progressbar(f, variable=self.pct, maximum=100)
        self.bar.pack(fill="x")
        bf = ttk.Frame(f)
        bf.pack(fill="x", pady=(14, 0))
        self.ok_btn = ttk.Button(bf, text="完成", state="disabled", command=self.destroy)
        self.ok_btn.pack(side="right")
        ttk.Button(bf, text="取消", command=self._cancel).pack(side="right", padx=(0, 8))

        self.transient(parent)
        self.grab_set()
        threading.Thread(target=self._work, daemon=True).start()

    def _cancel(self):
        self.cancelled = True
        self.msg.set("正在取消…")

    def _work(self):
        try:
            os.makedirs(os.path.dirname(self.dest), exist_ok=True)
            req = urllib.request.Request(self.url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=30) as resp, open(self.dest, "wb") as fp:
                total = int(resp.headers.get("Content-Length", 0))
                got = 0
                while True:
                    if self.cancelled:
                        self.msg.set("已取消")
                        return
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    fp.write(chunk)
                    got += len(chunk)
                    if total:
                        self.pct.set(int(got * 100 / total))
                        self.msg.set("已下载 %.1f / %.1f MB" % (got / 1048576, total / 1048576))
                    else:
                        self.msg.set("已下载 %.1f MB" % (got / 1048576))
            self.pct.set(100)
            self.msg.set("下载完成: %s" % os.path.basename(self.dest))
            self.after(0, lambda: self.ok_btn.config(state="normal"))
        except Exception as e:
            self.msg.set("下载失败: %s" % e)


# ============================================================
# 监视器窗口（独立 Toplevel，复用 CaptureBackend）
# ============================================================
class MonitorWindow(tk.Toplevel):
    def __init__(self, parent):
        super().__init__(parent)
        self.title("虚拟屏监视器 · 实时画面")
        self.geometry("1000x700")
        self.minsize(480, 360)

        if CaptureBackend is None:
            messagebox.showerror("无法打开", "抓屏模块未加载：%s" % _IMPORT_ERR, parent=self)
            self.destroy()
            return

        self.backend = CaptureBackend()
        self.displays = enum_displays() or []
        self.img = None
        self.last_error = None
        self.zoom_mode = "fit"   # fit | custom
        self.zoom_factor = 1.0
        self.save_dir = os.path.join(os.path.expanduser("~"), "虚拟屏截图")
        # 交互：模拟光标 + 点击转发（UU 会把真实光标拉回主屏，故用模拟光标）
        self._cursor_virtual = None   # 光标在虚拟屏上的绝对坐标
        self._draw_origin = (0, 0)
        self._draw_scale = 0
        self._virtual_pos = (0, 0)

        self._build()
        self._fill_displays()
        self._pump()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<Escape>", lambda e: self._exit_fullscreen())
        # 打开即自动预览选中的屏（默认虚拟屏），无需再点“开始”
        self.after(250, self._auto_start)

    def _auto_start(self):
        if self.backend.running or not self.displays:
            return
        idx = self.combo.current()
        if idx < 0:
            idx = 0
        self.backend.start(idx, 15)
        self.btn.config(text="■ 停止")
        self.status.config(text="正在启动预览…")

    def _build(self):
        bar = ttk.Frame(self, padding=(10, 8))
        bar.pack(side="top", fill="x")
        row1 = ttk.Frame(bar)
        row1.pack(fill="x", pady=(0, 6))
        ttk.Label(row1, text="屏幕:").pack(side="left")
        self.combo = ttk.Combobox(row1, state="readonly", width=44)
        self.combo.pack(side="left", padx=(4, 6))
        ttk.Button(row1, text="刷新", command=self._fill_displays, width=6).pack(side="left")
        self.btn = ttk.Button(row1, text="▶ 开始", command=self._toggle, width=10)
        self.btn.pack(side="left", padx=(6, 0))
        ttk.Label(row1, text="FPS:").pack(side="left", padx=(10, 0))
        self.fps = ttk.Combobox(row1, values=["10", "15", "20", "30"], width=5, state="readonly")
        self.fps.set("20")
        self.fps.pack(side="left", padx=4)

        row2 = ttk.Frame(bar)
        row2.pack(fill="x")
        ttk.Label(row2, text="画面:").pack(side="left")
        ttk.Button(row2, text="－", width=3, command=self.zoom_out).pack(side="left", padx=(4, 2))
        ttk.Button(row2, text="＋", width=3, command=self.zoom_in).pack(side="left", padx=2)
        ttk.Button(row2, text="适应窗口", command=self.zoom_fit).pack(side="left", padx=2)
        ttk.Button(row2, text="100%", command=self.zoom_actual).pack(side="left", padx=2)
        ttk.Separator(row2, orient="vertical").pack(side="left", padx=8, fill="y")
        ttk.Label(row2, text="窗口:").pack(side="left")
        ttk.Button(row2, text="最小化", command=self.iconify).pack(side="left", padx=(4, 2))
        self.max_btn = ttk.Button(row2, text="最大化", command=self._toggle_max)
        self.max_btn.pack(side="left", padx=2)
        ttk.Button(row2, text="全屏", command=self._toggle_full).pack(side="left", padx=2)
        ttk.Button(row2, text="置顶", command=self._toggle_top).pack(side="left", padx=2)
        ttk.Button(row2, text="截图", command=self._save).pack(side="left", padx=2)

        self.canvas = tk.Canvas(self, bg="#101010", highlightthickness=0, cursor="none")
        self.canvas.pack(side="top", fill="both", expand=True, padx=10, pady=(2, 4))
        self.canvas.bind("<Configure>", lambda e: self._redraw())
        self.canvas.bind("<MouseWheel>", self._wheel)
        # 鼠标位置 → 虚拟屏坐标；点击 → 转发到虚拟屏
        self.canvas.bind("<Motion>", self._on_motion)
        self.canvas.bind("<Button-1>", self._on_click)
        self.canvas.bind("<Button-3>", self._on_click)      # 右键
        self.canvas.bind("<Button-2>", self._on_click)      # 中键
        self.canvas.bind("<Leave>", lambda e: self._clear_cursor())

        foot = ttk.Frame(self, padding=(10, 0, 10, 8))
        foot.pack(side="bottom", fill="x")
        self.status = ttk.Label(foot, text="就绪 · 选择屏幕后点开始", anchor="w")
        self.status.pack(side="left", fill="x", expand=True)

    def _fill_displays(self):
        self.displays = enum_displays() or []
        # 用 Windows API 拿虚拟屏位置，再按位置匹配 mss 屏（设备名编号与 mss 下标不对应）
        vpos = virtual_screen_pos()
        self._virtual_pos = vpos or (0, 0)
        if hasattr(self, "_canvas"):
            self._canvas.config(cursor="none" if vpos else "")
        labels = ["屏幕 %d — %dx%d @(%d,%d)%s" %
                  (i, w, h, x, y, "  ← 虚拟屏" if vpos and (x, y) == vpos else "")
                  for i, w, h, x, y in self.displays]
        self.combo["values"] = labels or ["未检测到屏幕"]
        if labels:
            # 默认选中虚拟屏；没有则退回第一块
            virt = next((i for i, _w, _h, x, y in self.displays
                         if vpos and (x, y) == vpos), 0)
            self.combo.current(virt)
        self.status.config(text=("检测到 %d 块屏幕" % len(labels)) if labels else "未检测到屏幕，请先唤醒虚拟屏")

    def _toggle(self):
        if self.backend.running:
            self.backend.stop()
            self.btn.config(text="▶ 开始")
            self.status.config(text="已停止")
            return
        idx = self.combo.current()
        if idx < 0 or not self.displays:
            messagebox.showwarning("无屏幕", "请先唤醒虚拟屏并刷新列表。", parent=self)
            return
        try:
            fps = int(self.fps.get())
        except ValueError:
            fps = 20
        self.last_error = None
        self.backend.start(idx, fps)
        self.btn.config(text="■ 停止")
        self.status.config(text="正在启动捕获…")

    def _pump(self):
        if self.backend.running:
            if self.backend.error and self.backend.error != self.last_error:
                self.last_error = self.backend.error
                self.status.config(text=self.backend.error)
            while not self.backend.frames.empty():
                try:
                    self.img = self.backend.frames.get_nowait()
                except queue.Empty:
                    break
            if self.backend.failed:
                self.btn.config(text="▶ 开始")
                self.status.config(text=self.backend.error or "捕获失败")
            elif self.img is not None and not self.backend.error:
                mode = "基础（兼容）" if self.backend.mode == "gdi" and self.backend.notice else \
                       ("基础" if self.backend.mode == "gdi" else "高级")
                z = "适应" if self.zoom_mode == "fit" else "%d%%" % int(self.zoom_factor * 100)
                self.status.config(text="监控中 · %dx%d · %s模式 · 缩放 %s" %
                                   (self.img.width, self.img.height, mode, z))
            self._redraw()
        self.after(50, self._pump)

    def _redraw(self):
        self.canvas.delete("all")
        if self.img is None:
            return
        cw, ch = self.canvas.winfo_width(), self.canvas.winfo_height()
        if cw < 10 or ch < 10:
            return
        fit = min(cw / self.img.width, ch / self.img.height)
        scale = fit if self.zoom_mode == "fit" else fit * self.zoom_factor
        size = (max(1, int(self.img.width * scale)), max(1, int(self.img.height * scale)))
        ox, oy = (cw - size[0]) // 2, (ch - size[1]) // 2
        self._draw_origin = (ox, oy)
        self._draw_scale = scale
        try:
            frame = self.img
            # 叠加模拟光标（UU 会把真实光标拉回主屏，所以用虚拟坐标画一个）
            if self._cursor_virtual and getattr(self, "_virtual_pos", None):
                frame = overlay_cursor(frame, self._virtual_pos[0], self._virtual_pos[1],
                                       cursor_pos=self._cursor_virtual)
            thumb = frame.resize(size, Image.Resampling.LANCZOS)
            photo = ImageTk.PhotoImage(thumb)
            self.canvas.create_image(ox + size[0] // 2, oy + size[1] // 2,
                                     image=photo, anchor="center")
            self.canvas.image = photo
            self._draw_err = None
        except Exception as _e:
            # 绘制失败以前被静默吞掉（Image 未导入导致黑屏），这里记一次让故障可见
            sig = "%s: %s" % (type(_e).__name__, _e)
            if sig != getattr(self, "_draw_err", None):
                self._draw_err = sig
                debug("MONITOR DRAW FAIL: %s" % sig)

    def _on_motion(self, event):
        """画布坐标 → 虚拟屏绝对坐标，记录模拟光标位置。"""
        vp = getattr(self, "_virtual_pos", (0, 0))
        ix, iy = self._canvas_to_image(event.x, event.y)
        if ix is None:
            self._cursor_virtual = None
            return
        self._cursor_virtual = (vp[0] + ix, vp[1] + iy)

    def _canvas_to_image(self, cx, cy):
        """画布坐标 → 原始帧内的像素坐标（含缩放/居中偏移）。"""
        if self.img is None:
            return None, None
        ox, oy = self._draw_origin
        scale = self._draw_scale or 1.0
        ix = (cx - ox) / scale
        iy = (cy - oy) / scale
        if not (0 <= ix < self.img.width and 0 <= iy < self.img.height):
            return None, None
        return int(ix), int(iy)

    def _on_click(self, event):
        """把一次完整点击（按下+抬起）原子转发到虚拟屏对应位置。

        关键：DOWN 和 UP 必须在同一次调用里连续发出。旧版把 DOWN 放在
        Button-1、UP 放在 ButtonRelease-1，中间隔着 Tk 事件循环；UU 远程
        会在这个间隙把光标抢回主屏，导致 UP 落在主屏、点击作废。
        """
        import ctypes
        vp = getattr(self, "_virtual_pos", (0, 0))
        ix, iy = self._canvas_to_image(event.x, event.y)
        if ix is None:
            return
        vx, vy = vp[0] + ix, vp[1] + iy
        # event.num: 1=左 2=中 3=右
        num = getattr(event, "num", 1)
        btn = {1: "left", 2: "middle", 3: "right"}.get(num, "left")
        ok, landed = inject_click(vx, vy, btn) if inject_click else (False, (0, 0))
        debug("MONITOR CLICK btn=%s canvas=(%d,%d) -> virtual=(%d,%d) landed=%s ok=%s" %
              (btn, event.x, event.y, vx, vy, landed, ok))

    def _clear_cursor(self):
        self._cursor_virtual = None

    def _wheel(self, event):
        if event.delta > 0:
            self.zoom_in()
        else:
            self.zoom_out()

    def zoom_in(self):
        self.zoom_mode = "custom"
        self.zoom_factor = min(8.0, self.zoom_factor * 1.25)
        self._redraw()

    def zoom_out(self):
        self.zoom_mode = "custom"
        self.zoom_factor = max(0.1, self.zoom_factor / 1.25)
        self._redraw()

    def zoom_fit(self):
        self.zoom_mode = "fit"
        self.zoom_factor = 1.0
        self._redraw()

    def zoom_actual(self):
        # 100% = 1 像素对 1 像素
        self.zoom_mode = "custom"
        if self.img and self.canvas.winfo_width() > 10:
            fit = min(self.canvas.winfo_width() / self.img.width,
                      self.canvas.winfo_height() / self.img.height)
            if fit:
                self.zoom_factor = 1.0 / fit
        self._redraw()

    def _toggle_max(self):
        if self.state() == "zoomed":
            self.state("normal")
            self.max_btn.config(text="最大化")
        else:
            self.state("zoomed")
            self.max_btn.config(text="还原")

    def _toggle_full(self):
        cur = self.attributes("-fullscreen")
        self.attributes("-fullscreen", not cur)

    def _exit_fullscreen(self):
        if self.attributes("-fullscreen"):
            self.attributes("-fullscreen", False)

    def _toggle_top(self):
        self.attributes("-topmost", not self.attributes("-topmost"))

    def _save(self):
        if self.img is None:
            messagebox.showinfo("提示", "还没有画面，请先开始监控。", parent=self)
            return
        os.makedirs(self.save_dir, exist_ok=True)
        path = os.path.join(self.save_dir, time.strftime("监视器_%Y%m%d_%H%M%S.png"))
        self.img.save(path)
        self.status.config(text="已保存: %s" % path)

    def _on_close(self):
        self.backend.stop()
        self.destroy()


# ============================================================
# 主控制中心
# ============================================================
class App:
    def __init__(self, root):
        self.root = root
        self.root.title("VDD 虚拟屏控制中心 v2.0")
        self.root.geometry("920x680")
        self.root.minsize(780, 560)

        self.build, self.disp = windows_build()
        self.monitor_win = None
        self.log = None

        self._style()
        self._build_ui()
        self.refresh_status()

    def _style(self):
        st = ttk.Style()
        try:
            st.theme_use("clam")
        except Exception:
            pass
        st.configure("Title.TLabel", font=("Microsoft YaHei", 17, "bold"))
        st.configure("Sub.TLabel", font=("Microsoft YaHei", 9), foreground="#777777")
        st.configure("H.TLabel", font=("Microsoft YaHei", 11, "bold"))
        st.configure("Go.TButton", font=("Microsoft YaHei", 11, "bold"))
        st.configure("TButton", font=("Microsoft YaHei", 10))
        st.configure("TLabel", font=("Microsoft YaHei", 10))

    def _build_ui(self):
        head = ttk.Frame(self.root, padding=(16, 12, 16, 4))
        head.pack(side="top", fill="x")
        ttk.Label(head, text="VDD 虚拟屏控制中心", style="Title.TLabel").pack(anchor="w")
        ttk.Label(head, text="驱动安装 · 虚拟屏开关与分辨率 · 实时监视器 — 一套界面搞定",
                  style="Sub.TLabel").pack(anchor="w", pady=(2, 0))

        self.status_var = tk.StringVar(value="正在读取系统状态…")
        sf = ttk.LabelFrame(self.root, text=" 当前状态 ", padding=(12, 8))
        sf.pack(side="top", fill="x", padx=16, pady=8)
        ttk.Label(sf, textvariable=self.status_var, wraplength=860,
                  font=("Microsoft YaHei", 9)).pack(anchor="w")
        bf = ttk.Frame(sf)
        bf.pack(fill="x", pady=(6, 0))
        ttk.Button(bf, text="刷新状态", command=self.refresh_status).pack(side="left")
        ttk.Button(bf, text="打开监视器窗口", command=self.open_monitor).pack(side="left", padx=8)

        nb = ttk.Notebook(self.root)
        nb.pack(side="top", fill="both", expand=True, padx=16, pady=(4, 12))
        self.tab_driver = ttk.Frame(nb, padding=14)
        self.tab_screen = ttk.Frame(nb, padding=14)
        self.tab_monitor = ttk.Frame(nb, padding=14)
        nb.add(self.tab_driver, text="  ① 驱动管理  ")
        nb.add(self.tab_screen, text="  ② 虚拟屏控制  ")
        nb.add(self.tab_monitor, text="  ③ 监视器  ")

        self._build_driver_tab()
        self._build_screen_tab()
        self._build_monitor_tab()

    # ---------- Tab 1: 驱动管理 ----------
    def _build_driver_tab(self):
        p = self.tab_driver
        info = ttk.LabelFrame(p, text=" 系统检测 ", padding=12)
        info.pack(fill="x", pady=(0, 10))
        rec = recommend_version(self.build)
        ttk.Label(info, text="Windows: build %s  (%s)" % (self.build or "?", self.disp or "?"),
                  font=("Microsoft YaHei", 10)).pack(anchor="w")
        ttk.Label(info, text="IddCx 对应关系: Win10 22H2→1.5 ｜ Win11 22H2→1.9 ｜ 24H2→1.11",
                  font=("Microsoft YaHei", 9), foreground="#777").pack(anchor="w", pady=(2, 0))
        ttk.Label(info, text="推荐驱动: %s" % rec, style="H.TLabel").pack(anchor="w", pady=(8, 0))

        sel = ttk.LabelFrame(p, text=" 选择并安装驱动 ", padding=12)
        sel.pack(fill="x", pady=(0, 10))
        row = ttk.Frame(sel)
        row.pack(fill="x")
        ttk.Label(row, text="驱动版本:").pack(side="left")
        self.ver = tk.StringVar(value=rec)
        self.ver_combo = ttk.Combobox(row, textvariable=self.ver, state="readonly", width=16,
                                      values=list(DRIVERS.keys()))
        self.ver_combo.pack(side="left", padx=6)
        self.ver_combo.bind("<<ComboboxSelected>>", lambda e: self._update_driver_note())
        self.note_var = tk.StringVar()
        ttk.Label(row, textvariable=self.note_var, wraplength=520,
                  font=("Microsoft YaHei", 9), foreground="#555").pack(side="left", padx=10)
        self._update_driver_note()

        btns = ttk.Frame(sel)
        btns.pack(fill="x", pady=(12, 0))
        ttk.Button(btns, text="↓ 下载驱动到项目目录", command=self.download_driver,
                   style="Go.TButton").pack(side="left")
        ttk.Button(btns, text="⚙ 安装所选驱动", command=self.install_driver).pack(side="left", padx=8)
        ttk.Button(btns, text="打开设备管理器", command=self.open_devmgr).pack(side="left", padx=8)

        guide = ttk.LabelFrame(p, text=" 安装说明（重要） ", padding=12)
        guide.pack(fill="both", expand=True)
        txt = (
            "1. 老系统（Win10 / Win11 21H2~23H2）请选 24.12.24 —— 它最稳，本机就是用它成功的。\n"
            "2. 只有 Win11 24H2（build 26100+）才建议选 26.12.3，可用 HDR / D3D12。\n"
            "3. 点击“安装所选驱动”会弹 UAC，把驱动装入系统驱动库。\n"
            "4. 24.12.24 没有一键安装包：装入库后通常需要再走一次设备管理器\n"
            "   “操作 → 添加旧硬件 → 手动选显示适配器 → 从磁盘安装 → 选 MttVDD.inf”，\n"
            "   虚拟屏设备才会真正出现（这一步 Windows 无法完全自动化）。\n"
            "5. 25.5.2 / 26.12.3 是带 GUI 的安装包，下载后直接以管理员运行 exe 即可。"
        )
        ttk.Label(guide, text=txt, justify="left", font=("Microsoft YaHei", 9),
                  wraplength=850).pack(anchor="nw")

    def _update_driver_note(self):
        d = DRIVERS.get(self.ver.get(), {})
        self.note_var.set(d.get("note", "") + "  (" + d.get("kind", "") + ")")

    def download_driver(self):
        ver = self.ver.get()
        d = DRIVERS[ver]
        dest = os.path.join(app_dir(), DRIVER_DIR_NAME, d["file"])
        if os.path.exists(dest) and not messagebox.askyesno("已存在", "文件已存在，重新下载？\n%s" % dest):
            return
        DownloadDialog(self.root, d["url"], dest, "下载驱动 %s" % ver)

    def install_driver(self):
        ver = self.ver.get()
        d = DRIVERS[ver]
        path = os.path.join(app_dir(), DRIVER_DIR_NAME, d["file"])
        if d["kind"] == "exe":
            if not os.path.exists(path):
                messagebox.showwarning("先下载", "请先点“下载驱动到项目目录”。")
                return
            # 以管理员运行安装包（不能隐藏窗口，否则 UAC 弹不出来）
            threading.Thread(target=lambda: subprocess.run(
                ["powershell.exe", "-NoProfile", "-Command",
                 'Start-Process -FilePath "%s" -Verb RunAs' % path]), daemon=True).start()
            messagebox.showinfo("已启动", "已请求以管理员运行安装包，请在 UAC 弹窗点“是”，然后按安装向导完成。")
            return

        # zip：解压 → 提权 pnputil 安装
        if not os.path.exists(path):
            messagebox.showwarning("先下载", "请先点“下载驱动到项目目录”。")
            return
        extract = os.path.join(app_dir(), DRIVER_DIR_NAME, "v" + ver)
        try:
            os.makedirs(extract, exist_ok=True)
            with zipfile.ZipFile(path) as z:
                z.extractall(extract)
        except Exception as e:
            messagebox.showerror("解压失败", str(e))
            return
        inf = None
        for f in os.listdir(extract):
            if f.lower().endswith(".inf"):
                inf = os.path.join(extract, f)
                break
        if not inf:
            messagebox.showerror("未找到 INF", "解压目录里没有 .inf 文件。")
            return
        if not messagebox.askyesno("确认安装", "即将把驱动装入系统（会弹 UAC）。\n\n%s\n\n继续？" % inf):
            return
        ok, msg = run_admin("install", inf)
        if ok:
            messagebox.showinfo("驱动已入库",
                "驱动已加入系统驱动库。\n\n%s\n\n下一步请点“打开设备管理器”：\n"
                "操作 → 添加旧硬件 → 手动选显示适配器 → 从磁盘安装 → 选这个 INF，\n"
                "完成即可创建虚拟屏设备。" % msg)
        else:
            messagebox.showerror("安装失败", msg)
        self.refresh_status()

    def open_devmgr(self):
        threading.Thread(target=lambda: subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", "Start-Process devmgmt.msc"],
            creationflags=CREATE_NO_WINDOW), daemon=True).start()

    # ---------- Tab 2: 虚拟屏控制 ----------
    def _build_screen_tab(self):
        p = self.tab_screen

        sw = ttk.LabelFrame(p, text=" 虚拟屏开关 ", padding=14)
        sw.pack(fill="x", pady=(0, 12))
        ttk.Label(sw, text="开启 = 启用设备 + 通知驱动建屏；关闭 = 禁用设备节点（两者都会弹 UAC）。",
                  font=("Microsoft YaHei", 9), foreground="#666").pack(anchor="w", pady=(0, 10))
        row = ttk.Frame(sw)
        row.pack(fill="x")
        ttk.Button(row, text="▶ 开启虚拟屏", command=self.wake_screen, style="Go.TButton").pack(side="left")
        ttk.Button(row, text="■ 关闭虚拟屏", command=self.sleep_screen).pack(side="left", padx=10)
        ttk.Button(row, text="仅启用设备", command=self.enable_device).pack(side="left")
        ttk.Button(row, text="仅禁用设备", command=self.disable_device).pack(side="left", padx=10)

        rs = ttk.LabelFrame(p, text=" 分辨率与刷新率 ", padding=14)
        rs.pack(fill="x", pady=(0, 12))
        ttk.Label(rs, text="驱动没有“切分辨率”命令：这里会改配置→重载驱动→用 Windows API 切换。",
                  font=("Microsoft YaHei", 9), foreground="#666").pack(anchor="w", pady=(0, 10))
        row2 = ttk.Frame(rs)
        row2.pack(fill="x")
        ttk.Label(row2, text="分辨率:").pack(side="left")
        st0 = parse_status()
        presets = ["1920x1080", "2560x1440", "1366x768", "1280x720", "3840x2160", "800x600"]
        for r in st0.get("resolutions", []):
            if r not in presets:
                presets.insert(0, r)
        self.res = tk.StringVar(value=presets[0])
        ttk.Combobox(row2, textvariable=self.res, values=presets, width=14).pack(side="left", padx=6)
        ttk.Label(row2, text="刷新率:").pack(side="left", padx=(12, 0))
        self.rate = tk.StringVar(value="60")
        ttk.Combobox(row2, textvariable=self.rate,
                     values=["30", "60", "90", "120", "144", "165", "244"],
                     width=8, state="readonly").pack(side="left", padx=6)
        ttk.Button(row2, text="应用分辨率", command=self.apply_resolution,
                   style="Go.TButton").pack(side="left", padx=(12, 0))
        ttk.Button(row2, text="恢复默认列表", command=self.restore_resolutions).pack(side="left", padx=8)

        tip = ttk.LabelFrame(p, text=" 操作提示 ", padding=14)
        tip.pack(fill="both", expand=True)
        ttk.Label(tip, text=(
            "· 改分辨率只在虚拟屏处于开启状态时有效；若切换失败，会提示你到“设置 → 系统 → 屏幕”手动选。\n"
            "· 配置文件位于 C:\\VirtualDisplayDriver\\vdd_settings.xml，改动前会自动备份到项目 backups\\ 目录。\n"
            "· “仅启用/仅禁用设备”用于驱动卡住时手动复位，正常开关请用上面两个按钮。"
        ), justify="left", font=("Microsoft YaHei", 9), wraplength=850).pack(anchor="nw")

    def wake_screen(self):
        def work():
            ok, msg = run_admin("enable")
            if not ok:
                messagebox.showerror("启用设备失败", msg)
                return
            time.sleep(1)
            sok, _ = pipe_send("SETDISPLAYCOUNT 1")
            time.sleep(2)
            self.root.after(0, lambda: (
                messagebox.showinfo("已开启", "虚拟屏已唤醒。\n管道命令: %s\n请在“设置 → 系统 → 屏幕”确认新屏幕。" %
                                    ("成功" if sok else "未确认")),
                self.refresh_status()))
        threading.Thread(target=work, daemon=True).start()

    def sleep_screen(self):
        def work():
            ok, msg = run_admin("disable")
            self.root.after(0, lambda: (
                messagebox.showinfo("已关闭" if ok else "关闭失败",
                                    "虚拟屏已禁用。" if ok else msg),
                self.refresh_status()))
        threading.Thread(target=work, daemon=True).start()

    def enable_device(self):
        def work():
            ok, msg = run_admin("enable")
            self.root.after(0, lambda: (messagebox.showinfo("结果", msg), self.refresh_status()))
        threading.Thread(target=work, daemon=True).start()

    def disable_device(self):
        def work():
            ok, msg = run_admin("disable")
            self.root.after(0, lambda: (messagebox.showinfo("结果", msg), self.refresh_status()))
        threading.Thread(target=work, daemon=True).start()

    def apply_resolution(self):
        wh = self.res.get().strip()
        m = re.match(r"(\d+)\s*[xX×]\s*(\d+)", wh)
        if not m:
            messagebox.showwarning("格式错误", "分辨率应形如 1920x1080")
            return
        w, h = m.group(1), m.group(2)
        rate = self.rate.get()
        # 备份
        try:
            bdir = os.path.join(app_dir(), "backups")
            os.makedirs(bdir, exist_ok=True)
            import shutil
            shutil.copy(XML_PATH, os.path.join(bdir, "vdd_settings_before_res_%s.xml" %
                                               time.strftime("%Y%m%d-%H%M%S")))
            txt = open(XML_PATH, encoding="utf-8").read()
        except Exception as e:
            messagebox.showerror("读取配置失败", str(e))
            return
        # 把第一个 resolution 改成目标值，并清掉额外的 resolution（只留一种模式，确保生效）
        first = "<resolution>\n            <width>%s</width>\n            <height>%s</height>\n            <refresh_rate>%s</refresh_rate>\n        </resolution>" % (w, h, rate)
        new_txt, n = re.subn(r"<resolution>.*?</resolution>", first, txt,
                             count=1, flags=re.S)
        # 删除其余 resolution 块
        blocks = re.findall(r"<resolution>.*?</resolution>\s*", new_txt, flags=re.S)
        for extra in blocks[1:]:
            new_txt = new_txt.replace(extra, "", 1)
        if n == 0:
            messagebox.showerror("配置格式异常", "未找到 <resolution> 节点。")
            return
        try:
            open(XML_PATH, "w", encoding="utf-8").write(new_txt)
        except Exception as e:
            messagebox.showerror("写入失败", str(e) + "\n（可能需要管理员权限写入该目录）")
            return
        # 重载驱动
        ok, out = pipe_send("RELOAD_DRIVER", timeout=6)
        time.sleep(2)
        # Windows API 直接切换
        name = find_virtual_display_name()
        api_ok, api_msg = (False, "未找到虚拟屏设备名，略过 API 切换")
        if name:
            api_ok, api_msg = set_display_mode(name, int(w), int(h), int(rate))
        self.refresh_status()
        if api_ok:
            messagebox.showinfo("已应用", "分辨率已设为 %s @ %sHz。\n%s\n管道重载: %s" %
                                (wh, rate, api_msg, "成功" if ok else "未确认"))
        else:
            messagebox.showwarning("配置已改，请手动确认",
                "配置已更新并重载驱动，但自动切换未成功：%s\n\n"
                "请到 设置 → 系统 → 屏幕，选中虚拟屏，手动选 %s @ %sHz。" %
                (api_msg, wh, rate))

    def restore_resolutions(self):
        bdir = os.path.join(app_dir(), "backups")
        cands = [f for f in os.listdir(bdir) if f.startswith("vdd_settings_before_res_")] if os.path.isdir(bdir) else []
        if not cands:
            messagebox.showinfo("无备份", "没有找到分辨率改动前的备份。")
            return
        cands.sort()
        src = os.path.join(bdir, cands[0])
        try:
            import shutil
            shutil.copy(src, XML_PATH)
            pipe_send("RELOAD_DRIVER", timeout=6)
            messagebox.showinfo("已恢复", "已从最早的备份恢复分辨率列表。")
            self.refresh_status()
        except Exception as e:
            messagebox.showerror("恢复失败", str(e))

    # ---------- Tab 3: 监视器 ----------
    def _build_monitor_tab(self):
        p = self.tab_monitor
        ttk.Label(p, text="把虚拟屏（或任意屏幕）的画面实时显示在独立窗口里，支持放大 / 缩小 / 最小化 / 最大化 / 全屏 / 置顶 / 截图。",
                  font=("Microsoft YaHei", 10), wraplength=850).pack(anchor="w", pady=(0, 14))
        ttk.Button(p, text="▶ 打开监视器窗口", command=self.open_monitor,
                   style="Go.TButton").pack(anchor="w")
        ttk.Label(p, text=(
            "\n使用步骤：\n"
            "1. 先在“② 虚拟屏控制”里开启虚拟屏。\n"
            "2. 点上面的按钮打开监视器窗口——会自动识别虚拟屏并开始预览，无需手动点开始。\n"
            "3. 画面里会显示一个模拟鼠标光标（跟随你在窗口内的鼠标）。左键/右键点击都会\n"
            "   转发到虚拟屏对应位置，可以直接操作虚拟屏上的图标、打开右键菜单。\n"
            "4. 用“＋/－/适应窗口/100%”缩放画面；用“全屏/置顶/最小化/最大化”控制窗口。\n"
            "5. 按 Esc 退出全屏；“截图”把当前画面存到 “~/虚拟屏截图”。\n"
            "6. 说明：因 UU 远程会抢光标，画面里的是模拟光标；点击转发是真实输入，可正常操作。"
        ), justify="left", font=("Microsoft YaHei", 9), wraplength=850).pack(anchor="nw", pady=(14, 0))

    def open_monitor(self):
        if self.monitor_win is not None and self.monitor_win.winfo_exists():
            self.monitor_win.lift()
            return
        self.monitor_win = MonitorWindow(self.root)

    # ---------- 状态 ----------
    def refresh_status(self):
        st = parse_status()
        self.status_var.set(status_text(st))


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
