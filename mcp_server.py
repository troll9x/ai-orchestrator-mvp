"""Serve the built-in project inspection tools over MCP stdio."""

import json
import sys

from mcp_transport import MAX_MESSAGE, VERSIONS
from task_plugins import BUILT_INS


SCHEMA = {'type': 'object', 'properties': {'files': {'type': 'object', 'additionalProperties': {'type': ['string', 'null']}}},
          'required': ['files'], 'additionalProperties': False}


def main():
    initialized = False
    negotiated = False
    while line := sys.stdin.buffer.readline(MAX_MESSAGE + 1):
        if len(line) > MAX_MESSAGE:
            return
        try:
            message = json.loads(line)
        except ValueError:
            emit(None, error=(-32700, 'Parse error'))
            continue
        if not isinstance(message, dict) or message.get('jsonrpc') != '2.0':
            emit(None, error=(-32600, 'Invalid request'))
            continue
        method, request_id = message.get('method'), message.get('id')
        params = message.get('params', {})
        if 'id' not in message:
            if method == 'notifications/initialized' and negotiated:
                initialized = True
            continue
        if not isinstance(params, dict):
            emit(request_id, error=(-32602, 'Invalid params'))
        elif method == 'initialize' and not negotiated:
            version = params.get('protocolVersion')
            negotiated = True
            emit(request_id, {'protocolVersion': version if version in VERSIONS else VERSIONS[0],
                              'capabilities': {'tools': {}},
                              'serverInfo': {'name': 'orchestrator-project-tools', 'version': '1.0.0'}})
        elif method == 'ping':
            emit(request_id, {})
        elif not initialized:
            emit(request_id, error=(-32600, 'Server not initialized'))
        elif method == 'tools/list':
            emit(request_id, {'tools': [{'name': name, 'title': title, 'description': description,
                    'inputSchema': SCHEMA, 'annotations': {'readOnlyHint': True, 'openWorldHint': False}}
                    for name, (title, description, _) in BUILT_INS.items()]})
        elif method == 'tools/call':
            name = params.get('name')
            arguments = params.get('arguments')
            files = arguments.get('files') if isinstance(arguments, dict) else None
            if (not isinstance(name, str) or name not in BUILT_INS or not isinstance(files, dict) or
                    set(arguments) != {'files'} or any(value is not None and not isinstance(value, str) for value in files.values())):
                emit(request_id, error=(-32602, 'Unknown tool or invalid files argument'))
                continue
            try:
                output = BUILT_INS[name][2](files)
                emit(request_id, {'structuredContent': output, 'content': [{'type': 'text',
                                  'text': json.dumps(output, ensure_ascii=False)}]})
            except (ValueError, RuntimeError) as error:
                emit(request_id, {'isError': True, 'content': [{'type': 'text', 'text': str(error)}]})
        else:
            emit(request_id, error=(-32601, 'Method not found'))


def emit(request_id, result=None, *, error=None):
    response = {'jsonrpc': '2.0', 'id': request_id}
    if error is None:
        response['result'] = result
    else:
        response['error'] = {'code': error[0], 'message': error[1]}
    sys.stdout.buffer.write(json.dumps(response, ensure_ascii=False).encode('utf-8') + b'\n')
    sys.stdout.buffer.flush()


if __name__ == '__main__':
    main()
