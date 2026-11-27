"""只读采集、服务发现和日志查询，不依赖远端 Python 或监控代理。

按 OpsDeck 1.3.0 反编译源码重建的可运行版本。
"""

import datetime
import json
import re
import shlex

SUDO_MODES = ('none', 'nopasswd', 'password')


def sudo_command(command, server, ssh_password):
    """按服务器 sudo 设置包装命令，返回 (命令, sudo 密码或 None)。"""
    mode = server.get('sudo_mode', 'none')
    if mode not in SUDO_MODES:
        raise ValueError('不支持的 sudo 模式')
    if mode == 'none':
        return command, None
    if not shlex.split(command) or shlex.split(command)[0] not in ('systemctl', 'journalctl', 'docker'):
        raise ValueError('此命令不支持 sudo 提权')
    if mode == 'nopasswd':
        return 'sudo -n -- ' + command, None
    password = ssh_password if server.get('sudo_use_ssh_password', True) else server.get('sudo_password', '')
    if not password:
        raise ValueError('未设置 sudo 密码，请在「配置 → SSH 账号」中设置')
    if '\n' in password or '\r' in password:
        raise ValueError('sudo 密码不能包含换行')
    return "sudo -k -S -p '' -- " + command, password


def log_command(svc):
    """构造日志查询命令；行数 1-50000，svc['log_since'] 为 UTC ISO 时间。"""
    lines = svc.get('log_lines', 100)
    if type(lines) is not int or not 1 <= lines <= 50000:
        raise ValueError('日志行数必须为 1 到 50000')
    since = svc.get('log_since', '')
    if since:
        datetime.datetime.strptime(since, '%Y-%m-%dT%H:%M:%SZ')
    sid = shlex.quote(svc['id'])
    if svc['type'] == 'systemd':
        start = ' --since %s' % shlex.quote(since.replace('T', ' ').replace('Z', ' UTC')) if since else ''
        return 'journalctl --no-pager -o short-iso -n %d%s -u %s' % (lines, start, sid)
    if svc['type'] == 'docker':
        start = ' --since %s' % shlex.quote(since) if since else ''
        return 'docker logs --timestamps --tail %d%s %s 2>&1' % (lines, start, sid)
    raise ValueError('此类型不支持日志查询')


def unit_key(name):
    """去掉 systemd 单元的 .service 后缀，用于宽松匹配。"""
    if name.endswith('.service'):
        return name[:-8]
    return name


def merge_discovered_services(config, ip, selected):
    """把勾选的服务并入对应服务器的配置，返回新增数量。"""
    server = next((s for s in config['servers'] if s['ip'] == ip), None)
    if server is None:
        raise ValueError('服务器已从配置中移除')
    services = server.setdefault('services', [])

    def key(svc):
        return (svc['type'], unit_key(svc['id']) if svc['type'] == 'systemd' else svc['id'])

    known = {key(svc) for svc in services}
    ids = {svc['id'] for svc in services}
    added = 0
    for row in selected:
        if row.get('template') or key(row) in known:
            continue
        if row['id'] in ids:
            raise ValueError('服务标识 %s 已被另一种服务类型使用，请在配置中处理同名标识。' % row['id'])
        services.append({field: row.get(field, '') for field in ['id', 'label', 'type', 'port']})
        known.add(key(row))
        ids.add(row['id'])
        added += 1
    return added


BUSINESS_NAMES = re.compile(
    r'^(nginx|httpd|apache2|mysql|mysqld|mariadb|postgresql(?:-\d+)?|redis(?:-server)?|'
    r'rabbitmq-server|mongod|mongodb|elasticsearch|opensearch|kafka|zookeeper|consul|vault|'
    r'jenkins|gitlab.*|tomcat\d*|gunicorn|uwsgi|celery)(?:[.@_-]|$)', re.I)
SYSTEM_NAMES = re.compile(
    r'^(systemd(?:-|$)|dbus(?:-|$)|sshd?(?:[.@-]|$)|cron(?:d|$)|chrony(?:d|$)|'
    r'NetworkManager(?:-|$)|network(?:d|$)|udev|polkit|firewalld|nftables|iptables|'
    r'rsyslog|auditd|logrotate|serial-getty|getty|user@|docker(?:\.|$)|containerd)', re.I)


def parse_systemd_discovery(files, units, local_names, configured):
    """合并 unit-files / list-units / 本地单元目录输出为发现记录。"""
    configured = {unit_key(s['id']) for s in configured if s['type'] == 'systemd'}
    local_names = set(local_names.splitlines())
    entries = {}
    for line in files.splitlines():
        fields = line.split()
        if fields and fields[0].endswith('.service'):
            entries[fields[0]] = {'enabled': fields[1] if len(fields) > 1 else 'unknown'}
    for line in units.splitlines():
        fields = line.lstrip('● ').split(None, 4)
        if len(fields) >= 4 and fields[0].endswith('.service'):
            row = entries.setdefault(fields[0], {'enabled': 'unknown'})
            row['state'] = fields[2] + '/' + fields[3]
    records = []
    for name, values in sorted(entries.items()):
        known = unit_key(name) in configured
        template = name.endswith('@.service')
        custom = name in local_names and not SYSTEM_NAMES.match(unit_key(name))
        common = bool(BUSINESS_NAMES.match(unit_key(name)))
        if template:
            source = '模板（需指定实例）'
        elif known:
            source = '已配置'
        elif custom:
            source = '本地自定义候选'
        elif common:
            source = '常见业务候选'
        else:
            source = '系统/其他'
        records.append({
            'id': name,
            'label': unit_key(name),
            'type': 'systemd',
            'port': '',
            'state': values.get('state', '未加载') + ' · ' + values['enabled'],
            'source': source,
            'configured': known,
            'template': template,
            'candidate': known or (not template and (custom or common)),
        })
    return records


