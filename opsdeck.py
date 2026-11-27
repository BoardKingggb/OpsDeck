"""
OpsDeck · 小工具合集

按 OpsDeck 1.3.0 反编译源码重建，并重构为「左侧导航 + 右侧内容」的小工具合集架构。
每个功能是一个独立的工具插件（ToolBase 子类），在左侧栏切换；
后续扩展只需在 tools/ 目录新增一个定义 TOOL 的 .py 文件即可。

内置工具：服务器运维 / 主机资源 / 网络检查 / 网络设备 / SSH 命令 / 运维手册。
跨平台（Windows / Linux / macOS），Python 3.8+，依赖 paramiko。
"""

import copy
import datetime
import ipaddress
import json
import os
import queue
import re
import shlex
import socket
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import tkinter as tk
from tkinter import messagebox, filedialog, ttk

import paramiko

from opsdeck_features import (
    log_command, unit_key, discover_services, merge_discovered_services,
    RESOURCE_COMMAND, parse_resources, sudo_command, SUDO_MODES,
)

APP_NAME = 'OpsDeck'
APP_TITLE = 'OpsDeck · 小工具合集'
APP_VERSION = '1.3.0'

DOC_TEXT = '''# OpsDeck 小工具合集

## 开始使用
在左侧栏「⚙ 配置」中添加 Linux 服务器（IP + SSH 用户名/密码）及服务。首次运行没有任何预置服务器。
左侧栏切换各工具：服务器运维、主机资源、网络检查、网络设备、SSH 命令、SFTP 传输、TCP/UDP 测试、网段扫描、持续 Ping、路由跟踪、串口调试、端口扫描、运维手册。
支持 systemd、Docker 容器，以及只读进程监测；当前支持 IPv4 地址。

## 服务操作
使用「操作 ▾」菜单查看状态、最近日志、自启动设置，或启动、停止、重启服务。
设置 systemd 开机自启动不会立即启动服务；取消也不会立即停止服务。
Docker 的自启动策略为 unless-stopped，依赖 Docker 引擎自身开机启动。
只读进程只显示状态，不提供启停操作。

## 普通账号与 sudo
使用 ubuntu 等普通账号时，在该服务器的表单中填写 SSH 用户名/密码，并勾选「使用 sudo」，选择「密码 sudo」或「免密 sudo」。
密码模式默认复用 SSH 密码，也可取消勾选并填写独立 sudo 密码；免密模式要求服务器事先配置 NOPASSWD。
服务启停、自启动设置、systemd 日志以及 Docker 操作会按设置提权；系统状态查询和主机资源采集保持普通权限。
sudo 密码通过加密 SSH 通道的标准输入传递，不放入命令参数；独立密码与 SSH 密码一样保存在本地配置文件。
工具不会赋予账号新的服务器权限。账号无 sudo 授权、密码错误或服务器要求交互终端时会提示失败，需要服务器管理员调整授权。

## 日志导出
在「操作 → 查看/导出日志」中选择最多 1 到 50000 行，以及最近 1 小时、24 小时、7 天或不限时间。
结果窗口可复制或导出 UTF-8 .log / .txt。导出的是此次查询结果，不代表服务器上完整历史日志。

## 服务发现
在服务器运维工具点击「发现服务」，选择 systemd 或 Docker 并扫描。扫描是只读操作，勾选后点击「加入管理并保存」才写入本机配置。
systemd 默认显示已配置、本地自定义和常见业务候选，系统及其他服务默认隐藏；可搜索或勾选「显示全部系统服务」。分类不保证准确。
模板单元需要实际实例名称，不可直接加入。Docker 同时列出运行和停止的容器。发现功能需要服务器上相应命令和读取权限。

## 主机资源
打开主机资源工具查看 CPU、内存、1/5/15 分钟负载、CPU 核数、运行时间及磁盘挂载点。
可每 10 秒自动刷新，CPU 采用约 1 秒的两次计数差采样。通过 SSH 读取 Linux /proc、df 和 getconf，不需要部署采集代理。
资源使用率达到 90% 显示红色；部分采集失败会显示不可用项，整次失败时清空旧数据显示错误。

## SSH 命令
在 SSH 命令工具中选择服务器，输入任意命令执行（可勾选 sudo），输出显示在下方面板。
用于临时检查与调试；频繁使用的操作请配置为服务或使用其他工具。

## 配置和文档
opsdeck_config.json 保存在程序旁边；请为它设置合适的本机文件访问权限，SSH 密码保存在此文件中。
同目录存在旧版 ddg_config.json 时可兼容读取，保存到新文件，原文件保留。
在程序旁放置 opsdeck_manual.md，可替换本帮助内容，点击「重新加载」生效。
网络检查支持 ping、TCP 端口和 chrony 时间源；服务操作通过 SSH 执行。

## 独立网络设备
在「配置 → 网络设备」添加摄像头、交换机等，只需名称、IPv4 地址、TCP 端口，无需 SSH 或 sudo。
可单独关闭设备的 Ping 检查。勾选自动检查后每 15 秒探测一次，与服务器网络检查共享自动开关。
设备不参与服务器服务管理。端口连通性类似 telnet 检查，不能证明视频正常出图；此版本不检测 UDP。

## 扩展工具
在程序旁创建 tools/ 目录，放入定义 TOOL 的 .py 文件即可新增左侧栏工具，无需改动主程序。
'''

REFRESH_SEC = 10
NET_REFRESH_SEC = 15
CONFIG_FILE = 'opsdeck_config.json'

BG = '#f2f4f8'
CARD = '#ffffff'
ACCENT = '#2f80ed'
ACCENT_D = '#1b63c7'
GREEN = '#27ae60'
RED = '#eb5757'
YELLOW = '#f2c94c'
GREY = '#bdbdbd'
TEXT = '#1f2937'
MUTED = '#9ca3af'

SIDEBAR_BG = '#17243e'
SIDEBAR_FG = '#c7d3e8'
SIDEBAR_HOVER = '#233452'
SIDEBAR_LINE = '#2b3d63'

IS_WINDOWS = sys.platform == 'win32'
IS_MACOS = sys.platform == 'darwin'

# 界面字体：Windows 微软雅黑，macOS 苹方，Linux 常见 CJK 字体；缺失时 tkinter 自动回退
if IS_WINDOWS:
    FONT = 'Microsoft YaHei UI'
elif IS_MACOS:
    FONT = 'PingFang SC'
else:
    FONT = 'Noto Sans CJK SC'

# Linux 上按实际已安装的字体挑选第一个可用的中文字体，避免系统缺字体时界面变方框
_LINUX_FONT_CANDIDATES = ('Noto Sans CJK SC', 'Noto Sans CJK', 'Noto Sans SC',
                          'Source Han Sans SC', 'Source Han Sans CN', 'Source Han Sans',
                          'WenQuanYi Micro Hei', 'WenQuanYi Zen Hei',
                          'Droid Sans Fallback', 'AR PL UMing CN', 'SimSun')


def resolve_font(root):
    """运行时解析字体；root 为已创建的 Tk。返回应使用的字体名，并同步全局 FONT。"""
    global FONT
    if IS_WINDOWS or IS_MACOS:
        return FONT
    try:
        import tkinter.font as tkfont
        families = set(tkfont.families(root))
        for cand in _LINUX_FONT_CANDIDATES:
            if cand in families:
                FONT = cand
                return FONT
    except Exception:
        pass
    return FONT

DEFAULT_CONFIG = {
    'ssh_user': 'root',
    'ssh_pass': '',
    'servers': [],
    'net_ports': {},
    'ntp_checks': [],
    'network_devices': [],
}


def _base_dir():
    """exe 模式下取 exe 所在目录，脚本模式取脚本所在目录。"""
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def load_config():
    """优先读取通用配置，兼容同目录旧配置；不搜索不确定的工作目录。"""
    target = os.path.join(_base_dir(), CONFIG_FILE)
    candidates = [target, os.path.join(_base_dir(), 'ddg_config.json')]
    for path in candidates:
        try:
            if os.path.isfile(path):
                with open(path, encoding='utf-8') as f:
                    user_cfg = json.load(f)
                if not isinstance(user_cfg, dict):
                    raise ValueError('配置顶层必须是 JSON 对象')
                cfg = json.loads(json.dumps(DEFAULT_CONFIG))
                for k in ['ssh_user', 'ssh_pass', 'servers', 'net_ports', 'ntp_checks',
                          'network_devices']:
                    if k in user_cfg:
                        cfg[k] = user_cfg[k]
                validate_config(cfg)
                return cfg, target
        except (OSError, ValueError, TypeError) as exc:
            raise ValueError('配置文件读取失败：%s\n%s' % (path, exc)) from exc
    path = os.path.join(_base_dir(), CONFIG_FILE)
    try:
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(DEFAULT_CONFIG, f, ensure_ascii=False, indent=2)
    except Exception:
        pass
    return json.loads(json.dumps(DEFAULT_CONFIG)), path


def validate_network_device(device):
    if not isinstance(device, dict):
        raise ValueError('网络设备配置必须是对象')
    ipaddress.IPv4Address(device.get('ip', ''))
    if not isinstance(device.get('name', ''), str):
        raise ValueError('网络设备名称必须是文本')
    ports = device.get('ports', [])
    if not isinstance(ports, list) or any(type(p) is not int or not 1 <= p <= 65535 for p in ports):
        raise ValueError('设备 TCP 端口必须是 1 到 65535 的整数数组')
    if type(device.get('ping', True)) is not bool:
        raise ValueError('设备 Ping 设置必须是布尔值')
    if not ports and not device.get('ping', True):
        raise ValueError('至少配置一个 TCP 端口，或启用 Ping')


def validate_config(cfg):
    """在改动运行态或磁盘文件之前校验关键字段。"""
    servers = cfg.get('servers')
    if not isinstance(servers, list):
        raise ValueError('服务器列表必须是数组')
    devices = cfg.get('network_devices', [])
    if not isinstance(devices, list):
        raise ValueError('网络设备列表必须是数组')
    device_ips = set()
    for device in devices:
        validate_network_device(device)
        if device['ip'] in device_ips:
            raise ValueError('网络设备 IP 重复：%s' % device['ip'])
        device_ips.add(device['ip'])
    ips = set()
    for server in servers:
        if not isinstance(server, dict):
            raise ValueError('服务器配置必须是对象')
        if server.get('sudo_mode', 'none') not in SUDO_MODES:
            raise ValueError('sudo 模式必须为 none、nopasswd 或 password')
        if not isinstance(server.get('sudo_password', ''), str) \
                or type(server.get('sudo_use_ssh_password', True)) is not bool:
            raise ValueError('sudo 密码或账号密码复用设置不正确')
        if '\n' in server.get('sudo_password', '') or '\r' in server.get('sudo_password', ''):
            raise ValueError('sudo 密码不能包含换行')
        if server.get('sudo_mode') == 'password' and not server.get('sudo_use_ssh_password', True) \
                and not server.get('sudo_password'):
            raise ValueError('密码 sudo 模式需要填写独立密码，或勾选使用 SSH 密码')
        ip = server.get('ip', '')
        ipaddress.IPv4Address(ip)
        if ip in ips:
            raise ValueError('服务器 IP 重复：%s' % ip)
        ips.add(ip)
        services = server.get('services', [])
        if not isinstance(services, list):
            raise ValueError('服务列表必须是数组')
        ids = set()
        for svc in services:
            if not isinstance(svc, dict):
                raise ValueError('服务配置必须是对象')
            sid = svc.get('id', '')
            if not isinstance(sid, str) or not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.@:-]*', sid):
                raise ValueError('服务标识不合法：%s' % sid)
            if sid in ids:
                raise ValueError('服务标识重复：%s' % sid)
            ids.add(sid)
            if svc.get('type') not in ('systemd', 'docker', 'process'):
                raise ValueError('服务类型不正确：%s' % sid)
    ports = cfg.get('net_ports', {})
    if not isinstance(ports, dict):
        raise ValueError('net_ports 必须是对象')
    for values in ports.values():
        if isinstance(values, list) and any(type(p) is not int or not 1 <= p <= 65535 for p in values):
            raise ValueError('TCP 端口必须是 1 到 65535 之间的整数数组')
    checks = cfg.get('ntp_checks', [])
    if not isinstance(checks, list):
        raise ValueError('ntp_checks 必须是数组')
    for pair in checks:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError('NTP 配置必须包含客户端和时间源')
        for ip in pair:
            ipaddress.IPv4Address(ip)


# 全局运行态（apply_config 填充）
SSH_USER = 'root'
SSH_PASS = ''
SERVERS = []
SERVER_BY_IP = {}
NET_SERVERS = {}
NET_DEVICES = []
NTP_CHECKS = []


def apply_config(cfg):
    """把配置写入全局运行态并返回规范化服务器列表（热重载时复用）。"""
    global SSH_USER, SSH_PASS, SERVERS, SERVER_BY_IP, NET_SERVERS, NET_DEVICES, NTP_CHECKS
    SSH_USER = cfg.get('ssh_user', 'root')
    SSH_PASS = cfg.get('ssh_pass', '')
    servers = []
    for raw in cfg.get('servers') or []:
        if not isinstance(raw, dict) or not raw.get('ip'):
            continue
        srv = {
            'ip': raw['ip'],
            'name': raw.get('name', raw['ip']),
            'sub': raw.get('sub', ''),
            'services': [
                dict(svc, label=svc.get('label') or svc['id'], port=svc.get('port', ''))
                for svc in raw.get('services', [])
                if isinstance(svc, dict) and svc.get('id')
            ],
        }
        if raw.get('ssh_user'):
            srv['ssh_user'] = raw['ssh_user']
        if raw.get('ssh_pass'):
            srv['ssh_pass'] = raw['ssh_pass']
        for key in ['sudo_mode', 'sudo_password', 'sudo_use_ssh_password']:
            if key in raw:
                srv[key] = raw[key]
        servers.append(srv)
    SERVERS = servers
    SERVER_BY_IP = {s['ip']: s for s in SERVERS}
    net_ports = cfg.get('net_ports') or {}
    NET_SERVERS = {s['ip']: (s['name'], net_ports.get(s['ip'], [22])) for s in SERVERS}
    NET_DEVICES = [
        dict(device, name=device.get('name') or device['ip'],
             ports=list(dict.fromkeys(device.get('ports', []))),
             ping=device.get('ping', True))
        for device in cfg.get('network_devices', [])
        if isinstance(device, dict) and device.get('ip')
    ]
    NTP_CHECKS = [tuple(x) for x in cfg.get('ntp_checks') or []
                  if isinstance(x, (list, tuple)) and len(x) == 2]
    return SERVERS


def save_config(cfg, path=None):
    """校验并原子保存配置。"""
    validate_config(cfg)
    target = os.path.abspath(path or CONFIG_PATH)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8',
                                         dir=os.path.dirname(target), delete=False) as f:
            temp_path = f.name
            json.dump(cfg, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, target)
    finally:
        if temp_path and os.path.exists(temp_path):
            os.unlink(temp_path)


CONFIG_ERROR = None
try:
    CFG, CONFIG_PATH = load_config()
except (ValueError, TypeError) as exc:
    CONFIG_ERROR = str(exc)
    CFG = copy.deepcopy(DEFAULT_CONFIG)
    CONFIG_PATH = os.path.join(_base_dir(), CONFIG_FILE)
apply_config(CFG)


class SSHPool:
    """按主机缓存的 SSH 连接池；每主机串行执行，密码脱敏。"""

    def __init__(self):
        self._clients = {}
        self._locks = {}
        self._guard = threading.Lock()
        self._generation = 0

    def _host_lock(self, host):
        with self._guard:
            return self._locks.setdefault(host, threading.Lock())

    def exec(self, host, cmd, timeout=30, allowed_exit_codes=(0,), sudo=False):
        with self._host_lock(host):
            c = None
            secrets = []

            def redact(text):
                for secret in sorted((s for s in secrets if s), key=len, reverse=True):
                    text = text.replace(secret, '[已隐藏密码]')
                return text

            try:
                user, pwd = SSH_USER, SSH_PASS
                s = SERVER_BY_IP.get(host)
                if s:
                    user = s.get('ssh_user') or user
                    pwd = s.get('ssh_pass') or pwd
                secrets.append(pwd)
                password = None
                elevated = False
                if sudo:
                    cmd, password = sudo_command(cmd, s or {}, pwd)
                    elevated = (s or {}).get('sudo_mode', 'none') != 'none'
                if password:
                    secrets.append(password)
                if s and s.get('sudo_password'):
                    secrets.append(s['sudo_password'])

                with self._guard:
                    generation = self._generation
                    c = self._clients.get(host)
                if c is None or c.get_transport() is None or not c.get_transport().is_active():
                    if c is not None:
                        c.close()
                    c = paramiko.SSHClient()
                    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
                    c.connect(host, username=user, password=pwd, timeout=8,
                              banner_timeout=10, auth_timeout=10,
                              look_for_keys=False, allow_agent=False)
                    with self._guard:
                        if generation != self._generation:
                            raise RuntimeError('配置已变更，请重新执行')
                        self._clients[host] = c

                stdin, out, stderr = c.exec_command(cmd, timeout=timeout)
                channel = out.channel
                stdout_data, stderr_data = bytearray(), bytearray()
                deadline = time.monotonic() + timeout
                if password is not None:
                    stdin.write(password + '\n')
                    stdin.flush()
                stdin.channel.shutdown_write()
                stdin.close()
                while True:
                    if time.monotonic() >= deadline:
                        raise TimeoutError('远程命令执行超时（%s 秒）' % timeout)
                    if channel.recv_ready():
                        stdout_data.extend(channel.recv(65536))
                    if channel.recv_stderr_ready():
                        stderr_data.extend(channel.recv_stderr(65536))
                    if channel.exit_status_ready() and not channel.recv_ready() \
                            and not channel.recv_stderr_ready():
                        break
                    time.sleep(0.01)
                code = channel.recv_exit_status()
                channel.close()

                result = redact(stdout_data.decode('utf-8', 'replace'))
                error_text = redact(stderr_data.decode('utf-8', 'replace'))
                sudo_failed = elevated and code != 0 \
                    and re.search(r'(?:^|\n)sudo(?:\[\d+\])?:', error_text)
                if code not in allowed_exit_codes or sudo_failed:
                    detail = error_text.strip() or result.strip()
                    if sudo_failed:
                        detail = 'sudo 提权失败，请检查 sudo 权限、密码或免密设置。\n' + detail
                    return result, RuntimeError('远程命令退出码 %s：%s' % (code, detail[:2000]))
                if code != 0 and stderr_data:
                    result += '\n' + error_text
                return result, None
            except Exception as e:
                with self._guard:
                    self._clients.pop(host, None)
                if c is not None:
                    c.close()
                if any(secret and secret in str(e) for secret in secrets):
                    return '', RuntimeError(redact(str(e)))
                return '', e

    def close_all(self):
        """断开所有缓存连接（配置/账号变更后调用，下次执行时用新配置重连）。"""
        with self._guard:
            self._generation += 1
            clients = list(self._clients.values())
            self._clients.clear()
        for c in clients:
            try:
                c.close()
            except Exception:
                pass


POOL = SSHPool()


def open_with_default_app(path):
    """跨平台用系统默认程序打开文件或目录。"""
    try:
        if IS_WINDOWS:
            os.startfile(path)
        elif IS_MACOS:
            subprocess.Popen(['open', path])
        else:
            subprocess.Popen(['xdg-open', path])
        return True
    except Exception:
        return False


def ping(ip):
    """ICMP 探测；Windows -n/-w(毫秒)，Linux -c/-W(秒)，macOS -c/-t(秒)。"""
    try:
        kwargs = {}
        if IS_WINDOWS:
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 0
            kwargs = dict(startupinfo=si, creationflags=subprocess.CREATE_NO_WINDOW)
            command = ['ping', '-n', '1', '-w', '1200', ip]
        elif IS_MACOS:
            command = ['ping', '-c', '1', '-t', '2', ip]
        else:
            command = ['ping', '-c', '1', '-W', '2', ip]
        return subprocess.run(command, capture_output=True, timeout=5, **kwargs).returncode == 0
    except Exception:
        return False


def tcp(ip, port, timeout=2):
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except OSError:
        return False


SERVICE_ACTIONS = {
    'status': '查看详细状态',
    'logs': '查看/导出日志…',
    'start': '启动',
    'stop': '停止',
    'restart': '重启',
    'enabled': '查看自启动设置',
    'enable': '设置开机自启动',
    'disable': '取消开机自启动',
}


def service_command(svc, action):
    """只构造对应服务类型支持的命令，同时声明正常的查询退出码。"""
    sid = shlex.quote(svc['id'])
    kind = svc['type']
    if kind == 'systemd':
        if action == 'status':
            return 'systemctl status --no-pager --full --lines=40 -- %s' % sid, (0, 3, 4)
        if action == 'logs':
            return log_command(svc), (0,)
        if action == 'enabled':
            return 'systemctl is-enabled -- %s' % sid, (0, 1, 3, 4)
        if action in ('start', 'stop', 'restart', 'enable', 'disable'):
            return 'systemctl %s -- %s' % (action, sid), (0,)
    elif kind == 'docker':
        if action == 'status':
            return ("docker inspect --format '名称: {{.Name}}\n状态: {{json .State}}\n"
                    "重启策略: {{json .HostConfig.RestartPolicy}}\n端口: {{json .NetworkSettings.Ports}}' %s" % sid), (0,)
        if action == 'logs':
            return log_command(svc), (0,)
        if action == 'enabled':
            return "docker inspect --format '{{json .HostConfig.RestartPolicy}}' %s" % sid, (0,)
        if action in ('start', 'stop', 'restart'):
            return 'docker %s %s' % (action, sid), (0,)
        if action in ('enable', 'disable'):
            policy = 'unless-stopped' if action == 'enable' else 'no'
            return 'docker update --restart=%s %s' % (policy, sid), (0,)
    elif kind == 'process' and action == 'status':
        return 'pgrep -a -x -- %s' % sid, (0, 1)
    raise ValueError('此服务不支持该操作')


def service_needs_sudo(svc, action):
    """systemd 状态查询不提权，其余 systemd 操作和 Docker 全部操作提权。"""
    if svc['type'] == 'docker':
        return True
    if svc['type'] == 'systemd':
        return action not in ('status', 'enabled')
    return False


class FlatButton(tk.Button):
    def __init__(self, master, text, command=None, bg=ACCENT, fg='#ffffff',
                 hover=ACCENT_D, font=None, padx=14, pady=6, **kw):
        if font is None:
            font = (FONT, 10)
        super().__init__(master, text=text, command=command, bg=bg, fg=fg,
                         font=font, relief='flat', bd=0, highlightthickness=0,
                         padx=padx, pady=pady, cursor='hand2',
                         activebackground=hover, activeforeground=fg, **kw)
        self._bg, self._hover, self._fg = bg, hover, fg
        self.bind('<Enter>', lambda e: self.configure(bg=self._hover))
        self.bind('<Leave>', lambda e: self.configure(bg=self._bg))

    def set_colors(self, bg, hover):
        self._bg, self._hover = bg, hover
        self.configure(bg=bg, activebackground=hover)


class Lamp(tk.Canvas):
    """状态圆灯。"""

    def __init__(self, master, size=16, bg=CARD):
        super().__init__(master, width=size, height=size, bg=bg,
                         highlightthickness=0, bd=0)
        self.size = size
        self.set_color(GREY)

    def set_color(self, color):
        self.delete('all')
        m = 2
        self.create_oval(m, m, self.size - m, self.size - m, fill=color, outline='')


class ServiceCard(tk.Frame):
    """一行服务卡片：灯 + 名称 + 状态 + 操作下拉菜单。"""

    def __init__(self, master, tool, svc):
        super().__init__(master, bg=CARD, highlightbackground='#e5e7eb',
                         highlightthickness=1, bd=0)
        self.tool, self.svc = tool, svc
        self.lamp = Lamp(self, 18)
        self.lamp.pack(side='left', padx=(14, 10), pady=12)
        mid = tk.Frame(self, bg=CARD)
        mid.pack(side='left', fill='x', expand=True, pady=6)
        tk.Label(mid, text=svc['label'], bg=CARD, fg=TEXT, font=(FONT, 11, 'bold'),
                 anchor='w').pack(fill='x')
        tk.Label(mid, text='%s · 端口 %s' % (svc['type'], svc['port']),
                 bg=CARD, fg=MUTED, font=(FONT, 9), anchor='w').pack(fill='x')
        self.st = tk.Label(self, text='查询中…', bg=CARD, fg=MUTED, font=(FONT, 10),
                           width=12, anchor='e')
        self.st.pack(side='left', padx=8)
        self.action_btn = tk.Menubutton(
            self, text='只读操作 ▾' if svc['type'] == 'process' else '操作 ▾',
            bg='#eef2f7', fg=TEXT, activebackground='#dbe4ee', relief='flat', bd=0,
            font=(FONT, 9), padx=12, pady=4, cursor='hand2', direction='below')
        self.action_btn.pack(side='left', padx=(0, 12))
        self.action_menu = tk.Menu(self.action_btn, tearoff=False, font=(FONT, 10))
        self.action_btn.configure(menu=self.action_menu)
        actions = ['status'] if svc['type'] == 'process' else [
            'status', 'logs', 'enabled', None, 'start', 'stop', 'restart',
            None, 'enable', 'disable']
        for action in actions:
            if action is None:
                self.action_menu.add_separator()
            else:
                self.action_menu.add_command(
                    label=SERVICE_ACTIONS[action],
                    command=lambda a=action: self.tool.service_action(self.svc, a))

    def set_status(self, text, level):
        color = {'ok': GREEN, 'bad': RED, 'warn': YELLOW, 'unk': GREY}[level]
        self.lamp.set_color(color)
        fg = {'ok': GREEN, 'bad': RED, 'warn': '#b58900', 'unk': MUTED}[level]
        self.st.configure(text=text, fg=fg)


