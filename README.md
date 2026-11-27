# OpsDeck · 小工具合集（重建版）

基于 Python 和 Tkinter 的运维小工具合集，可在有图形界面的 Windows、Linux 和 macOS 上运行。
左侧栏切换工具，右侧为工具内容区，底部是全局日志面板。

## 从源码运行

使用 Python 3.10 或更新版本，并确保 Python 带有 Tkinter。在 Ubuntu 22.04 上可用 `sudo apt install python3-tk` 安装 Tkinter。

在项目目录下创建虚拟环境，安装依赖并启动。

Linux / macOS

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python opsdeck.py
```

Windows（PowerShell）

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe opsdeck.py
```

请从桌面图形会话启动。首次启动会在程序目录生成 `opsdeck_config.json`，可在左侧「配置」中编辑，保存即生效。该文件可能包含 SSH 凭据，请保存在本机。

Ubuntu 22.04 上如需使用 Ping 和路由跟踪，可安装 `iputils-ping` 和 `traceroute`。创建虚拟环境需要 `python3-venv`。

## 内置工具

| 工具 | 说明 |
| --- | --- |
| 服务器运维 | 服务状态卡片、启动/停止/重启、自启动开关、日志导出、服务发现 |
| 主机资源 | CPU / 内存 / 负载 / 磁盘 / 运行时间，SSH 采集 /proc 数据 |
| 网络检查 | 服务器 Ping + TCP 端口连通性、NTP 时钟同步检查 |
| 网络设备 | 摄像头、交换机等独立设备连通性管理 |
| SSH 命令 | 选服务器、输命令（可选 sudo）、查看输出 |
| TCP/UDP 测试 | 客户端连接或本机起服务端，收发内容按编码（UTF-8/GBK/ASCII）或 Hex 显示 |
| 网段扫描 | 对 CIDR 网段（如 192.168.1.0/24）做 ICMP 存活探测，方块矩阵显示通不通 |
| 持续 Ping | 对目标持续探测，实时延迟曲线、丢包率、最小/平均/最大统计 |
| 路由跟踪 | tracert / traceroute 逐跳显示路径，超时高亮 |
| 串口调试 | COM 口收发，波特率/数据位/校验/停止位可配，HEX 与多编码显示 |
| 端口扫描 | 单主机 TCP connect 扫描（范围或列表），识别常见服务端口 |
| SFTP 传输 | 本地/远程双栏浏览，双击或按钮上传下载，带进度显示 |
| 运维手册 | 内置帮助，支持同目录 `opsdeck_manual.md` 覆盖与关键词搜索 |

## 扩展新工具（插件机制）

在程序目录下建 `tools/` 文件夹，放入任意 `.py` 文件并定义 `TOOL` 即可自动加载，
无需修改主程序：

```python
# tools/my_tool.py
import tkinter as tk
from opsdeck import ToolBase, BG, TEXT, FONT

class MyTool(ToolBase):
    key = 'my'            # 唯一标识（与内置工具冲突会被跳过）
    title = '我的工具'     # 左侧栏显示名

    def build(self, parent):          # 必需：构建界面
        tk.Label(parent, text='Hello', bg=BG, fg=TEXT,
                 font=(FONT, 12)).pack(padx=20, pady=20)

    def on_show(self):                # 可选：切换到本工具时
        pass

    def on_tick(self):                # 可选：每 10 秒（self.visible 为 True）
        pass

    def reload(self):                 # 可选：配置热重载后
        pass

TOOL = MyTool
```

外部工具可使用主程序中的 `ToolBase`、`tk`、`APP_TITLE`、`BG/CARD/TEXT/MUTED/ACCENT`、
`FlatButton` 等组件与常量，也可通过 `self.app.log()`、`self.app.q` 与主窗口交互。

## 配置说明

可参考 `opsdeck_config.example.json`。各服务器支持独立 SSH 账号和 sudo 模式（`none`、`nopasswd`、`password`）。
