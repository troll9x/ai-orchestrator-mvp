"""Task-scoped plugins invoked by the local orchestrator before the worker."""

import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from threading import Lock

from mcp_transport import call_tool
from orchestrator import WorkflowError, run_command


METHODS = {'get', 'put', 'post', 'delete', 'options', 'head', 'patch', 'trace'}


def inspect_ui(files):
    result = {}
    for path, text in files.items():
        if text is not None and Path(path).suffix.lower() in {'.css', '.scss', '.html', '.tsx', '.jsx', '.vue'}:
            result[path] = {
                'css_variables': sorted(set(re.findall(r'(--[\w-]+)\s*:', text)))[:25],
                'breakpoints': re.findall(r'@media[^\n{]*', text)[:12],
                'headings': re.findall(r'<h[1-6][^>]*>\s*([^<]+)', text, re.I)[:12],
            }
    return result or {'hint': 'Include a stylesheet or markup file as context to inspect it.'}


def inspect_api(files):
    result = {}
    for path, text in files.items():
        if text is None or not path.lower().endswith('.json'):
            continue
        try:
            spec = json.loads(text)
        except ValueError:
            continue
        if not isinstance(spec, dict) or not ('openapi' in spec or 'swagger' in spec):
            continue
        routes = spec.get('paths', {})
        if not isinstance(routes, dict):
            raise WorkflowError(f'Invalid OpenAPI paths object in {path}.')
        endpoints = [{'path': endpoint, 'method': method.upper(),
                      'responses': sorted(operation.get('responses', {}))[:12]
                      if isinstance(operation.get('responses'), dict) else []}
                     for endpoint, verbs in routes.items() if isinstance(verbs, dict)
                     for method, operation in verbs.items() if method.lower() in METHODS and isinstance(operation, dict)]
        result[path] = {'version': spec.get('openapi') or spec.get('swagger'), 'endpoints': endpoints[:25]}
    return result or {'hint': 'Include an OpenAPI JSON document as context to inspect its endpoints.'}


def inspect_docs(files):
    result = {path: {'headings': re.findall(r'^#{1,6}\s+(.+)$', text, re.M)[:20],
                     'links': re.findall(r'\[[^]\n]+\]\(([^)\n]+)\)', text)[:20]}
              for path, text in files.items() if text is not None and path.lower().endswith('.md')}
    return result or {'hint': 'Include a Markdown document as context to inspect its outline and links.'}


BUILT_INS = {
    'ui-inventory': ('UI Inventory', 'Đọc biến CSS, breakpoint và tiêu đề trong mã giao diện.', inspect_ui),
    'api-contract': ('OpenAPI Contract', 'Trích endpoint, HTTP method và mã phản hồi từ OpenAPI JSON.', inspect_api),
    'docs-outline': ('Markdown Outline', 'Trích cấu trúc tiêu đề và liên kết trong tài liệu.', inspect_docs),
}