# ============================================================
# 工具插件架构
# ============================================================

class ToolBase:
    """工具插件基类。子类设置 key/title，实现 build(parent)。

    生命周期钩子（均可选覆盖）：
      on_show()    切换到该工具时
      on_tick()    每 REFRESH_SEC 秒
      on_net_tick() 每 NET_REFRESH_SEC 秒
      reload()     配置热重载后
    App 在 show_tool 时维护 self.visible。
    """

    key = ''
    title = ''

    def __init__(self, app):
        self.app = app
        self.frame = None
        self.visible = False

    def build(self, parent):
        raise NotImplementedError

    def on_show(self):
        pass

    def on_tick(self):
        pass

    def on_net_tick(self):
        pass

    def reload(self):
        pass


class ServerOpsTool(ToolBase):
    """服务器运维：服务状态卡片、操作、日志导出、服务发现。"""

    key = 'ops'
    title = '服务器运维'

    def __init__(self, app):
        super().__init__(app)
        self.cards = {}
        self._refreshing = set()
        self.auto_refresh = tk.BooleanVar(master=app, value=True)

    # ---------- 构建 ----------

    def build(self, parent):
        bar = tk.Frame(parent, bg=BG)
        bar.pack(fill='x', padx=4, pady=(10, 0))
        self.srv_bar = tk.Frame(bar, bg=BG)
        self.srv_bar.pack(side='left')
        self.srv_btns = {}
        self._rebuild_server_buttons()

        head = tk.Frame(parent, bg=BG)
        head.pack(fill='x', padx=4, pady=(12, 4))
        left = tk.Frame(head, bg=BG)
        left.pack(side='left')
        self.big_name = tk.Label(left, text='', bg=BG, fg=TEXT,
                                 font=(FONT, 18, 'bold'), anchor='w')
        self.big_name.pack(fill='x')
        self.sub_name = tk.Label(left, text='', bg=BG, fg=MUTED, font=(FONT, 10), anchor='w')
        self.sub_name.pack(fill='x', pady=(3, 0))
        right = tk.Frame(head, bg=BG)
        right.pack(side='right')
        self.health_lamp = Lamp(right, 22, bg=BG)
        self.health_lamp.pack(side='left', padx=(0, 6))
        self.health = tk.Label(right, text='查询中…', bg=BG, fg=MUTED,
                               font=(FONT, 14, 'bold'))
        self.health.pack(side='left')
        tk.Frame(right, bg='#dfe4ec', width=1).pack(side='left', fill='y',
                                                    padx=(14, 14), pady=6)
        tk.Checkbutton(right, text='自动刷新', variable=self.auto_refresh,
                       bg=BG, fg=TEXT, font=(FONT, 9), activebackground=BG,
                       selectcolor=CARD, highlightthickness=0, bd=0) \
            .pack(side='left', padx=(0, 8))
        FlatButton(right, text='刷新', command=self._trigger_refresh, bg='#e5e9f0',
                   fg=TEXT, hover='#d6dde8', font=(FONT, 9), padx=10, pady=4).pack(side='left')

        toolbar = tk.Frame(parent, bg=BG)
        toolbar.pack(fill='x', padx=4, pady=(6, 0))
        FlatButton(toolbar, text='发现服务…', command=self._open_discovery,
                   bg='#e5e9f0', fg=TEXT, hover='#d6dde8', pady=3).pack(side='left')
        tk.Label(toolbar, text='扫描后勾选加入管理，不自动添加系统服务',
                 font=(FONT, 9), bg=BG, fg=MUTED).pack(side='left', padx=12)

        holder = tk.Frame(parent, bg=BG)
        holder.pack(fill='both', expand=True, pady=6)
        canvas = tk.Canvas(holder, bg=BG, highlightthickness=0)
        scroll = tk.Scrollbar(holder, command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        canvas.pack(side='left', fill='both', expand=True)
        self.card_area = tk.Frame(canvas, bg=BG)
        item = canvas.create_window((0, 0), window=self.card_area, anchor='nw')
        self.card_area.bind('<Configure>', lambda e: canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.bind('<Configure>', lambda e: canvas.itemconfigure(item, width=e.width))

        def wheel(event):
            widget = event.widget
            while widget is not None:
                if widget is self.card_area or widget is canvas:
                    canvas.yview_scroll(-int(event.delta / 120), 'units')
                    return 'break'
                widget = getattr(widget, 'master', None)

        self.app.bind('<MouseWheel>', wheel, add='+')
        self._fill_cards_skeleton()

    # ---------- 服务器切换 ----------

    def _rebuild_server_buttons(self):
        for w in self.srv_bar.winfo_children():
            w.destroy()
        self.srv_btns = {}
        if not SERVERS:
            self.srv_bar.pack_forget()
            return
        self.srv_bar.pack(side='left')
        for s in SERVERS:
            b = FlatButton(self.srv_bar, text=s['name'], bg='#e5e9f0', fg=TEXT,
                           hover='#d6dde8', font=(FONT, 10),
                           command=lambda ip=s['ip']: self._switch_server(ip))
            b.pack(side='left', padx=(0, 6))
            self.srv_btns[s['ip']] = b
        self._mark_server_btn()

    def _mark_server_btn(self):
        for ip, b in self.srv_btns.items():
            if ip == self.app.current_ip:
                b.set_colors(ACCENT, ACCENT_D)
                b.configure(fg='#ffffff', activeforeground='#ffffff')
            else:
                b.set_colors('#e5e9f0', '#d6dde8')
                b.configure(fg=TEXT, activeforeground=TEXT)

    def _switch_server(self, ip):
        self.app.switch_server(ip)

    def _fill_cards_skeleton(self):
        for w in self.card_area.winfo_children():
            w.destroy()
        self.cards = {}
        s = SERVER_BY_IP.get(self.app.current_ip)
        if not s:
            self.big_name.configure(text='欢迎使用 OpsDeck')
            self.sub_name.configure(text='在「⚙ 配置」中添加服务器后，即可查看状态并管理服务')
            self.health.configure(text='尚未配置', fg=MUTED)
            self.health_lamp.set_color(GREY)
            FlatButton(self.card_area, text='＋ 添加第一台服务器',
                       command=self.app._open_config_editor).pack(pady=40)
        else:
            self.big_name.configure(text='%s  %s' % (s['name'], s['ip']))
            self.sub_name.configure(text=s['sub'])
            for svc in s['services']:
                card = ServiceCard(self.card_area, self, svc)
                card.pack(fill='x', pady=3)
                self.cards[svc['id']] = card
            self.health.configure(text='查询中…', fg=MUTED)
            self.health_lamp.set_color(GREY)

    # ---------- 刷新 ----------

    def on_tick(self):
        if self.auto_refresh.get():
            self._trigger_refresh()

    def reload(self):
        if self.app.current_ip not in SERVER_BY_IP:
            self.app.current_ip = SERVERS[0]['ip'] if SERVERS else None
        self._rebuild_server_buttons()
        self._fill_cards_skeleton()
        self._trigger_refresh()

    def _trigger_refresh(self):
        if not self.app.current_ip:
            return
        key = (self.app._config_generation, self.app.current_ip)
        if key in self._refreshing:
            return
        self._refreshing.add(key)
        threading.Thread(target=self._refresh_worker,
                         args=(self.app.current_ip, self.app._config_generation),
                         daemon=True).start()

    def _refresh_worker(self, ip, generation):
        try:
            self._collect_svc_status(ip, generation)
        except Exception as exc:
            self.app.log('查询 %s 异常: %s' % (ip, exc))
        finally:
            self.app.q.put(('refresh_done', (generation, ip)))

    def _collect_svc_status(self, ip, generation):
        s = copy.deepcopy(SERVER_BY_IP.get(ip))
        if not s:
            return
        result = {}
        systemd = [x['id'] for x in s['services'] if x['type'] == 'systemd']
        dockers = [x['id'] for x in s['services'] if x['type'] == 'docker']
        procs = [x['id'] for x in s['services'] if x['type'] == 'process']

        if systemd:
            cmd = ';'.join('echo %s:$(systemctl is-active -- %s 2>/dev/null)'
                           % (shlex.quote(x), shlex.quote(x)) for x in systemd)
            out, err = POOL.exec(ip, cmd, timeout=25)
            if err:
                self.app.log('连接 %s 失败: %s' % (ip, err))
                for x in systemd:
                    result[x] = ('连接失败', 'bad')
            for line in out.splitlines():
                if ':' in line:
                    k, v = line.split(':', 1)
                    v = v.strip()
                    lv = 'ok' if v == 'active' else 'warn' if v == 'activating' else 'bad'
                    result[k.strip()] = (v, lv)

        if dockers:
            out, err = POOL.exec(ip, "docker ps -a --format '{{.Names}}:{{.Status}}'",
                                 timeout=25, sudo=True)
            names = {}
            if err:
                for x in dockers:
                    result[x] = ('连接失败', 'bad')
            for line in out.splitlines():
                if ':' in line:
                    k, v = line.split(':', 1)
                    names[k.strip()] = v.strip()
            for x in dockers:
                if err:
                    continue
                st = names.get(x)
                if st is None:
                    result[x] = ('不存在', 'bad')
                else:
                    short = '运行中' if st.startswith('Up') else '已停止'
                    result[x] = (short, 'ok' if st.startswith('Up') else 'bad')

        for x in procs:
            out, err = POOL.exec(ip, 'pgrep -x -- %s >/dev/null && echo 运行中 || echo 已停止'
                                 % shlex.quote(x), timeout=20)
            st = out.strip()
            result[x] = ('查询失败', 'bad') if err else (st, 'ok' if st == '运行中' else 'bad')

        if not s['services']:
            # 未配置服务时也做一次连通性探测，让状态栏明确显示已连接/连接失败
            try:
                out, err = POOL.exec(ip, 'echo __OPS_OK__', timeout=10)
                ok = (not err) and '__OPS_OK__' in out
            except Exception:
                ok = False
            self.app.q.put(('conn_status', (generation, ip, ok)))
            return

        self.app.q.put(('svc_status', (generation, ip, result)))

    def _apply_conn_status(self, payload):
        """无服务配置时的连通性结果：明确显示已连接 / 连接失败。"""
        generation, ip, ok = payload
        if generation != self.app._config_generation or ip != self.app.current_ip:
            return
        if self.cards:
            return
        if ok:
            self.health.configure(text='已连接 · 未配置服务', fg=GREEN)
            self.health_lamp.set_color(GREEN)
        else:
            self.health.configure(text='连接失败 · 请检查 SSH 配置', fg=RED)
            self.health_lamp.set_color(RED)

    def _apply_svc_status(self, payload):
        generation, ip, result = payload
        if generation != self.app._config_generation or ip != self.app.current_ip:
            return
        bad = 0
        for iid, card in self.cards.items():
            text, lv = result.get(iid, ('状态未知', 'unk'))
            card.set_status(text, lv)
            bad += 0 if lv == 'ok' else 1
        if not self.cards:
            self.health.configure(text='未配置服务', fg=MUTED)
            self.health_lamp.set_color(GREY)
            return
        if bad == 0:
            self.health.configure(text='全部正常', fg=GREEN)
            self.health_lamp.set_color(GREEN)
        else:
            self.health.configure(text='%d 项异常' % bad, fg=RED)
            self.health_lamp.set_color(RED)

    # ---------- 服务操作 ----------

    def service_action(self, svc, action, log_options=None):
        if action == 'logs' and log_options is None:
            self._open_log_options(svc)
            return
        if log_options is not None:
            svc = dict(svc, **log_options)
        server = SERVER_BY_IP[self.app.current_ip]
        ip = server['ip']
        key = (ip, svc['id'])
        try:
            service_command(svc, action)
        except ValueError as exc:
            messagebox.showinfo('不支持的操作', str(exc), parent=self.app)
            return
        read_only = action in ('status', 'logs', 'enabled')
        if key in self.app._service_busy:
            messagebox.showinfo('操作进行中', '请等待当前服务操作完成。', parent=self.app)
            return
        label = SERVICE_ACTIONS[action]
        if not read_only:
            notes = {
                'start': '将启动该服务。',
                'stop': '将停止该服务，相关业务会中断。',
                'restart': '重启期间服务会短暂中断。',
                'enable': '仅修改开机自启动设置，不立即启动服务。',
                'disable': '仅取消开机自启动，不立即停止当前服务。',
            }
            note = notes[action]
            if svc['type'] == 'docker' and action in ('enable', 'disable'):
                note += ('\n容器重启策略将设为 unless-stopped；手动停止后保持停止，'
                         '并依赖 Docker 引擎开机启动。'
                         if action == 'enable' else
                         '\n容器重启策略将设为 no，同时取消故障自动重启。')
            if not messagebox.askyesno(
                    '确认' + label,
                    '%s  %s\n服务：%s\n操作：%s\n\n%s'
                    % (server['name'], ip, svc['label'], label, note),
                    parent=self.app):
                return
        self.app._service_busy.add(key)
        self.cards[svc['id']].action_btn.configure(state='disabled')
        threading.Thread(target=self._service_task,
                         args=(ip, copy.deepcopy(svc), action), daemon=True).start()

    def _service_task(self, ip, svc, action):
        label = SERVICE_ACTIONS[action]
        read_only = action in ('status', 'logs', 'enabled')
        self.app.log('%s %s @ %s ...' % (label, svc['id'], ip))
        title = '%s · %s · %s (%s)' % (label, svc['label'], ip, svc['id'])
        if action == 'logs':
            title += ' · 最多 %d 行 · %s' % (svc.get('log_lines', 100),
                                             svc.get('log_period', '不限时间'))
        try:
            cmd, codes = service_command(svc, action)
            out, err = POOL.exec(ip, cmd,
                                 timeout=120 if not read_only else 30,
                                 allowed_exit_codes=codes,
                                 sudo=service_needs_sudo(svc, action))
            if err:
                self.app.log('%s %s 失败: %s' % (label, svc['id'], err))
                self.app.q.put(('service_detail', (title, '操作失败：%s\n\n%s' % (err, out))))
                if read_only:
                    text = out.strip() or ('进程未运行。' if svc['type'] == 'process' else '无输出。')
                    self.app.q.put(('service_detail', (title, text)))
                    self.app.log('%s %s 完成' % (label, svc['id']))
            else:
                text = out.strip() or ('进程未运行。' if svc['type'] == 'process' else '无输出。')
                self.app.q.put(('service_detail', (title, text)))
                self.app.log('%s %s 完成' % (label, svc['id']))
        except Exception as exc:
            self.app.log('%s %s 异常: %s' % (label, svc['id'], exc))
            self.app.q.put(('service_detail', (title, '操作异常：%s' % exc)))
        finally:
            self.app.q.put(('service_done', (ip, svc['id'])))
            if not read_only:
                self.app.q.put(('refresh', None))

    def _service_done(self, payload):
        self.app._service_busy.discard(payload)
        if payload[0] == self.app.current_ip and payload[1] in self.cards:
            self.cards[payload[1]].action_btn.configure(state='normal')

    # ---------- 日志选项弹窗 ----------

    def _open_log_options(self, svc):
        ip = self.app.current_ip
        window = tk.Toplevel(self.app)
        window.title('查看/导出日志 · %s' % svc['label'])
        window.configure(bg=BG)
        window.resizable(False, False)
        window.transient(self.app)
        form = tk.Frame(window, bg=BG)
        form.pack(padx=20, pady=18)
        tk.Label(form, text='%s · %s' % (ip, svc['id']), bg=BG, fg=TEXT,
                 font=(FONT, 10, 'bold')).grid(row=0, column=0, columnspan=2, pady=(0, 14))
        tk.Label(form, text='最多行数', bg=BG, fg=TEXT, font=(FONT, 10)) \
            .grid(row=1, column=0, sticky='w', pady=6)
        lines = tk.StringVar(value='1000')
        ttk.Combobox(form, textvariable=lines, values=(100, 1000, 5000, 10000, 50000),
                     width=18).grid(row=1, column=1, padx=12)
        tk.Label(form, text='时间范围', bg=BG, fg=TEXT, font=(FONT, 10)) \
            .grid(row=2, column=0, sticky='w', pady=6)
        period = tk.StringVar(value='最近24小时')
        ttk.Combobox(form, textvariable=period, state='readonly', width=18,
                     values=('最近1小时', '最近24小时', '最近7天', '不限时间')) \
            .grid(row=2, column=1, padx=12)
        tk.Label(form, text='读取后可在结果窗口点击「导出文件」，保存 UTF-8 日志。',
                 bg=BG, fg=MUTED, font=(FONT, 9)).grid(row=3, column=0, columnspan=2, pady=12)

        def run():
            if self.app.current_ip != ip:
                messagebox.showinfo('服务器已切换', '请关闭此窗口，为当前服务器重新打开日志。',
                                    parent=window)
                return
            try:
                count = int(lines.get())
                if not 1 <= count <= 50000:
                    raise ValueError()
            except ValueError:
                messagebox.showerror('行数不正确', '请输入 1 到 50000 之间的整数。', parent=window)
                return
            seconds = {'最近1小时': 3600, '最近24小时': 86400, '最近7天': 604800}.get(period.get())
            since = datetime.datetime.fromtimestamp(
                time.time() - seconds, datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ') \
                if seconds else ''
            window.destroy()
            self.service_action(svc, 'logs', {'log_lines': count, 'log_since': since,
                                            'log_period': period.get()})

        FlatButton(form, text='读取日志', command=run).grid(row=4, column=0, columnspan=2)

    # ---------- 服务发现 ----------

    def _open_discovery(self):
        if not self.app.current_ip:
            messagebox.showinfo('发现服务', '请先在配置中添加并保存服务器及 SSH 账号。', parent=self.app)
            return
        editor = getattr(self.app, '_cfg_editor', None)
        if editor is not None and editor.winfo_exists():
            messagebox.showinfo('配置编辑中', '请先保存并关闭配置编辑器，再发现服务。', parent=self.app)
            return
        window = getattr(self.app, '_discovery_window', None)
        if window is not None and window.winfo_exists():
            window.lift()
            return
        self.app._discovery_window = DiscoveryDialog(self.app, self.app.current_ip)


# ======================================================================
# 内置工具之二：主机资源
# ======================================================================

class ResourceTool(ToolBase):
    """主机资源：CPU / 内存 / 负载 / 磁盘，通过 SSH 采集 Linux /proc 数据。"""

    key = 'resources'
    title = '主机资源'

    def __init__(self, app):
        super().__init__(app)
        self._running = set()
        self.auto_resources = tk.BooleanVar(master=app, value=False)

    # ---------- 构建 ----------

    def build(self, parent):
        self.srv_bar = tk.Frame(parent, bg=BG)
        self.srv_bar.pack(fill='x', pady=(8, 0))
        self.srv_btns = {}
        self._rebuild_server_buttons()

        toolbar = tk.Frame(parent, bg=BG)
        toolbar.pack(fill='x', pady=8)
        FlatButton(toolbar, text='刷新资源', command=self._trigger_resources,
                   bg='#e5e9f0', fg=TEXT, hover='#d6dde8', pady=3).pack(side='left')
        tk.Checkbutton(toolbar, text='每 10 秒自动刷新（仅本工具可见时）',
                       variable=self.auto_resources, font=(FONT, 9),
                       bg=BG, fg=TEXT, bd=0, activebackground=BG,
                       selectcolor=CARD, highlightthickness=0).pack(side='left', padx=10)
        self.resource_info = tk.Label(parent, text='', font=(FONT, 9), bg=BG, fg=MUTED,
                                      anchor='w', wraplength=800)
        self.resource_info.pack(fill='x', pady=(0, 8))
        metrics = tk.Frame(parent, bg=BG)
        metrics.pack(fill='x')
        self.resource_values = {}
        for column, (key, title) in enumerate(
                (('cpu', 'CPU 使用率'), ('memory', '内存使用'), ('load', '系统负载 · 1 / 5 / 15 分钟'))):
            metrics.columnconfigure(column, weight=1)
            card = tk.Frame(metrics, bg=CARD, highlightthickness=1,
                            highlightbackground='#e5e7eb')
            card.grid(row=0, column=column, sticky='nsew', padx=(0, 6), ipady=10)
            tk.Label(card, text=title, font=(FONT, 9), fg=MUTED, bg=CARD).pack(pady=(6, 8))
            value = tk.Label(card, text='—', font=(FONT, 15, 'bold'), fg=TEXT, bg=CARD)
            value.pack()
            self.resource_values[key] = value
        self.resource_meta = tk.Label(parent, text='', bg=BG, fg=TEXT,
                                      font=(FONT, 10), anchor='w')
        self.resource_meta.pack(fill='x', pady=12)
        tk.Label(parent, text='磁盘与挂载点（不含 tmpfs / devtmpfs）',
                 font=(FONT, 10, 'bold'), bg=BG, fg=TEXT).pack(anchor='w')
        frame = tk.Frame(parent, bg=BG)
        frame.pack(fill='both', expand=True, pady=6)
        columns = ('mount', 'device', 'total', 'used', 'free', 'percent')
        self.disk_grid = ttk.Treeview(frame, columns=columns, show='headings', height=6)
        for key, title, width in zip(columns,
                                     ('挂载点', '文件系统', '总量 GiB', '已用 GiB', '可用 GiB', '使用率'),
                                     (130, 170, 90, 90, 90, 70)):
            self.disk_grid.heading(key, text=title)
            self.disk_grid.column(key, width=width, minwidth=60)
        scroll = ttk.Scrollbar(frame, orient='vertical', command=self.disk_grid.yview)
        self.disk_grid.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        self.disk_grid.pack(fill='both', expand=True)
        self.disk_grid.tag_configure('high', foreground=RED)
        self._reset_resources()

    # ---------- 采集 ----------

    def _reset_resources(self):
        for label in self.resource_values.values():
            label.configure(text='—', fg=TEXT)
        self.resource_meta.configure(text='')
        self.disk_grid.delete(*self.disk_grid.get_children())
        self.resource_info.configure(
            text='切换到本工具后自动采集当前服务器资源' if self.app.current_ip else '请先在「⚙ 配置」中添加服务器',
            fg=MUTED)

    def on_show(self):
        self._trigger_resources()

    # ---------- 服务器切换 ----------

    def _rebuild_server_buttons(self):
        for w in self.srv_bar.winfo_children():
            w.destroy()
        self.srv_btns = {}
        if not SERVERS:
            self.srv_bar.pack_forget()
            return
        self.srv_bar.pack(fill='x', pady=(8, 0))
        for s in SERVERS:
            b = FlatButton(self.srv_bar, text=s['name'], bg='#e5e9f0', fg=TEXT,
                           hover='#d6dde8', font=(FONT, 10),
                           command=lambda ip=s['ip']: self.app.switch_server(ip))
            b.pack(side='left', padx=(0, 6))
            self.srv_btns[s['ip']] = b
        self._mark_server_btn()

    def _mark_server_btn(self):
        for ip, b in self.srv_btns.items():
            if ip == self.app.current_ip:
                b.set_colors(ACCENT, ACCENT_D)
                b.configure(fg='#ffffff', activeforeground='#ffffff')
            else:
                b.set_colors('#e5e9f0', '#d6dde8')
                b.configure(fg=TEXT, activeforeground=TEXT)

    def on_server_change(self):
        self._mark_server_btn()
        self._reset_resources()
        self._trigger_resources()

    def on_tick(self):
        if self.visible and self.auto_resources.get():
            self._trigger_resources()

    def reload(self):
        if self.app.current_ip not in SERVER_BY_IP:
            self.app.current_ip = SERVERS[0]['ip'] if SERVERS else None
        self._rebuild_server_buttons()
        self._reset_resources()

    def _trigger_resources(self):
        if not self.app.current_ip:
            return
        key = (self.app._config_generation, self.app.current_ip)
        if key in self._running:
            return
        self._running.add(key)
        self.resource_info.configure(
            text='正在采集 %s，CPU 采样约需 1 秒…' % self.app.current_ip, fg=MUTED)
        threading.Thread(target=self._resource_worker, args=key, daemon=True).start()

    def _resource_worker(self, generation, ip):
        data, error = None, None
        try:
            output, error = POOL.exec(ip, RESOURCE_COMMAND, timeout=30)
            if error:
                raise RuntimeError(str(error))
            data = parse_resources(output)
        except Exception as exc:
            error = str(exc)
        self.app.q.put(('resource_result', (generation, ip, data, error, time.strftime('%H:%M:%S'))))

    def _apply_resources(self, payload):
        generation, ip, data, error, sampled = payload
        self._running.discard((generation, ip))
        if generation != self.app._config_generation or ip != self.app.current_ip:
            return
        if error:
            self._reset_resources()
            self.resource_info.configure(
                text='%s · 采集失败（%s）：%s' % (ip, sampled, error), fg=RED)
            return
        cpu, memory, load = data['cpu'], data['memory'], data['load']
        self.resource_values['cpu'].configure(
            text='%.1f%%' % cpu if cpu is not None else '不可用',
            fg=RED if cpu is not None and cpu >= 90 else TEXT)
        self.resource_values['memory'].configure(
            text='%.1f%% · %.1f / %.1f GiB' % (memory['percent'],
                                               memory['used_kib'] / 1048576,
                                               memory['total_kib'] / 1048576)
            if memory else '不可用',
            fg=RED if memory and memory['percent'] >= 90 else TEXT)
        self.resource_values['load'].configure(
            text=' / '.join('%.2f' % x for x in load) if load else '不可用')
        uptime = data['uptime']
        running = ('%d 天 %d 小时 %d 分钟'
                   % (uptime // 86400, uptime % 86400 // 3600, uptime % 3600 // 60)) \
            if uptime is not None else '不可用'
        self.resource_meta.configure(
            text='CPU 核数：%s    ·    运行时间：%s' % (data['cores'] or '不可用', running))
        self.disk_grid.delete(*self.disk_grid.get_children())
        for row in data['disks']:
            self.disk_grid.insert(
                '', 'end',
                values=(row['mount'], row['device'],
                        '%.1f' % (row['total_kib'] / 1048576),
                        '%.1f' % (row['used_kib'] / 1048576),
                        '%.1f' % (row['free_kib'] / 1048576), '%s%%' % row['percent']),
                tags=('high',) if row['percent'] >= 90 else ())
        warning = '；'.join(data['warnings'])
        self.resource_info.configure(
            text='%s · 更新于 %s%s' % (ip, sampled, ' · ' + warning if warning else ''),
            fg=RED if warning else MUTED)


# ======================================================================
# 内置工具之三：网络检查
# ======================================================================

class NetCheckTool(ToolBase):
    """网络检查：Ping 与 TCP 端口连通性检查（服务器 + NTP 时钟同步）。"""

    key = 'net'
    title = '网络检查'

    def build(self, parent):
        top = tk.Frame(parent, bg=BG)
        top.pack(fill='x', pady=6)
        self.net_health = tk.Label(top, text='尚未检查', bg=BG, fg=MUTED,
                                    font=(FONT, 13, 'bold'))
        self.net_health.pack(side='left')
        tk.Checkbutton(top, text='自动检查', variable=self.app.auto_net, bg=BG, fg=TEXT,
                       font=(FONT, 9), activebackground=BG, selectcolor=CARD,
                       highlightthickness=0, bd=0).pack(side='left', padx=(16, 4))
        FlatButton(top, text='立即检查', command=self.app._trigger_net_check,
                   bg='#e5e9f0', fg=TEXT, hover='#d6dde8',
                   font=(FONT, 9), padx=10, pady=4).pack(side='left')
        self.net_grid = self._network_grid(parent)

    def _network_grid(self, pane):
        frame = tk.Frame(pane, bg=BG)
        frame.pack(fill='both', expand=True, pady=6)
        canvas = tk.Canvas(frame, bg=BG, highlightthickness=0)
        scroll = tk.Scrollbar(frame, command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        canvas.pack(side='left', fill='both', expand=True)
        grid = tk.Frame(canvas, bg=BG)
        item = canvas.create_window((0, 0), window=grid, anchor='nw')
        grid.bind('<Configure>', lambda e: canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.bind('<Configure>', lambda e: canvas.itemconfigure(item, width=e.width))
        return grid

    def _clear(self):
        for widget in self.net_grid.winfo_children():
            widget.destroy()
        self.net_health.configure(
            text='等待检查' if (NET_SERVERS or NTP_CHECKS) else '尚未配置', fg=MUTED)

    def on_show(self):
        if not self.net_grid.winfo_children():
            self.app._trigger_net_check()

    def reload(self):
        self._clear()

    def _apply(self, rows):
        """只处理非 device_ 前缀的检查行。"""
        items = [row for row in rows if not row[0].startswith('device_')]
        for widget in self.net_grid.winfo_children():
            widget.destroy()
        for _, label, cells in items:
            row = tk.Frame(self.net_grid, bg=CARD, highlightbackground='#e5e7eb',
                           highlightthickness=1)
            row.pack(fill='x', pady=2)
            tk.Label(row, text=label, bg=CARD, fg=TEXT, width=27, anchor='w',
                     wraplength=260, font=(FONT, 10)) \
                .pack(side='left', padx=(10, 6), pady=6)
            badges = tk.Frame(row, bg=CARD)
            badges.pack(side='left', fill='x', expand=True, pady=4)
            for index, (text, ok) in enumerate(cells):
                tk.Label(badges, text=text, bg=GREEN if ok else RED, fg='#ffffff',
                         padx=6, pady=2, font=(FONT, 9)) \
                    .grid(row=index // 7, column=index % 7, padx=2, pady=2)
        failures = sum(1 for _, _, cells in items for _, ok in cells if not ok)
        total = sum(len(cells) for _, _, cells in items)
        if total:
            text = ('● %d 项检查正常（%s）' % (total, time.strftime('%H:%M:%S'))
                    if not failures else
                    '● 异常 %d / %d 项（%s）' % (failures, total, time.strftime('%H:%M:%S')))
        else:
            text = '尚未配置服务器检查'
        self.net_health.configure(text=text,
                                  fg=RED if failures else GREEN if total else MUTED)


# ======================================================================
# 内置工具之四：网络设备
# ======================================================================

class DeviceTool(ToolBase):
    """网络设备：摄像头、交换机等独立设备连通性管理。"""

    key = 'devices'
    title = '网络设备'

    def build(self, parent):
        top = tk.Frame(parent, bg=BG)
        top.pack(fill='x', pady=8)
        self.device_health = tk.Label(top, text='尚未检查', bg=BG, fg=MUTED,
                                      font=(FONT, 13, 'bold'))
        self.device_health.pack(side='left')
        FlatButton(top, text='立即检查', command=self.app._trigger_net_check,
                   bg='#e5e9f0', fg=TEXT, hover='#d6dde8', pady=4).pack(side='right')
        FlatButton(top, text='管理设备…', command=self.app._manage_devices,
                   bg='#e5e9f0', fg=TEXT, hover='#d6dde8', pady=4).pack(side='right', padx=(8, 0))
        tk.Label(parent,
                 text='摄像头、交换机等独立管理，无需 SSH。TCP 端口连通性类似 telnet 检查；连通不代表视频正常出图。',
                 bg=BG, fg=MUTED, font=(FONT, 9), wraplength=800, anchor='w').pack(fill='x')
        self.device_grid = NetCheckTool._network_grid(self, parent)

    def _clear(self):
        for widget in self.device_grid.winfo_children():
            widget.destroy()
        self.device_health.configure(
            text='等待检查' if NET_DEVICES else '尚未配置', fg=MUTED)

    def on_show(self):
        if not self.device_grid.winfo_children():
            self.app._trigger_net_check()

    def reload(self):
        self._clear()

    def _apply(self, rows):
        """只处理 device_ 前缀的检查行。"""
        items = [row for row in rows if row[0].startswith('device_')]
        for widget in self.device_grid.winfo_children():
            widget.destroy()
        for _, label, cells in items:
            row = tk.Frame(self.device_grid, bg=CARD, highlightbackground='#e5e7eb',
                           highlightthickness=1)
            row.pack(fill='x', pady=2)
            tk.Label(row, text=label, bg=CARD, fg=TEXT, width=27, anchor='w',
                     wraplength=260, font=(FONT, 10)) \
                .pack(side='left', padx=(10, 6), pady=6)
            badges = tk.Frame(row, bg=CARD)
            badges.pack(side='left', fill='x', expand=True, pady=4)
            for index, (text, ok) in enumerate(cells):
                tk.Label(badges, text=text, bg=GREEN if ok else RED, fg='#ffffff',
                         padx=6, pady=2, font=(FONT, 9)) \
                    .grid(row=index // 7, column=index % 7, padx=2, pady=2)
        failures = sum(1 for _, _, cells in items for _, ok in cells if not ok)
        total = sum(len(cells) for _, _, cells in items)
        if total:
            text = ('● %d 项检查正常（%s）' % (total, time.strftime('%H:%M:%S'))
                    if not failures else
                    '● 异常 %d / %d 项（%s）' % (failures, total, time.strftime('%H:%M:%S')))
        else:
            text = '请点击「管理设备」添加设备'
        self.device_health.configure(text=text,
                                     fg=RED if failures else GREEN if total else MUTED)


# ======================================================================
# 内置工具之五：SSH 命令
# ======================================================================

class SshTool(ToolBase):
    """SSH 命令：选择服务器直接执行命令并查看输出。"""

    key = 'ssh'
    title = 'SSH 命令'

    def __init__(self, app):
        super().__init__(app)
        self._server_names = []

    def build(self, parent):
        form = tk.Frame(parent, bg=CARD, highlightbackground='#e5e7eb', highlightthickness=1)
        form.pack(fill='x', pady=(6, 8))
        tk.Label(form, text='服务器:', bg=CARD, fg=MUTED, font=(FONT, 9)) \
            .grid(row=0, column=0, padx=(10, 4), pady=(8, 4), sticky='w')
        self.server_var = tk.StringVar()
        self.server_box = ttk.Combobox(form, textvariable=self.server_var, state='readonly',
                                       width=28, font=(FONT, 9))
        self.server_box.grid(row=0, column=1, padx=4, pady=(8, 4), sticky='w')
        tk.Label(form, text='命令:', bg=CARD, fg=MUTED, font=(FONT, 9)) \
            .grid(row=1, column=0, padx=(10, 4), pady=4, sticky='w')
        self.cmd_var = tk.StringVar()
        ent = tk.Entry(form, textvariable=self.cmd_var, width=60, font=('Consolas', 10),
                       relief='flat', bg=BG, highlightbackground='#e5e7eb',
                       highlightthickness=1)
        ent.grid(row=1, column=1, padx=4, pady=4, sticky='we')
        ent.bind('<Return>', lambda e: self._run())
        self.sudo_var = tk.BooleanVar(value=False)
        tk.Checkbutton(form, text='以 sudo 执行（按服务器 sudo 配置）', variable=self.sudo_var,
                       bg=CARD, fg=TEXT, font=(FONT, 9), activebackground=CARD,
                       selectcolor=CARD, highlightthickness=0, bd=0) \
            .grid(row=2, column=1, padx=4, pady=4, sticky='w')
        FlatButton(form, text='执行', command=self._run,
                   bg=ACCENT, fg='#ffffff', hover=ACCENT_D, pady=3) \
            .grid(row=3, column=1, padx=4, pady=(2, 8), sticky='w')
        FlatButton(form, text='清空输出', command=self._clear_output,
                   bg='#e5e9f0', fg=TEXT, hover='#d6dde8', pady=3) \
            .grid(row=3, column=1, padx=(70, 4), pady=(2, 8), sticky='w')
        form.columnconfigure(1, weight=1)

        tk.Label(parent, text='输出:', bg=BG, fg=MUTED, font=(FONT, 9)).pack(anchor='w')
        frame = tk.Frame(parent, bg=CARD, highlightbackground='#e5e7eb', highlightthickness=1)
        frame.pack(fill='both', expand=True, pady=4)
        self.outputw = tk.Text(frame, wrap='none', state='disabled', bg=CARD, fg=TEXT,
                               relief='flat', bd=0, padx=10, pady=8,
                               font=('Consolas', 9))
        sb = tk.Scrollbar(frame, command=self.outputw.yview)
        self.outputw.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        self.outputw.pack(fill='both', expand=True)
        self._refresh_servers()

    def _refresh_servers(self):
        self._server_names = [s['name'] for s in SERVERS]
        self.server_box.configure(values=self._server_names)
        current = SERVER_BY_IP.get(self.app.current_ip)
        if current:
            self.server_var.set(current['name'])
        elif self._server_names:
            self.server_var.set(self._server_names[0])
        elif not SERVERS:
            self.server_var.set('')

    def reload(self):
        self._refresh_servers()

    def _run(self):
        name = self.server_var.get().strip()
        ip = next((s['ip'] for s in SERVERS if s['name'] == name), None)
        cmd = self.cmd_var.get().strip()
        if not ip:
            messagebox.showinfo('未选择服务器', '请先在「⚙ 配置」中添加服务器。', parent=self.app)
            return
        if not cmd:
            messagebox.showinfo('命令为空', '请输入要执行的命令。', parent=self.app)
            return
        sudo = self.sudo_var.get()
        self._append('$ %s%s\n' % (cmd, '   (sudo)' if sudo else ''))
        threading.Thread(target=self._worker, args=(ip, cmd, sudo), daemon=True).start()

    def _worker(self, ip, cmd, sudo):
        try:
            out, err = POOL.exec(ip, cmd, timeout=60, sudo=sudo)
        except Exception as exc:
            out, err = '', str(exc)
        self.app.q.put(('ssh_result', (ip, cmd, out, err)))

    def _apply(self, payload):
        ip, cmd, out, err = payload
        if out:
            self._append(out if out.endswith('\n') else out + '\n')
        if err:
            self._append('[stderr] %s\n' % err)
        self._append('\n')

    def _append(self, text):
        self.outputw.configure(state='normal')
        self.outputw.insert('end', text)
        self.outputw.see('end')
        self.outputw.configure(state='disabled')

    def _clear_output(self):
        self.outputw.configure(state='normal')
        self.outputw.delete('1.0', 'end')
        self.outputw.configure(state='disabled')


# ======================================================================
# 内置工具之六：运维手册
# ======================================================================

class DocTool(ToolBase):
    """运维手册：内置帮助文档，支持同目录自定义手册与关键词搜索。"""

    key = 'doc'
    title = '运维手册'

    def _load_doc_text(self):
        """自定义手册只从程序目录读取；默认内嵌通用帮助。"""
        path = os.path.join(_base_dir(), 'opsdeck_manual.md')
        if os.path.isfile(path):
            try:
                with open(path, encoding='utf-8') as f:
                    return f.read(), path
            except Exception:
                pass
        return DOC_TEXT, None

    def build(self, parent):
        top = tk.Frame(parent, bg=BG)
        top.pack(fill='x', pady=(6, 0))
        self.doc_src = tk.Label(top, text='', bg=BG, fg=MUTED, font=(FONT, 9))
        self.doc_src.pack(side='left')
        FlatButton(top, text='重新加载', command=self._render_doc, bg='#e5e9f0',
                   fg=TEXT, hover='#d6dde8', font=(FONT, 9), padx=10, pady=3) \
            .pack(side='left', padx=10)
        tk.Label(top, text='搜索:', bg=BG, fg=MUTED, font=(FONT, 9)) \
            .pack(side='left', padx=(18, 4))
        self.search_var = tk.StringVar()
        ent = tk.Entry(top, textvariable=self.search_var, width=18, font=(FONT, 9),
                       relief='flat', bg=CARD, highlightbackground='#e5e7eb',
                       highlightthickness=1)
        ent.pack(side='left', ipady=2)
        ent.bind('<Return>', lambda e: self._doc_search(1))
        FlatButton(top, text='上一个', command=lambda: self._doc_search(-1),
                   bg='#e5e9f0', fg=TEXT, hover='#d6dde8',
                   font=(FONT, 9), padx=8, pady=2).pack(side='left', padx=(6, 2))
        FlatButton(top, text='下一个', command=lambda: self._doc_search(1),
                   bg='#e5e9f0', fg=TEXT, hover='#d6dde8',
                   font=(FONT, 9), padx=8, pady=2).pack(side='left')
        self.search_info = tk.Label(top, text='', bg=BG, fg=MUTED, font=(FONT, 9))
        self.search_info.pack(side='left', padx=8)

        frame = tk.Frame(parent, bg=CARD, highlightbackground='#e5e7eb', highlightthickness=1)
        frame.pack(fill='both', expand=True, pady=6)
        self.docw = tk.Text(frame, wrap='word', state='disabled', bg=CARD, fg=TEXT,
                            relief='flat', bd=0, padx=14, pady=10, spacing1=2,
                            spacing3=2, font=(FONT, 10))
        sb = tk.Scrollbar(frame, command=self.docw.yview)
        self.docw.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        self.docw.pack(fill='both', expand=True)
        self.docw.tag_configure('h1', font=(FONT, 16, 'bold'), foreground=ACCENT,
                                spacing1=10, spacing3=6)
        self.docw.tag_configure('h2', font=(FONT, 13, 'bold'), foreground=TEXT,
                                spacing1=10, spacing3=4)
        self.docw.tag_configure('h3', font=(FONT, 11, 'bold'), foreground=TEXT,
                                spacing1=6, spacing3=2)
        self.docw.tag_configure('code', font=('Consolas', 9), background='#f3f4f6',
                                lmargin1=16, lmargin2=16, spacing1=1, spacing3=1)
        self.docw.tag_configure('table', font=('Consolas', 9), foreground='#374151')
        self.docw.tag_configure('quote', foreground=MUTED, lmargin1=14, lmargin2=14,
                                font=(FONT, 9, 'italic'))
        self.docw.tag_configure('bold', font=(FONT, 10, 'bold'))
        self.docw.tag_configure('hr', foreground='#d1d5db')
        self.docw.tag_configure('hit', background='#fef08a')
        self.docw.tag_configure('hit_cur', background='#fdba74')
        self._doc_hits = []
        self._doc_hit_idx = -1
        self._render_doc()

    def _doc_search(self, direction):
        """搜索并高亮；direction: 1 下一个 / -1 上一个。"""
        w = self.docw
        kw = self.search_var.get().strip()
        if kw and kw == getattr(self, '_last_kw', None) and self._doc_hits:
            self._doc_show_hit(direction)
            return
        w.tag_remove('hit', '1.0', 'end')
        w.tag_remove('hit_cur', '1.0', 'end')
        self._doc_hits = []
        self._doc_hit_idx = -1
        self._last_kw = kw
        if not kw:
            self.search_info.configure(text='')
            return
        start = '1.0'
        while True:
            pos = w.search(kw, start, stopindex='end', nocase=True)
            if not pos:
                break
            endpos = '%s+%dc' % (pos, len(kw))
            w.tag_add('hit', pos, endpos)
            self._doc_hits.append(pos)
            start = endpos
        if not self._doc_hits:
            self.search_info.configure(text='无匹配')
            return
        self._doc_hit_idx = 0 if direction > 0 else len(self._doc_hits) - 1
        self._doc_show_hit(direction)

    def _doc_show_hit(self, direction=0):
        w = self.docw
        n = len(self._doc_hits)
        if n == 0:
            return
        self._doc_hit_idx = (self._doc_hit_idx + direction) % n if direction else self._doc_hit_idx
        pos = self._doc_hits[self._doc_hit_idx]
        kw_len = len(self.search_var.get().strip())
        w.tag_remove('hit_cur', '1.0', 'end')
        w.tag_add('hit_cur', pos, '%s+%dc' % (pos, kw_len))
        w.see(pos)
        self.search_info.configure(text='%d/%d' % (self._doc_hit_idx + 1, n))

    def _render_doc(self):
        self._last_kw = None
        text, src = self._load_doc_text()
        self.doc_src.configure(
            text='来源: %s（可编辑后点重新加载）' % src
            if src else '来源: OpsDeck 使用帮助（同目录 opsdeck_manual.md 可覆盖）')
        w = self.docw
        w.configure(state='normal')
        w.delete('1.0', 'end')
        in_code = False
        for line in text.splitlines():
            raw = line
            line = line.rstrip()
            if line.strip().startswith('```'):
                in_code = not in_code
            elif in_code:
                w.insert('end', raw + '\n', 'code')
            elif line.startswith('# '):
                w.insert('end', line[2:] + '\n', 'h1')
            elif line.startswith('## '):
                w.insert('end', line[3:] + '\n', 'h2')
            elif line.startswith('### '):
                w.insert('end', line[4:] + '\n', 'h3')
            elif line.strip().startswith('>'):
                w.insert('end', line.strip().lstrip('> ').strip() + '\n', 'quote')
            else:
                if set(line.strip()) <= set('|-: ') and line.strip():
                    continue  # markdown 表格分隔行
                if line.strip().startswith('|'):
                    w.insert('end', line + '\n', 'table')
                elif line.strip() == '---':
                    w.insert('end', '────────────────────────────────────────────────────────────\n', 'hr')
                else:
                    pos = 0
                    for m in re.finditer(r'\*\*(.+?)\*\*', line):
                        w.insert('end', line[pos:m.start()])
                        w.insert('end', m.group(1), 'bold')
                        pos = m.end()
                    w.insert('end', line[pos:] + '\n')
        w.configure(state='disabled')


# ======================================================================
# 内置工具之七：TCP/UDP 测试
# ======================================================================

class NetIoTool(ToolBase):
    """TCP/UDP 测试：客户端连接远端，或在本机起服务端；收发内容按编码或 Hex 显示。"""

    key = 'netio'
    title = 'TCP/UDP 测试'
    queue_kinds = ('io_event',)

    ENCODINGS = ('UTF-8', 'GBK', 'ASCII', 'HEX')

    def __init__(self, app):
        super().__init__(app)
        self._stop = threading.Event()
        self._sock = None
        self._clients = []
        self._last_udp_peer = None
        self._lock = threading.Lock()

    # ---------- 构建 ----------

    def build(self, parent):
        top = tk.Frame(parent, bg=CARD, highlightbackground='#e5e7eb', highlightthickness=1)
        top.pack(fill='x', pady=(4, 8))
        row1 = tk.Frame(top, bg=CARD)
        row1.pack(fill='x', padx=10, pady=(8, 4))
        tk.Label(row1, text='模式:', bg=CARD, fg=MUTED, font=(FONT, 9)).pack(side='left')
        self.mode_var = tk.StringVar(value='client')
        for text, val in (('客户端', 'client'), ('服务端', 'server')):
            tk.Radiobutton(row1, text=text, value=val, variable=self.mode_var,
                           bg=CARD, fg=TEXT, font=(FONT, 9), activebackground=CARD,
                           selectcolor=CARD, highlightthickness=0, bd=0,
                           command=self._mode_changed).pack(side='left', padx=(2, 12))
        tk.Label(row1, text='协议:', bg=CARD, fg=MUTED, font=(FONT, 9)).pack(side='left')
        self.proto_var = tk.StringVar(value='TCP')
        for text in ('TCP', 'UDP'):
            tk.Radiobutton(row1, text=text, value=text, variable=self.proto_var,
                           bg=CARD, fg=TEXT, font=(FONT, 9), activebackground=CARD,
                           selectcolor=CARD, highlightthickness=0, bd=0,
                           command=self._proto_changed).pack(side='left', padx=(2, 12))
        tk.Label(row1, text='显示:', bg=CARD, fg=MUTED, font=(FONT, 9)).pack(side='left')
        self.disp_var = tk.StringVar(value='UTF-8')
        ttk.Combobox(row1, textvariable=self.disp_var, values=self.ENCODINGS,
                     state='readonly', width=7, font=(FONT, 9)).pack(side='left')

        # 客户端参数
        self.client_frame = tk.Frame(top, bg=CARD)
        self.client_frame.pack(fill='x', padx=10, pady=2)
        tk.Label(self.client_frame, text='主机:', bg=CARD, fg=MUTED, font=(FONT, 9)) \
            .pack(side='left')
        self.host_var = tk.StringVar(value='127.0.0.1')
        tk.Entry(self.client_frame, textvariable=self.host_var, width=18,
                 font=(FONT, 9), relief='flat', bg=BG,
                 highlightbackground='#e5e7eb', highlightthickness=1) \
            .pack(side='left', padx=(4, 10), ipady=2)
        tk.Label(self.client_frame, text='端口:', bg=CARD, fg=MUTED, font=(FONT, 9)) \
            .pack(side='left')
        self.cport_var = tk.StringVar(value='5001')
        tk.Entry(self.client_frame, textvariable=self.cport_var, width=7,
                 font=(FONT, 9), relief='flat', bg=BG,
                 highlightbackground='#e5e7eb', highlightthickness=1) \
            .pack(side='left', padx=(4, 10), ipady=2)
        self.conn_btn = FlatButton(self.client_frame, text='连 接', command=self._connect,
                                   pady=3, padx=16)
        self.conn_btn.pack(side='left')
        self.conn_state = tk.Label(self.client_frame, text='未连接', bg=CARD, fg=MUTED,
                                   font=(FONT, 9))
        self.conn_state.pack(side='left', padx=10)

        # 服务端参数
        self.server_frame = tk.Frame(top, bg=CARD)
        tk.Label(self.server_frame, text='监听端口:', bg=CARD, fg=MUTED, font=(FONT, 9)) \
            .pack(side='left')
        self.sport_var = tk.StringVar(value='5001')
        tk.Entry(self.server_frame, textvariable=self.sport_var, width=7,
                 font=(FONT, 9), relief='flat', bg=BG,
                 highlightbackground='#e5e7eb', highlightthickness=1) \
            .pack(side='left', padx=(4, 10), ipady=2)
        self.listen_btn = FlatButton(self.server_frame, text='启动服务', command=self._listen,
                                     pady=3, padx=16)
        self.listen_btn.pack(side='left')
        self.listen_state = tk.Label(self.server_frame, text='未启动', bg=CARD, fg=MUTED,
                                     font=(FONT, 9))
        self.listen_state.pack(side='left', padx=10)

        # 发送区
        send = tk.Frame(parent, bg=BG)
        send.pack(fill='x', pady=(0, 6))
        tk.Label(send, text='发送:', bg=BG, fg=MUTED, font=(FONT, 9)).pack(side='left')
        self.send_var = tk.StringVar()
        ent = tk.Entry(send, textvariable=self.send_var, font=('Consolas', 10),
                       relief='flat', bg=CARD, highlightbackground='#e5e7eb',
                       highlightthickness=1)
        ent.pack(side='left', fill='x', expand=True, padx=(4, 8), ipady=3)
        ent.bind('<Return>', lambda e: self._send())
        tk.Label(send, text='编码:', bg=BG, fg=MUTED, font=(FONT, 9)).pack(side='left')
        self.send_enc_var = tk.StringVar(value='UTF-8')
        ttk.Combobox(send, textvariable=self.send_enc_var,
                     values=self.ENCODINGS[:3], state='readonly', width=7,
                     font=(FONT, 9)).pack(side='left', padx=(2, 8))
        self.hex_send_var = tk.BooleanVar(value=False)
        tk.Checkbutton(send, text='HEX 发送', variable=self.hex_send_var, bg=BG, fg=TEXT,
                       font=(FONT, 9), activebackground=BG, selectcolor=CARD,
                       highlightthickness=0, bd=0).pack(side='left')
        self.nl_var = tk.BooleanVar(value=False)
        tk.Checkbutton(send, text='追加\\n', variable=self.nl_var, bg=BG, fg=TEXT,
                       font=(FONT, 9), activebackground=BG, selectcolor=CARD,
                       highlightthickness=0, bd=0).pack(side='left', padx=6)
        FlatButton(send, text='发 送', command=self._send, pady=3, padx=14) \
            .pack(side='left', padx=(6, 0))

        # 输出区
        frame = tk.Frame(parent, bg=CARD, highlightbackground='#e5e7eb', highlightthickness=1)
        frame.pack(fill='both', expand=True)
        self.outputw = tk.Text(frame, wrap='word', state='disabled', bg=CARD, fg=TEXT,
                               relief='flat', bd=0, padx=10, pady=8,
                               font=('Consolas', 9))
        sb = tk.Scrollbar(frame, command=self.outputw.yview)
        self.outputw.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        self.outputw.pack(fill='both', expand=True)
        for tag, color in (('tx', '#1b63c7'), ('rx', '#1e7d43'),
                           ('sys', '#6b7280'), ('err', '#c0392b')):
            self.outputw.tag_configure(tag, foreground=color)
        head = tk.Frame(parent, bg=BG)
        head.pack(fill='x', pady=(4, 0))
        self.stat_label = tk.Label(head, text='就绪', bg=BG, fg=MUTED, font=(FONT, 9),
                                     anchor='w')
        self.stat_label.pack(side='left', fill='x', expand=True)
        FlatButton(head, text='清空', command=self._clear, bg='#e5e9f0', fg=TEXT,
                   hover='#d6dde8', font=(FONT, 9), padx=10, pady=2).pack(side='right')

    # ---------- 界面状态 ----------

    def _mode_changed(self):
        if self.mode_var.get() == 'client':
            self.server_frame.pack_forget()
            self.client_frame.pack(fill='x', padx=10, pady=2)
        else:
            self.client_frame.pack_forget()
            self.server_frame.pack(fill='x', padx=10, pady=2)

    def _proto_changed(self):
        self._log('sys', '协议切换为 %s（已建立的连接不受影响）' % self.proto_var.get())

    def _busy(self):
        with self._lock:
            return self._sock is not None

    # ---------- 客户端 ----------

    def _connect(self):
        if self._busy():
            self._stop.set()
            return
        host = self.host_var.get().strip()
        try:
            port = int(self.cport_var.get().strip())
            assert 1 <= port <= 65535
        except (ValueError, AssertionError):
            self._log('err', '端口无效：%s' % self.cport_var.get())
            return
        self._stop = threading.Event()
        proto = self.proto_var.get()
        threading.Thread(target=self._client_worker, args=(host, port, proto),
                         daemon=True).start()

    def _client_worker(self, host, port, proto):
        try:
            s = socket.socket(socket.AF_INET,
                              socket.SOCK_STREAM if proto == 'TCP' else socket.SOCK_DGRAM)
            s.settimeout(0.5)
            s.connect((host, port))
        except OSError as exc:
            self._post(('err', '连接 %s:%d 失败: %s' % (host, port, exc)))
            return
        with self._lock:
            self._sock = s
        self._post(('sys', '%s 已连接 %s:%d' % (proto, host, port)))
        self._post(('state', ('conn', True)))
        while not self._stop.is_set():
            try:
                data = s.recv(65536)
            except socket.timeout:
                continue
            except OSError:
                break
            if not data:
                break
            self._post(('rx', data))
        with self._lock:
            self._sock = None
            try:
                s.close()
            except OSError:
                pass
        self._post(('sys', '连接已断开'))
        self._post(('state', ('conn', False)))

    # ---------- 服务端 ----------

    def _listen(self):
        if self._busy():
            self._stop.set()
            return
        try:
            port = int(self.sport_var.get().strip())
            assert 1 <= port <= 65535
        except (ValueError, AssertionError):
            self._log('err', '端口无效：%s' % self.sport_var.get())
            return
        self._stop = threading.Event()
        proto = self.proto_var.get()
        threading.Thread(target=self._server_worker, args=(port, proto),
                         daemon=True).start()

    def _server_worker(self, port, proto):
        try:
            s = socket.socket(socket.AF_INET,
                              socket.SOCK_STREAM if proto == 'TCP' else socket.SOCK_DGRAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(('0.0.0.0', port))
            if proto == 'TCP':
                s.listen(8)
            s.settimeout(0.5)
        except OSError as exc:
            self._post(('err', '监听端口 %d 失败: %s' % (port, exc)))
            return
        with self._lock:
            self._sock = s
        self._post(('sys', '%s 服务已启动，监听 0.0.0.0:%d' % (proto, port)))
        self._post(('state', ('listen', True)))
        if proto == 'TCP':
            while not self._stop.is_set():
                try:
                    conn, addr = s.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                with self._lock:
                    self._clients.append(conn)
                    count = len(self._clients)
                self._post(('sys', '客户端接入 %s:%d（在线 %d）'
                            % (addr[0], addr[1], count)))
                threading.Thread(target=self._srv_client, args=(conn, addr),
                                 daemon=True).start()
        else:
            while not self._stop.is_set():
                try:
                    data, addr = s.recvfrom(65536)
                except socket.timeout:
                    continue
                except OSError:
                    break
                self._last_udp_peer = addr
                self._post(('rx', data, '%s:%d' % addr))
        self._post(('sys', '服务已停止'))
        self._post(('state', ('listen', False)))

    def _srv_client(self, conn, addr):
        peer = '%s:%d' % addr
        while not self._stop.is_set():
            try:
                data = conn.recv(65536)
            except OSError:
                break
            if not data:
                break
            self._post(('rx', data, peer))
        with self._lock:
            if conn in self._clients:
                self._clients.remove(conn)
            count = len(self._clients)
        try:
            conn.close()
        except OSError:
            pass
        self._post(('sys', '客户端断开 %s（在线 %d）' % (peer, count)))

    # ---------- 发送 ----------

    def _send(self):
        text = self.send_var.get()
        if self.hex_send_var.get():
            try:
                data = bytes.fromhex(text.replace(' ', ''))
            except ValueError:
                self._log('err', 'HEX 格式无效，只能包含十六进制字符和空格')
                return
        else:
            enc = self.send_enc_var.get().lower()
            data = text.encode(enc, errors='replace')
            if self.nl_var.get():
                data += b'\n'
        targets = []
        is_server = self.mode_var.get() == 'server'
        with self._lock:
            sock = self._sock
            clients = list(self._clients)
        if is_server:
            if self.proto_var.get() == 'TCP':
                targets = clients
            else:
                targets = [sock] if sock is not None else []
                if self._last_udp_peer is None:
                    self._log('err', 'UDP 服务端：尚未收到任何客户端数据，不知道回给谁')
                    return
        else:
            targets = [sock] if sock is not None else []
        if not targets:
            self._log('err', '当前没有可发送的连接')
            return
        for t in targets:
            try:
                if is_server and self.proto_var.get() == 'UDP':
                    t.sendto(data, self._last_udp_peer)
                else:
                    t.send(data)
            except OSError as exc:
                self._log('err', '发送失败: %s' % exc)
                continue
            label = self._peer_label(t)
            if is_server and self.proto_var.get() == 'UDP':
                label = str(self._last_udp_peer)
            self._log('tx', '%s → %s' % (self._decode(data), label))

    def _peer_label(self, sock):
        try:
            peer = sock.getpeername()
            return '%s:%d' % peer
        except OSError:
            return '?'

    # ---------- 显示 ----------

    def _decode(self, data):
        enc = self.disp_var.get()
        if enc == 'HEX':
            return ' '.join('%02X' % b for b in data)
        return data.decode(enc.lower(), errors='replace')

    def _log(self, tag, text):
        stamp = time.strftime('%H:%M:%S')
        self.outputw.configure(state='normal')
        self.outputw.insert('end', '[%s] %s\n' % (stamp, text), tag)
        self.outputw.see('end')
        self.outputw.configure(state='disabled')

    def _post(self, payload):
        self.app.q.put(('io_event', payload))

    def _apply(self, payload):
        kind = payload[0]
        if kind == 'rx':
            peer = payload[2] if len(payload) > 2 else self._peer_label_safe()
            self._log('rx', '%s ← %s' % (self._decode(payload[1]), peer))
        elif kind == 'state':
            what, on = payload[1]
            if what == 'conn':
                self.conn_state.configure(text='已连接' if on else '未连接',
                                          fg=GREEN if on else MUTED)
                self.conn_btn.configure(text='断 开' if on else '连 接')
            else:
                self.listen_state.configure(text='监听中' if on else '未启动',
                                            fg=GREEN if on else MUTED)
                self.listen_btn.configure(text='停止服务' if on else '启动服务')
                if not on:
                    with self._lock:
                        self._clients = []
        else:
            self._log(kind, payload[1])

    def _peer_label_safe(self):
        with self._lock:
            sock = self._sock
        return self._peer_label(sock) if sock is not None else '?'

    def _clear(self):
        self.outputw.configure(state='normal')
        self.outputw.delete('1.0', 'end')
        self.outputw.configure(state='disabled')

    def reload(self):
        self._stop.set()
        with self._lock:
            sock, self._sock = self._sock, None
            clients, self._clients = self._clients, []
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        for c in clients:
            try:
                c.close()
            except OSError:
                pass
        self.conn_state.configure(text='未连接', fg=MUTED)
        self.conn_btn.configure(text='连 接')
        self.listen_state.configure(text='未启动', fg=MUTED)
        self.listen_btn.configure(text='启动服务')


# ======================================================================
# 内置工具之八：网段扫描
# ======================================================================
# 内置工具之八：网段扫描（方块矩阵显示）
# ======================================================================

class IpScanTool(ToolBase):
    """网段扫描：对给定 CIDR 网段做 ICMP 存活探测，方块矩阵显示每个 IP 通不通。"""

    key = 'ipscan'
    title = '网段扫描'
    queue_kinds = ('scan_event',)
    MAX_HOSTS = 1024

    COLOR_WAIT = '#d5dae3'
    COLOR_UP = '#27ae60'
    COLOR_DOWN = '#eb5757'
    CELL_W, CELL_H, COLS = 34, 22, 16

    def __init__(self, app):
        super().__init__(app)
        self._stop = threading.Event()
        self._running = False
        self._results = {}

    # ---------- 构建 ----------

    def build(self, parent):
        top = tk.Frame(parent, bg=CARD, highlightbackground='#e5e7eb', highlightthickness=1)
        top.pack(fill='x', pady=(4, 8))
        row = tk.Frame(top, bg=CARD)
        row.pack(fill='x', padx=10, pady=10)
        tk.Label(row, text='网段:', bg=CARD, fg=MUTED, font=(FONT, 9)).pack(side='left')
        self.cidr_var = tk.StringVar()
        self.entry = tk.Entry(row, textvariable=self.cidr_var, width=22,
                              font=('Consolas', 10), relief='flat', bg=BG,
                              highlightbackground='#e5e7eb', highlightthickness=1,
                              fg=MUTED)
        self.entry.pack(side='left', padx=(4, 10), ipady=3)
        self.entry.insert(0, '192.168.1.0/24')
        self._placeholder = True
        self.entry.bind('<FocusIn>', self._focus_in)
        self.entry.bind('<FocusOut>', self._focus_out)
        tk.Label(row, text='示例：192.168.1.0/24', bg=CARD, fg=MUTED,
                 font=(FONT, 8)).pack(side='left', padx=(0, 10))
        self.scan_btn = FlatButton(row, text='开始扫描', command=self._start, pady=3, padx=16)
        self.scan_btn.pack(side='left')
        self.stop_btn = FlatButton(row, text='停止', command=self._stop_scan,
                                   bg='#fdecec', fg=RED, hover='#f9d5d5', pady=3, padx=14)
        self.stop_btn.pack(side='left', padx=8)
        self.stop_btn.configure(state='disabled')
        self.progress = tk.Label(row, text='', bg=CARD, fg=MUTED, font=(FONT, 9))
        self.progress.pack(side='left', padx=10)

        head = tk.Frame(parent, bg=BG)
        head.pack(fill='x', pady=(0, 4))
        for color, text in ((self.COLOR_UP, '通'), (self.COLOR_DOWN, '不通'),
                            (self.COLOR_WAIT, '待扫描')):
            tk.Label(head, text='■', bg=BG, fg=color, font=(FONT, 10)).pack(side='left')
            tk.Label(head, text=text + '  ', bg=BG, fg=MUTED, font=(FONT, 9)) \
                .pack(side='left', padx=(0, 8))
        self.summary = tk.Label(head, text='', bg=BG, fg=MUTED, font=(FONT, 9), anchor='w')
        self.summary.pack(side='left', fill='x', expand=True, padx=6)
        FlatButton(head, text='复制在线 IP', command=self._copy, bg='#e5e9f0', fg=TEXT,
                   hover='#d6dde8', font=(FONT, 9), padx=10, pady=2).pack(side='left', padx=4)
        FlatButton(head, text='清空', command=self._clear, bg='#e5e9f0', fg=TEXT,
                   hover='#d6dde8', font=(FONT, 9), padx=10, pady=2).pack(side='left')

        holder = tk.Frame(parent, bg=CARD, highlightbackground='#e5e7eb', highlightthickness=1)
        holder.pack(fill='both', expand=True)
        canvas = tk.Canvas(holder, bg=CARD, highlightthickness=0)
        scroll = tk.Scrollbar(holder, command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        canvas.pack(side='left', fill='both', expand=True)
        self.canvas = canvas
        self.detail = tk.Label(parent, text='点击方块查看单个 IP', bg=BG, fg=MUTED,
                               font=(FONT, 9), anchor='w')
        self.detail.pack(fill='x', pady=(4, 0))
        canvas.bind('<Motion>', self._hover)
        canvas.bind('<Button-1>', self._hover)

    # ---------- 输入框占位样例 ----------

    def _focus_in(self, _evt):
        if self._placeholder:
            self.entry.delete(0, 'end')
            self.entry.configure(fg=TEXT)
            self._placeholder = False

    def _focus_out(self, _evt):
        if not self.cidr_var.get().strip():
            self._placeholder = True
            self.entry.configure(fg=MUTED)
            self.entry.insert(0, '192.168.1.0/24')

    # ---------- 方块矩阵 ----------

    def _draw_grid(self, hosts):
        self.canvas.delete('all')
        self._cells = {}
        cols = self.COLS
        for i, ip in enumerate(hosts):
            col, rown = i % cols, i // cols
            x0 = 6 + col * (self.CELL_W + 2)
            y0 = 6 + rown * (self.CELL_H + 2)
            last = ip.split('.')[-1]
            rect = self.canvas.create_rectangle(
                x0, y0, x0 + self.CELL_W, y0 + self.CELL_H,
                fill=self.COLOR_WAIT, outline='', tags=('cell', ip))
            self.canvas.create_text(x0 + self.CELL_W / 2, y0 + self.CELL_H / 2,
                                    text=last, font=(FONT, 7), fill='#6b7280',
                                    tags=('cell', ip))
            self._cells[ip] = rect
        width = 12 + cols * (self.CELL_W + 2)
        height = 12 + max(1, (len(hosts) + cols - 1) // cols) * (self.CELL_H + 2)
        self.canvas.configure(scrollregion=(0, 0, width, height))

    def _paint(self, ip, ok):
        rect = self._cells.get(ip)
        if rect is None:
            return
        self.canvas.itemconfigure(rect, fill=self.COLOR_UP if ok else self.COLOR_DOWN)

    def _hover(self, event):
        ip = self._ip_at(event)
        if ip is None:
            return
        state = self._results.get(ip)
        if state is None:
            text = '%s · 待扫描' % ip
        else:
            text = '%s · %s' % (ip, '通' if state else '不通')
        self.detail.configure(text=text, fg=TEXT if state else MUTED)

    def _ip_at(self, event):
        item = self.canvas.find_closest(event.x, event.y)
        if not item:
            return None
        for tag in self.canvas.gettags(item[0]):
            if re.fullmatch(r'\d+\.\d+\.\d+\.\d+', tag):
                return tag
        return None

    # ---------- 扫描 ----------

    def _start(self):
        if self._running:
            return
        text = self.entry.get().strip()
        try:
            network = ipaddress.ip_network(text, strict=False)
        except ValueError as exc:
            self.summary.configure(text='网段格式无效：%s' % exc, fg=RED)
            return
        hosts = [str(ip) for ip in network.hosts()] or [str(network.network_address)]
        if len(hosts) > self.MAX_HOSTS:
            self.summary.configure(
                text='网段过大：%d 个地址，最多支持 %d 个（可用 /22 这样的小网段）'
                     % (len(hosts), self.MAX_HOSTS), fg=RED)
            return
        self._results = {}
        self._draw_grid(hosts)
        self.summary.configure(text='扫描中… 0/%d' % len(hosts), fg=MUTED)
        self.detail.configure(text='点击方块查看单个 IP', fg=MUTED)
        self._stop = threading.Event()
        self._running = True
        self.scan_btn.configure(state='disabled')
        self.stop_btn.configure(state='normal')
        self.progress.configure(text='')
        threading.Thread(target=self._worker, args=(hosts,), daemon=True).start()

    def _stop_scan(self):
        self._stop.set()

    def _worker(self, hosts):
        started = time.monotonic()
        total = len(hosts)
        done = 0
        alive = []
        try:
            with ThreadPoolExecutor(max_workers=64) as executor:
                futures = {executor.submit(ping, ip): ip for ip in hosts}
                for future, ip in futures.items():
                    if self._stop.is_set():
                        break
                    try:
                        ok = future.result()
                    except Exception:
                        ok = False
                    done += 1
                    if ok:
                        alive.append(ip)
                    self.app.q.put(('scan_event', ('ip', ip, ok, done, total)))
        except Exception as exc:
            self.app.q.put(('scan_event', ('error', str(exc))))
        elapsed = time.monotonic() - started
        self.app.q.put(('scan_event',
                        ('done', done, total, len(alive), elapsed, self._stop.is_set())))

    # ---------- 队列与显示 ----------

    def _apply(self, payload):
        kind = payload[0]
        if kind == 'ip':
            _, ip, ok, done, total = payload
            self._results[ip] = ok
            self._paint(ip, ok)
            self.summary.configure(text='扫描中… %d/%d' % (done, total), fg=MUTED)
        elif kind == 'error':
            self.summary.configure(text='扫描出错：%s' % payload[1], fg=RED)
            self._finished()
        elif kind == 'done':
            _, done, total, alive, elapsed, stopped = payload
            if stopped:
                self.summary.configure(
                    text='已停止：扫描 %d/%d，%d 台在线（%.1f 秒）'
                         % (done, total, alive, elapsed), fg=MUTED)
            else:
                self.summary.configure(
                    text='完成：%d 个地址，%d 台在线，用时 %.1f 秒'
                         % (total, alive, elapsed), fg=GREEN if alive else MUTED)
            self.progress.configure(text='')
            self._finished()

    def _finished(self):
        self._running = False
        self.scan_btn.configure(state='normal')
        self.stop_btn.configure(state='disabled')

    def _copy(self):
        ips = sorted(ip for ip, ok in self._results.items() if ok)
        if not ips:
            self.summary.configure(text='没有在线 IP 可复制', fg=MUTED)
            return
        self.app.clipboard_clear()
        self.app.clipboard_append('\n'.join(ips))
        self.summary.configure(text='已复制 %d 个在线 IP 到剪贴板' % len(ips), fg=GREEN)

    def _clear(self):
        self._results = {}
        self.canvas.delete('all')
        self._cells = {}
        self.summary.configure(text='', fg=MUTED)
        self.detail.configure(text='点击方块查看单个 IP', fg=MUTED)

    def reload(self):
        self._stop.set()


# ======================================================================
# 内置工具之九：持续 Ping（延迟曲线）
# ======================================================================

def _ping_once(host, timeout_ms=1000):
    """ping 一次并返回毫秒延迟（失败/超时返回 None）。"""
    try:
        if IS_WINDOWS:
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 0
            cmd = ['ping', '-n', '1', '-w', str(timeout_ms), host]
            out = subprocess.run(cmd, capture_output=True, timeout=timeout_ms / 1000 + 4,
                                 startupinfo=si,
                                 creationflags=subprocess.CREATE_NO_WINDOW).stdout
            text = out.decode('gbk', 'replace')
        elif IS_MACOS:
            text = subprocess.run(['ping', '-c', '1', '-t', '2', host],
                                  capture_output=True, timeout=5).stdout \
                .decode('utf-8', 'replace')
        else:
            text = subprocess.run(['ping', '-c', '1', '-W', '2', host],
                                  capture_output=True, timeout=5).stdout \
                .decode('utf-8', 'replace')
    except Exception:
        return None
    m = re.search(r'时间[<=](\d+(?:\.\d+)?)ms|time[<=](\d+(?:\.\d+)?)\s*ms', text)
    if not m:
        return None
    return float(next(g for g in m.groups() if g is not None))


class PingMonTool(ToolBase):
    """持续 Ping：对目标持续探测，实时延迟曲线、丢包率与统计。"""

    key = 'pingmon'
    title = '持续 Ping'
    queue_kinds = ('ping_event',)
    MAX_SAMPLES = 120

    def __init__(self, app):
        super().__init__(app)
        self._stop = threading.Event()
        self._running = False
        self._samples = []
        self._sent = 0
        self._recv = 0
        self._min = None
        self._max = None
        self._sum = 0.0

    def build(self, parent):
        top = tk.Frame(parent, bg=CARD, highlightbackground='#e5e7eb', highlightthickness=1)
        top.pack(fill='x', pady=(4, 8))
        row = tk.Frame(top, bg=CARD)
        row.pack(fill='x', padx=10, pady=10)
        tk.Label(row, text='目标:', bg=CARD, fg=MUTED, font=(FONT, 9)).pack(side='left')
        self.host_var = tk.StringVar(value='192.168.1.1')
        tk.Entry(row, textvariable=self.host_var, width=20, font=('Consolas', 10),
                 relief='flat', bg=BG, highlightbackground='#e5e7eb',
                 highlightthickness=1).pack(side='left', padx=(4, 10), ipady=3)
        tk.Label(row, text='间隔:', bg=CARD, fg=MUTED, font=(FONT, 9)).pack(side='left')
        self.interval_var = tk.StringVar(value='1 秒')
        ttk.Combobox(row, textvariable=self.interval_var, state='readonly', width=6,
                     font=(FONT, 9), values=('0.5 秒', '1 秒', '2 秒', '5 秒')) \
            .pack(side='left', padx=(2, 10))
        self.start_btn = FlatButton(row, text='开 始', command=self._start, pady=3, padx=16)
        self.start_btn.pack(side='left')
        self.stop_btn = FlatButton(row, text='停止', command=self._stop_ping,
                                   bg='#fdecec', fg=RED, hover='#f9d5d5', pady=3, padx=14)
        self.stop_btn.pack(side='left', padx=8)
        self.stop_btn.configure(state='disabled')

        stats = tk.Frame(parent, bg=BG)
        stats.pack(fill='x', pady=(0, 4))
        self.stat_labels = {}
        for key, title in (('cur', '当前'), ('avg', '平均'), ('min', '最小'),
                           ('max', '最大'), ('loss', '丢包率'), ('count', '发包/收包')):
            cell = tk.Frame(stats, bg=CARD, highlightbackground='#e5e7eb', highlightthickness=1)
            cell.pack(side='left', fill='x', expand=True, padx=(0, 6))
            tk.Label(cell, text=title, bg=CARD, fg=MUTED, font=(FONT, 8)).pack(pady=(4, 0))
            value = tk.Label(cell, text='—', bg=CARD, fg=TEXT, font=(FONT, 12, 'bold'))
            value.pack(pady=(0, 4))
            self.stat_labels[key] = value

        frame = tk.Frame(parent, bg=CARD, highlightbackground='#e5e7eb', highlightthickness=1)
        frame.pack(fill='both', expand=True)
        self.chart = tk.Canvas(frame, bg=CARD, highlightthickness=0, height=170)
        self.chart.pack(fill='both', expand=True, padx=4, pady=4)
        self.chart.bind('<Configure>', lambda e: self._draw())

    def _start(self):
        if self._running:
            return
        host = self.host_var.get().strip()
        if not host:
            return
        try:
            interval = float(self.interval_var.get().split()[0])
        except (ValueError, IndexError):
            interval = 1.0
        self._samples = []
        self._sent = self._recv = 0
        self._min = self._max = None
        self._sum = 0.0
        self._stop = threading.Event()
        self._running = True
        self.start_btn.configure(state='disabled')
        self.stop_btn.configure(state='normal')
        threading.Thread(target=self._worker, args=(host, interval), daemon=True).start()

    def _stop_ping(self):
        self._stop.set()

    def _worker(self, host, interval):
        while not self._stop.is_set():
            rtt = _ping_once(host)
            self.app.q.put(('ping_event', ('sample', rtt)))
            self._stop.wait(interval)
        self.app.q.put(('ping_event', ('done',)))

    def _apply(self, payload):
        kind = payload[0]
        if kind == 'sample':
            rtt = payload[1]
            self._sent += 1
            if rtt is not None:
                self._recv += 1
                self._sum += rtt
                self._min = rtt if self._min is None else min(self._min, rtt)
                self._max = rtt if self._max is None else max(self._max, rtt)
            self._samples.append(rtt)
            if len(self._samples) > self.MAX_SAMPLES:
                self._samples.pop(0)
            self._update_stats(rtt)
            self._draw()
        elif kind == 'done':
            self._running = False
            self.start_btn.configure(state='normal')
            self.stop_btn.configure(state='disabled')

    def _update_stats(self, cur):
        sl = self.stat_labels
        sl['cur'].configure(text='%.0f ms' % cur if cur is not None else '超时',
                            fg=RED if cur is None else TEXT)
        sl['avg'].configure(text='%.0f ms' % (self._sum / self._recv) if self._recv else '—')
        sl['min'].configure(text='%.0f ms' % self._min if self._min is not None else '—')
        sl['max'].configure(text='%.0f ms' % self._max if self._max is not None else '—')
        loss = 100 * (self._sent - self._recv) / self._sent if self._sent else 0
        sl['loss'].configure(text='%.0f%%' % loss, fg=RED if loss >= 10 else TEXT)
        sl['count'].configure(text='%d / %d' % (self._recv, self._sent))

    def _draw(self):
        c = self.chart
        c.delete('all')
        w = max(c.winfo_width(), 300)
        h = max(c.winfo_height(), 120)
        pad_l, pad_b, pad_t = 40, 16, 8
        cw, ch = w - pad_l - 10, h - pad_t - pad_b
        valid = [s for s in self._samples if s is not None]
        ymax = max(10.0, (max(valid) if valid else 10.0) * 1.2)
        for i in range(5):
            y = pad_t + ch - ch * i / 4
            c.create_line(pad_l, y, w - 8, y, fill='#eef1f5')
            c.create_text(pad_l - 5, y, text='%d' % round(ymax * i / 4),
                          anchor='e', font=(FONT, 7), fill=MUTED)
        samples = self._samples
        n = len(samples)
        if not n:
            return
        step = cw / max(n - 1, 1)
        prev = None
        for i, s in enumerate(samples):
            x = pad_l + i * step
            if s is None:
                y = pad_t + ch
                c.create_line(x - 3, y - 3, x + 3, y + 3, fill=RED)
                c.create_line(x - 3, y + 3, x + 3, y - 3, fill=RED)
                prev = None
            else:
                y = pad_t + ch - ch * min(s, ymax) / ymax
                if prev is not None:
                    c.create_line(prev[0], prev[1], x, y, fill=ACCENT, width=1.5)
                prev = (x, y)

    def reload(self):
        self._stop.set()


# ======================================================================
# 内置工具之十：路由跟踪
# ======================================================================

class TraceTool(ToolBase):
    """路由跟踪：tracert / traceroute，逐跳显示路径与超时。"""

    key = 'trace'
    title = '路由跟踪'
    queue_kinds = ('trace_event',)

    def __init__(self, app):
        super().__init__(app)
        self._proc = None
        self._running = False

    def build(self, parent):
        top = tk.Frame(parent, bg=CARD, highlightbackground='#e5e7eb', highlightthickness=1)
        top.pack(fill='x', pady=(4, 8))
        row = tk.Frame(top, bg=CARD)
        row.pack(fill='x', padx=10, pady=10)
        tk.Label(row, text='目标:', bg=CARD, fg=MUTED, font=(FONT, 9)).pack(side='left')
        self.host_var = tk.StringVar(value='192.168.1.1')
        tk.Entry(row, textvariable=self.host_var, width=20, font=('Consolas', 10),
                 relief='flat', bg=BG, highlightbackground='#e5e7eb',
                 highlightthickness=1).pack(side='left', padx=(4, 10), ipady=3)
        self.start_btn = FlatButton(row, text='开 始', command=self._start, pady=3, padx=16)
        self.start_btn.pack(side='left')
        self.stop_btn = FlatButton(row, text='停止', command=self._stop_trace,
                                   bg='#fdecec', fg=RED, hover='#f9d5d5', pady=3, padx=14)
        self.stop_btn.pack(side='left', padx=8)
        self.stop_btn.configure(state='disabled')
        tk.Label(row, text='最大 30 跳 · 每跳超时 2 秒', bg=CARD, fg=MUTED,
                 font=(FONT, 8)).pack(side='left', padx=10)

        frame = tk.Frame(parent, bg=CARD, highlightbackground='#e5e7eb', highlightthickness=1)
        frame.pack(fill='both', expand=True)
        self.outputw = tk.Text(frame, wrap='none', state='disabled', bg=CARD, fg=TEXT,
                               relief='flat', bd=0, padx=10, pady=8,
                               font=('Consolas', 9))
        sb = tk.Scrollbar(frame, command=self.outputw.yview)
        self.outputw.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        self.outputw.pack(fill='both', expand=True)
        self.outputw.tag_configure('timeout', foreground=RED)
        self.outputw.tag_configure('head', foreground=ACCENT)
        head = tk.Frame(parent, bg=BG)
        head.pack(fill='x', pady=(4, 0))
        self.summary = tk.Label(head, text='', bg=BG, fg=MUTED, font=(FONT, 9), anchor='w')
        self.summary.pack(side='left', fill='x', expand=True)
        FlatButton(head, text='清空', command=self._clear, bg='#e5e9f0', fg=TEXT,
                   hover='#d6dde8', font=(FONT, 9), padx=10, pady=2).pack(side='right')

    def _start(self):
        if self._running:
            return
        host = self.host_var.get().strip()
        if not host:
            return
        if IS_WINDOWS:
            cmd = ['tracert', '-d', '-h', '30', '-w', '2000', host]
            enc = 'gbk'
        else:
            cmd = ['traceroute', '-n', '-m', '30', '-w', '2', host]
            enc = 'utf-8'
        self.outputw.configure(state='normal')
        self.outputw.delete('1.0', 'end')
        self.outputw.configure(state='disabled')
        self.summary.configure(text='跟踪中…', fg=MUTED)
        self._running = True
        self.start_btn.configure(state='disabled')
        self.stop_btn.configure(state='normal')
        threading.Thread(target=self._worker, args=(cmd, enc), daemon=True).start()

    def _stop_trace(self):
        proc = self._proc
        if proc is not None:
            try:
                proc.terminate()
            except OSError:
                pass

    def _worker(self, cmd, enc):
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    encoding=enc, errors='replace', bufsize=1)
        except FileNotFoundError:
            self.app.q.put(('trace_event', ('line', '找不到命令：%s' % cmd[0], 'timeout')))
            self.app.q.put(('trace_event', ('done', -1)))
            return
        except OSError as exc:
            self.app.q.put(('trace_event', ('line', '启动失败: %s' % exc, 'timeout')))
            self.app.q.put(('trace_event', ('done', -1)))
            return
        self._proc = proc
        for line in proc.stdout:
            text = line.rstrip()
            if not text:
                continue
            tag = 'timeout' if ('*' in text or '超时' in text or 'timed out' in text.lower()) \
                else 'head' if text[:1].isdigit() else ''
            self.app.q.put(('trace_event', ('line', text, tag)))
        code = proc.wait()
        self._proc = None
        self.app.q.put(('trace_event', ('done', code)))

    def _apply(self, payload):
        kind = payload[0]
        if kind == 'line':
            _, text, tag = payload
            self.outputw.configure(state='normal')
            self.outputw.insert('end', text + '\n', tag)
            self.outputw.see('end')
            self.outputw.configure(state='disabled')
        elif kind == 'done':
            self._running = False
            self.start_btn.configure(state='normal')
            self.stop_btn.configure(state='disabled')
            code = payload[1]
            if code == 0:
                self.summary.configure(text='跟踪完成', fg=GREEN)
            elif code == -1:
                self.summary.configure(text='无法启动跟踪命令', fg=RED)
            else:
                self.summary.configure(text='跟踪结束（被停止或出错，退出码 %s）' % code,
                                       fg=MUTED)

    def _clear(self):
        self.outputw.configure(state='normal')
        self.outputw.delete('1.0', 'end')
        self.outputw.configure(state='disabled')
        self.summary.configure(text='', fg=MUTED)

    def reload(self):
        self._stop_trace()


# ======================================================================
# 内置工具之十一：串口调试
# ======================================================================

try:
    import serial
    import serial.tools.list_ports
    HAS_SERIAL = True
except Exception:
    HAS_SERIAL = False


class SerialTool(ToolBase):
    """串口调试：打开 COM 口收发，支持 HEX 与多编码显示。"""

    key = 'serial'
    title = '串口调试'
    queue_kinds = ('serial_event',)
    ENCODINGS = ('UTF-8', 'GBK', 'ASCII', 'HEX')

    def __init__(self, app):
        super().__init__(app)
        self._ser = None
        self._lock = threading.Lock()

    def build(self, parent):
        top = tk.Frame(parent, bg=CARD, highlightbackground='#e5e7eb', highlightthickness=1)
        top.pack(fill='x', pady=(4, 8))
        row = tk.Frame(top, bg=CARD)
        row.pack(fill='x', padx=10, pady=10)
        if not HAS_SERIAL:
            tk.Label(row, text='串口功能需要 pyserial：请先执行  pip install pyserial  后重启本程序',
                     bg=CARD, fg=RED, font=(FONT, 10)).pack(side='left')
            return

        tk.Label(row, text='端口:', bg=CARD, fg=MUTED, font=(FONT, 9)).pack(side='left')
        self.port_var = tk.StringVar()
        self.port_box = ttk.Combobox(row, textvariable=self.port_var, width=10,
                                     font=('Consolas', 9))
        self.port_box.pack(side='left', padx=(4, 6))
        FlatButton(row, text='刷新', command=self._refresh_ports, bg='#e5e9f0',
                   fg=TEXT, hover='#d6dde8', font=(FONT, 9), padx=8, pady=2) \
            .pack(side='left', padx=(0, 10))
        tk.Label(row, text='波特率:', bg=CARD, fg=MUTED, font=(FONT, 9)).pack(side='left')
        self.baud_var = tk.StringVar(value='115200')
        ttk.Combobox(row, textvariable=self.baud_var, width=8, font=(FONT, 9),
                     values=('9600', '19200', '38400', '57600', '115200')) \
            .pack(side='left', padx=(2, 10))
        tk.Label(row, text='数据位:', bg=CARD, fg=MUTED, font=(FONT, 9)).pack(side='left')
        self.data_var = tk.StringVar(value='8')
        ttk.Combobox(row, textvariable=self.data_var, state='readonly', width=3,
                     font=(FONT, 9), values=('8', '7')).pack(side='left', padx=(2, 10))
        tk.Label(row, text='校验:', bg=CARD, fg=MUTED, font=(FONT, 9)).pack(side='left')
        self.parity_var = tk.StringVar(value='N')
        ttk.Combobox(row, textvariable=self.parity_var, state='readonly', width=3,
                     font=(FONT, 9), values=('N', 'E', 'O')).pack(side='left', padx=(2, 10))
        tk.Label(row, text='停止位:', bg=CARD, fg=MUTED, font=(FONT, 9)).pack(side='left')
        self.stop_var = tk.StringVar(value='1')
        ttk.Combobox(row, textvariable=self.stop_var, state='readonly', width=3,
                     font=(FONT, 9), values=('1', '2')).pack(side='left', padx=(2, 10))
        self.open_btn = FlatButton(row, text='打 开', command=self._open_close, pady=3, padx=16)
        self.open_btn.pack(side='left', padx=(4, 8))
        self.state_label = tk.Label(row, text='未打开', bg=CARD, fg=MUTED, font=(FONT, 9))
        self.state_label.pack(side='left')
        self._refresh_ports()

        send = tk.Frame(parent, bg=BG)
        send.pack(fill='x', pady=(0, 6))
        tk.Label(send, text='发送:', bg=BG, fg=MUTED, font=(FONT, 9)).pack(side='left')
        self.send_var = tk.StringVar()
        ent = tk.Entry(send, textvariable=self.send_var, font=('Consolas', 10),
                       relief='flat', bg=CARD, highlightbackground='#e5e7eb',
                       highlightthickness=1)
        ent.pack(side='left', fill='x', expand=True, padx=(4, 8), ipady=3)
        ent.bind('<Return>', lambda e: self._send())
        tk.Label(send, text='显示:', bg=BG, fg=MUTED, font=(FONT, 9)).pack(side='left')
        self.disp_var = tk.StringVar(value='HEX')
        ttk.Combobox(send, textvariable=self.disp_var, state='readonly', width=6,
                     font=(FONT, 9), values=self.ENCODINGS).pack(side='left', padx=(2, 8))
        self.hex_send_var = tk.BooleanVar(value=True)
        tk.Checkbutton(send, text='HEX 发送', variable=self.hex_send_var, bg=BG, fg=TEXT,
                       font=(FONT, 9), activebackground=BG, selectcolor=CARD,
                       highlightthickness=0, bd=0).pack(side='left', padx=4)
        FlatButton(send, text='发 送', command=self._send, pady=3, padx=14) \
            .pack(side='left', padx=(6, 0))

        frame = tk.Frame(parent, bg=CARD, highlightbackground='#e5e7eb', highlightthickness=1)
        frame.pack(fill='both', expand=True)
        self.outputw = tk.Text(frame, wrap='none', state='disabled', bg=CARD, fg=TEXT,
                               relief='flat', bd=0, padx=10, pady=8,
                               font=('Consolas', 9))
        sb = tk.Scrollbar(frame, command=self.outputw.yview)
        self.outputw.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        self.outputw.pack(fill='both', expand=True)
        self.outputw.tag_configure('tx', foreground='#1b63c7')
        self.outputw.tag_configure('rx', foreground='#1e7d43')
        self.outputw.tag_configure('err', foreground='#c0392b')

    def _refresh_ports(self):
        try:
            ports = [p.device for p in serial.tools.list_ports.comports()]
        except Exception:
            ports = []
        self.port_box.configure(values=ports)
        if ports and not self.port_var.get():
            self.port_var.set(ports[0])

    def _open_close(self):
        with self._lock:
            if self._ser is not None:
                ser, self._ser = self._ser, None
                try:
                    ser.close()
                except Exception:
                    pass
                self.app.q.put(('serial_event', ('state', False, '')))
                return
        port = self.port_var.get().strip()
        if not port:
            self._log('err', '请先选择或输入端口号')
            return
        try:
            ser = serial.Serial(port=port, baudrate=int(self.baud_var.get()),
                                bytesize=int(self.data_var.get()),
                                parity=self.parity_var.get(),
                                stopbits=float(self.stop_var.get()), timeout=0.2)
        except (ValueError, serial.SerialException) as exc:
            self._log('err', '打开 %s 失败: %s' % (port, exc))
            return
        with self._lock:
            self._ser = ser
        self._log('sys', '已打开 %s @ %s' % (port, self.baud_var.get()))
        self.app.q.put(('serial_event', ('state', True, port)))
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        while True:
            with self._lock:
                ser = self._ser
            if ser is None:
                return
            try:
                waiting = ser.in_waiting
                data = ser.read(waiting or 1)
            except Exception as exc:
                self.app.q.put(('serial_event', ('err', '串口异常: %s' % exc)))
                with self._lock:
                    self._ser = None
                self.app.q.put(('serial_event', ('state', False, '')))
                return
            if data:
                self.app.q.put(('serial_event', ('rx', data)))

    def _send(self):
        with self._lock:
            ser = self._ser
        if ser is None:
            self._log('err', '串口未打开')
            return
        text = self.send_var.get()
        if self.hex_send_var.get():
            try:
                data = bytes.fromhex(text.replace(' ', ''))
            except ValueError:
                self._log('err', 'HEX 格式无效')
                return
        else:
            data = text.encode('utf-8', errors='replace')
        try:
            ser.write(data)
        except Exception as exc:
            self._log('err', '发送失败: %s' % exc)
            return
        self._log('tx', self._decode(data))

    def _decode(self, data):
        enc = self.disp_var.get()
        if enc == 'HEX':
            return ' '.join('%02X' % b for b in data)
        return data.decode(enc.lower(), errors='replace')

    def _log(self, tag, text):
        self.outputw.configure(state='normal')
        self.outputw.insert('end', '[%s] %s\n' % (time.strftime('%H:%M:%S'), text), tag)
        self.outputw.see('end')
        self.outputw.configure(state='disabled')

    def _apply(self, payload):
        kind = payload[0]
        if kind == 'rx':
            self._log('rx', '← %s' % self._decode(payload[1]))
        elif kind == 'state':
            _, on, port = payload
            if hasattr(self, 'open_btn'):
                self.open_btn.configure(text='关 闭' if on else '打 开')
                self.state_label.configure(text='%s 已打开' % port if on else '未打开',
                                           fg=GREEN if on else MUTED)
        elif kind == 'err':
            self._log('err', payload[1])

    def reload(self):
        self._open_close() if getattr(self, 'open_btn', None) else None


# ======================================================================
# 内置工具之十二：端口扫描
# ======================================================================

class PortScanTool(ToolBase):
    """端口扫描：对单主机做 TCP connect 扫描，列出开放端口。"""

    key = 'portscan'
    title = '端口扫描'
    queue_kinds = ('portscan_event',)
    MAX_PORTS = 10000

    SERVICES = {
        21: 'FTP', 22: 'SSH', 23: 'Telnet', 25: 'SMTP', 53: 'DNS', 80: 'HTTP',
        110: 'POP3', 111: 'RPC', 135: 'RPC', 139: 'NetBIOS', 143: 'IMAP',
        161: 'SNMP', 389: 'LDAP', 443: 'HTTPS', 445: 'SMB', 502: 'Modbus',
        587: 'SMTP', 636: 'LDAPS', 873: 'RSYNC', 902: 'VMware', 1080: 'SOCKS',
        1433: 'MSSQL', 1521: 'Oracle', 1723: 'PPTP', 1883: 'MQTT', 2181: 'ZooKeeper',
        2375: 'Docker', 3000: 'Grafana', 3306: 'MySQL', 3389: 'RDP', 4380: 'SQLSRV',
        4840: 'OPC-UA', 5000: 'Flask', 5432: 'PostgreSQL', 5672: 'RabbitMQ',
        5900: 'VNC', 5985: 'WinRM', 6379: 'Redis', 7001: 'WebLogic', 8000: 'HTTP-ALT',
        8009: 'AJP', 8080: 'HTTP-PROXY', 8443: 'HTTPS-ALT', 8883: 'MQTT-SSL',
        9000: 'Portainer', 9042: 'Cassandra', 9090: 'Prometheus', 9200: 'ES',
        9300: 'ES-TRANS', 10250: 'Kubelet', 11211: 'Memcached', 27017: 'MongoDB',
    }

    def __init__(self, app):
        super().__init__(app)
        self._stop = threading.Event()
        self._running = False

    def build(self, parent):
        top = tk.Frame(parent, bg=CARD, highlightbackground='#e5e7eb', highlightthickness=1)
        top.pack(fill='x', pady=(4, 8))
        row = tk.Frame(top, bg=CARD)
        row.pack(fill='x', padx=10, pady=10)
        tk.Label(row, text='主机:', bg=CARD, fg=MUTED, font=(FONT, 9)).pack(side='left')
        self.host_var = tk.StringVar(value='192.168.1.10')
        tk.Entry(row, textvariable=self.host_var, width=18, font=('Consolas', 10),
                 relief='flat', bg=BG, highlightbackground='#e5e7eb',
                 highlightthickness=1).pack(side='left', padx=(4, 10), ipady=3)
        tk.Label(row, text='端口:', bg=CARD, fg=MUTED, font=(FONT, 9)).pack(side='left')
        self.ports_var = tk.StringVar(value='22,80,443,445,3389,8080')
        tk.Entry(row, textvariable=self.ports_var, width=26, font=('Consolas', 9),
                 relief='flat', bg=BG, highlightbackground='#e5e7eb',
                 highlightthickness=1).pack(side='left', padx=(4, 10), ipady=3)
        tk.Label(row, text='如 1-1024 或 22,80,8080', bg=CARD, fg=MUTED,
                 font=(FONT, 8)).pack(side='left', padx=(0, 10))
        self.scan_btn = FlatButton(row, text='开始扫描', command=self._start, pady=3, padx=16)
        self.scan_btn.pack(side='left')
        self.stop_btn = FlatButton(row, text='停止', command=self._stop.set,
                                   bg='#fdecec', fg=RED, hover='#f9d5d5', pady=3, padx=14)
        self.stop_btn.pack(side='left', padx=8)
        self.stop_btn.configure(state='disabled')
        self.progress = tk.Label(row, text='', bg=CARD, fg=MUTED, font=(FONT, 9))
        self.progress.pack(side='left', padx=10)

        head = tk.Frame(parent, bg=BG)
        head.pack(fill='x', pady=(0, 4))
        self.summary = tk.Label(head, text='', bg=BG, fg=MUTED, font=(FONT, 9), anchor='w')
        self.summary.pack(side='left', fill='x', expand=True)
        FlatButton(head, text='复制开放端口', command=self._copy, bg='#e5e9f0', fg=TEXT,
                   hover='#d6dde8', font=(FONT, 9), padx=10, pady=2).pack(side='left', padx=4)
        FlatButton(head, text='清空', command=self._clear, bg='#e5e9f0', fg=TEXT,
                   hover='#d6dde8', font=(FONT, 9), padx=10, pady=2).pack(side='left')

        frame = tk.Frame(parent, bg=CARD, highlightbackground='#e5e7eb', highlightthickness=1)
        frame.pack(fill='both', expand=True)
        columns = ('port', 'state', 'service')
        self.gridw = ttk.Treeview(frame, columns=columns, show='headings', height=10)
        for key, title, width in zip(columns, ('端口', '状态', '常见服务'), (120, 100, 160)):
            self.gridw.heading(key, text=title)
            self.gridw.column(key, width=width, minwidth=60)
        scroll = ttk.Scrollbar(frame, orient='vertical', command=self.gridw.yview)
        self.gridw.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        self.gridw.pack(fill='both', expand=True)
        self.gridw.tag_configure('open', foreground=GREEN)
        self.gridw.tag_configure('closed', foreground=MUTED)

    # ---------- 扫描 ----------

    def _parse_ports(self, text):
        ports = set()
        for part in re.split(r'[,，、\s]+', text):
            if not part:
                continue
            if '-' in part:
                a, _, b = part.partition('-')
                if a.strip().isdigit() and b.strip().isdigit():
                    lo, hi = int(a), int(b)
                    if lo > hi:
                        lo, hi = hi, lo
                    ports.update(range(max(1, lo), min(65535, hi) + 1))
            elif part.isdigit() and 1 <= int(part) <= 65535:
                ports.add(int(part))
        return sorted(ports)

    def _start(self):
        if self._running:
            return
        host = self.host_var.get().strip()
        if not host:
            return
        ports = self._parse_ports(self.ports_var.get())
        if not ports:
            self.summary.configure(text='端口格式无效，如 1-1024 或 22,80,8080', fg=RED)
            return
        if len(ports) > self.MAX_PORTS:
            self.summary.configure(text='端口过多：%d 个，最多支持 %d 个' %
                                   (len(ports), self.MAX_PORTS), fg=RED)
            return
        for item in self.gridw.get_children():
            self.gridw.delete(item)
        self.summary.configure(text='扫描中…', fg=MUTED)
        self.progress.configure(text='0 / %d' % len(ports))
        self._stop = threading.Event()
        self._running = True
        self.scan_btn.configure(state='disabled')
        self.stop_btn.configure(state='normal')
        threading.Thread(target=self._worker, args=(host, ports), daemon=True).start()

    def _worker(self, host, ports):
        started = time.monotonic()
        total = len(ports)
        done = 0
        open_ports = []
        try:
            with ThreadPoolExecutor(max_workers=64) as executor:
                futures = {executor.submit(_tcp_probe, host, p): p for p in ports}
                for future, port in futures.items():
                    if self._stop.is_set():
                        break
                    try:
                        ok = future.result()
                    except Exception:
                        ok = False
                    done += 1
                    if ok:
                        open_ports.append(port)
                    self.app.q.put(('portscan_event', ('progress', port, ok, done, total)))
        except Exception as exc:
            self.app.q.put(('portscan_event', ('error', str(exc))))
        elapsed = time.monotonic() - started
        self.app.q.put(('portscan_event',
                        ('done', done, total, sorted(open_ports), elapsed,
                         self._stop.is_set())))

    def _apply(self, payload):
        kind = payload[0]
        if kind == 'progress':
            _, port, ok, done, total = payload
            self.progress.configure(text='%d / %d' % (done, total))
            self._insert(port, ok)
        elif kind == 'error':
            self.summary.configure(text='扫描出错：%s' % payload[1], fg=RED)
            self._finished()
        elif kind == 'done':
            _, done, total, open_ports, elapsed, stopped = payload
            for port in open_ports:
                self._insert(port, True)
            if stopped:
                self.summary.configure(
                    text='已停止：扫了 %d/%d 个端口，开放 %d 个（%.1f 秒）'
                         % (done, total, len(open_ports), elapsed), fg=MUTED)
            else:
                self.summary.configure(
                    text='完成：%d 个端口，开放 %d 个，用时 %.1f 秒'
                         % (total, len(open_ports), elapsed),
                    fg=GREEN if open_ports else MUTED)
            self.progress.configure(text='')
            self._finished()

    def _insert(self, port, ok):
        state = '开放' if ok else '关闭'
        service = self.SERVICES.get(port, '') if ok else ''
        self.gridw.insert('', 'end', values=(port, state, service),
                          tags=('open',) if ok else ('closed',))

    def _finished(self):
        self._running = False
        self.scan_btn.configure(state='normal')
        self.stop_btn.configure(state='disabled')

    def _copy(self):
        ports = [str(v[0]) for v in (self.gridw.item(i, 'values')
                                     for i in self.gridw.get_children())
                 if v[1] == '开放']
        if not ports:
            self.summary.configure(text='没有开放端口可复制', fg=MUTED)
            return
        self.app.clipboard_clear()
        self.app.clipboard_append(','.join(ports))
        self.summary.configure(text='已复制 %d 个开放端口' % len(ports), fg=GREEN)

    def _clear(self):
        for item in self.gridw.get_children():
            self.gridw.delete(item)
        self.summary.configure(text='', fg=MUTED)

    def reload(self):
        self._stop.set()


def _tcp_probe(host, port, timeout=0.6):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


# ======================================================================
# 内置工具之十三：交互式 SSH 终端
# ======================================================================

def _ssh_credentials(host):
    """取某台服务器的 SSH 账号（服务器配置优先，其次全局默认）。"""
    s = SERVER_BY_IP.get(host)
    user = (s or {}).get('ssh_user') or SSH_USER
    pwd = (s or {}).get('ssh_pass') or SSH_PASS
    return user, pwd

# ======================================================================
# 内置工具之十四：SFTP 文件传输
# ======================================================================

import posixpath


class SftpTool(ToolBase):
    """SFTP 文件传输：本地/远程双栏浏览，双击或按钮上传下载。"""

    key = 'sftp'
    title = 'SFTP 传输'
    queue_kinds = ('sftp_event',)

    def __init__(self, app):
        super().__init__(app)
        self._client = None
        self._sftp = None
        self._lock = threading.Lock()
        self._remote_cwd = None

    # ---------- 构建 ----------

    def build(self, parent):
        top = tk.Frame(parent, bg=CARD, highlightbackground='#e5e7eb', highlightthickness=1)
        top.pack(fill='x', pady=(4, 8))
        row = tk.Frame(top, bg=CARD)
        row.pack(fill='x', padx=10, pady=8)
        tk.Label(row, text='服务器:', bg=CARD, fg=MUTED, font=(FONT, 9)).pack(side='left')
        self.server_var = tk.StringVar()
        self.server_box = ttk.Combobox(row, textvariable=self.server_var, state='readonly',
                                       width=24, font=(FONT, 9))
        self.server_box.pack(side='left', padx=(4, 10))
        self.conn_btn = FlatButton(row, text='连 接', command=self._connect, pady=3, padx=16)
        self.conn_btn.pack(side='left')
        self.state_label = tk.Label(row, text='未连接', bg=CARD, fg=MUTED, font=(FONT, 9))
        self.state_label.pack(side='left', padx=10)
        self.progress = tk.Label(row, text='', bg=CARD, fg=ACCENT, font=(FONT, 9))
        self.progress.pack(side='right', padx=6)
        self._refresh_servers()

        main = tk.Frame(parent, bg=BG)
        main.pack(fill='both', expand=True)
        self.local = self._build_pane(main, '本地', side='left')
        mid = tk.Frame(main, bg=BG)
        mid.pack(side='left', fill='y', padx=6)
        tk.Label(mid, text='', bg=BG).pack(pady=30)
        FlatButton(mid, text='上传 →', command=self._upload, pady=4, padx=14) \
            .pack(pady=(20, 6))
        FlatButton(mid, text='← 下载', command=self._download, pady=4, padx=14,
                   bg='#e5e9f0', fg=TEXT, hover='#d6dde8').pack()
        tk.Label(mid, text='双击文件\n直接传输', bg=BG, fg=MUTED, font=(FONT, 8)) \
            .pack(pady=10)
        self.remote = self._build_pane(main, '远程', side='left')

        self._local_go(os.path.expanduser('~'))

    def _build_pane(self, parent, title, side):
        pane = tk.Frame(parent, bg=BG)
        pane.pack(side=side, fill='both', expand=True)
        tk.Label(pane, text=title, bg=BG, fg=TEXT, font=(FONT, 10, 'bold')).pack(anchor='w')
        bar = tk.Frame(pane, bg=CARD, highlightbackground='#e5e7eb', highlightthickness=1)
        bar.pack(fill='x', pady=2)
        path_var = tk.StringVar()
        entry = tk.Entry(bar, textvariable=path_var, font=('Consolas', 9), relief='flat',
                         bg=CARD, fg=TEXT, highlightthickness=0)
        entry.pack(side='left', fill='x', expand=True, padx=4, ipady=3)
        box = tk.Frame(pane, bg=CARD, highlightbackground='#e5e7eb', highlightthickness=1)
        box.pack(fill='both', expand=True)
        tree = ttk.Treeview(box, columns=('name', 'size', 'mtime'), show='headings')
        for key, lab, w in (('name', '名称', 180), ('size', '大小', 70), ('mtime', '修改时间', 120)):
            tree.heading(key, text=lab)
            tree.column(key, width=w, minwidth=50)
        sb = ttk.Scrollbar(box, orient='vertical', command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        tree.pack(fill='both', expand=True)
        tree.tag_configure('dir', foreground=ACCENT)
        info = {'path_var': path_var, 'tree': tree, 'entries': {}}
        if title == '本地':
            entry.bind('<Return>', lambda e: self._local_go(path_var.get().strip()))
            FlatButton(bar, text='上级', bg='#e5e9f0', fg=TEXT, hover='#d6dde8',
                       font=(FONT, 8), padx=6, pady=1,
                       command=self._local_up).pack(side='right', padx=2)
            FlatButton(bar, text='刷新', bg='#e5e9f0', fg=TEXT, hover='#d6dde8',
                       font=(FONT, 8), padx=6, pady=1,
                       command=lambda: self._local_go(path_var.get().strip())) \
                .pack(side='right', padx=2)
            tree.bind('<Double-Button-1>', self._local_open)
        else:
            entry.bind('<Return>', lambda e: self._remote_go(path_var.get().strip()))
            FlatButton(bar, text='上级', bg='#e5e9f0', fg=TEXT, hover='#d6dde8',
                       font=(FONT, 8), padx=6, pady=1,
                       command=self._remote_up).pack(side='right', padx=2)
            FlatButton(bar, text='刷新', bg='#e5e9f0', fg=TEXT, hover='#d6dde8',
                       font=(FONT, 8), padx=6, pady=1,
                       command=lambda: self._remote_refresh()) \
                .pack(side='right', padx=2)
            tree.bind('<Double-Button-1>', self._remote_open)
        return info

    def _refresh_servers(self):
        names = [s['name'] for s in SERVERS]
        self.server_box.configure(values=names)
        current = SERVER_BY_IP.get(self.app.current_ip)
        if current:
            self.server_var.set(current['name'])
        elif names:
            self.server_var.set(names[0])

    def reload(self):
        self._disconnect()
        self._refresh_servers()

    # ---------- 本地目录 ----------

    def _local_go(self, path):
        if not path:
            return
        if not os.path.isdir(path):
            self.progress.configure(text='本地路径不存在：%s' % path, fg=RED)
            return
        try:
            entries = []
            for item in os.scandir(path):
                try:
                    st = item.stat()
                    entries.append((item.name, st.st_size if item.is_file() else None,
                                    st.st_mtime, item.is_dir()))
                except OSError:
                    continue
        except OSError as exc:
            self.progress.configure(text='读取本地目录失败: %s' % exc, fg=RED)
            return
        entries.sort(key=lambda x: (not x[3], x[0].lower()))
        self._fill_pane(self.local, path, entries)

    def _local_up(self):
        self._local_go(os.path.dirname(self.local['path_var'].get().strip()))

    def _local_open(self, _evt):
        item = self._local_sel()
        if item is None:
            return
        name, is_dir = item
        if is_dir:
            self._local_go(os.path.join(self.local['path_var'].get().strip(), name))
        else:
            self._upload()

    def _local_sel(self):
        sel = self.local['tree'].selection()
        if not sel:
            return None
        return self.local['entries'][sel[0]]

    # ---------- 远程目录 ----------

    def _remote_go(self, path):
        with self._lock:
            sftp = self._sftp
        if sftp is None or not path:
            return
        threading.Thread(target=self._remote_list, args=(path,), daemon=True).start()

    def _remote_up(self):
        with self._lock:
            sftp = self._sftp
        if sftp is None:
            return
        cur = self.remote['path_var'].get().strip() or '/'
        parent = posixpath.dirname(cur.rstrip('/')) or '/'
        self._remote_go(parent)

    def _remote_refresh(self):
        cur = self.remote['path_var'].get().strip()
        if cur:
            self._remote_go(cur)

    def _remote_list(self, path):
        with self._lock:
            sftp = self._sftp
        if sftp is None:
            return
        try:
            attrs = sftp.listdir_attr(path)
        except Exception as exc:
            self.app.q.put(('sftp_event', ('status', '读取远程目录失败: %s' % exc, 'err')))
            return
        entries = []
        for attr in attrs:
            is_dir = attr.st_mode is not None and (attr.st_mode & 0o170000) == 0o040000
            entries.append((attr.filename, None if is_dir else attr.st_size,
                            attr.st_mtime, is_dir))
        entries.sort(key=lambda x: (not x[3], x[0].lower()))
        self.app.q.put(('sftp_event', ('remote', path, entries)))

    def _remote_open(self, _evt):
        item = self._remote_sel()
        if item is None:
            return
        name, is_dir = item
        if is_dir:
            cur = self.remote['path_var'].get().strip() or '/'
            self._remote_go(posixpath.join(cur, name))
        else:
            self._download()

    def _remote_sel(self):
        sel = self.remote['tree'].selection()
        if not sel:
            return None
        return self.remote['entries'][sel[0]]

    def _fill_pane(self, pane, path, entries):
        tree = pane['tree']
        tree.delete(*tree.get_children())
        pane['entries'] = {}
        pane['path_var'].set(path)
        for name, size, mtime, is_dir in entries:
            size_text = '目录' if is_dir else self._fmt_size(size)
            mtime_text = time.strftime('%Y-%m-%d %H:%M', time.localtime(mtime)) \
                if mtime else ''
            iid = tree.insert('', 'end', values=(name, size_text, mtime_text),
                              tags=('dir',) if is_dir else ())
            pane['entries'][iid] = (name, is_dir)

    @staticmethod
    def _fmt_size(size):
        if size is None:
            return ''
        for unit in ('B', 'KB', 'MB', 'GB'):
            if size < 1024 or unit == 'GB':
                return '%.0f %s' % (size, unit) if unit == 'B' else '%.1f %s' % (size, unit)
            size /= 1024
        return '%d B' % size

    # ---------- 连接 ----------

    def _selected_ip(self):
        name = self.server_var.get().strip()
        return next((s['ip'] for s in SERVERS if s['name'] == name), None)

    def _connect(self):
        with self._lock:
            if self._client is not None:
                self._disconnect()
                return
        ip = self._selected_ip()
        if not ip:
            messagebox.showinfo('未选择服务器', '请先在「⚙ 配置」中添加服务器。', parent=self.app)
            return
        threading.Thread(target=self._session, args=(ip,), daemon=True).start()

    def _disconnect(self):
        with self._lock:
            sftp, self._sftp = self._sftp, None
            client, self._client = self._client, None
        for obj in (sftp, client):
            if obj is not None:
                try:
                    obj.close()
                except Exception:
                    pass
        self.app.q.put(('sftp_event', ('state', False)))

    def _session(self, ip):
        user, pwd = _ssh_credentials(ip)
        try:
            client = paramiko.SSHClient()
            client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            client.connect(ip, username=user, password=pwd, timeout=8,
                           banner_timeout=10, auth_timeout=10,
                           look_for_keys=False, allow_agent=False)
            sftp = client.open_sftp()
            home = sftp.normalize('.')
        except Exception as exc:
            self.app.q.put(('sftp_event', ('status', '连接 %s 失败：%s' % (ip, exc), 'err')))
            return
        with self._lock:
            self._client = client
            self._sftp = sftp
        self.app.q.put(('sftp_event', ('state', True)))
        self._remote_list(home)

    # ---------- 上传/下载 ----------

    def _upload(self):
        with self._lock:
            sftp = self._sftp
        item = self._local_sel()
        if sftp is None:
            self.progress.configure(text='请先连接远程服务器', fg=RED)
            return
        if item is None:
            self.progress.configure(text='先在左侧选中一个本地文件', fg=MUTED)
            return
        name, is_dir = item
        if is_dir:
            self.progress.configure(text='暂不支持上传目录', fg=MUTED)
            return
        local = os.path.join(self.local['path_var'].get().strip(), name)
        remote_dir = self.remote['path_var'].get().strip() or '.'
        remote = posixpath.join(remote_dir, name)
        total = os.path.getsize(local)

        def work():
            self._xfer(sftp.put, local, remote, total, '上传')

        threading.Thread(target=work, daemon=True).start()

    def _download(self):
        with self._lock:
            sftp = self._sftp
        item = self._remote_sel()
        if sftp is None:
            self.progress.configure(text='请先连接远程服务器', fg=RED)
            return
        if item is None:
            self.progress.configure(text='先在右侧选中一个远程文件', fg=MUTED)
            return
        name, is_dir = item
        if is_dir:
            self.progress.configure(text='暂不支持下载目录', fg=MUTED)
            return
        remote = posixpath.join(self.remote['path_var'].get().strip() or '.', name)
        local_dir = self.local['path_var'].get().strip()
        local = os.path.join(local_dir, name)
        try:
            total = sftp.stat(remote).st_size
        except Exception:
            total = 0

        def work():
            self._xfer(sftp.get, remote, local, total, '下载')

        threading.Thread(target=work, daemon=True).start()

    def _xfer(self, func, src, dst, total, label):
        state = {'last': 0.0}
        with self._lock:
            sftp = self._sftp
        if sftp is None:
            return

        def cb(done, _total):
            now = time.monotonic()
            if now - state['last'] > 0.2:
                state['last'] = now
                self.app.q.put(('sftp_event', ('progress', label, done, total)))

        try:
            func(src, dst, callback=cb)
        except Exception as exc:
            self.app.q.put(('sftp_event', ('status', '%s失败: %s' % (label, exc), 'err')))
            return
        self.app.q.put(('sftp_event', ('progress', label, total, total)))
        self.app.q.put(('sftp_event', ('status', '%s完成：%s' % (label, dst), 'ok')))
        # 只发消息，由 UI 线程读取路径并刷新，工作线程不得触碰 tkinter 控件
        if label == '上传':
            self.app.q.put(('sftp_event', ('remote_refresh',)))
        else:
            self.app.q.put(('sftp_event', ('local_refresh',)))

    # ---------- 队列 ----------

    def _apply(self, payload):
        kind = payload[0]
        if kind == 'state':
            on = payload[1]
            self.conn_btn.configure(text='断 开' if on else '连 接')
            self.state_label.configure(text='已连接' if on else '未连接',
                                       fg=GREEN if on else MUTED)
        elif kind == 'remote':
            _, path, entries = payload
            self._fill_pane(self.remote, path, entries)
        elif kind == 'remote_refresh':
            self._remote_refresh()
        elif kind == 'local_refresh':
            if len(payload) > 1:
                self._local_go(payload[1])
            else:
                cur = self.local['path_var'].get().strip()
                if cur:
                    self._local_go(cur)
        elif kind == 'progress':
            _, label, done, total = payload
            if total:
                self.progress.configure(
                    text='%s中… %s / %s (%.0f%%)' % (label, self._fmt_size(done),
                                                    self._fmt_size(total),
                                                    100 * done / total), fg=ACCENT)
            else:
                self.progress.configure(text='%s中… %s' % (label, self._fmt_size(done)),
                                        fg=ACCENT)
        elif kind == 'status':
            _, text, level = payload
            self.progress.configure(text=text, fg=GREEN if level == 'ok' else RED)


# ======================================================================
# 工具注册与外部扩展
# ======================================================================

BUILTIN_TOOLS = [ServerOpsTool, ResourceTool, NetCheckTool, DeviceTool, SshTool,
                 NetIoTool, IpScanTool, PingMonTool, TraceTool, SerialTool,
                 PortScanTool, SftpTool, DocTool]


def load_external_tools():
    """扫描程序目录下 tools/*.py，导入其中定义了 TOOL（ToolBase 子类）的模块。

    外部工具写法见 README.md；导入失败的文件打印错误并跳过，不影响启动。
    """
    import importlib.util
    found = []
    tools_dir = os.path.join(_base_dir(), 'tools')
    if not os.path.isdir(tools_dir):
        return found
    for fname in sorted(os.listdir(tools_dir)):
        if not fname.endswith('.py') or fname.startswith('_'):
            continue
        path = os.path.join(tools_dir, fname)
        try:
            spec = importlib.util.spec_from_file_location('opsdeck_tool_%s' % fname[:-3], path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            tool = getattr(module, 'TOOL', None)
            if tool is None:
                print('tools/%s: 未定义 TOOL，已跳过' % fname)
                continue
            if not (isinstance(tool, type) and issubclass(tool, ToolBase)):
                print('tools/%s: TOOL 必须是 ToolBase 的子类，已跳过' % fname)
                continue
            found.append(tool)
            print('tools/%s: 已加载工具 %r' % (fname, getattr(tool, 'key', '?')))
        except Exception as exc:
            print('tools/%s: 加载失败: %s' % (fname, exc))
    return found


# ======================================================================
# 主窗口：左侧工具栏 + 右侧内容区
# ======================================================================

SIDEBAR = '#17243e'
SIDEBAR_TEXT = '#c7d3e8'
SIDEBAR_HOVER = '#233452'
SIDEBAR_LINE = '#2b3d63'


class App(tk.Tk):
    """主窗口：左侧导航栏切换工具，右侧为工具内容区，底部全局日志。"""

    def __init__(self):
        super().__init__()
        resolve_font(self)
        if CONFIG_ERROR:
            self.withdraw()
            messagebox.showerror('配置错误',
                                 CONFIG_ERROR + '\n原配置已保留，请修正后重新启动。',
                                 parent=self)
            self.destroy()
            raise SystemExit(1)
        self.title(APP_TITLE + '  ' + APP_VERSION)
        try:
            self.iconbitmap(os.path.join(getattr(sys, '_MEIPASS', _base_dir()),
                                         'assets', 'opsdeck.ico'))
        except tk.TclError:
            pass
        self.geometry('1020x680')
        self.minsize(880, 620)
        self.configure(bg=BG)
        self.q = queue.Queue()
        self.current_ip = SERVERS[0]['ip'] if SERVERS else None
        self.auto_net = tk.BooleanVar(value=False)
        self._service_busy = set()
        self._net_running = False
        self._config_generation = 0
        self.tools = {}
        self._nav_btns = {}
        self._build_ui()
        self._build_tools()
        self.show_tool('ops')
        self.after(200, self._poll_queue)
        self.tools['ops']._trigger_refresh()
        self._trigger_net_check()
        self.after(REFRESH_SEC * 1000, self._auto_tick)
        self.after(NET_REFRESH_SEC * 1000, self._auto_net_tick)
        self.log('配置文件: %s（点左侧「⚙ 配置」可视化修改，保存即生效）' % CONFIG_PATH)

    # ---------- 界面骨架 ----------

    def _build_ui(self):
        sidebar = tk.Frame(self, bg=SIDEBAR, width=180)
        sidebar.pack(side='left', fill='y')
        sidebar.pack_propagate(False)
        brand = tk.Frame(sidebar, bg=SIDEBAR)
        brand.pack(fill='x', padx=14, pady=(14, 4))
        tk.Label(brand, text='OpsDeck', font=(FONT, 15, 'bold'), bg=SIDEBAR,
                 fg='#f1f6ff').pack(anchor='w')
        tk.Label(brand, text='小工具合集 · v' + APP_VERSION, font=(FONT, 8),
                 bg=SIDEBAR, fg='#8fa3c4').pack(anchor='w')
        tk.Frame(sidebar, bg=SIDEBAR_LINE, height=1).pack(fill='x', padx=10, pady=(8, 6))

        nav_holder = tk.Frame(sidebar, bg=SIDEBAR)
        nav_holder.pack(fill='both', expand=True, padx=8)
        nav_canvas = tk.Canvas(nav_holder, bg=SIDEBAR, highlightthickness=0, bd=0)
        nav_scroll = tk.Scrollbar(nav_holder, command=nav_canvas.yview, width=6)
        nav_canvas.configure(yscrollcommand=nav_scroll.set)
        nav_scroll.pack(side='right', fill='y')
        nav_canvas.pack(side='left', fill='both', expand=True)
        self.nav_area = tk.Frame(nav_canvas, bg=SIDEBAR)
        nav_item = nav_canvas.create_window((0, 0), window=self.nav_area, anchor='nw')
        self.nav_area.bind('<Configure>', lambda e: nav_canvas.configure(
            scrollregion=nav_canvas.bbox('all')))
        nav_canvas.bind('<Configure>', lambda e: nav_canvas.itemconfigure(
            nav_item, width=e.width))

        def _nav_wheel(event):
            nav_canvas.yview_scroll(-int(event.delta / 120), 'units')
            return 'break'

        self._nav_wheel = _nav_wheel
        self.nav_area.bind('<MouseWheel>', _nav_wheel)
        nav_canvas.bind('<MouseWheel>', _nav_wheel)

        bottom = tk.Frame(sidebar, bg=SIDEBAR)
        bottom.pack(side='bottom', fill='x', padx=8, pady=10)
        tk.Frame(bottom, bg=SIDEBAR_LINE, height=1).pack(fill='x', pady=(0, 8))
        FlatButton(bottom, text='⚙ 设置 / 配置', command=self._open_config_editor,
                   bg=SIDEBAR_HOVER, fg='#e8eefb', hover='#31476e',
                   font=(FONT, 10, 'bold'), padx=14, pady=9, anchor='w') \
            .pack(fill='x')

        right = tk.Frame(self, bg=BG)
        right.pack(side='left', fill='both', expand=True)
        self.tool_area = tk.Frame(right, bg=BG)
        self.tool_area.pack(fill='both', expand=True, padx=16, pady=(12, 6))
        self.tool_area.rowconfigure(0, weight=1)
        self.tool_area.columnconfigure(0, weight=1)

        self.log_expanded = False
        bot = tk.Frame(right, bg=BG)
        bot.pack(fill='x', padx=16, pady=(6, 12))
        log_head = tk.Frame(bot, bg=CARD, highlightbackground='#e5e7eb', highlightthickness=1)
        log_head.pack(fill='x')
        self.log_toggle = FlatButton(log_head, text='▶ 日志', bg=CARD, fg=MUTED,
                                     hover='#eef2f7', font=(FONT, 9), padx=8, pady=2,
                                     command=self._toggle_log)
        self.log_toggle.pack(side='left')
        self.log_last = tk.Label(log_head, text='（暂无日志）', bg=CARD, fg=MUTED,
                                 font=(FONT, 9), anchor='w')
        self.log_last.pack(side='left', fill='x', expand=True, padx=6)
        self.log_frame = tk.Frame(bot, bg=CARD, highlightbackground='#e5e7eb',
                                  highlightthickness=1)
        self.logw = tk.Text(self.log_frame, height=7, state='disabled', wrap='word',
                            bg=CARD, fg=TEXT, font=('Consolas', 9), relief='flat',
                            bd=4, highlightthickness=0)
        self.logw.pack(fill='both', expand=True)

    def _toggle_log(self):
        self.log_expanded = not self.log_expanded
        if self.log_expanded:
            self.log_frame.pack(fill='both', expand=True, pady=(2, 0))
            self.log_toggle.configure(text='▼ 日志')
        else:
            self.log_frame.pack_forget()
            self.log_toggle.configure(text='▶ 日志')

    def _build_tools(self):
        classes = list(BUILTIN_TOOLS)
        for cls in load_external_tools():
            if cls.key not in [c.key for c in classes]:
                classes.append(cls)
            else:
                self.log('外部工具 %r 与内置工具 key 冲突，已跳过' % cls.key)
        for cls in classes:
            tool = cls(self)
            container = tk.Frame(self.tool_area, bg=BG)
            container.grid(row=0, column=0, sticky='nsew')
            tool.build(container)
            tool.container = container
            self.tools[tool.key] = tool
            btn = FlatButton(self.nav_area, text=tool.title, bg=SIDEBAR, fg=SIDEBAR_TEXT,
                             hover=SIDEBAR_HOVER, font=(FONT, 10), padx=14, pady=9,
                             anchor='w',
                             command=lambda k=tool.key: self.show_tool(k))
            btn.pack(fill='x', pady=1)
            btn.bind('<MouseWheel>', self._nav_wheel)
            self._nav_btns[tool.key] = btn

    def show_tool(self, key):
        if key not in self.tools:
            return
        for k, tool in self.tools.items():
            tool.container.grid_remove()
            tool.visible = False
            b = self._nav_btns[k]
            b.set_colors(SIDEBAR, SIDEBAR_HOVER)
            b.configure(fg=SIDEBAR_TEXT, activeforeground=SIDEBAR_TEXT)
        tool = self.tools[key]
        tool.container.grid()
        tool.visible = True
        b = self._nav_btns[key]
        b.set_colors(ACCENT, ACCENT_D)
        b.configure(fg='#ffffff', activeforeground='#ffffff')
        tool.on_show()

    def switch_server(self, ip):
        """全局切换当前服务器：同步服务器运维与主机资源两个工具。"""
        self.current_ip = ip
        ops = self.tools.get('ops')
        if ops is not None:
            ops._mark_server_btn()
            ops._fill_cards_skeleton()
            ops._trigger_refresh()
        res = self.tools.get('resources')
        if res is not None:
            res._mark_server_btn()
            res.on_server_change()

    # ---------- 配置入口 ----------

    def _open_config_editor(self):
        """打开可视化配置编辑器。"""
        if self._service_busy:
            messagebox.showinfo('操作进行中', '请等待服务操作完成后再修改配置。', parent=self)
            return
        editor = getattr(self, '_cfg_editor', None)
        if editor is not None and editor.winfo_exists():
            try:
                editor.lift()
                editor.focus_force()
                return
            except Exception:
                self._cfg_editor = None
        self._cfg_editor = ConfigEditor(self)

    def _reload_config(self):
        """配置保存后热重载：重读文件、断开旧 SSH、重建各工具。"""
        global CONFIG_PATH, CFG
        try:
            cfg, path = load_config()
        except (ValueError, TypeError) as exc:
            messagebox.showerror('配置错误', str(exc), parent=self)
            return
        self._config_generation += 1
        CFG, CONFIG_PATH = cfg, path
        apply_config(cfg)
        POOL.close_all()
        if self.current_ip not in SERVER_BY_IP:
            self.current_ip = SERVERS[0]['ip'] if SERVERS else None
        for tool in self.tools.values():
            tool.reload()
        self._trigger_net_check()
        self.log('配置已保存并重载：%s' % path)

    def _open_config(self):
        """用系统默认程序打开配置文件（高级用户手动编辑用）。"""
        if open_with_default_app(CONFIG_PATH):
            messagebox.showinfo('提示', '修改并保存 %s 后，\n点左侧「⚙ 配置」→「保存并生效」，\n或重启本工具生效。' % CONFIG_FILE)
        else:
            messagebox.showerror('打开失败', '无法打开配置文件：\n%s' % CONFIG_PATH)

    def _manage_devices(self):
        self._open_config_editor()
        editor = getattr(self, '_cfg_editor', None)
        if editor is not None and editor.winfo_exists():
            editor._switch('devices')

    # ---------- 日志队列与调度 ----------

    def log(self, msg):
        self.q.put(('log', '[%s] %s' % (time.strftime('%H:%M:%S'), msg)))

    def _poll_queue(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                try:
                    self._dispatch(kind, payload)
                except Exception as exc:
                    self.log('界面更新异常 (%s): %s' % (kind, exc))
        except queue.Empty:
            pass
        self.after(200, self._poll_queue)

    def _dispatch(self, kind, payload):
        if kind == 'log':
            self.logw.configure(state='normal')
            self.logw.insert('end', payload + '\n')
            self.logw.see('end')
            self.logw.configure(state='disabled')
            self.log_last.configure(text=payload, fg=TEXT)
            if ('失败' in payload or '异常' in payload) and not self.log_expanded:
                self._toggle_log()
        elif kind == 'svc_status':
            self.tools['ops']._apply_svc_status(payload)
        elif kind == 'conn_status':
            self.tools['ops']._apply_conn_status(payload)
        elif kind == 'resource_result':
            self.tools['resources']._apply_resources(payload)
        elif kind == 'net_result':
            if payload[0] != self._config_generation:
                return
            self.tools['net']._apply(payload[1])
            self.tools['devices']._apply(payload[1])
        elif kind == 'refresh_done':
            self.tools['ops']._refreshing.discard(payload)
        elif kind == 'net_done':
            self._net_running = False
            if payload != self._config_generation:
                self._trigger_net_check()
        elif kind == 'refresh':
            self.tools['ops']._trigger_refresh()
        elif kind == 'service_done':
            self.tools['ops']._service_done(payload)
        elif kind == 'service_detail':
            self._show_service_detail(*payload)
        elif kind == 'ssh_result':
            self.tools['ssh']._apply(payload)
        else:
            # 工具自定义队列消息：声明 queue_kinds 的工具按 key 接收
            for tool in self.tools.values():
                if kind in getattr(tool, 'queue_kinds', ()):
                    tool._apply(payload)
                    break

    def _auto_tick(self):
        self.tools['ops'].on_tick()
        self.tools['resources'].on_tick()
        self.after(REFRESH_SEC * 1000, self._auto_tick)

    def _auto_net_tick(self):
        if self.auto_net.get():
            self._trigger_net_check()
        self.after(NET_REFRESH_SEC * 1000, self._auto_net_tick)

    # ---------- 网络检查 ----------

    def _trigger_net_check(self):
        if not NET_SERVERS and not NTP_CHECKS and not NET_DEVICES:
            net, dev = self.tools.get('net'), self.tools.get('devices')
            if net is not None and not NET_SERVERS and not NTP_CHECKS:
                net.net_health.configure(text='请先添加服务器', fg=MUTED)
            if dev is not None and not NET_DEVICES:
                dev.device_health.configure(text='请先添加网络设备', fg=MUTED)
            return
        if self._net_running:
            return
        self._net_running = True
        net, dev = self.tools.get('net'), self.tools.get('devices')
        if net is not None:
            net.net_health.configure(
                text='检查中…' if NET_SERVERS or NTP_CHECKS else '尚未配置服务器检查', fg=MUTED)
        if dev is not None:
            dev.device_health.configure(
                text='检查中…' if NET_DEVICES else '请点击「管理设备」添加设备', fg=MUTED)
        threading.Thread(target=self._net_task, args=(self._config_generation,),
                         daemon=True).start()

    def _net_task(self, generation):
        try:
            self._net_worker(generation)
        except Exception as exc:
            self.log('网络检查异常: %s' % exc)
        finally:
            self.q.put(('net_done', generation))

    def _net_worker(self, generation):
        rows, bad = [], 0
        servers = copy.deepcopy(NET_SERVERS)
        devices = copy.deepcopy(NET_DEVICES)
        checks = list(NTP_CHECKS)
        targets = [('', ip, name, ports, True) for ip, (name, ports) in servers.items()]
        targets.extend(('device_', d['ip'], d['name'], d['ports'], d['ping']) for d in devices)
        with ThreadPoolExecutor(max_workers=12) as executor:
            pings = {ip: executor.submit(ping, ip)
                     for _, ip, _, _, use_ping in targets if use_ping}
            probes = {(ip, port): executor.submit(tcp, ip, port)
                      for _, ip, _, ports, _ in targets for port in ports}
            for prefix, ip, name, ports, use_ping in targets:
                label = '%s  %s' % (name, ip)
                if use_ping:
                    ok = pings[ip].result()
                    bad += not ok
                    rows.append((prefix + 'ping', label, [('Ping', ok)]))
                if ports:
                    cells = [(str(port), probes[ip, port].result()) for port in ports]
                    bad += sum(1 for _, ok in cells if not ok)
                    rows.append((prefix + 'ports', label, cells))
        for client, server in checks:
            try:
                out, err = POOL.exec(client, 'chronyc -n sources', timeout=15)
                ok = (not err) and any(
                    len(parts) >= 2 and parts[0] == '^*' and parts[1] == server
                    for parts in (line.split() for line in out.splitlines()))
            except Exception:
                ok = False
            bad += 0 if ok else 1
            rows.append(('ntp', 'NTP  %s → %s' % (client, server), [('同步', ok)]))
        self.q.put(('net_result', (generation, rows, bad)))

    # ---------- 服务详情窗口 ----------

    def _show_service_detail(self, title, content):
        window = tk.Toplevel(self)
        window.title(title)
        window.geometry('900x580')
        window.minsize(640, 400)
        window.configure(bg=BG)
        tk.Label(window, text=title, bg=BG, fg=TEXT, font=(FONT, 11, 'bold'),
                 anchor='w', wraplength=840).pack(fill='x', padx=14, pady=12)
        area = tk.Frame(window, bg=CARD)
        area.pack(fill='both', expand=True, padx=14)
        scroll = tk.Scrollbar(area)
        scroll.pack(side='right', fill='y')
        text = tk.Text(area, wrap='word', font=('Consolas', 10), bg=CARD, fg=TEXT,
                       relief='flat', padx=10, pady=10, yscrollcommand=scroll.set)
        text.pack(fill='both', expand=True)
        scroll.configure(command=text.yview)
        text.insert('1.0', content)
        text.configure(state='disabled')
        buttons = tk.Frame(window, bg=BG)
        buttons.pack(fill='x', padx=14, pady=12)

        def copy_content():
            window.clipboard_clear()
            window.clipboard_append(content)

        FlatButton(buttons, text='复制内容', command=copy_content).pack(side='left')

        def export_content():
            filename = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', title)[:100]
            path = filedialog.asksaveasfilename(
                parent=window, title='导出内容', defaultextension='.log',
                initialfile=filename + '_' + time.strftime('%Y%m%d_%H%M%S') + '.log',
                filetypes=[('日志文件', '*.log'), ('文本文件', '*.txt'), ('所有文件', '*.*')])
            if not path:
                return
            try:
                with open(path, 'w', encoding='utf-8', newline='\n') as stream:
                    stream.write(content)
                self.log('已导出：%s' % path)
                messagebox.showinfo('导出完成', '已保存 UTF-8 文件：\n%s' % path, parent=window)
            except OSError as exc:
                messagebox.showerror('导出失败', str(exc))

        FlatButton(buttons, text='导出文件…', command=export_content,
                   bg='#e5e9f0', fg=TEXT, hover='#d6dde8').pack(side='left', padx=8)
        FlatButton(buttons, text='关闭', command=window.destroy,
                   bg='#e5e9f0', fg=TEXT, hover='#d6dde8').pack(side='right')


# ======================================================================
# 弹窗：服务发现 / 网络设备 / 服务编辑 / 配置编辑器
# ======================================================================

class DiscoveryDialog(tk.Toplevel):
    """发现结果由用户筛选、勾选后加入配置；扫描不更改远端服务。"""

    def __init__(self, app, ip):
        super().__init__(app)
        self.app, self.ip = app, ip
        self.generation = app._config_generation
        self.configured = copy.deepcopy(SERVER_BY_IP[ip]['services'])
        self.title('发现服务 · %s · %s' % (SERVER_BY_IP[ip]['name'], ip))
        self.geometry('920x600')
        self.minsize(780, 480)
        self.configure(bg=BG)
        self.transient(app)
        self.results = {'systemd': [], 'docker': []}
        self.selected = set()
        self.scanning = False
        self.q = queue.Queue()
        self.kind = tk.StringVar(value='systemd')
        self.search = tk.StringVar()
        self.show_all = tk.BooleanVar(value=False)

        toolbar = tk.Frame(self, bg=BG)
        toolbar.pack(fill='x', padx=14, pady=12)
        source = ttk.Combobox(toolbar, textvariable=self.kind, state='readonly',
                              values=('systemd', 'docker'), width=12)
        source.pack(side='left')
        source.bind('<<ComboboxSelected>>', lambda e: self._source_changed())
        self.scan_btn = FlatButton(toolbar, text='扫描', command=self._scan, pady=3)
        self.scan_btn.pack(side='left', padx=8)
        tk.Label(toolbar, text='搜索', bg=BG, fg=TEXT, font=(FONT, 9)) \
            .pack(side='left', padx=(8, 4))
        tk.Entry(toolbar, textvariable=self.search, font=(FONT, 10), width=24) \
            .pack(side='left')
        self.search.trace_add('write', lambda *_: self._render())
        tk.Checkbutton(toolbar, text='显示全部系统服务', variable=self.show_all,
                       command=self._render, bg=BG, fg=TEXT, font=(FONT, 9)) \
            .pack(side='left', padx=10)
        tk.Label(self,
                 text='systemd 默认展示已配置、本地自定义及常见业务候选；分类仅用于筛选。勾选后才加入管理。',
                 font=(FONT, 9), bg=BG, fg=MUTED, anchor='w', wraplength=870).pack(fill='x', padx=14)
        self.status = tk.Label(self, text='', font=(FONT, 9), bg=BG, fg=MUTED,
                               anchor='w', wraplength=870)
        self.status.pack(fill='x', padx=14, pady=6)

        frame = tk.Frame(self, bg=BG)
        frame.pack(fill='both', expand=True, padx=14)
        columns = ('check', 'id', 'state', 'source')
        self.tree = ttk.Treeview(frame, columns=columns, show='headings', selectmode='none')
        for key, title, width in zip(columns, ('选择', '服务 / 容器名称', '状态', '分类 / 镜像'),
                                     (70, 260, 220, 230)):
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, minwidth=55)
        scroll = ttk.Scrollbar(frame, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        self.tree.pack(fill='both', expand=True)
        self.tree.bind('<Button-1>', self._toggle)
        self.tree.tag_configure('configured', foreground=MUTED)

        foot = tk.Frame(self, bg=BG)
        foot.pack(fill='x', padx=14, pady=12)
        FlatButton(foot, text='全选当前结果', command=self._select_visible,
                   bg='#e5e9f0', fg=TEXT, hover='#d6dde8').pack(side='left')
        FlatButton(foot, text='清空选择', command=self._clear_selection,
                   bg='#e5e9f0', fg=TEXT, hover='#d6dde8').pack(side='left', padx=8)
        self.count = tk.Label(foot, text='', font=(FONT, 9), bg=BG, fg=MUTED)
        self.count.pack(side='left')
        self.add_btn = FlatButton(foot, text='加入管理并保存', command=self._import)
        self.add_btn.pack(side='right')

        self.visible = {}
        self._poll_id = self.after(150, self._poll)
        self._scan()

    def destroy(self):
        if getattr(self, '_poll_id', None):
            self.after_cancel(self._poll_id)
            self._poll_id = None
        super().destroy()

    def _source_changed(self):
        self.search.set('')
        self._render()

    def _scan(self):
        if self.scanning:
            return
        self.scanning = True
        kind = self.kind.get()
        self.scan_btn.configure(state='disabled')
        self.status.configure(text='正在扫描 %s @ %s…' % (kind, self.ip), fg=MUTED)
        threading.Thread(target=self._worker, args=(kind,), daemon=True).start()

    def _worker(self, kind):
        try:
            def execute(host, command, timeout):
                return POOL.exec(host, command, timeout=timeout, sudo=kind == 'docker')

            records, warning = discover_services(execute, self.ip, kind, self.configured)
            self.q.put((kind, records, warning, None))
        except Exception as exc:
            self.q.put((kind, [], '', str(exc)))

    def _poll(self):
        try:
            while True:
                kind, records, warning, error = self.q.get_nowait()
                self.scanning = False
                self.scan_btn.configure(state='normal')
                if self.app._config_generation != self.generation:
                    self.status.configure(text='配置已变更，请关闭此窗口后重新发现服务。', fg=RED)
                    self.add_btn.configure(state='disabled')
                    continue
                if error:
                    self.status.configure(text='%s 扫描失败：%s' % (kind, error), fg=RED)
                    self.app.log('%s 服务发现失败 @ %s: %s' % (kind, self.ip, error))
                    continue
                self.results[kind] = records
                keys = {(kind, row['id']) for row in records}
                self.selected = {key for key in self.selected
                                 if key[0] != kind or key in keys}
                self.status.configure(
                    text='%s 扫描完成，共 %d 项%s' % (kind, len(records),
                                                    ' · ' + warning if warning else ''),
                    fg=RED if warning else MUTED)
                self._render()
        except queue.Empty:
            pass
        self._poll_id = self.after(150, self._poll)

    def _render(self):
        if not hasattr(self, 'tree'):
            return
        position = self.tree.yview()
        self.tree.delete(*self.tree.get_children())
        self.visible = {}
        kind, query = self.kind.get(), self.search.get().strip().casefold()
        for row in self.results[kind]:
            if kind == 'systemd' and not self.show_all.get() and not row['candidate']:
                continue
            if query and query not in (row['id'] + ' ' + row['label'] + ' '
                                       + row['state'] + ' ' + row['source']).casefold():
                continue
            key = (kind, row['id'])
            check = ('已加入' if row['configured'] else
                     '模板' if row['template'] else
                     '☑' if key in self.selected else '☐')
            iid = self.tree.insert('', 'end', values=(check, row['id'], row['state'], row['source']),
                                   tags=('configured',) if row['configured'] else ())
            self.visible[iid] = row
        self.count.configure(text='显示 %d / %d 项 · 已选 %d 项'
                             % (len(self.visible), len(self.results[kind]), len(self.selected)))
        if position:
            self.tree.yview_moveto(position[0])

    def _toggle(self, event):
        iid = self.tree.identify_row(event.y)
        row = self.visible.get(iid)
        if row and not row['configured'] and not row['template']:
            key = (self.kind.get(), row['id'])
            if key in self.selected:
                self.selected.remove(key)
            else:
                self.selected.add(key)
            self._render()
            return 'break'
        return None

    def _select_visible(self):
        for row in self.visible.values():
            if row['configured'] or row['template']:
                continue
            self.selected.add((self.kind.get(), row['id']))
        self._render()

    def _clear_selection(self):
        self.selected.clear()
        self._render()

    def _import(self):
        if self.app._config_generation != self.generation:
            messagebox.showinfo('配置已变更', '请关闭后重新发现服务。', parent=self)
            return
        editor = getattr(self.app, '_cfg_editor', None)
        if self.app._service_busy or \
                (editor is not None and editor.winfo_exists()):
            messagebox.showinfo('操作进行中', '请完成服务操作或保存关闭配置编辑器后再加入管理。',
                                parent=self)
            return
        rows = [row for kind, records in self.results.items()
                for row in records if (kind, row['id']) in self.selected]
        if not rows:
            messagebox.showinfo('尚未选择', '请先勾选需要管理的服务。', parent=self)
            return
        config = copy.deepcopy(CFG)
        try:
            count = merge_discovered_services(config, self.ip, rows)
            save_config(config)
        except (OSError, ValueError) as exc:
            messagebox.showerror('保存失败', str(exc), parent=self)
            return
        self.app._reload_config()
        self.app.log('服务发现：已将 %d 项加入 %s 的管理配置' % (count, self.ip))
        self.destroy()


class NetworkDeviceDialog(tk.Toplevel):
    """新增/编辑独立网络设备（摄像头、交换机等）。"""

    def __init__(self, parent, device=None):
        super().__init__(parent)
        self.title('编辑网络设备' if device else '新增网络设备')
        self.configure(bg=BG)
        self.resizable(False, False)
        self.transient(parent)
        self.result = None
        device = device or {}
        form = tk.Frame(self, bg=BG)
        form.pack(padx=18, pady=16)
        self.entries = {}
        for index, (key, title, value) in enumerate((
                ('name', '名称', device.get('name', '')),
                ('ip', 'IPv4 地址 *', device.get('ip', '')),
                ('ports', 'TCP 端口', ','.join(str(p) for p in device.get('ports', []))))):
            tk.Label(form, text=title, bg=BG, fg=TEXT, font=(FONT, 10)) \
                .grid(row=index, column=0, sticky='e', pady=6)
            entry = tk.Entry(form, width=32, font=(FONT, 10))
            entry.insert(0, value)
            entry.grid(row=index, column=1, padx=10, pady=6)
            self.entries[key] = entry
        self.use_ping = tk.BooleanVar(value=device.get('ping', True))
        tk.Checkbutton(form, text='检查 Ping（设备禁用 ICMP 时可取消）',
                       variable=self.use_ping, bg=BG, fg=TEXT, font=(FONT, 9)) \
            .grid(row=3, column=0, columnspan=2, sticky='w', pady=6)
        tk.Label(form,
                 text='多个端口用逗号分隔，例如 80,443,554；请填写设备实际开启的 TCP 端口。\n'
                      '无需 SSH 账号。端口连通不代表视频画面正常。',
                 bg=BG, fg=MUTED, font=(FONT, 9), justify='left') \
            .grid(row=4, column=0, columnspan=2, sticky='w', pady=8)
        buttons = tk.Frame(form, bg=BG)
        buttons.grid(row=5, column=0, columnspan=2, pady=(8, 0))
        FlatButton(buttons, text='确定', command=self._ok).pack(side='left', padx=6)
        FlatButton(buttons, text='取消', command=self.destroy,
                   bg='#e5e9f0', fg=TEXT, hover='#d6dde8').pack(side='left', padx=6)
        self.entries['ip'].focus_set()
        self.grab_set()
        self.wait_window()

    def _ok(self):
        try:
            tokens = [t for t in re.split(r'[,，、\s/]+', self.entries['ports'].get().strip()) if t]
            if any(not t.isdigit() or not 1 <= int(t) <= 65535 for t in tokens):
                raise ValueError('TCP 端口必须为 1 到 65535 的整数，用逗号分隔')
            ip = self.entries['ip'].get().strip()
            device = {
                'ip': ip,
                'name': self.entries['name'].get().strip() or ip,
                'ports': list(dict.fromkeys(int(t) for t in tokens)),
                'ping': self.use_ping.get(),
            }
            validate_network_device(device)
        except ValueError as exc:
            messagebox.showerror('配置不正确', str(exc), parent=self)
            return
        self.result = device
        self.destroy()


class ServiceEditDialog(tk.Toplevel):
    """新增/编辑单个服务的小弹窗；确定后结果放在 self.result。"""

    def __init__(self, parent, svc=None):
        super().__init__(parent)
        self.title('编辑服务' if svc else '新增服务')
        self.configure(bg=BG)
        self.resizable(False, False)
        self.transient(parent)
        self.result = None
        svc = svc or {}
        frm = tk.Frame(self, bg=BG)
        frm.pack(padx=16, pady=(14, 4))
        rows = [('服务标识 *', 'id', svc.get('id', '')),
                ('显示名称', 'label', svc.get('label', '')),
                ('端口说明', 'port', svc.get('port', ''))]
        self.entries = {}
        for i, (lab, key, val) in enumerate(rows):
            tk.Label(frm, text=lab, bg=BG, fg=TEXT, font=(FONT, 10),
                     anchor='e', width=10).grid(row=i, column=0, sticky='e', pady=4)
            e = tk.Entry(frm, width=28, font=(FONT, 10), relief='flat', bg=CARD,
                         highlightbackground='#e5e7eb', highlightthickness=1)
            e.grid(row=i, column=1, sticky='w', pady=4, ipady=3, padx=(6, 0))
            e.insert(0, val)
            self.entries[key] = e
        tk.Label(frm, text='类型', bg=BG, fg=TEXT, font=(FONT, 10),
                 anchor='e', width=10).grid(row=3, column=0, sticky='e', pady=4)
        self.type_var = tk.StringVar(value=svc.get('type', 'systemd'))
        om = tk.OptionMenu(frm, self.type_var, 'systemd', 'docker', 'process')
        om.configure(font=(FONT, 10), bg=CARD, fg=TEXT, relief='flat',
                     highlightthickness=1, highlightbackground='#e5e7eb',
                     activebackground='#eef2f7')
        om.grid(row=3, column=1, sticky='w', pady=4, padx=(6, 0))
        tk.Label(frm, text='标识即 systemctl / docker / pgrep 使用的名字；\n'
                           'process 类型只提供只读状态查询',
                 bg=BG, fg=MUTED, font=(FONT, 9), justify='left') \
            .grid(row=4, column=0, columnspan=2, sticky='w', pady=(4, 0))
        btns = tk.Frame(self, bg=BG)
        btns.pack(pady=(6, 14))
        FlatButton(btns, text='确定', command=self._ok, padx=18).pack(side='left', padx=6)
        FlatButton(btns, text='取消', command=self.destroy, bg='#e5e9f0',
                   fg=TEXT, hover='#d6dde8', padx=18).pack(side='left', padx=6)
        self.entries['id'].focus_set()
        self.grab_set()
        self.wait_window()

    def _ok(self):
        sid = self.entries['id'].get().strip()
        if not sid:
            messagebox.showwarning('提示', '服务标识不能为空', parent=self)
            return
        self.result = {
            'id': sid,
            'label': self.entries['label'].get().strip() or sid,
            'type': self.type_var.get(),
            'port': self.entries['port'].get().strip(),
        }
        self.destroy()


class ConfigEditor(tk.Toplevel):
    """可视化配置编辑器：服务器/服务/端口/NTP/SSH账号，保存后立即生效。"""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title('配置编辑（保存后立即生效，无需重启）')
        self.geometry('780x620')
        self.minsize(720, 560)
        self.configure(bg=BG)
        self.protocol('WM_DELETE_WINDOW', self.destroy)
        self.cfg = json.loads(json.dumps(CFG))
        self.cfg.setdefault('net_ports', {})
        self.cfg.setdefault('ntp_checks', [])
        self.cfg.setdefault('network_devices', [])
        self._cur_tab = None
        self._build()
        self._switch('srv')

    def _build(self):
        bar = tk.Frame(self, bg=BG)
        bar.pack(fill='x', padx=12, pady=(10, 4))
        self.tab_btns = {}
        for key, label in [('srv', '服务器与服务'), ('net', '服务器端口'),
                           ('devices', '网络设备'), ('misc', 'NTP 时钟')]:
            b = FlatButton(bar, text=label, bg='#e5e9f0', fg=TEXT, hover='#d6dde8',
                           font=(FONT, 10),
                           command=lambda k=key: self._switch(k))
            b.pack(side='left', padx=(0, 4))
            self.tab_btns[key] = b
        FlatButton(bar, text='打开 JSON 文件', command=self.app._open_config,
                   bg='#e5e9f0', fg=MUTED, hover='#d6dde8',
                   font=(FONT, 9), padx=10, pady=4).pack(side='right')
        self.body = tk.Frame(self, bg=BG)
        self.body.pack(fill='both', expand=True, padx=12, pady=4)
        self.panes = {}
        for key in ['srv', 'net', 'devices', 'misc']:
            self.panes[key] = tk.Frame(self.body, bg=BG)
        self._build_srv(self.panes['srv'])
        foot = tk.Frame(self, bg=BG)
        foot.pack(fill='x', padx=12, pady=(4, 12))
        tk.Label(foot, text='保存到 %s，立即生效' % CONFIG_FILE, bg=BG, fg=MUTED,
                 font=(FONT, 9)).pack(side='left')
        FlatButton(foot, text='取消', command=self.destroy, bg='#e5e9f0', fg=TEXT,
                   hover='#d6dde8', padx=18).pack(side='right', padx=(6, 0))
        FlatButton(foot, text='保存并生效', command=self._save,
                   font=(FONT, 10, 'bold'), padx=18).pack(side='right')

    def _switch(self, key):
        if self._cur_tab == 'misc' and key != 'misc':
            try:
                self._commit_misc()
            except ValueError as exc:
                messagebox.showerror('校验失败', str(exc), parent=self)
                return
        if self._cur_tab == 'srv' and key != 'srv':
            self._commit_srv_form()
        if self._cur_tab == 'net' and key != 'net':
            self._commit_net()
        if key == 'net':
            self._build_net(self.panes['net'])
        elif key == 'devices':
            self._build_devices(self.panes['devices'])
        elif key == 'misc':
            self._build_misc(self.panes['misc'])
        else:  # srv
            self._resync_srv_tab()
        for k, p in self.panes.items():
            p.pack_forget()
            self.tab_btns[k].set_colors('#e5e9f0', '#d6dde8')
            self.tab_btns[k].configure(fg=TEXT, activeforeground=TEXT)
        self.panes[key].pack(fill='both', expand=True)
        self.tab_btns[key].set_colors(ACCENT, ACCENT_D)
        self.tab_btns[key].configure(fg='#ffffff', activeforeground='#ffffff')
        self._cur_tab = key

    def _resync_srv_tab(self):
        """从其他页签切回服务器页签：刷新列表并恢复选中项。"""
        if not self.cfg['servers']:
            self._refresh_srv_list()
            return
        sel = self.srv_list.curselection()
        ip = self.cfg['servers'][sel[0]].get('ip') if sel else self.cfg['servers'][0].get('ip')
        ips = [s.get('ip') for s in self.cfg['servers']]
        if ip not in ips:
            ip = ips[0]
        self._refresh_srv_list(keep_ip=ip)
        idx = ips.index(ip)
        self.srv_list.selection_set(idx)
        self._load_srv_form(self.cfg['servers'][idx])

    @staticmethod
    def _entry(parent, width=24, val=''):
        e = tk.Entry(parent, width=width, font=(FONT, 10), relief='flat', bg='#f7f9fc',
                     fg=TEXT, highlightbackground='#e5e7eb', highlightthickness=1)
        if val:
            e.insert(0, str(val))
        return e

    # ---------- 服务器与服务 ----------

    def _build_srv(self, pane):
        left = tk.Frame(pane, bg=BG)
        left.pack(side='left', fill='y', pady=6)
        tk.Label(left, text='服务器列表', bg=BG, fg=MUTED, font=(FONT, 9)).pack(anchor='w')
        self.srv_list = tk.Listbox(left, width=24, height=20, font=(FONT, 10),
                                   relief='flat', bg=CARD, fg=TEXT,
                                   highlightbackground='#e5e7eb', highlightthickness=1,
                                   selectbackground=ACCENT, selectforeground='#ffffff',
                                   activestyle='none', exportselection=False)
        self.srv_list.pack(fill='y', expand=True, pady=4)
        self.srv_list.bind('<<ListboxSelect>>', self._on_srv_select)
        row = tk.Frame(left, bg=BG)
        row.pack(fill='x')
        FlatButton(row, text='＋ 新增', command=self._add_srv, bg='#e5e9f0', fg=TEXT,
                   hover='#d6dde8', font=(FONT, 9), padx=8, pady=3).pack(side='left', padx=(0, 4))
        FlatButton(row, text='－ 删除', command=self._del_srv, bg='#fdecec', fg=RED,
                   hover='#f9d5d5', font=(FONT, 9), padx=8, pady=3).pack(side='left')

        right = tk.Frame(pane, bg=BG)
        right.pack(side='left', fill='both', expand=True, padx=(12, 0), pady=6)
        card = tk.Frame(right, bg=CARD, highlightbackground='#e5e7eb', highlightthickness=1)
        card.pack(fill='x')
        form = tk.Frame(card, bg=CARD)
        form.pack(padx=14, pady=10, anchor='w')
        fields = [('IP 地址 *', 'ip', 18), ('显示名称', 'name', 18), ('说明', 'sub', 18),
                  ('SSH 用户名 *', 'ssh_user', 18), ('SSH 密码', 'ssh_pass', 18),
                  ('检测端口(逗号分隔)', 'ports', 30)]
        self.srv_e = {}
        for i, (lab, key, w) in enumerate(fields):
            tk.Label(form, text=lab, bg=CARD, fg=TEXT, font=(FONT, 9),
                     anchor='e', width=15).grid(row=i, column=0, sticky='e', pady=3)
            e = self._entry(form, w)
            e.grid(row=i, column=1, sticky='w', padx=(6, 0), ipady=2, pady=3)
            self.srv_e[key] = e
        self.srv_e['ssh_pass'].configure(show='●')
        sudo_row = tk.Frame(card, bg=CARD)
        sudo_row.pack(fill='x', padx=14, pady=(2, 8))
        self.sudo_enabled = tk.BooleanVar(value=False)
        tk.Checkbutton(sudo_row, text='使用 sudo', variable=self.sudo_enabled,
                       bg=CARD, fg=TEXT, font=(FONT, 9), activebackground=CARD,
                       selectcolor=CARD, highlightthickness=0, bd=0,
                       command=self._sudo_changed).pack(side='left')
        self.sudo_mode = tk.StringVar(value='密码 sudo')
        self.sudo_mode_box = ttk.Combobox(sudo_row, textvariable=self.sudo_mode,
                                          values=('密码 sudo', '免密 sudo'),
                                          state='readonly', width=12)
        self.sudo_mode_box.pack(side='left', padx=8)
        self.sudo_mode_box.bind('<<ComboboxSelected>>', lambda e: self._sudo_changed())
        self.sudo_reuse = tk.BooleanVar(value=True)
        self.sudo_reuse_box = tk.Checkbutton(sudo_row, text='sudo 复用 SSH 密码',
                                             variable=self.sudo_reuse, bg=CARD, fg=TEXT,
                                             font=(FONT, 9), activebackground=CARD,
                                             selectcolor=CARD, highlightthickness=0, bd=0,
                                             command=self._sudo_changed)
        self.sudo_reuse_box.pack(side='left', padx=8)
        self.sudo_pass = self._entry(sudo_row, 18)
        self.sudo_pass.configure(show='●')
        self.sudo_pass.pack(side='left', padx=4, ipady=2)
        tk.Label(sudo_row, text='独立 sudo 密码', bg=CARD, fg=MUTED,
                 font=(FONT, 9)).pack(side='left', padx=4)
        tk.Label(right, text='该服务器的服务（双击编辑）', bg=BG, fg=MUTED,
                 font=(FONT, 9)).pack(anchor='w', pady=(8, 0))
        svc_box = tk.Frame(right, bg=CARD, highlightbackground='#e5e7eb', highlightthickness=1)
        svc_box.pack(fill='both', expand=True, pady=4)
        self.svc_list = tk.Listbox(svc_box, height=8, font=(FONT, 10), relief='flat',
                                   bg=CARD, fg=TEXT, highlightthickness=0,
                                   selectbackground=ACCENT, selectforeground='#ffffff',
                                   activestyle='none', exportselection=False)
        self.svc_list.pack(fill='both', expand=True, padx=2, pady=2)
        self.svc_list.bind('<Double-Button-1>', lambda e: self._edit_svc())
        btns = tk.Frame(right, bg=BG)
        btns.pack(fill='x')
        for txt, cmd in [('＋ 新增', self._add_svc), ('✎ 编辑', self._edit_svc),
                         ('－ 删除', self._del_svc),
                         ('↑', lambda: self._move_svc(-1)),
                         ('↓', lambda: self._move_svc(1))]:
            FlatButton(btns, text=txt, command=cmd, bg='#e5e9f0', fg=TEXT,
                       hover='#d6dde8', font=(FONT, 9), padx=8, pady=3) \
                .pack(side='left', padx=(0, 4))
        self._refresh_srv_list()
        if self.cfg['servers']:
            self.srv_list.selection_set(0)
            self._load_srv_form(self.cfg['servers'][0])

    def _sudo_changed(self):
        on = self.sudo_enabled.get()
        needs_password = on and self.sudo_mode.get() == '密码 sudo'
        self.sudo_mode_box.configure(state='readonly' if on else 'disabled')
        self.sudo_reuse_box.configure(state='normal' if needs_password else 'disabled')
        self.sudo_pass.configure(state='normal'
                                 if needs_password and not self.sudo_reuse.get()
                                 else 'disabled')

    def _refresh_srv_list(self, keep_ip=None):

        self.srv_list.delete(0, 'end')
        for s in self.cfg['servers']:
            mark = ' 🔑' if s.get('ssh_user') else ''
            self.srv_list.insert('end', '%s  (%s)%s' % (s.get('name', ''), s.get('ip', ''), mark))
        if keep_ip:
            for i, s in enumerate(self.cfg['servers']):
                if s.get('ip') == keep_ip:
                    self.srv_list.selection_set(i)
                    self.srv_list.see(i)
                    break

    def _cur_server(self):
        sel = self.srv_list.curselection()
        if not sel or sel[0] >= len(self.cfg['servers']):
            return None
        return self.cfg['servers'][sel[0]]

    def _on_srv_select(self, _evt):
        s = self._cur_server()
        if s is not None:
            self._load_srv_form(s)

    def _load_srv_form(self, s):
        self.srv_e['ip'].delete(0, 'end')
        self.srv_e['ip'].insert(0, s.get('ip', ''))
        self.srv_e['name'].delete(0, 'end')
        self.srv_e['name'].insert(0, s.get('name', ''))
        self.srv_e['sub'].delete(0, 'end')
        self.srv_e['sub'].insert(0, s.get('sub', ''))
        self.srv_e['ports'].delete(0, 'end')
        ports = self.cfg['net_ports'].get(s.get('ip'), [22])
        self.srv_e['ports'].insert(0, ', '.join(str(p) for p in ports))
        self.srv_e['ssh_user'].delete(0, 'end')
        self.srv_e['ssh_user'].insert(0, s.get('ssh_user') or self.cfg.get('ssh_user', ''))
        self.srv_e['ssh_pass'].delete(0, 'end')
        self.srv_e['ssh_pass'].insert(0, s.get('ssh_pass') or self.cfg.get('ssh_pass', ''))
        self.sudo_enabled.set(s.get('sudo_mode', 'none') != 'none')
        self.sudo_mode.set('免密 sudo' if s.get('sudo_mode') == 'nopasswd'
                           else '密码 sudo')
        self.sudo_reuse.set(s.get('sudo_use_ssh_password', True))
        self.sudo_pass.delete(0, 'end')
        self.sudo_pass.insert(0, s.get('sudo_password', ''))
        self._sudo_changed()
        self._refresh_svc_list(s)

    def _refresh_svc_list(self, s):
        self.svc_list.delete(0, 'end')
        for svc in s.get('services', []):
            self.svc_list.insert('end', '%s  ·  %s  ·  %s  ·  端口 %s'
                                 % (svc.get('label', svc.get('id', '')), svc.get('id', ''),
                                    svc.get('type', ''), svc.get('port', '')))

    def _commit_srv_form(self):
        """把右侧表单写回当前选中的服务器（含 IP 变更时迁移端口配置）。"""
        s = self._cur_server()
        if s is None:
            return
        old_ip = s.get('ip', '')
        new_ip = self.srv_e['ip'].get().strip()
        if not new_ip:
            new_ip = old_ip
            self.srv_e['ip'].delete(0, 'end')
            self.srv_e['ip'].insert(0, old_ip)
        if new_ip != old_ip:
            if any(x is not s and x.get('ip') == new_ip for x in self.cfg['servers']):
                messagebox.showwarning('提示', 'IP %s 已存在，未修改' % new_ip, parent=self)
                self.srv_e['ip'].delete(0, 'end')
                self.srv_e['ip'].insert(0, old_ip)
                new_ip = old_ip
            else:
                np = self.cfg['net_ports']
                if old_ip in np:
                    np[new_ip] = np.pop(old_ip)
                s['ip'] = new_ip
                self.cfg['ntp_checks'] = [[new_ip if ip == old_ip else ip for ip in pair]
                                          for pair in self.cfg['ntp_checks']]
        s['name'] = self.srv_e['name'].get().strip() or s['ip']
        s['sub'] = self.srv_e['sub'].get().strip()
        ports = []
        for tok in re.split(r'[,，、\s/]+', self.srv_e['ports'].get()):
            if tok.strip().isdigit() and 1 <= int(tok) <= 65535:
                ports.append(int(tok))
        self.cfg['net_ports'][s['ip']] = ports or [22]
        user = self.srv_e['ssh_user'].get().strip()
        password = self.srv_e['ssh_pass'].get()
        if user:
            s['ssh_user'] = user
        else:
            s.pop('ssh_user', None)
        if password:
            s['ssh_pass'] = password
        else:
            s.pop('ssh_pass', None)
        labels = {'免密 sudo': 'nopasswd', '密码 sudo': 'password'}
        s['sudo_mode'] = labels[self.sudo_mode.get()] if self.sudo_enabled.get() else 'none'
        s['sudo_use_ssh_password'] = self.sudo_reuse.get()
        if s['sudo_mode'] == 'password' and not self.sudo_reuse.get():
            s['sudo_password'] = self.sudo_pass.get()
        else:
            s.pop('sudo_password', None)

    def _add_srv(self):
        self.cfg['servers'].append({'ip': '192.168.1.10', 'name': '新服务器', 'sub': '',
                                    'ssh_user': self.cfg.get('ssh_user', 'root'),
                                    'ssh_pass': self.cfg.get('ssh_pass', ''),
                                    'services': []})
        self.cfg['net_ports']['192.168.1.10'] = [22]
        self._refresh_srv_list()
        self.srv_list.selection_clear(0, 'end')
        self.srv_list.selection_set('end')
        self.srv_list.see('end')
        self._on_srv_select(None)
        self.srv_e['ip'].focus_set()
        self.srv_e['ip'].select_range(0, 'end')

    def _del_srv(self):
        s = self._cur_server()
        if s is None:
            return
        if not messagebox.askyesno('确认删除',
                                   '删除服务器【%s  %s】及其全部服务配置？'
                                   % (s.get('name', ''), s.get('ip', '')), parent=self):
            return
        self.cfg['servers'].remove(s)
        self.cfg['net_ports'].pop(s.get('ip'), None)
        self.cfg['ntp_checks'] = [x for x in self.cfg['ntp_checks'] if s.get('ip') not in x]
        self._refresh_srv_list()
        if self.cfg['servers']:
            self.srv_list.selection_set(0)
            self._load_srv_form(self.cfg['servers'][0])
        else:
            for e in self.srv_e.values():
                e.delete(0, 'end')
            self.svc_list.delete(0, 'end')

    def _cur_svc_index(self):
        sel = self.svc_list.curselection()
        return sel[0] if sel else None

    def _add_svc(self):
        s = self._cur_server()
        if s is None:
            messagebox.showwarning('提示', '请先在左侧选择一台服务器', parent=self)
            return
        d = ServiceEditDialog(self)
        if d.result:
            s.setdefault('services', []).append(d.result)
            self._refresh_svc_list(s)

    def _edit_svc(self):
        s = self._cur_server()
        i = self._cur_svc_index()
        if s is None or i is None or i >= len(s.get('services', [])):
            return
        d = ServiceEditDialog(self, s['services'][i])
        if d.result:
            s['services'][i] = d.result
            self._refresh_svc_list(s)
            self.svc_list.selection_set(i)

    def _del_svc(self):
        s = self._cur_server()
        i = self._cur_svc_index()
        if s is None or i is None or i >= len(s.get('services', [])):
            return
        del s['services'][i]
        self._refresh_svc_list(s)

    def _move_svc(self, delta):
        s = self._cur_server()
        i = self._cur_svc_index()
        if s is None or i is None:
            return
        j = i + delta
        svcs = s.get('services', [])
        if 0 <= j < len(svcs):
            svcs[i], svcs[j] = svcs[j], svcs[i]
            self._refresh_svc_list(s)
            self.svc_list.selection_set(j)

    # ---------- 网络设备 ----------

    def _build_devices(self, pane):
        for widget in pane.winfo_children():
            widget.destroy()
        tk.Label(pane, text='摄像头、交换机等网络设备：仅检测 Ping / TCP 端口，不使用 SSH 或 sudo。',
                 bg=BG, fg=TEXT, font=(FONT, 10), anchor='w', wraplength=720) \
            .pack(fill='x', pady=10)
        frame = tk.Frame(pane, bg=BG)
        frame.pack(fill='both', expand=True)
        columns = ('name', 'ip', 'ports', 'ping')
        self.devices_tree = ttk.Treeview(frame, columns=columns, show='headings',
                                         selectmode='browse')
        for key, title, width in zip(columns, ('设备名称', 'IP 地址', 'TCP 端口', 'Ping'),
                                     (180, 150, 260, 70)):
            self.devices_tree.heading(key, text=title)
            self.devices_tree.column(key, width=width, minwidth=60)
        scroll = ttk.Scrollbar(frame, orient='vertical', command=self.devices_tree.yview)
        self.devices_tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        self.devices_tree.pack(fill='both', expand=True)
        self.devices_tree.bind('<Double-Button-1>', lambda e: self._edit_device())
        buttons = tk.Frame(pane, bg=BG)
        buttons.pack(fill='x', pady=10)
        for text, callback in [('＋ 添加设备', self._add_device),
                               ('编辑', self._edit_device),
                               ('删除', self._delete_device)]:
            FlatButton(buttons, text=text, command=callback, bg='#e5e9f0', fg=TEXT,
                       hover='#d6dde8').pack(side='left', padx=(0, 8))
        tk.Label(pane, text='保存后在主界面「网络设备」页查看结果；自动检查与「网络检查」共享，每 15 秒一次。',
                 bg=BG, fg=MUTED, font=(FONT, 9), anchor='w', wraplength=720).pack(fill='x', pady=4)
        self._refresh_devices()

    def _refresh_devices(self, select_ip=None):
        self.devices_tree.delete(*self.devices_tree.get_children())
        for index, device in enumerate(self.cfg['network_devices']):
            iid = str(index)
            self.devices_tree.insert('', 'end', iid=iid, values=(
                device.get('name') or device['ip'], device['ip'],
                ', '.join(str(p) for p in device.get('ports', [])),
                '是' if device.get('ping', True) else '否'))
            if device['ip'] == select_ip:
                self.devices_tree.selection_set(iid)
                self.devices_tree.see(iid)

    def _add_device(self):
        dialog = NetworkDeviceDialog(self)
        if dialog.result:
            if any(device['ip'] == dialog.result['ip'] for device in self.cfg['network_devices']):
                messagebox.showerror('IP 重复', '网络设备列表中已存在该 IP。', parent=self)
                return
            self.cfg['network_devices'].append(dialog.result)
            self._refresh_devices(dialog.result['ip'])

    def _edit_device(self):
        selection = self.devices_tree.selection()
        if not selection:
            return
        index = int(selection[0])
        dialog = NetworkDeviceDialog(self, self.cfg['network_devices'][index])
        if dialog.result:
            if any(i != index and device['ip'] == dialog.result['ip']
                   for i, device in enumerate(self.cfg['network_devices'])):
                messagebox.showerror('IP 重复', '网络设备列表中已存在该 IP。', parent=self)
                return
            self.cfg['network_devices'][index] = dialog.result
            self._refresh_devices(dialog.result['ip'])

    def _delete_device(self):
        selection = self.devices_tree.selection()
        if not selection:
            return
        index = int(selection[0])
        device = self.cfg['network_devices'][index]
        if messagebox.askyesno('删除设备', '从本机监测配置中删除 %s（%s）？'
                               % (device.get('name', ''), device['ip']), parent=self):
            self.cfg['network_devices'].pop(index)
            self._refresh_devices()

    # ---------- 服务器端口 ----------

    def _build_net(self, pane):
        for w in pane.winfo_children():
            w.destroy()
        self.net_e = {}
        tk.Label(pane, text='各服务器在「网络检查」页签中探测的 TCP 端口（逗号分隔）：',
                 bg=BG, fg=MUTED, font=(FONT, 9), anchor='w').pack(fill='x', pady=(4, 6))
        for s in self.cfg['servers']:
            row = tk.Frame(pane, bg=CARD, highlightbackground='#e5e7eb', highlightthickness=1)
            row.pack(fill='x', pady=2)
            tk.Label(row, text='%s  %s' % (s.get('name', ''), s.get('ip', '')),
                     bg=CARD, fg=TEXT, width=26, anchor='w', font=(FONT, 10)) \
                .pack(side='left', padx=(10, 6), pady=6)
            ports = self.cfg['net_ports'].get(s.get('ip'), [22])
            e = self._entry(row, 36, ', '.join(str(p) for p in ports))
            e.pack(side='left', ipady=2, pady=6)
            self.net_e[s.get('ip')] = e

    def _commit_net(self):
        if not hasattr(self, 'net_e'):
            return
        for ip, e in self.net_e.items():
            ports = []
            for tok in re.split(r'[,，、\s/]+', e.get()):
                if tok.strip().isdigit() and 1 <= int(tok) <= 65535:
                    ports.append(int(tok))
            self.cfg['net_ports'][ip] = ports or [22]

    # ---------- NTP 时钟 ----------

    def _build_misc(self, pane):
        for w in pane.winfo_children():
            w.destroy()
        tk.Label(pane, text='NTP 时钟同步检查（客户端 → 时间源）：', bg=BG, fg=MUTED,
                 font=(FONT, 9), anchor='w').pack(fill='x', pady=(4, 4))
        self.ntp_rows = []
        self.ntp_box = tk.Frame(pane, bg=BG)
        self.ntp_box.pack(fill='x')
        for pair in self.cfg['ntp_checks']:
            self._add_ntp_row(pair[0] if len(pair) > 0 else '', pair[1] if len(pair) > 1 else '')
        FlatButton(pane, text='＋ 添加一行', command=lambda: self._add_ntp_row(),
                   bg='#e5e9f0', fg=TEXT, hover='#d6dde8',
                   font=(FONT, 9), padx=8, pady=3).pack(anchor='w', pady=4)

    def _add_ntp_row(self, client='', server=''):
        row = tk.Frame(self.ntp_box, bg=CARD, highlightbackground='#e5e7eb',
                       highlightthickness=1)
        row.pack(fill='x', pady=2)
        e_c = self._entry(row, 16, client)
        e_c.pack(side='left', padx=(10, 2), pady=5, ipady=2)
        tk.Label(row, text='→', bg=CARD, fg=MUTED, font=(FONT, 10)).pack(side='left', padx=2)
        e_s = self._entry(row, 16, server)
        e_s.pack(side='left', padx=(2, 6), ipady=2)
        FlatButton(row, text='删除', bg='#fdecec', fg=RED, hover='#f9d5d5',
                   font=(FONT, 9), padx=8, pady=2,
                   command=lambda: self._del_ntp_row(row)).pack(side='left', padx=4)
        self.ntp_rows.append((row, e_c, e_s))

    def _del_ntp_row(self, row):
        self.ntp_rows = [r for r in self.ntp_rows if r[0] is not row]
        row.destroy()

    def _commit_misc(self):
        if hasattr(self, 'ntp_rows'):
            self.cfg['ntp_checks'] = [[e_c.get().strip(), e_s.get().strip()]
                                      for _, e_c, e_s in self.ntp_rows
                                      if e_c.get().strip() and e_s.get().strip()]

    # ---------- 保存 ----------

    def _save(self):
        if self._cur_tab == 'srv':
            self._commit_srv_form()
        elif self._cur_tab == 'net':
            self._commit_net()
        if self._cur_tab == 'misc':
            try:
                self._commit_misc()
            except ValueError as exc:
                messagebox.showerror('校验失败', str(exc), parent=self)
                return
        self.cfg.pop('groups', None)
        self.cfg.pop('ssh_user', None)
        self.cfg.pop('ssh_pass', None)
        servers = [s for s in self.cfg['servers'] if s.get('ip')]
        ips = [s['ip'] for s in servers]
        dup = [ip for ip in set(ips) if ips.count(ip) > 1]
        if dup:
            messagebox.showerror('校验失败', '服务器 IP 重复：%s' % '、'.join(dup), parent=self)
            return
        bad_ip = [ip for ip in ips if not re.match(r'^\d{1,3}(\.\d{1,3}){3}$', ip)]
        if bad_ip:
            messagebox.showerror('校验失败', 'IP 格式不正确：%s' % '、'.join(bad_ip), parent=self)
            return
        for s in servers:
            s.setdefault('services', [])
        self.cfg['servers'] = servers
        try:
            save_config(self.cfg)
        except Exception as e:
            messagebox.showerror('保存失败', '写入配置文件失败：\n%s' % e, parent=self)
            return
        self.app._reload_config()
        self.destroy()


if __name__ == '__main__':
    App().mainloop()
