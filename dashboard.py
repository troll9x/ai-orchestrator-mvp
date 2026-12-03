"""Serve the local desktop dashboard and run the Git orchestrator."""

import argparse
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from threading import Event, Lock, Thread
from time import monotonic, sleep
from urllib.parse import parse_qs, urlsplit
import webbrowser

from codex_accounts import Accounts, PUBLIC_ACCOUNT
from orchestrator import (PROVIDERS, TASK_ID, Workflow, WorkflowError, check_arg, command_prefix,
                          demo_source, git, ollama_models, validate_path, validate_plan)
from task_plugins import PluginRegistry, stdio_definition
from team_workflow import ROLES, TeamWorkflow


HOME = Path(__file__).resolve().parent
RUN_ID = re.compile(r'run-[a-z0-9_]{8}')
MODEL_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:/-]{0,95}')
GITHUB_REPO = re.compile(r'(?:https://github\.com/)?([A-Za-z0-9][A-Za-z0-9-]{0,38})/([A-Za-z0-9_.-]{1,100})/?', re.I)
DONE = {'merged', 'blocked', 'merge_declined'}
MODELS = {
    'codex': [['gpt-6.2-sol', 'GPT-6.2 Sol'], ['gpt-6.2-astra', 'GPT-6.2 Astra'],
              ['gpt-5.4', 'GPT-5.4']],
    'agy': [['gemini-4-hydrogen-medium', 'Gemini 4 Hydrogen · Medium'],
            ['gemini-3.8-flash-medium', 'Gemini 3.8 Flash · Medium'],
            ['gemini-4-neon-high', 'Gemini 4 Neon · High']],
}
PROFESSIONS = {
    'frontend': {'name': 'Lập trình Frontend', 'provider': 'agy', 'plugin': 'ui-inventory',
                 'instructions': 'Xác định giao diện cần sửa, các breakpoint và cách kiểm tra trên màn hình nhỏ.'},
    'backend': {'name': 'Lập trình Backend', 'provider': 'codex', 'plugin': 'api-contract',
                'instructions': 'Đối chiếu hợp đồng API, kiểm tra dữ liệu hợp lệ và các trường hợp lỗi trước khi bàn giao.'},
    'qa': {'name': 'Kiểm thử phần mềm', 'provider': 'codex', 'plugin': 'api-contract',
           'instructions': 'Lập ca kiểm thử từ tiêu chí chấp nhận. Bao phủ luồng chính, lỗi và trường hợp biên.'},
    'docs': {'name': 'Viết tài liệu kỹ thuật', 'provider': 'agy', 'plugin': 'docs-outline',
             'instructions': 'Cập nhật hướng dẫn dựa trên hành vi đã xác nhận. Nêu cách kiểm tra để người đọc làm theo.'},
    'release': {'name': 'Tích hợp và bàn giao', 'provider': 'agy', 'plugin': 'docs-outline',
                'instructions': 'Tổng hợp kết quả từ nhiệm vụ phụ thuộc, ghi lại những gì đã kiểm tra và các bước bàn giao.'},
}


def defaults():
    return {
        'mode': 'demo', 'repo': '', 'branch': 'main', 'lead': 'lead', 'gate': True,
        'goal': 'Hoàn thiện một lượt cập nhật cho website thiệp cưới.',
        'context': ['styles.css', 'openapi.json', 'README.md'],
        'checks': [],
        'team': {'enabled': True, 'mobileDelivery': False, 'roles': {
            role: {'agent': {'project': 'lead', 'devops': 'release'}.get(role, role),
                   'plugin': {'ba':'docs-outline', 'ux':'ui-inventory', 'frontend':'ui-inventory',
                              'backend':'api-contract', 'qa':'api-contract', 'devops':'docs-outline'}.get(role, '')}
            for role in ROLES}},
        'agents': [
            {'id': 'lead', 'name': 'Agent điều phối', 'provider': 'codex', 'model': ''},
            {'id': 'frontend', 'name': 'Frontend Agent', 'provider': 'agy', 'model': 'gemini-3.8-flash-medium'},
            {'id': 'backend', 'name': 'Backend Agent', 'provider': 'codex', 'model': 'gpt-6.2-sol'},
            {'id': 'release', 'name': 'Release Agent', 'provider': 'agy', 'model': 'gemini-4-hydrogen-medium'},
            *[{'id': role, 'name': ROLES[role][0], 'provider': provider, 'model': ''}
              for role, provider in [('ceo','codex'), ('product','agy'), ('ba','codex'),
                                     ('ux','agy'), ('mobile','agy'), ('qa','codex')]],
        ],
        'tasks': [
            {'id': 'frontend', 'title': 'Cập nhật giao diện thiệp cưới', 'agent': 'frontend', 'model': None, 'profession': 'frontend',
             'plugin': 'ui-inventory', 'reviewer': 'lead', 'files': ['frontend.txt'], 'depends_on': [],
             'instructions': 'Đọc bảng màu và breakpoint. Ghi chú trạng thái triển khai giao diện thiệp.'},
            {'id': 'backend', 'title': 'Hoàn thiện hợp đồng API RSVP', 'agent': 'backend', 'model': None, 'profession': 'backend',
             'plugin': 'api-contract', 'reviewer': 'frontend', 'files': ['backend.txt'], 'depends_on': [],
             'instructions': 'Đối chiếu các endpoint xác nhận tham dự và ghi chú trạng thái backend.'},
            {'id': 'handoff', 'title': 'Bàn giao bản cập nhật', 'agent': 'release', 'model': None, 'profession': 'release',
             'plugin': 'docs-outline', 'reviewer': 'lead', 'files': ['handoff.txt'],
             'depends_on': ['frontend', 'backend'], 'instructions': 'Tổng hợp kết quả frontend và backend đã được duyệt.'},
        ],
    }