class PluginRegistry:
    def __init__(self, folder):
        self.folder = folder.resolve()
        self.items = {key: {'id': key, 'name': name, 'description': description, 'type': 'mcp'}
                      for key, (name, description, _) in BUILT_INS.items()}
        self.scripts = {}
        self.servers = {}
        self.github_entries = []
        self.lock = Lock()
        self.manifest = self.folder/'github-plugins.json'
        manifest = self.folder / 'plugins.json'
        entries = json.loads(manifest.read_text(encoding='utf-8-sig')) if manifest.exists() else []
        self.github_entries = json.loads(self.manifest.read_text(encoding='utf-8-sig')) if self.manifest.exists() else []
        if not isinstance(entries, list) or not isinstance(self.github_entries,list):
            raise WorkflowError('plugins.json must contain an array.')
        for entry in [*entries,*self.github_entries]:
            if not isinstance(entry, dict) or any(not isinstance(entry.get(key), str)
                                                   for key in ('id', 'name', 'description')):
                raise WorkflowError('Plugin entries require id, name and description strings.')
            key = entry['id']
            if not re.fullmatch(r'[a-z][a-z0-9-]{0,31}', key) or key in self.items:
                raise WorkflowError(f'Invalid or duplicate plugin id: {key}.')
            if 'mcp' in entry:
                server = entry['mcp']
                if not isinstance(server, dict):
                    raise WorkflowError(f'Invalid MCP config: {key}.')
                command, tool = server.get('command'), server.get('tool')
                args, arguments = server.get('args', []), server.get('arguments', {})
                if (not isinstance(command, str) or not command or not isinstance(tool, str) or not tool or
                        not isinstance(args, list) or any(not isinstance(arg, str) for arg in args) or
                        not isinstance(arguments, dict)):
                    raise WorkflowError(f'MCP plugin requires command, tool, args and arguments of the correct types: {key}.')
                cwd = Path(entry['cwd']) if entry.get('cwd') else self.folder
                self.servers[key] = ([command, *args], tool, arguments, server.get('includeFiles') is True, cwd)
                kind = 'mcp'
            else:
                if not isinstance(entry.get('script'), str):
                    raise WorkflowError(f'Plugin requires an MCP config or a script: {key}.')
                script = (self.folder / entry['script']).resolve()
                if script.suffix != '.py' or not script.is_relative_to(self.folder) or not script.is_file():
                    raise WorkflowError(f'Plugin script must be a Python file inside the plugin folder: {key}.')
                self.scripts[key] = script
                kind = 'local'
            self.items[key] = {'id': key, 'name': entry['name'], 'description': entry['description'], 'type': kind}
            if isinstance(entry.get('source'),str):
                self.items[key]['source'] = entry['source']

    def register_github(self, *, key, name, source, cwd, definition, tool, arguments, include_files):
        if (not isinstance(key,str) or not re.fullmatch(r'[a-z][a-z0-9-]{0,31}',key) or
                not isinstance(name,str) or not 1 <= len(name.strip()) <= 80 or
                not isinstance(tool,str) or not 1 <= len(tool.strip()) <= 120 or not isinstance(arguments,dict)):
            raise WorkflowError('ID, tên, tên MCP tool hoặc arguments không hợp lệ.')
        command, args = stdio_definition(definition)
        entry = {'id':key, 'name':name.strip(), 'source':source, 'cwd':str(cwd),
                 'description':f'MCP tool {tool.strip()} từ {source}.',
                 'mcp':{'command':command,'args':args,'tool':tool.strip(),'arguments':arguments,'includeFiles':include_files}}
        with self.lock:
            if key in self.items:
                raise WorkflowError('ID plugin đã được đăng ký.')
            data = [*self.github_entries,entry]
            self.folder.mkdir(parents=True,exist_ok=True)
            temporary = self.manifest.with_suffix('.tmp')
            temporary.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
            temporary.replace(self.manifest)
            self.github_entries = data
            self.servers[key] = ([command,*args],tool.strip(),arguments,include_files,cwd)
            result = {'id':key,'name':name.strip(),'description':entry['description'],'type':'mcp','source':source}
            self.items[key] = result
        return result

    def invoke(self, key, task, files):
        if key in BUILT_INS:
            folder = Path(__file__).resolve().parent
            output = call_tool([sys.executable, str(folder / 'mcp_server.py')], folder, key, {'files': files})
        elif key in self.servers:
            command, tool, arguments, include_files, cwd = self.servers[key]
            command = expand_command(command,cwd)
            output = call_tool(command, cwd, tool, {**arguments, 'files': files} if include_files else arguments)
        else:
            try:
                result = run_command([sys.executable, '-I', str(self.scripts[key])], self.folder,
                                     timeout=20, prompt=json.dumps({'task': task, 'files': files}))
                if result.returncode or len(result.stdout) > 8000:
                    raise WorkflowError(f'Plugin {key} failed or exceeded its output limit.')
                output = json.loads(result.stdout)
            except (KeyError, ValueError, subprocess.TimeoutExpired) as error:
                raise WorkflowError(f'Plugin {key} did not return valid JSON.') from error
        encoded = json.dumps(output, ensure_ascii=False)
        if len(encoded) > 6000:
            raise WorkflowError(f'Plugin {key} produced too much context.')
        return output


def stdio_definition(value):
    if not isinstance(value,dict) or value.get('type','stdio') != 'stdio' or 'url' in value:
        raise WorkflowError('Cấu hình này cần một server MCP stdio.')
    command,args = value.get('command'),value.get('args',[])
    if (not isinstance(command,str) or not command.strip() or not isinstance(args,list) or len(args)>32 or
            any(not isinstance(arg,str) or len(arg)>1800 for arg in args)):
        raise WorkflowError('Manifest MCP cần command và danh sách args hợp lệ.')
    return command,args


def expand_command(command,cwd):
    program,*args = [item.replace('${workspaceFolder}',str(cwd)) for item in command]
    if sys.platform=='win32' and program.casefold() in ('npx','npx.cmd','npm','npm.cmd'):
        node = shutil.which('node.exe')
        shim = shutil.which(program.split('.')[0]+'.cmd')
        if node and shim:
            script = Path(shim).parent/'node_modules'/'npm'/'bin'/(program.split('.')[0]+'-cli.js')
            if script.is_file():
                return [node,str(script),*args]
    return [program,*args]
