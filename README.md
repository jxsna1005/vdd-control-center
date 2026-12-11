# VDD 控制中心 · 虚拟屏监视器

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-blue.svg)](https://www.microsoft.com/windows)

一套给 Windows 用的**虚拟显示器工具箱**：装上虚拟屏、开关它、改分辨率，然后把它的画面实时投到主屏窗口里看——三件事在一个界面里完成。

它本身不造驱动。底层用的是 MikeTheTech 的 [Virtual Display Driver](https://github.com/VirtualDrivers/Virtual-Display-Driver)（MIT），本项目是套在它上面的图形界面与自动化脚本，把原本需要手动查版本、改 XML、敲管道命令、点设备管理器的流程做成了按钮。

---

## 解决什么问题

虚拟显示器（Virtual Display Driver，简称 VDD）能在没有物理面板的情况下给 Windows 增加一块屏幕，远程桌面、串流、多屏办公都用得上。但原版驱动用起来有几个真实的麻烦：

- **版本挑系统**：驱动必须匹配系统的 IddCx 版本，装错版本直接加载崩溃，而版本号和 Windows build 的对应关系并不直观。
- **开关不直观**：驱动管道里把屏幕数设为 0 会被强制改回 1，关不掉屏，得去禁用设备节点（还要过 UAC）。
- **改分辨率要三步**：驱动没有"设分辨率"命令，要改配置文件 → 重载驱动 → 再调 Windows API 切显示模式。
- **容易误伤别的虚拟屏**：装了网易 UU 远程的机器上会多出 `GameViewer Virtual Display Adapter`，瞎操作会改错设备。

本项目把这些坑逐个填掉，做成一套界面和脚本。

## 功能和亮点

| 标签页 | 能做什么 |
|---|---|
| **① 驱动管理** | 自动读 Windows build，推荐匹配版本（老系统 → 24.12.24，Win11 24H2 → 26.12.3），一键下载官方安装包、安装入系统 |
| **② 虚拟屏控制** | 开启 / 关闭虚拟屏，设定分辨率与刷新率，恢复默认；带"仅启用 / 仅禁用设备"手动复位按钮 |
| **③ 监视器** | 实时画面窗口：适应 / 100% / 放大缩小、最小化 / 最大化 / 全屏 / 置顶、一键截图；窗口内点击会转发到虚拟屏对应坐标（键盘不转发） |

**值得注意的几点：**

- **版本匹配内置**：控制中心按系统版本给推荐，避免装错驱动导致崩溃。
- **精确设备识别**：只操作 MikeTheTech 的 VDD，明确排除 UU 远程的 GameViewer 适配器。
- **免开原版控制面板**：唤醒和重载直接走命名管道 `\\.\pipe\MTTVirtualDisplayPipe`。
- **两种抓屏模式**：默认 Windows Graphics Capture（高级），失败自动回退 GDI（基础），状态栏会显示当前模式。
- **可单独分发的监视器**：`vdd_monitor.py` 能独立打包成一个 exe，给不懂 Python 的同事直接双击用。
- **不随仓库分发驱动**：安装包由程序按版本从上游官方 Releases 下载，仓库保持干净、签名不被破坏。

## 快速开始

### 场景 A：我拿到了打包好的 exe

1. 双击 `VDD控制中心.exe`（首次运行 Windows 会提示"未知发布者"，选「更多信息」→「仍要运行」）。
2. **① 驱动管理**：按推荐版本点「下载驱动」→「安装所选驱动」，会弹 UAC。
3. **② 虚拟屏控制**：点「开启虚拟屏」，到 Windows「设置 → 系统 → 屏幕」确认多出一块屏。
4. **③ 监视器**：选那块虚拟屏，点「▶ 开始」就能看到实时画面。

> 不同版本的驱动安装步骤略有差异：用 24.12.24 时，驱动入系统库后还需在「设备管理器 → 操作 → 添加旧硬件 → 从磁盘安装 → 选 MttVDD.inf」手动添加一次设备，虚拟屏才会出现。界面里也有对应提示。

### 场景 B：我想从源码跑 / 自己打包

```bat
:: 1. 装 Python 3.9+（勾选 Add Python to PATH）
:: 2. 装依赖（一次即可）
一键安装.bat

:: 3. 直接运行控制中心
启动控制中心.bat

:: 4. 或打包成独立 exe → dist\VDD控制中心.exe
打包控制中心.bat
```

`启动控制中心.bat` 优先用 `%LOCALAPPDATA%\Programs\Python312\pythonw.exe`，找不到就回退到 PATH 里的 `pythonw`。如果你机器上 Python 装在别处，改这一行即可。

更完整的安装流程、原理和排障见 **[《使用说明.md》](使用说明.md)**，图文版见 **[《虚拟屏驱动安装教程.html》](虚拟屏驱动安装教程.html)**。

## 系统要求与限制

- Windows 10 / 11（x64），Python 3.9+（仅从源码运行时需要）。
- 抓屏优先 Windows Graphics Capture；被监控窗口最小化或独占全屏时会黑屏。
- HDR 屏幕可能偏色（当前按 SDR 处理）。
- 虚拟屏分辨率变更或驱动重启后，点「停止」再「开始」以重建会话。
- 改分辨率依赖 Windows API 切换，失败时会提示到系统显示设置里手动选。

## 使用边界

本工具只用于查看**你有权限访问**的屏幕。若在办公场所等涉及他人的场景使用，请事先告知并取得同意，遵守当地隐私与劳动法规。

监视器的点击转发让它可以作为虚拟屏的操作入口（例如配合远程桌面），但键盘输入不会被转发。项目不隐藏自身、不静默驻留、不绕过系统的捕获提示（如 Windows 的黄色边框）。

## 项目结构

```
vdd_control_center.py   控制中心源码（GUI 入口）
vdd_monitor.py          监视器源码（抓屏后端，可独立运行）
build.py                PyInstaller 打包脚本
一键安装.bat / 一键打包.bat       装依赖 / 生成监视器 exe
启动控制中心.bat / 打包控制中心.bat  运行 / 打包控制中心
*.ps1 / *.bat           驱动开关、提权、计划任务等辅助脚本
使用说明.md             详细使用说明与排障
虚拟屏驱动安装教程.html  驱动安装图文教程
tutorial_images/        教程截图
THIRD_PARTY_NOTICES.md  第三方组件署名与许可
LICENSE                 本项目 MIT 许可证
```

## 与上游的关系

本项目是**独立开发**的工具，**不是** Virtual Display Driver 的官方项目，也未获其作者背书。底层驱动来自 MikeTheTech 的 [Virtual Display Driver](https://github.com/VirtualDrivers/Virtual-Display-Driver)（MIT），本项目只在运行时通过其公开接口调用它，不修改、也不随仓库分发驱动二进制。

完整的第三方署名、许可证原文与致谢名单见 **[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)**。

## 许可与贡献

- 本项目源码：[MIT License](LICENSE)。
- 欢迎 Issue 与 Pull Request；提交前请确保不引入任何未署名的第三方二进制或代码片段。
