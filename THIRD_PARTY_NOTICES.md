# 第三方组件声明

本项目由本人独立编写的图形界面与自动化脚本组成，并在运行时依赖下列第三方开源组件。本文件用于说明各组件的来源、许可与署名，履行相应许可证的署名义务。

---

## 1. Virtual Display Driver（虚拟显示驱动）

这是本项目的底层驱动内核，本项目**并未修改其源码**，仅通过其公开的命名管道接口（`\\.\pipe\MTTVirtualDisplayPipe`）和官方安装包与其交互。

- 项目主页：https://github.com/VirtualDrivers/Virtual-Display-Driver
- 创建与维护者：MikeTheTech
- 版权声明：Copyright (c) 2024 Virtual Display
- 许可证：MIT License（全文见下）
- 在本项目中的使用方式：控制中心按 Windows 版本向用户推荐并下载其官方 Release 中的驱动安装包；仓库内**不随附**任何驱动二进制文件（`.dll` / `.inf` / `.cat` / 安装包）。

上游致谢名单（依其 README 所载，在此一并保留）：

- Jocke —— 脚本、EDID 集成与安装器工作
- Bud —— 早期驱动开发
- @ye4241 —— WinGet 打包
- Roshkins —— 原始仓库
- Baloukj —— 8-bit / 10-bit 支持
- Anakngtokwa —— 定位驱动源码
- AKATrevorJay —— 高分辨率 EDID
- LexTrack —— MiniScreenRecorder
- Lune Studios —— 32-bit 浮点音频工作
- 微软 Indirect Display Driver 样例 —— 驱动构建基础
- SignPath.io / SignPath Foundation —— 免费 Windows 代码签名与证书

### 上游 MIT 许可证原文

```
MIT License

Copyright (c) 2024 Virtual Display

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

---

## 2. 运行时 Python 依赖

以下依赖由 `一键安装.bat` 通过 pip 安装，本项目不修改也不随仓库分发其源码，各库按其自身许可证使用：

| 依赖 | 用途 | 许可证 |
|---|---|---|
| windows-capture | Windows Graphics Capture 抓屏后端 | MIT |
| Pillow | 图像处理 | HPND |
| mss | GDI 基础抓屏回退 | MIT |
| numpy | 图像数组处理 | BSD-3-Clause |
| PyInstaller | 打包为 exe（仅开发时使用） | GPL-2.0-or-later with exception |

各依赖完整许可证文本可在其安装包或项目主页查看。若你重新分发打包后的可执行文件，请自行核对所含依赖的许可证要求。

---

## 3. 商标与非背书声明

"Virtual Display Driver"、"MikeTheTech" 及相关名称为其各自权利人的标识。本项目为独立开发的第三方工具，**并非**上游项目的官方项目，也未获得其作者的背书或赞助。本仓库使用这些名称仅用于准确说明技术来源与致谢。