def read_events(directory):
    events = []
    path = directory / 'events.jsonl'
    if path.is_file():
        for line in path.read_text(encoding='utf-8').splitlines():
            try:
                events.append(json.loads(line))
            except ValueError:
                continue
    return events


def string(value, label, limit, *, optional=False):
    if not isinstance(value, str) or len(value) > limit or (not optional and not value.strip()):
        raise WorkflowError(f'Giá trị không hợp lệ: {label}.')
    return value.strip()


def identifier(value, label):
    if not TASK_ID.fullmatch(string(value, label, 24)):
        raise WorkflowError(f'ID không hợp lệ: {label}.')
    return value.strip()


def selected_model(value):
    model = string(value, 'model', 96, optional=True)
    if model and not MODEL_ID.fullmatch(model):
        raise WorkflowError('Model ID chỉ dùng chữ, số và ký tự phân tách trong mã CLI.')
    return model


def file_list(value, label, *, empty=False):
    if (not isinstance(value, list) or len(value) > 24 or (not empty and not value) or
            any(not isinstance(path, str) or len(path) > 180 for path in value)):
        raise WorkflowError(f'Danh sách file không hợp lệ: {label}.')
    return [validate_path(path) for path in value]


def validate_team(value, agents, plugins):
    if value is None or (isinstance(value, dict) and value.get('enabled') is not True):
        return None
    mapping = value.get('roles') if isinstance(value, dict) else None
    if not isinstance(mapping, dict) or set(mapping) != set(ROLES):
        raise WorkflowError('Chọn đầy đủ mười vai trò trong Đội nghiệp vụ.')
    roles = {}
    for role in ROLES:
        selection = mapping[role]
        if not isinstance(selection, dict):
            raise WorkflowError(f'Chưa cấu hình vai trò {ROLES[role][0]}.')
        profile = identifier(selection.get('agent'), f'Agent {ROLES[role][0]}')
        tool = string(selection.get('plugin', ''), 'công cụ của vai trò', 32, optional=True)
        if profile not in agents or (tool and tool not in plugins.items):
            raise WorkflowError(f'Agent hoặc công cụ không tồn tại cho {ROLES[role][0]}.')
        roles[role] = {'agent': profile, 'plugin': tool}
    return {'enabled': True, 'mobileDelivery': value.get('mobileDelivery') is True, 'roles': roles}


