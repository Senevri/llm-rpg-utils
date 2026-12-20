import json, socket, ssl, sys, threading, time

sys.path.insert(0, '..'); sys.path.insert(0, '.')
import chat_proxy

def run_backend(port):
    import fake_backend  # noqa - not used directly; keep simple:

# Start in-process fake backends the way the old test did (subprocess).
import subprocess, os
FIX = os.path.dirname(os.path.abspath(__file__))
os.chdir(FIX)
b1 = subprocess.Popen([sys.executable, os.path.join(FIX, 'fake_backend.py'), '8123'])
time.sleep(0.5)

proxy = chat_proxy.ChatProxy('127.0.0.1', 8123, 44398, mapping=None, smart=True)
proxy.start()
time.sleep(1)

msg = {"model": "mock", "messages": [
    {"role": "system", "content": "worldbook: the sky is green"},
    {"role": "user", "content": "hello from mock browser\nsecond line"}]}
body = json.dumps(msg).encode()

ctx = ssl._create_unverified_context()
s = ctx.wrap_socket(socket.create_connection(('127.0.0.1', 44398)), server_hostname='localhost')
req = (f"POST http://127.0.0.1:8123/api/chat HTTP/1.1\r\nHost: localhost\r\n"
       f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n")
s.sendall(req.encode() + body)
s.settimeout(3)
resp = b''
try:
    while True:
        c = s.recv(65536)
        if not c: break
        resp += c
except socket.timeout: pass
print('CLIENT GOT:', resp.split(b'\r\n')[0])
s.close()
proxy.stop(); b1.terminate()
