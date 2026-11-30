import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
port = int(sys.argv[1])
class H(BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get('Content-Length') or 0)
        body = self.rfile.read(n)
        try: data = json.loads(body)
        except Exception: data = None
        out = json.dumps({"got_path": self.path, "got_body_tail": str(body[-60:]) }).encode()
        self.send_response(200)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)
    log_message = lambda *a, **k: None
HTTPServer(("127.0.0.1", port), H).serve_forever()