def validate_config(body, plugins, planning=False, accounts=None):
    mode = body.get('mode')
    if mode not in ('demo', 'live'):
        raise WorkflowError('Chọn Demo hoặc Tài khoản thật.')
    goal = string(body.get('goal'), 'mục tiêu', 3000)
    branch = string(body.get('branch'), 'nhánh đích', 120)
    repo = string(body.get('repo'), 'repo', 1024, optional=mode == 'demo')
    if branch.startswith(('-', 'ai/')):
        raise WorkflowError('Nhánh đích phải nằm ngoài không gian tên ai/.')
    context = file_list(body.get('context'), 'ngữ cảnh', empty=True)
    checks = body.get('checks')
    if not isinstance(checks, list) or len(checks) > 5 or (mode == 'live' and not planning and not checks):
        raise WorkflowError('Lượt chạy thật cần ít nhất một lệnh kiểm thử.')
    checks = [check_arg(json.dumps(check)) for check in checks]
    if any(not check[0].strip() or len(check) > 30 or any(len(arg) > 1500 for arg in check) for check in checks):
        raise WorkflowError('Lệnh kiểm thử không hợp lệ hoặc quá dài.')
    raw_agents = body.get('agents')
    if not isinstance(raw_agents, list) or not 2 <= len(raw_agents) <= 12:
        raise WorkflowError('Cần từ 2 đến 12 Agent để phân công và review.')
    agents = {}
    for item in raw_agents:
        if not isinstance(item, dict) or item.get('provider') not in PROVIDERS:
            raise WorkflowError('Nhà cung cấp của agent không hợp lệ.')
        key = identifier(item.get('id'), 'agent')
        if key in agents:
            raise WorkflowError(f'ID agent bị trùng: {key}.')
        account = item.get('account') or PUBLIC_ACCOUNT[item['provider']]
        if not isinstance(account,str) or (accounts and accounts.find(account)['provider'] != item['provider']):
            raise WorkflowError(f'Hồ sơ tài khoản không đúng nhà cung cấp của {key}.')
        agents[key] = {'id': key, 'name': string(item.get('name'), 'tên agent', 60), 'account':account,
                       'provider': item['provider'], 'model': selected_model(item.get('model', ''))}
    lead = identifier(body.get('lead'), 'agent điều phối')
    if lead not in agents:
        raise WorkflowError('Chưa chọn Agent điều phối.')
    team = validate_team(body.get('team'), agents, plugins)
    raw_tasks = body.get('tasks')
    if not isinstance(raw_tasks, list) or not 1 <= len(raw_tasks) <= 8:
        raise WorkflowError('Cần từ 1 đến 8 nhiệm vụ. Mỗi nhiệm vụ có ít nhất một file được phép sửa.')
    files = []
    tasks = []
    scope_hints = []
    for item in raw_tasks:
        if not isinstance(item, dict):
            raise WorkflowError('Nhiệm vụ không hợp lệ.')
        scope = file_list(item.get('files'), 'phạm vi sửa')
        files.extend(scope)
        if team:
            role = string(item.get('profession', ''), 'vai trò gợi ý', 30, optional=True)
            if role == 'release':
                role = 'devops'
            pin = None
            if item.get('pin') is True:
                profile = agents.get(identifier(item.get('agent'), 'Agent đã ghim'))
                if profile is None:
                    raise WorkflowError('Agent được ghim không tồn tại.')
                model = selected_model(item['model']) if item.get('model') is not None else profile['model']
                pin = (profile['id'], model)
            scope_hints.append({'id': identifier(item.get('id'), 'nhóm phạm vi'),
                                'title': string(item.get('title'), 'tên nhóm phạm vi', 100),
                                'role': role, 'files': scope, 'pin': pin,
                                'instructions': string(item.get('instructions', ''), 'gợi ý triển khai', 1000, optional=True)})
            continue
        if planning:
            continue
        key = identifier(item.get('id'), 'nhiệm vụ')
        agent = agents.get(identifier(item.get('agent'), 'agent thực hiện'))
        if agent is None:
            raise WorkflowError(f'Chưa có agent thực hiện cho {key}.')
        preferred = item.get('reviewer')
        if preferred:
            reviewer = agents.get(identifier(preferred, 'agent review'))
        else:
            reviewer = next((other for other in agents.values() if other['provider'] != agent['provider']),
                            next(other for other in agents.values() if other['id'] != agent['id']))
        if reviewer is None or reviewer['id'] == agent['id']:
            raise WorkflowError(f'Chọn Agent review khác Agent triển khai: {key}.')
        plugin = string(item.get('plugin', ''), 'plugin', 32, optional=True)
        if plugin and plugin not in plugins.items:
            raise WorkflowError(f'Plugin chưa được đăng ký: {plugin}.')
        model = item.get('model')
        profession = string(item.get('profession', ''), 'vai trò', 30, optional=True)
        if profession and profession not in PROFESSIONS:
            raise WorkflowError(f'Vai trò nhiệm vụ không hợp lệ: {profession}.')
        tasks.append({'id': key, 'title': string(item.get('title'), 'tên nhiệm vụ', 100), 'files': scope,
                      'profession': profession, 'profession_label': PROFESSIONS.get(profession, {}).get('name', ''),
                      'depends_on': item.get('depends_on'), 'instructions': string(item.get('instructions'), 'yêu cầu nhiệm vụ', 2000),
                      'agent': agent['id'], 'worker': agent['provider'], 'reviewer_agent': reviewer['id'],
                      'account': agent['account'], 'review_account': reviewer['account'],
                      'reviewer': reviewer['provider'], 'model': agent['model'] if model is None else selected_model(model),
                      'review_model': reviewer['model'], 'plugin': plugin})
    all_paths = [*files, *context]
    if len({path.casefold() for path in all_paths}) != len(all_paths):
        raise WorkflowError('Các nhiệm vụ và phần ngữ cảnh cần khai báo các file riêng biệt.')
    if len({hint['id'] for hint in scope_hints}) != len(scope_hints):
        raise WorkflowError('ID nhóm phạm vi bị trùng.')
    if tasks:
        validate_plan({'tasks': [{**task} for task in tasks]}, files, agents[lead]['provider'])
    return {'mode': mode, 'repo': repo, 'branch': 'main' if mode == 'demo' else branch,
            'goal': goal, 'context': context, 'files': files, 'checks': checks, 'lead': lead,
            'gate': body.get('gate') is not False, 'agents': agents, 'tasks': tasks,
            'team': team, 'scope_hints': scope_hints}


