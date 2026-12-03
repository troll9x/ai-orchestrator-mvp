"""Profile-scoped Codex OAuth and account rate limits via the local App Server."""

import json
from pathlib import Path
from queue import Empty, Queue
import re
import subprocess
from threading import Lock, Thread
from time import monotonic
from uuid import uuid4
from urllib.parse import urlsplit

from orchestrator import WorkflowError, agent_environment, command_prefix


PROFILE = re.compile(r'[0-9a-f]{12}')
PUBLIC_ACCOUNT = {'codex':'codex-default', 'agy':'agy-default', 'ollama':'ollama-local'}


def write_json(path, value):
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    temp.replace(path)


class AppServer:
    def __init__(self, cwd, home):
        options = ['-c','cli_auth_credentials_store="file"'] if home else []
        self.process = subprocess.Popen([*command_prefix('codex'), *options, 'app-server', '--listen','stdio://'],
                                        cwd=cwd, env=agent_environment(home), text=True, encoding='utf-8',
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.inbox = Queue()
        self.serial = 0
        self.reader = Thread(target=self.read, daemon=True)
        self.reader.start()
        try:
            self.request('initialize', {'clientInfo':{'name':'orchestrator-studio','version':'1.0.0'}})
            self.send({'method':'initialized'})
        except (WorkflowError,OSError):
            self.close()
            raise

    def read(self):
        try:
            for line in self.process.stdout:
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if isinstance(message,dict):
                    self.inbox.put(message)
        finally:
            self.inbox.put(None)

    def send(self, packet):
        self.process.stdin.write(json.dumps(packet)+'\n')
        self.process.stdin.flush()

    def receive(self, predicate, timeout):
        deadline = monotonic()+timeout
        while monotonic()<deadline:
            try:
                packet = self.inbox.get(timeout=max(0,deadline-monotonic()))
            except Empty:
                break
            if packet is None:
                raise WorkflowError('Codex App Server đã đóng phiên.')
            if predicate(packet):
                return packet
        raise WorkflowError('Hết thời gian chờ phản hồi của Codex App Server.')

    def request(self, method, params=None, timeout=12):
        self.serial += 1
        packet = {'id':self.serial, 'method':method}
        if params is not None:
            packet['params'] = params
        self.send(packet)
        message = self.receive(lambda item: item.get('id')==self.serial and 'method' not in item,timeout)
        if not isinstance(message.get('result'),dict):
            raise WorkflowError(f'Codex không trả dữ liệu cho {method}.')
        return message['result']

    def close(self):
        self.process.stdin.close()
        try:
            self.process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.reader.join(timeout=1)
        self.process.stdout.close()


class Accounts:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True,exist_ok=True)
        self.index = self.root/'profiles.json'
        self.lock = Lock()
        self.pending = None
        self.cache = {}

    def profiles(self):
        base = [{'id':'codex-default','name':'Codex mặc định','provider':'codex'},
                {'id':'agy-default','name':'Antigravity mặc định','provider':'agy'},
                {'id':'ollama-local','name':'Ollama trên máy này','provider':'ollama'}]
        records = json.loads(self.index.read_text(encoding='utf-8')) if self.index.exists() else []
        return [*base,*records]

    def find(self, profile):
        entry = next((item for item in self.profiles() if item['id']==profile),None)
        if entry is None:
            raise WorkflowError('Không tìm thấy hồ sơ tài khoản.')
        return entry

    def create(self, name):
        if not isinstance(name,str) or not 1 <= len(name.strip()) <= 60:
            raise WorkflowError('Nhập tên hồ sơ dài từ 1 đến 60 ký tự.')
        with self.lock:
            profiles = [item for item in self.profiles() if PROFILE.fullmatch(item['id'])]
            if len(profiles)>=20:
                raise WorkflowError('Đã tạo 20 hồ sơ Codex.')
            entry = {'id':uuid4().hex[:12], 'name':name.strip(), 'provider':'codex'}
            self.home(entry['id']).mkdir(exist_ok=False)
            write_json(self.index,[*profiles,entry])
        return entry

    def home(self, profile):
        return self.root/profile if PROFILE.fullmatch(profile or '') else None

    def login(self, profile):
        entry = self.find(profile)
        if entry['provider']!='codex' or not self.home(profile):
            raise WorkflowError('Tạo một hồ sơ Codex riêng trước khi mở liên kết đăng nhập.')
        with self.lock:
            if self.pending:
                raise WorkflowError('Đang có một cửa sổ đăng nhập Codex. Hoàn tất phiên đó trước.')
            server = AppServer(self.root,self.home(profile))
            try:
                result = server.request('account/login/start',{'type':'chatgpt'},timeout=20)
                url = result.get('authUrl','')
                parsed = urlsplit(url)
                if parsed.scheme!='https' or parsed.hostname not in ('auth.openai.com','chatgpt.com') or parsed.username:
                    raise WorkflowError('Codex không trả liên kết xác thực chính thức.')
            except (WorkflowError,ValueError,OSError):
                server.close()
                raise
            self.pending = profile
            self.cache.pop(profile,None)

        def complete():
            try:
                server.receive(lambda item: item.get('method')=='account/login/completed' and
                               item.get('params',{}).get('loginId')==result.get('loginId'),600)
            except WorkflowError:
                pass
            finally:
                server.close()
                with self.lock:
                    self.pending = None
                    self.cache.pop(profile,None)

        Thread(target=complete,daemon=True).start()
        return {'url':url}

    def quota(self, profile):
        entry = self.find(profile)
        if entry['provider']=='ollama':
            return {'state':'local','windows':[]}
        if entry['provider']!='codex':
            return {'state':'unavailable','windows':[]}
        with self.lock:
            if self.pending==profile:
                return {'state':'connecting','windows':[]}
            cached = self.cache.get(profile)
            if cached and monotonic()-cached[0]<50:
                return cached[1]
        server = None
        try:
            server = AppServer(self.root,self.home(profile))
            status = server.request('account/read',{'refreshToken':False})
            if not status.get('account'):
                result = {'state':'signed_out','windows':[]}
            else:
                account = status['account']
                try:
                    quota = server.request('account/rateLimits/read')
                except WorkflowError:
                    quota = {}
                result = {'state':'connected', 'plan':account.get('planType'),
                          'windows':quota_windows(quota)}
        except (WorkflowError,OSError):
            result = {'state':'unavailable','windows':[]}
        finally:
            if server:
                server.close()
        with self.lock:
            self.cache[profile]=(monotonic(),result)
        return result


def quota_windows(result):
    raw = result.get('rateLimitsByLimitId') or {'codex': result.get('rateLimits')}
    windows = []
    for bucket in raw.values():
        if not isinstance(bucket,dict):
            continue
        for key in ('primary','secondary'):
            window = bucket.get(key)
            if not isinstance(window,dict) or type(window.get('usedPercent')) not in (float,int):
                continue
            windows.append({'bucket':bucket.get('limitName') or bucket.get('limitId') or 'Codex',
                            'used':window['usedPercent'],'minutes':window.get('windowDurationMins'),
                            'reset':window.get('resetsAt')})
    return windows
