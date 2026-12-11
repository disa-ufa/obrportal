from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.client import HTTPConnection
from urllib.parse import urlsplit
import re, time
UPSTREAM_HOST = 'obr-m4p9-20261111-api'
UPSTREAM_PORT = 8000
MAX_REQUEST_BYTES = 20 * 1024 * 1024
HOP_HEADERS = {'connection', 'proxy-connection', 'keep-alive', 'transfer-encoding', 'upgrade', 'te', 'trailer', 'proxy-authenticate', 'proxy-authorization'}

def select_upstream(method, raw_target, parsed):
    path = parsed.path
    if path.startswith('/api/v1/') or path in ('/health', '/openapi.json'):
        return (UPSTREAM_HOST, UPSTREAM_PORT)
    if method not in ('GET', 'HEAD'):
        return None
    if parsed.scheme or parsed.netloc or parsed.fragment:
        return None
    if raw_target.split('?', 1)[0] != path:
        return None
    if not path.startswith('/') or '//' in path:
        return None
    allowed_chars = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/-_.~'
    if any((ch not in allowed_chars for ch in path)):
        return None
    segments = path.split('/')[1:]
    if any((part in ('.', '..') or part.startswith('.') for part in segments)):
        return None
    if segments and segments[0].lower() in ('api', 'docs', 'redoc', 'openapi.json', 'health'):
        return None
    return ('frontend', 5173)

class WorkspaceGateway(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, format, *args):
        pass

    def reject(self, status, message):
        body = ('{"detail":"' + message + '"}').encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Connection', 'close')
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = True

    def forward(self):
        request_parts = self.requestline.split()
        if len(request_parts) != 3 or request_parts[1] != self.path:
            return self.reject(400, 'invalid request target')
        if len(self.headers.get_all('Content-Length', [])) > 1:
            return self.reject(400, 'duplicate content length')
        parsed = urlsplit(self.path)
        if parsed.scheme or parsed.netloc:
            return self.reject(400, 'Absolute URL not allowed')
        target = select_upstream(self.command, self.path, parsed)
        if target is None:
            return self.reject(404, 'Route not available')
        upstream_host, upstream_port = target
        if self.headers.get('Transfer-Encoding'):
            return self.reject(400, 'Chunked request not supported')
        try:
            length = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            return self.reject(400, 'Invalid content length')
        package_upload = self.command == 'POST' and re.fullmatch(r'/api/v1/competitions/[a-z0-9-]+/workspace/materials', parsed.path)
        maximum = 500 * 1024 * 1024 if package_upload else MAX_REQUEST_BYTES
        if length < 0 or length > maximum:
            return self.reject(413, 'Request size not allowed')
        if package_upload:
            reader = self.rfile
            deadline = time.monotonic() + 120
            self.connection.settimeout(120)
            class UploadStream:
                def __init__(self): self.remaining = length
                def read(self, size):
                    if not self.remaining: return b''
                    if time.monotonic() > deadline: raise TimeoutError()
                    data = reader.read(min(size, self.remaining))
                    if not data: raise ValueError('incomplete upload')
                    self.remaining -= len(data)
                    return data
            body = UploadStream()
        else:
            body = self.rfile.read(length) if length else None
        headers = {key: value for key, value in self.headers.items() if key.lower() not in HOP_HEADERS and key.lower() not in ('host', 'content-length')}
        headers['Host'] = f'{upstream_host}:{upstream_port}'
        if body is not None:
            headers['Content-Length'] = str(length)
        upstream = HTTPConnection(upstream_host, upstream_port, timeout=60)
        try:
            upstream.request(self.command, self.path, body=body, headers=headers)
            result = upstream.getresponse()
            self.send_response_only(result.status, result.reason)
            for key, value in result.getheaders():
                if key.lower() not in HOP_HEADERS:
                    self.send_header(key, value)
            self.send_header('Connection', 'close')
            self.end_headers()
            if self.command != 'HEAD':
                while True:
                    chunk = result.read(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
            self.close_connection = True
        except Exception:
            self.close_connection = True
        finally:
            upstream.close()
    do_GET = forward
    do_HEAD = forward
    do_POST = forward
    do_PUT = forward
    do_PATCH = forward
    do_DELETE = forward
    do_OPTIONS = forward
server = ThreadingHTTPServer(('0.0.0.0', 8080), WorkspaceGateway)
server.serve_forever()
