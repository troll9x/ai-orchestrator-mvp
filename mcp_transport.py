"""Small MCP tools client for trusted local stdio servers."""

import json
from queue import Empty, Queue
import subprocess
from threading import Thread
from time import monotonic

from orchestrator import WorkflowError


VERSIONS = ('2025-11-25', '2025-06-18', '2025-03-26', '2024-11-05')
MAX_MESSAGE = 256_000


def call_tool(command, cwd, name, arguments, timeout=25):
    deadline = monotonic() + timeout
    inbox = Queue()
    process = subprocess.Popen(command, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL)

    def read_messages():
        try:
            while line := process.stdout.readline(MAX_MESSAGE + 1):
                if len(line) > MAX_MESSAGE:
                    inbox.put(WorkflowError('MCP message exceeds the transport limit.'))
                    break
                inbox.put(json.loads(line))
        except (OSError, ValueError) as error:
            inbox.put(error)
        finally:
            inbox.put(None)

    def send(message):
        data = json.dumps({'jsonrpc': '2.0', **message}, ensure_ascii=False).encode('utf-8') + b'\n'
        if len(data) > MAX_MESSAGE:
            raise WorkflowError('MCP input exceeds the transport limit.')
        process.stdin.write(data)
        process.stdin.flush()

    def request(request_id, method, params):
        send({'id': request_id, 'method': method, 'params': params})
        while True:
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise WorkflowError('MCP server response timed out.')
            try:
                response = inbox.get(timeout=remaining)
            except Empty as error:
                raise WorkflowError('MCP server response timed out.') from error
            if not isinstance(response, dict) or response.get('jsonrpc') != '2.0':
                raise WorkflowError('MCP server stopped or sent invalid JSON-RPC.')
            if 'method' in response:
                if 'id' in response:
                    send({'id': response['id'], 'error': {'code': -32601, 'message': 'Method not supported'}})
                continue
            if response.get('id') != request_id:
                continue
            result = response.get('result')
            if 'error' in response or not isinstance(result, dict):
                raise WorkflowError(f'MCP server refused {method}.')
            return result

    reader = Thread(target=read_messages, daemon=True)
    reader.start()
    try:
        session = request(1, 'initialize', {'protocolVersion': VERSIONS[0], 'capabilities': {},
                          'clientInfo': {'name': 'orchestrator-studio', 'version': '1.0.0'}})
        capabilities = session.get('capabilities')
        if session.get('protocolVersion') not in VERSIONS or not isinstance(capabilities, dict) or 'tools' not in capabilities:
            raise WorkflowError('MCP server has no compatible stdio tools capability.')
        send({'method': 'notifications/initialized'})
        params = {}
        for index in range(2, 12):
            page = request(index, 'tools/list', params)
            tools = page.get('tools')
            if not isinstance(tools, list):
                raise WorkflowError('Invalid MCP tools list.')
            if any(isinstance(tool, dict) and tool.get('name') == name for tool in tools):
                answer = request(12, 'tools/call', {'name': name, 'arguments': arguments})
                if answer.get('isError'):
                    raise WorkflowError(f'MCP tool reported a failure: {name}.')
                if 'structuredContent' in answer:
                    return answer['structuredContent']
                if isinstance(answer.get('content'), list):
                    return answer['content']
                raise WorkflowError(f'MCP tool did not return content: {name}.')
            cursor = page.get('nextCursor')
            if not isinstance(cursor, str) or not cursor:
                break
            params = {'cursor': cursor}
        raise WorkflowError(f'Tool not offered by the MCP server: {name}.')
    except OSError as error:
        raise WorkflowError('MCP stdio connection closed unexpectedly.') from error
    finally:
        try:
            process.stdin.close()
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        finally:
            reader.join(timeout=1)
            process.stdout.close()