def discover_services(execute, ip, kind, configured):
    """扫描远端服务；execute(host, command, timeout) -> (output, error)。"""
    def run(command):
        output, error = execute(ip, command, timeout=30)
        if error:
            raise RuntimeError(str(error))
        return output

    if kind == 'docker':
        output = run("docker ps -a --format '{{json .}}'")
        known = {s['id'] for s in configured if s['type'] == 'docker'}
        records = []
        for line in output.splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            name = row['Names']
            records.append({
                'id': name,
                'label': name,
                'type': 'docker',
                'port': row.get('Ports', ''),
                'state': row.get('Status', row.get('State', '未知')),
                'source': '已配置' if name in known else row.get('Image', 'Docker 容器'),
                'configured': name in known,
                'template': False,
                'candidate': True,
            })
        return records, ''

    if kind != 'systemd':
        raise ValueError('未知服务类型')

    files = run('systemctl list-unit-files --type=service --no-legend --no-pager')
    units, error = execute(ip, 'systemctl list-units --type=service --all --no-legend --no-pager --plain', timeout=30)
    units_unavailable = bool(error)
    warnings = ['运行状态读取失败：%s' % error] if error else []
    if error:
        units = ''
    command = '\n'.join([
        'for dir in /etc/systemd/system /usr/local/lib/systemd/system; do',
        'if [ -d "$dir" ]; then',
        "find \"$dir\" -maxdepth 1 \\( -type f -o -type l \\) -name '*.service' -printf '%f\\n'",
        'fi',
        'done',
    ])
    local, error = execute(ip, command, timeout=30)
    if error:
        warnings.append('本地自定义服务读取失败：%s' % error)
        local = ''
    records = parse_systemd_discovery(files, units, local, configured)
    if units_unavailable:
        for row in records:
            row['state'] = row['state'].replace('未加载', '运行状态未知', 1)
    return records, '\n'.join(warnings)


RESOURCE_COMMAND = '\n'.join([
    'export LC_ALL=C',
    "printf '__OPS_CPU1__\\n'",
    'head -n 1 /proc/stat',
    'sleep 1',
    "printf '__OPS_CPU2__\\n'",
    'head -n 1 /proc/stat',
    "printf '__OPS_MEMORY__\\n'",
    'cat /proc/meminfo',
    "printf '__OPS_LOAD__\\n'",
    'cat /proc/loadavg',
    "printf '__OPS_UPTIME__\\n'",
    'cat /proc/uptime',
    "printf '__OPS_CORES__\\n'",
    'getconf _NPROCESSORS_ONLN',
    "printf '__OPS_DISKS__\\n'",
    'df -P -k -x tmpfs -x devtmpfs',
])


def parse_resources(output):
    """解析 RESOURCE_COMMAND 的输出，返回各项指标或抛错。"""
    sections = {}
    current = None
    for line in output.splitlines():
        if re.fullmatch(r'__OPS_[A-Z0-9]+__', line.strip()):
            current = line.strip()[6:-2]
            sections[current] = []
        elif current:
            sections[current].append(line)
    result = {'cpu': None, 'memory': None, 'load': None, 'uptime': None,
              'cores': None, 'disks': [], 'warnings': []}

    def values(key):
        return '\n'.join(sections.get(key, [])).strip()

    try:
        before = [int(x) for x in values('CPU1').split()[1:9]]
        after = [int(x) for x in values('CPU2').split()[1:9]]
        if len(before) < 4 or len(after) != len(before):
            raise ValueError()
        delta = [b - a for a, b in zip(before, after)]
        total = sum(delta)
        if total <= 0 or any(x < 0 for x in delta):
            raise ValueError()
        idle = delta[3] + (delta[4] if len(delta) > 4 else 0)
        result['cpu'] = max(0, min(100, 100 * (total - idle) / total))
    except (ValueError, IndexError):
        result['warnings'].append('CPU 采样不可用')

    try:
        memory = {line.split(':', 1)[0]: int(line.split()[1])
                  for line in sections.get('MEMORY', []) if ':' in line}
        total = memory['MemTotal']
        available = memory.get('MemAvailable')
        if available is None:
            available = sum(memory.get(k, 0) for k in ['MemFree', 'Buffers', 'Cached', 'SReclaimable']) \
                - memory.get('Shmem', 0)
        if total <= 0 or not 0 <= available <= total:
            raise ValueError()
        result['memory'] = {'total_kib': total, 'used_kib': total - available,
                            'percent': 100 * (total - available) / total}
    except (ValueError, KeyError, IndexError):
        result['warnings'].append('内存数据不可用')

    for key, parser in [('load', lambda s: [float(x) for x in s.split()[:3]]),
                        ('uptime', lambda s: float(s.split()[0])),
                        ('cores', int)]:
        try:
            result[key] = parser(values(key.upper()))
            if key == 'load' and len(result[key]) != 3:
                raise ValueError()
        except (ValueError, IndexError):
            result[key] = None
            result['warnings'].append('%s 数据不可用' % key)

    for line in sections.get('DISKS', []):
        parts = line.split(None, 5)
        if len(parts) != 6 or not parts[4].endswith('%'):
            continue
        try:
            result['disks'].append({
                'device': parts[0], 'total_kib': int(parts[1]), 'used_kib': int(parts[2]),
                'free_kib': int(parts[3]), 'percent': int(parts[4][:-1]), 'mount': parts[5],
            })
        except ValueError:
            pass
    if not result['disks']:
        result['warnings'].append('磁盘数据不可用')

    if all(result[key] is None for key in ['cpu', 'memory', 'load', 'uptime']) and not result['disks']:
        raise ValueError('未读取到有效的 Linux 主机资源数据')
    return result