def make_fixture(directory):
    repo = demo_source(directory)
    (repo / 'styles.css').write_text(':root { --wine: #732945; --paper: #fff7ed; }\n'
                                     '@media (max-width: 600px) { main { margin: 16px; } }\n', encoding='utf-8')
    (repo / 'openapi.json').write_text(json.dumps({'openapi': '3.1.0', 'paths': {
        '/rsvp': {'post': {'responses': {'201': {}, '422': {}}}},
    }}, indent=2) + '\n', encoding='utf-8')
    (repo / 'README.md').write_text('# Thiệp cưới\n\n## Triển khai\n\n[API](openapi.json)\n', encoding='utf-8')
    git(repo, 'add', '--', 'README.md', 'styles.css', 'openapi.json')
    git(repo, 'commit', '-m', 'Add fixture context for task plugins')
    return repo


class DashboardRun:
    def __init__(self, directory, config, plugins, source, accounts=None):
        self.directory = directory
        self.config = config
        self.signal = Event()
        self.decision = None
        self.decision_lock = Lock()
        lead = config['agents'][config['lead']]
        demo = config['mode'] == 'demo'
        team = config['team']
        checks = config['checks']
        if demo and not checks:
            checks = [[sys.executable, '-c', 'from pathlib import Path\nimport json\n'
                       'tasks = json.loads(Path("../plan.json").read_text(encoding="utf-8"))["tasks"]\n'
                       'expected = [(name, task) for task in tasks for name in task["files"]]\n'
                       'for name, task in expected:\n'
                       '    output = Path(name).read_text(encoding="utf-8")\n'
                       '    assert output.startswith(task["id"] + ": ready\\n"), name\n'
                       '    if task.get("role") == "backend":\n'
                       '        assert "qa: verified" in output, name\n'
                       'print("Demo worktree outputs verified")']]
        self.source = source
        params = {'plugin_runner': plugins.invoke, 'merge_gate': self.wait_for_merge if config['gate'] else None,
                  'account_home':accounts.home if accounts else None}
        if team:
            coordinator = config['agents'][team['roles']['project']['agent']]
            self.workflow = TeamWorkflow(directory, config['branch'], coordinator['provider'], checks, demo,
                                         planner_model=coordinator['model'], appointments=team['roles'],
                                         agents=config['agents'], mobile_delivery=team['mobileDelivery'],
                                         scope_hints=config['scope_hints'], **params)
        else:
            self.workflow = Workflow(directory, config['branch'], lead['provider'], checks, demo,
                                     planner_model=lead['model'], approved_plan={'tasks': deepcopy(config['tasks'])},
                                     planner_actor=lead['id'], planner_account=lead['account'],
                                     route_tasks=self.routes, **params)
        self.thread = Thread(target=self.execute, daemon=True)

    def routes(self, tasks):
        for task, routing in zip(tasks, self.config['tasks']):
            task.update(routing)

    def wait_for_merge(self):
        self.signal.wait()
        return self.decision

    def merge(self, decision):
        with self.decision_lock:
            events = read_events(self.directory)
            if self.decision is not None or not events or events[-1]['event'] != 'awaiting_merge':
                raise WorkflowError('Lượt chạy chưa chờ duyệt merge hoặc đã được xử lý.')
            self.decision = decision
            self.signal.set()

    def execute(self):
        try:
            self.workflow.save('dashboard.json', self.config)
            source = make_fixture(self.directory) if self.workflow.demo else self.source
            self.workflow.execute(source, self.config['goal'], self.config['files'], self.config['context'])
        except subprocess.TimeoutExpired:
            self.workflow.log('blocked', detail='Một tiến trình đã vượt thời gian chờ.')
        except (WorkflowError, ValueError, OSError) as error:
            self.workflow.log('blocked', detail=str(error))


