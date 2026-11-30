"""Send a mock browser chat request through the running proxy and confirm
the proxy prints it. Assumes proxy on https://127.0.0.1:44399 -> 127.0.0.1:8123.
Run the proxy first (see envcheck.ps1 / test_run_proxy.ps1)."""
import httpx, json, sys, socket

msg = {
    "model": "mock",
    "messages": [
        {"role": "system", "content": "worldbook: the sky is green"},
        {"role": "user", "content": "hello from mock browser\nsecond line"},
    ],
}
url = "https://127.0.0.1:44399/api/chat"
# upstream 8123 may be nothing but a place-holder; we only care that the
# PRINTER fires before forwarding. Connection to upstream may fail (502) -
# that's fine, the print already happened.
try:
    r = httpx.post(url, json=msg, verify=False, timeout=5)
    print("response:", r.status_code)
except Exception as e:
    print("request raised (likely upstream not listening - ok):", type(e).__name__, e)

# Also confirm port alive
s = socket.create_connection(("127.0.0.1", 44399), timeout=3); s.close()
print("port 44399: alive")
