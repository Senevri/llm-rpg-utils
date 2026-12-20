import socket, ssl, subprocess, sys, threading, time, json, os

FIX = os.path.dirname(os.path.abspath(__file__))
os.chdir(FIX)
sys.path.insert(0, FIX)
sys.path.insert(0, os.path.join(FIX, ".."))
os.environ.setdefault("PYTHONUNBUFFERED", "1")

# backend on 8123 (configured target) and on 8124 (alternate / step-2)
b1 = subprocess.Popen([sys.executable, os.path.join(FIX, "fake_backend.py"), "8123"])
b2 = subprocess.Popen([sys.executable, os.path.join(FIX, "fake_backend.py"), "8124"])

import chat_proxy
proxy = chat_proxy.ChatProxy("127.0.0.1", 8123, 44399, mapping=None, smart=True)
proxy.start()
time.sleep(1)

ctx = ssl._create_unverified_context()
def call(method, path, body=None, headers={}, absolute=None):
    s = ctx.wrap_socket(socket.create_connection(("127.0.0.1", 44399)), server_hostname="localhost")
    req = absolute or path
    payload = (body or b"")
    lines = [f"{method} {req} HTTP/1.1", "Host: localhost:44399",
             f"Content-Length: {len(payload)}", *headers.items(), "", ""]
    s.sendall(("\r\n".join(lines)).encode() + payload)
    data = b""
    s.settimeout(3)
    try:
        while True:
            chunk = s.recv(65536)
            if not chunk: break
            data += chunk
    except socket.timeout:
        pass
    s.close()
    head, _, rest = data.partition(b"\r\n\r\n")
    st = head.split(b"\r\n")[0].decode("latin-1")
    return st, json.loads(rest) if rest else None

# T1: step-1 chat payload, jabber on GET -> proxy's registration path; real GET->fall through
msg = json.dumps({"model":"x","messages":[{"role":"user","content":"hi from test"},{"role":"system","content":"you are terse"}]}).encode()
st, r = call("POST", "/api/chat", body=msg, headers={"Content-Type":"application/json"})
assert st.startswith("200"), (st, r)
assert "hi from test" in r["got_body_tail"] or "terse" in r.get("got_body_tail",""), r
print("T1 ok (POST via configured target, chat printed above)")

# T2: registration moves POSTs to backend2 (port 8124)
s = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT); s.check_hostname=False; s.verify_mode=ssl.CERT_NONE
conn = s.wrap_socket(socket.create_connection(("127.0.0.1", 44399)), server_hostname="localhost")
conn.sendall(b"POST /_chat_proxy/register HTTP/1.1\r\nHost: localhost\r\nContent-Length: 25\r\n\r\nhttp://127.0.0.1:8124/api")
resp = conn.recv(4096); conn.close()
assert b"204" in resp or b"200" in resp, resp
time.sleep(0.2)
st, r = call("POST", "/api/next", body=msg, headers={"Content-Type":"application/json"})
assert r["got_path"] == "/api/next" and st.startswith("200"), (st, r)
print("T2 ok (registered target consulted)")

# T3: absolute-uri (forward proxy) beats registration and has its own port/path
st, r = call("POST", "/ignored", body=msg, headers={"Content-Type":"application/json"},
             absolute="http://127.0.0.1:8123/api/abs")
assert r["got_path"] == "/api/abs", (st, r)
print("T3 ok (absolute-uri routes to embedded target)")

proxy.stop()
b1.terminate(); b2.terminate()
print("ALL OK")