class DashboardState:
    def __init__(self, output, plugins):
        self.output = output
        self.output.mkdir(parents=True, exist_ok=True)
        self.plugins = plugins
        self.accounts = Accounts(self.output / 'accounts')
        self.active = None
        self.lock = Lock()
        self.token = secrets.token_urlsafe(24)
        self.plugin_imports = {}

    def import_repo(self, body):
        value = string(body.get('url'), 'URL GitHub', 240)
        match = GITHUB_REPO.fullmatch(value)
        if match is None:
            raise WorkflowError('Nhập đường dẫn https://github.com/chủ-repo/tên-repo hoặc chủ-repo/tên-repo.')
        owner, name = match.groups()
        name = name.removesuffix('.git')
        if not name.strip('.'):
            raise WorkflowError('Tên repo GitHub không hợp lệ.')
        branch = string(body.get('branch', ''), 'nhánh tải về', 120, optional=True)
        if branch:
            if branch.startswith('-'):
                raise WorkflowError('Tên nhánh không hợp lệ.')
            git(self.output, 'check-ref-format', '--branch', branch)
        repos = self.output / 'repositories'
        repos.mkdir(exist_ok=True)
        directory = Path(tempfile.mkdtemp(prefix='github-', dir=repos))
        url = f'https://github.com/{owner}/{name}.git'
        try:
            git(directory, '-c', 'protocol.allow=never', '-c', 'protocol.https.allow=always',
                'clone', '--no-recurse-submodules', '--no-tags',
                *(['--branch', branch] if branch else []), '--', url, 'repo')
            repo = directory / 'repo'
            active_branch = git(repo, 'symbolic-ref', '--short', 'HEAD').strip()
        except (WorkflowError, OSError, subprocess.TimeoutExpired):
            if not any(directory.iterdir()):
                directory.rmdir()
            raise
        return {'repo': str(repo), 'branch': active_branch, 'url': url, 'name': f'{owner}/{name}'}

    def inspect_github_plugin(self, body):
        imported = self.import_repo(body)
        repo = Path(imported['repo'])
        path = string(body.get('manifest',''), 'đường dẫn manifest', 180, optional=True)
        candidates = [validate_path(path)] if path else ['.mcp.json','mcp.json','.vscode/mcp.json']
        manifest = next((repo / file for file in candidates if (repo / file).is_file()), None)
        if manifest is None or not manifest.resolve().is_relative_to(repo) or manifest.stat().st_size > 100_000:
            raise WorkflowError('Không tìm thấy manifest MCP JSON phù hợp trong repo.')
        decoded = json.loads(manifest.read_text(encoding='utf-8-sig'))
        definitions = (decoded.get('mcpServers') or decoded.get('servers')) if isinstance(decoded,dict) else None
        if not isinstance(definitions,dict):
            raise WorkflowError('Manifest cần chứa mcpServers hoặc servers.')
        servers = {}
        for key,value in definitions.items():
            try:
                command,args = stdio_definition(value)
            except WorkflowError:
                continue
            servers[key] = {'command':command,'args':args}
        if not servers:
            raise WorkflowError('Manifest không cung cấp server MCP stdio.')
        with self.lock:
            handle = secrets.token_urlsafe(12)
            if len(self.plugin_imports)>=20:
                self.plugin_imports.pop(next(iter(self.plugin_imports)))
            self.plugin_imports[handle] = {'repo':repo,'source':imported['name'],'servers':servers}
        return {'handle':handle,'source':imported['name'],'servers':servers}

    def register_github_plugin(self, body):
        if body.get('trusted') is not True:
            raise WorkflowError('Xác nhận đã kiểm tra mã và lệnh khởi chạy plugin trước khi đăng ký.')
        handle = string(body.get('handle'), 'lần nhập plugin', 40)
        server = string(body.get('server'), 'server MCP', 120)
        with self.lock:
            staged = self.plugin_imports.get(handle)
        if not staged or server not in staged['servers']:
            raise WorkflowError('Không tìm thấy cấu hình MCP đã xem trước.')
        return self.plugins.register_github(key=body.get('id'), name=body.get('name'), source=staged['source'],
                                            cwd=staged['repo'], definition=staged['servers'][server],
                                            tool=body.get('tool'), arguments=body.get('arguments',{}),
                                            include_files=body.get('includeFiles') is True)

    def source(self, config):
        if config['mode'] == 'demo':
            return None
        path = Path(config['repo'])
        if not path.is_absolute():
            raise WorkflowError('Nhập đường dẫn tuyệt đối tới một repo Git cục bộ.')
        repo = Path(git(path.resolve(strict=True), 'rev-parse', '--show-toplevel').strip()).resolve(strict=True)
        if self.output.is_relative_to(repo):
            raise WorkflowError('Thư mục runs phải nằm ngoài repo nguồn. Chạy dashboard với --out phù hợp.')
        git(repo, 'show-ref', '--verify', f"refs/heads/{config['branch']}")
        return repo

    def start(self, body):
        config = validate_config(body, self.plugins, accounts=self.accounts)
        source = self.source(config)
        if source:
            self.check_models(config)
        with self.lock:
            if self.active and self.active.thread.is_alive():
                raise WorkflowError('Một lượt chạy đang hoạt động. Hoàn thành hoặc từ chối merge trước khi chạy tiếp.')
            directory = Path(tempfile.mkdtemp(prefix='run-', dir=self.output))
            self.active = DashboardRun(directory, config, self.plugins, source, self.accounts)
            self.active.thread.start()
        return {'id': directory.name}

    def check_models(self, config):
        if config['team']:
            active = [config['agents'][role['agent']] for role in config['team']['roles'].values()]
            active.extend({**config['agents'][hint['pin'][0]], 'model': hint['pin'][1]}
                          for hint in config['scope_hints'] if hint['pin'])
        else:
            active = [{'provider': task['worker'], 'model': task['model']} for task in config['tasks']]
            active.extend({'provider':task['reviewer'], 'model':task['review_model']} for task in config['tasks'])
        providers = {entry['provider'] for entry in active}
        for provider in providers - {'ollama'}:
            command_prefix(provider)
        if 'ollama' in providers:
            available = set(ollama_models())
            missing = {entry['model'] or '(chưa chọn model)' for entry in active
                       if entry['provider'] == 'ollama' and entry['model'] not in available}
            if missing:
                raise WorkflowError(f"Model Ollama chưa sẵn sàng: {', '.join(sorted(missing))}.")

    def plan(self, body):
        config = validate_config(body, self.plugins, planning=True, accounts=self.accounts)
        if config['team']:
            raise WorkflowError('Bấm Chạy đội nghiệp vụ để các vai trò thảo luận và lập kế hoạch.')
        if config['mode'] == 'demo':
            return {'tasks': defaults()['tasks']}
        source = self.source(config)
        lead = config['agents'][config['lead']]
        with tempfile.TemporaryDirectory(prefix='plan-', dir=self.output) as folder:
            workflow = Workflow(Path(folder), config['branch'], lead['provider'], [], False, planner_model=lead['model'],
                                account_home=self.accounts.home, planner_actor=lead['id'], planner_account=lead['account'])
            workflow.prepare_repo(source)
            plan = workflow.plan(config['goal'], config['files'], config['context'])
            tasks = validate_plan(plan, config['files'], lead['provider'])
        workers = [agent for agent in config['agents'].values() if agent['id'] != config['lead']]
        result = []
        for index, task in enumerate(tasks):
            worker = workers[index % len(workers)]
            result.append({'id': task['id'], 'title': task['id'].replace('-', ' ').capitalize(),
                           'files': task['files'], 'depends_on': task['depends_on'], 'instructions': task['instructions'],
                           'agent': worker['id'], 'reviewer': '', 'model': None, 'plugin': '', 'profession': ''})
        return {'tasks': result}

    def snapshot(self, run_id):
        if not RUN_ID.fullmatch(run_id):
            raise WorkflowError('Lượt chạy không tồn tại.')
        directory = self.output / run_id
        if not directory.is_dir():
            raise WorkflowError('Lượt chạy không tồn tại.')
        events = read_events(directory)
        status = events[-1]['event'] if events else 'starting'
        alive = self.active is not None and self.active.directory == directory and self.active.thread.is_alive()
        if not alive and status not in DONE:
            status = 'stopped'
        info = directory / 'dashboard.json'
        try:
            config = json.loads(info.read_text(encoding='utf-8')) if info.is_file() else None
        except ValueError:
            config = None
        if config is None and alive:
            config = self.active.config
        if config and config.get('team') and (directory / 'plan.json').is_file():
            plan = json.loads((directory / 'plan.json').read_text(encoding='utf-8'))
            config = {**config, 'tasks': plan['tasks']}
        details = {}
        if config:
            for task in config['tasks']:
                key = task['id']
                detail = {}
                for artifact in ('plugin', 'review'):
                    path = directory / f'{artifact}-{key}.json'
                    if path.is_file():
                        try:
                            detail[artifact] = json.loads(path.read_text(encoding='utf-8'))
                        except ValueError:
                            continue
                diff = directory / f'diff-{key}.patch'
                if diff.is_file():
                    detail['diff'] = diff.read_text(encoding='utf-8')
                details[key] = detail
        return {'id': run_id, 'status': status, 'alive': alive, 'config': config, 'events': events,
                'directory': str(directory), 'details': details}

    def merge(self, run_id, decision):
        with self.lock:
            if type(decision) is not bool or self.active is None or self.active.directory.name != run_id:
                raise WorkflowError('Lượt chạy này không còn chờ duyệt merge.')
            self.active.merge(decision)
        return {'accepted': True}

    def vscode(self, run_id, task):
        snapshot = self.snapshot(run_id)
        directory = Path(snapshot['directory']).resolve()
        if task is None:
            folder = directory / 'repo'
        else:
            key = identifier(task, 'nhiệm vụ')
            config = snapshot.get('config') or {}
            if not any(entry['id'] == key for entry in config.get('tasks', [])):
                raise WorkflowError('Không tìm thấy nhiệm vụ trong lượt chạy này.')
            folder = directory / f'work-{key}'
        folder = folder.resolve()
        if folder.parent != directory or not (folder / '.git').exists():
            raise WorkflowError('Worktree chưa được tạo cho lựa chọn này.')
        app = vscode_command()
        if not app:
            raise WorkflowError('Không tìm thấy VS Code trên máy chạy Dashboard.')
        subprocess.Popen([app, '--new-window', str(folder)], cwd=directory, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {'folder': str(folder)}


def vscode_command():
    command = shutil.which('code') or shutil.which('code.cmd')
    if command and sys.platform == 'win32' and Path(command).suffix.lower() != '.exe':
        executable = Path(command).parent.parent / 'Code.exe'
        return str(executable) if executable.is_file() else None
    return command


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        return

    def send(self, status, body, mime='application/json; charset=utf-8'):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; style-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(data)

    def valid_host(self):
        port = self.server.server_port
        return self.headers.get('Host') in (f'127.0.0.1:{port}', f'localhost:{port}')

    def do_GET(self):
        if not self.valid_host():
            self.send(403, {'error': 'Chỉ dùng dashboard từ địa chỉ cục bộ.'})
            return
        state = self.server.state
        path = urlsplit(self.path)
        stream = re.fullmatch(r'/api/runs/(run-[a-z0-9_]{8})/events', path.path)
        if stream:
            self.stream_events(stream[1], parse_qs(path.query).get('after', ['0'])[0])
            return
        assets = {'/': ('index.html', 'text/html'), '/dashboard.css': ('dashboard.css', 'text/css'),
                  '/dashboard.js': ('dashboard.js', 'text/javascript'),
                  '/workflow_canvas.js': ('workflow_canvas.js', 'text/javascript')}
        if self.path in assets:
            name, mime = assets[self.path]
            self.send(200, (HOME / 'web' / name).read_bytes(), mime + '; charset=utf-8')
        elif self.path == '/api/bootstrap':
            installed = {}
            for provider in ('codex', 'agy'):
                try:
                    command_prefix(provider)
                    installed[provider] = True
                except WorkflowError:
                    installed[provider] = False
            try:
                local = ollama_models()
                installed['ollama'] = True
            except (WorkflowError, ValueError):
                local = []
                installed['ollama'] = False
            history = sorted((path.parent for path in state.output.glob('run-*/dashboard.json')),
                             key=lambda path: path.stat().st_mtime, reverse=True)
            self.send(200, {'token': state.token, 'defaults': defaults(),
                            'models': {**MODELS, 'ollama': [[model,model] for model in local]},
                            'vscode': bool(vscode_command()),
                            'accounts': state.accounts.profiles(),
                            'active_run': state.active.directory.name if state.active and state.active.thread.is_alive() else None,
                            'plugins': list(state.plugins.items.values()), 'professions': PROFESSIONS, 'installed': installed,
                            'roles': {role: {'name': label, 'duties': duties} for role, (label,duties) in ROLES.items()},
                            'runs': [path.name for path in history[:15]]})
        elif self.path.startswith('/api/runs/'):
            try:
                self.send(200, state.snapshot(self.path.rsplit('/', 1)[-1]))
            except (WorkflowError, OSError, ValueError) as error:
                self.send(404, {'error': str(error)})
        elif self.path.startswith('/api/accounts/') and self.path.endswith('/quota'):
            try:
                self.send(200,state.accounts.quota(self.path.split('/')[-2]))
            except WorkflowError as error:
                self.send(404,{'error':str(error)})
        else:
            self.send(404, {'error': 'Không tìm thấy trang.'})

    def stream_events(self, run_id, after):
        state = self.server.state
        try:
            directory = state.output / run_id
            if not directory.is_dir():
                raise ValueError()
            index = max(0,int(self.headers.get('Last-Event-ID') or after))
        except ValueError:
            self.send(404, {'error':'Không tìm thấy luồng sự kiện.'})
            return
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
        self.send_header('Cache-Control', 'no-cache, no-transform')
        self.end_headers()
        heartbeat = 0
        deadline = monotonic() + 90
        try:
            while monotonic() < deadline:
                events = read_events(directory)
                for event in events[index:]:
                    index += 1
                    line = f'id: {index}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n'
                    self.wfile.write(line.encode('utf-8'))
                if events and events[-1]['event'] in DONE:
                    self.wfile.write(b'event: end\ndata: {}\n\n')
                    self.wfile.flush()
                    return
                if monotonic() >= heartbeat:
                    self.wfile.write(b': heartbeat\n\n')
                    heartbeat = monotonic() + 10
                self.wfile.flush()
                sleep(.25)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return

    def do_POST(self):
        state = self.server.state
        if (not self.valid_host() or self.headers.get('Origin') != 'http://' + self.headers.get('Host', '') or
                self.headers.get('X-Orchestrator-Token') != state.token):
            self.send(403, {'error': 'Yêu cầu cần đến từ phiên dashboard cục bộ.'})
            return
        try:
            size = int(self.headers.get('Content-Length', 0))
            if self.headers.get_content_type() != 'application/json' or not 0 < size <= 64_000:
                raise WorkflowError('Yêu cầu JSON không hợp lệ hoặc quá dài.')
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise WorkflowError('Yêu cầu cần chứa một đối tượng JSON.')
            if self.path == '/api/runs':
                result = state.start(body)
            elif self.path == '/api/plan':
                result = state.plan(body)
            elif self.path == '/api/repositories/github':
                result = state.import_repo(body)
            elif self.path == '/api/accounts':
                result = state.accounts.create(body.get('name'))
            elif self.path.startswith('/api/accounts/') and self.path.endswith('/login'):
                result = state.accounts.login(self.path.split('/')[-2])
            elif self.path == '/api/plugins/github/inspect':
                result = state.inspect_github_plugin(body)
            elif self.path == '/api/plugins/github/register':
                result = state.register_github_plugin(body)
            elif self.path.startswith('/api/runs/') and self.path.endswith('/merge'):
                result = state.merge(self.path.split('/')[-2], body.get('approve'))
            elif self.path.startswith('/api/runs/') and self.path.endswith('/vscode'):
                result = state.vscode(self.path.split('/')[-2], body.get('task'))
            else:
                self.send(404, {'error': 'Không tìm thấy thao tác.'})
                return
        except subprocess.TimeoutExpired:
            self.send(408, {'error': 'Tiến trình quá thời gian chờ.'})
            return
        except (WorkflowError, OSError, ValueError) as error:
            self.send(400, {'error': str(error)})
            return
        self.send(200, result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--out', type=Path, default=HOME / 'runs')
    parser.add_argument('--plugin-dir', type=Path, default=HOME / 'plugins')
    parser.add_argument('--no-browser', action='store_true')
    options = parser.parse_args()
    state = DashboardState(options.out.resolve(), PluginRegistry(options.plugin_dir))
    with ThreadingHTTPServer(('127.0.0.1', options.port), Handler) as server:
        server.state = state
        url = f'http://127.0.0.1:{server.server_port}'
        print(f'Dashboard: {url}', flush=True)
        if not options.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
