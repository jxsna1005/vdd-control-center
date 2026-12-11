#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
虚拟屏监视器 v1.0 · 办公族友好版

把指定的 Windows 显示器（含虚拟显示器）画面实时投影到主屏窗口。
捕获优先使用 Windows Graphics Capture，失败自动回退 GDI。

Windows 10/11，Python 3.9+。
依赖: pip install windows-capture pillow mss numpy
"""

import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox

try:
    import numpy as np
    from PIL import Image, ImageTk
except ImportError:
    try:
        from tkinter import messagebox as _mb
        _mb.showerror("启动失败", "缺少依赖库。\n请运行一键安装.bat，或联系管理员。")
    except Exception:
        pass
    sys.exit(1)

IS_WINDOWS = sys.platform == "win32"


def enum_displays():
    """返回 [(序号, 宽, 高, 左, 上), ...]，序号从 0 开始，与 WGC monitor_index 一致。"""
    try:
        import mss
    except ImportError:
        return []
    with mss.mss() as sct:
        out = []
        for i, m in enumerate(sct.monitors[1:]):
            out.append((i, m["width"], m["height"], m["left"], m["top"]))
        return out


def to_image(arr):
    """numpy BGRA/RGBA 数组转 PIL Image，独立拷贝避免底层帧释放后失效。"""
    a = np.asarray(arr)
    if a.ndim == 3 and a.shape[2] == 4:
        if a.dtype == np.float16:
            a = (np.clip(a.astype(np.float32), 0.0, 1.0) * 255.0).astype(np.uint8)
        rgb = a[:, :, [2, 1, 0]].copy()
        return Image.fromarray(rgb, "RGB")
    if a.ndim == 3 and a.shape[2] == 3:
        return Image.fromarray(a[:, :, :3].copy(), "RGB")
    return None


def gdi_frame(shot):
    """从 mss 截图显式取 BGRA 字节，避免依赖 __array__ 协议。"""
    return np.frombuffer(shot.bgra, dtype=np.uint8).reshape(shot.height, shot.width, 4)


# ---------- 鼠标指针叠加（GDI 抓屏默认不含光标） ----------
if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    class _BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
                    ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
                    ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                    ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                    ("biClrImportant", wintypes.DWORD)]

    class _BITMAPINFO(ctypes.Structure):
        _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]

    class _ICONINFO(ctypes.Structure):
        _fields_ = [("fIcon", wintypes.BOOL), ("xHotspot", wintypes.DWORD),
                    ("yHotspot", wintypes.DWORD), ("hbmMask", wintypes.HBITMAP),
                    ("hbmColor", wintypes.HBITMAP)]

    class _CURSORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD),
                    ("hCursor", wintypes.HANDLE), ("ptScreenPos", wintypes.POINT)]


def system_cursor():
    """返回 (hCursor, screen_x, screen_y)；光标隐藏/调用失败返回 None。"""
    if not IS_WINDOWS:
        return None
    u32 = ctypes.windll.user32
    ci = _CURSORINFO()
    ci.cbSize = ctypes.sizeof(ci)
    if not u32.GetCursorInfo(ctypes.byref(ci)):
        return None
    if not (ci.flags & 0x1):   # CURSOR_SHOWING
        return None
    return ci.hCursor, int(ci.ptScreenPos.x), int(ci.ptScreenPos.y)


def overlay_cursor(img, left=0, top=0, cursor_pos=None):
    """把系统鼠标指针合成进 PIL 图像；left/top 为该屏在虚拟桌面中的位置。
    cursor_pos 可指定光标的屏幕绝对坐标（用于模拟光标），None 则用真实系统光标。
    光标不在该屏内则原样返回。"""
    if img is None:
        return img
    if cursor_pos is not None:
        # 模拟光标：始终用标准箭头句柄，不依赖易变的系统光标（UU 会临时隐藏/替换它）
        hcur = ctypes.windll.user32.LoadCursorW(0, 32512)  # IDC_ARROW
        sx, sy = cursor_pos
    else:
        info = system_cursor()
        if info is None:
            return img
        hcur, sx, sy = info
    if not hcur:
        return img
    lx, ly = sx - left, sy - top
    if not (0 <= lx < img.width and 0 <= ly < img.height):
        return img
    try:
        u32, g32 = ctypes.windll.user32, ctypes.windll.gdi32
        # 取光标热点，DrawIconEx 的定位点是左上角
        ii = _ICONINFO()
        hx = hy = 0
        if u32.GetIconInfo(hcur, ctypes.byref(ii)):   # GetIconInfo 属于 user32
            hx, hy = int(ii.xHotspot), int(ii.yHotspot)
            if ii.hbmMask:
                g32.DeleteObject(ii.hbmMask)
            if ii.hbmColor:
                g32.DeleteObject(ii.hbmColor)
        # 关键：64 位句柄必须声明指针型 restype/argtypes，否则 ctypes 默认
        # 按 c_int 截断，句柄值超 2^31 会抛 OverflowError（被 except 吞掉→光标画不出）
        c_void_p = ctypes.c_void_p
        u32.GetDC.restype = c_void_p
        u32.GetDC.argtypes = [c_void_p]
        u32.GetIconInfo.argtypes = [c_void_p, ctypes.POINTER(_ICONINFO)]
        g32.CreateDIBSection.restype = c_void_p
        g32.CreateDIBSection.argtypes = [c_void_p, ctypes.POINTER(_BITMAPINFO),
                                         wintypes.UINT, ctypes.POINTER(c_void_p),
                                         c_void_p, wintypes.DWORD]
        g32.CreateCompatibleDC.restype = c_void_p
        g32.CreateCompatibleDC.argtypes = [c_void_p]
        g32.SelectObject.restype = c_void_p
        g32.SelectObject.argtypes = [c_void_p, c_void_p]
        g32.DeleteObject.argtypes = [c_void_p]
        g32.DeleteDC.argtypes = [c_void_p]
        u32.ReleaseDC.argtypes = [c_void_p, c_void_p]
        u32.DrawIconEx.argtypes = [c_void_p, ctypes.c_int, ctypes.c_int, c_void_p,
                                   ctypes.c_int, ctypes.c_int, wintypes.UINT,
                                   c_void_p, wintypes.UINT]

        w, h = img.width, img.height
        bi = _BITMAPINFO()
        bi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bi.bmiHeader.biWidth = w
        bi.bmiHeader.biHeight = -h        # 自上而下，匹配 PIL 行序
        bi.bmiHeader.biPlanes = 1
        bi.bmiHeader.biBitCount = 32
        bi.bmiHeader.biCompression = 0    # BI_RGB
        ptr = c_void_p()
        hdc = u32.GetDC(0)
        hbmp = g32.CreateDIBSection(hdc, ctypes.byref(bi), 0,
                                    ctypes.byref(ptr), None, 0)
        if not hbmp:
            u32.ReleaseDC(0, hdc)
            return img
        memdc = g32.CreateCompatibleDC(hdc)
        old = g32.SelectObject(memdc, hbmp)
        arr = np.asarray(img.convert("RGB"))
        buf = np.empty((h, w, 4), dtype=np.uint8)
        buf[:, :, 0] = arr[:, :, 2]   # B
        buf[:, :, 1] = arr[:, :, 1]   # G
        buf[:, :, 2] = arr[:, :, 0]   # R
        buf[:, :, 3] = 255
        ctypes.memmove(ptr, buf.ctypes.data, buf.nbytes)
        u32.DrawIconEx(memdc, lx - hx, ly - hy, hcur, 0, 0, 0, None, 3)  # DI_NORMAL
        ctypes.memmove(buf.ctypes.data, ptr, buf.nbytes)
        g32.SelectObject(memdc, old)
        g32.DeleteDC(memdc)
        g32.DeleteObject(hbmp)
        u32.ReleaseDC(0, hdc)
        rgb = np.empty((h, w, 3), dtype=np.uint8)
        rgb[:, :, 0] = buf[:, :, 2]
        rgb[:, :, 1] = buf[:, :, 1]
        rgb[:, :, 2] = buf[:, :, 0]
        return Image.fromarray(rgb, "RGB")
    except Exception:
        return img


# ---------- 鼠标点击注入（供监视器窗口把点击转发到虚拟屏） ----------
if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                    ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_void_p)]

    class _INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("mi", _MOUSEINPUT)]

    class _POINT(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


def inject_click(x, y, button="left", retries=4):
    """把一次完整点击（按下+抬起）注入到屏幕绝对坐标 (x, y)。

    要点（UU 远程环境实测）：
      - 必须用 SendInput 一次性提交 DOWN+UP。旧的 mouse_event 分开调用会被
        UU 的鼠标钩子拦截/重定向，导致点击落在主屏。
      - 定位用 SetCursorPos（多屏下 ABSOLUTE 归一化会偏一半，不能用）。
      - UU 会间歇性把光标抢回主屏（约 20% 概率）。注入后读回位置校验，
        被抢回则重试，把成功率提到接近 100%。
    返回 (是否落在目标, 实际落点)。
    """
    if not IS_WINDOWS:
        return False, (0, 0)
    u32 = ctypes.windll.user32
    down, up = {"left": (0x0002, 0x0004),
                "right": (0x0008, 0x0010),
                "middle": (0x0020, 0x0040)}.get(button, (0x0002, 0x0004))

    def _at_target():
        p = _POINT()
        u32.GetCursorPos(ctypes.byref(p))
        return p.x, p.y

    last = (0, 0)
    for _ in range(max(1, retries)):
        u32.SetCursorPos(int(x), int(y))
        # 原子提交 DOWN + UP
        ins = (_INPUT * 2)(
            _INPUT(type=0, mi=_MOUSEINPUT(dwFlags=down)),
            _INPUT(type=0, mi=_MOUSEINPUT(dwFlags=up)),
        )
        u32.SendInput(2, ins, ctypes.sizeof(_INPUT))
        last = _at_target()
        if abs(last[0] - x) <= 3 and abs(last[1] - y) <= 3:
            return True, last
        # 被 UU 抢回，稍等片刻重试
        time.sleep(0.04)
    return False, last


class CaptureBackend:
    """捕获后端：优先 WGC，回退 GDI。帧为 PIL Image。"""

    def __init__(self):
        self.running = False
        self.frames = queue.Queue(maxsize=2)
        self.error = None
        self.notice = None   # 非致命提示（如 WGC 回退），不占用错误状态栏
        self.mode = None
        self.failed = False
        self._thread = None
        self._stop = None
        self._control = None
        self._last_ts = 0.0
        self.min_interval = 0.0

    def start(self, monitor_index, fps=20):
        self.stop()
        self.running = True
        self.error = None
        self.notice = None
        self.mode = None
        self.failed = False
        self.min_interval = 1.0 / max(1, min(60, fps))
        self._thread = threading.Thread(
            target=self._run, args=(monitor_index,), daemon=True
        )
        self._thread.start()

    def stop(self):
        self.running = False
        if self._stop is not None:
            try:
                self._stop()
            except Exception:
                pass
            self._stop = None

    def _publish(self, image):
        if image is None:
            return
        now = time.monotonic()
        if now - self._last_ts < self.min_interval:
            return
        self._last_ts = now
        # 回退提示是非致命通知：记到 notice，清空 error，避免状态栏一直显示红字
        if self.error and self.error.startswith("高级捕获不可用"):
            self.notice = "基础模式（兼容）"
            self.error = None
        while not self.frames.empty():
            try:
                self.frames.get_nowait()
            except queue.Empty:
                break
        self.frames.put(image)

    def _run(self, monitor_index):
        if IS_WINDOWS:
            try:
                self._run_wgc(monitor_index)
                return
            except Exception as e:
                self.error = f"高级捕获不可用，已切换基础模式：{e}"
        try:
            self._run_gdi(monitor_index)
        except Exception as e:
            self.error = f"捕获失败：{e}"
            self.running = False
            self.failed = True

    def _run_wgc(self, monitor_index):
        from windows_capture import WindowsCapture

        capture = WindowsCapture(
            cursor_capture=True,
            draw_border=False,
            monitor_index=monitor_index,
            window_name=None,
        )

        @capture.event
        def on_frame_arrived(frame, control):
            if not self.running:
                control.stop()
                return
            try:
                self._publish(to_image(frame.frame_buffer))
            except Exception:
                pass

        @capture.event
        def on_closed():
            if self.running:
                self.error = "捕获会话被系统关闭，请重新开始监控"
            self.running = False

        self.mode = "wgc"
        control = capture.start_free_threaded()
        self._control = control
        self._stop = lambda: control.stop()
        control.wait()

    def _run_gdi(self, monitor_index):
        import mss

        with mss.mss() as sct:
            if monitor_index + 1 >= len(sct.monitors):
                raise ValueError("显示器序号超出范围")
            monitor = sct.monitors[monitor_index + 1]
            self.mode = "gdi"
            while self.running:
                shot = sct.grab(monitor)
                self._publish(to_image(gdi_frame(shot)))
                time.sleep(self.min_interval)


class App:
    def __init__(self, root):
        self.root = root
        self.root.title("虚拟屏监视器")
        self.root.geometry("1040x720")
        self.root.minsize(720, 480)

        self.backend = CaptureBackend()
        self.displays = enum_displays()
        self.img = None
        self.last_error = None
        self.save_dir = os.path.join(os.path.expanduser("~"), "虚拟屏截图")

        self._style()
        self._build_ui()
        self._fill_displays()
        self.root.after(50, self._pump)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _style(self):
        st = ttk.Style()
        try:
            st.theme_use("clam")
        except Exception:
            pass
        st.configure("Title.TLabel", font=("Microsoft YaHei", 18, "bold"))
        st.configure("Sub.TLabel", font=("Microsoft YaHei", 9), foreground="#666666")
        st.configure("Step.TLabel", font=("Microsoft YaHei", 11, "bold"))
        st.configure("Norm.TLabel", font=("Microsoft YaHei", 10))
        st.configure("Go.TButton", font=("Microsoft YaHei", 12, "bold"))
        st.configure("Big.TButton", font=("Microsoft YaHei", 10))
        st.configure("TComboBox", font=("Microsoft YaHei", 10))
        st.configure("TCheckbutton", font=("Microsoft YaHei", 10))

    def _build_ui(self):
        head = ttk.Frame(self.root, padding=(16, 12, 16, 6))
        head.pack(side="top", fill="x")
        ttk.Label(head, text="虚拟屏监视器", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            head,
            text="把选中的屏幕实时显示在这个窗口里，可拖动、可缩放、可置顶",
            style="Sub.TLabel",
        ).pack(anchor="w", pady=(2, 0))

        ctrl = ttk.LabelFrame(self.root, text=" 操作步骤 ", padding=12)
        ctrl.pack(side="top", fill="x", padx=16, pady=8)

        row1 = ttk.Frame(ctrl)
        row1.pack(fill="x", pady=(0, 10))
        ttk.Label(row1, text="第 1 步  选择要监控的屏幕", style="Step.TLabel").pack(side="left")
        self.combo = ttk.Combobox(row1, state="readonly", width=52)
        self.combo.pack(side="left", padx=(12, 6))
        ttk.Button(row1, text="重新检测", command=self._fill_displays, style="Big.TButton").pack(side="left")

        row2 = ttk.Frame(ctrl)
        row2.pack(fill="x")
        ttk.Label(row2, text="第 2 步  开始监控", style="Step.TLabel").pack(side="left")
        self.btn = ttk.Button(row2, text="▶  开始监控", command=self._toggle, style="Go.TButton", width=18)
        self.btn.pack(side="left", padx=(12, 12))
        ttk.Label(row2, text="刷新速度:", style="Norm.TLabel").pack(side="left")
        self.fps = ttk.Combobox(row2, values=["10", "15", "20", "30"], width=5, state="readonly")
        self.fps.set("20")
        self.fps.pack(side="left", padx=4)
        self.top_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(row2, text="窗口始终在最前面", variable=self.top_var,
                        command=self._apply_top).pack(side="left", padx=(16, 0))

        self.canvas = tk.Canvas(self.root, bg="#1b1b1b", highlightthickness=0)
        self.canvas.pack(side="top", fill="both", expand=True, padx=16, pady=(4, 6))
        self.canvas.bind("<Configure>", lambda e: self._redraw())

        foot = ttk.Frame(self.root, padding=(16, 0, 16, 12))
        foot.pack(side="bottom", fill="x")
        self.status = ttk.Label(foot, text="就绪 · 请先选择屏幕，再点开始监控",
                                style="Norm.TLabel", anchor="w")
        self.status.pack(side="left", fill="x", expand=True)
        ttk.Button(foot, text="保存当前画面", command=self._save, style="Big.TButton").pack(side="left", padx=4)
        ttk.Button(foot, text="打开截图文件夹", command=self._open_folder, style="Big.TButton").pack(side="left", padx=4)

        self._apply_top()

    def _apply_top(self):
        self.root.attributes("-topmost", bool(self.top_var.get()))

    def _fill_displays(self):
        self.displays = enum_displays()
        labels = [
            f"屏幕 {i} — {w}×{h}   位置 ({x}, {y})"
            for i, w, h, x, y in self.displays
        ]
        self.combo["values"] = labels or ["未检测到显示器"]
        if labels:
            self.combo.current(0)
            self.status.config(text=f"检测到 {len(labels)} 块屏幕，请确认要监控哪一块")

    def _toggle(self):
        if self.backend.running:
            self.backend.stop()
            self.btn.config(text="▶  开始监控")
            self.status.config(text="已停止监控")
            return
        if not self.displays:
            messagebox.showwarning(
                "未检测到屏幕",
                "没有找到可用的显示器。\n请确认已安装虚拟显示驱动，并刷新列表。",
            )
            return
        idx = self.combo.current()
        if idx < 0:
            return
        try:
            fps = int(self.fps.get())
        except ValueError:
            fps = 20
        self.last_error = None
        self.backend.start(idx, fps)
        self.btn.config(text="■  停止监控")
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
                self.btn.config(text="▶  开始监控")
                self.status.config(text=self.backend.error or "捕获已停止")
            elif self.img is not None and not self.backend.error:
                mode = "基础模式" if self.backend.mode == "gdi" else "高级模式"
                self.status.config(
                    text=f"监控中 · 屏幕 {self.combo.current()} · {self.img.width}×{self.img.height} · {mode}"
                )
            self._redraw()
        self.root.after(50, self._pump)

    def _redraw(self):
        self.canvas.delete("all")
        if self.img is None:
            return
        cw = self.canvas.winfo_width()
        ch = self.canvas.winfo_height()
        if cw < 10 or ch < 10:
            return
        scale = min(cw / self.img.width, ch / self.img.height)
        size = (max(1, int(self.img.width * scale)), max(1, int(self.img.height * scale)))
        thumb = self.img.resize(size, Image.Resampling.LANCZOS)
        photo = ImageTk.PhotoImage(thumb)
        self.canvas.create_image(cw // 2, ch // 2, image=photo, anchor="center")
        self.canvas.image = photo

    def _save(self):
        if self.img is None:
            messagebox.showinfo("提示", "当前还没有画面，请先开始监控。")
            return
        os.makedirs(self.save_dir, exist_ok=True)
        path = os.path.join(self.save_dir, time.strftime("屏幕画面_%Y%m%d_%H%M%S.png"))
        self.img.save(path)
        self.status.config(text=f"已保存：{path}")

    def _open_folder(self):
        os.makedirs(self.save_dir, exist_ok=True)
        if IS_WINDOWS:
            os.startfile(self.save_dir)
        else:
            messagebox.showinfo("截图文件夹", self.save_dir)

    def _on_close(self):
        self.backend.stop()
        self.root.destroy()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
