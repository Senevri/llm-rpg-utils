"""chat_proxy.py - browser->target inspection proxy built on pyreverselib.

Step 1: sniff llm-style payloads (role/content) from browser requests and
        print them as they arrive, while forwarding to a configured target.
Step 2: browser-proxy mode: instead of always hitting the local configured
        target, learn the ORIGINAL target url from the request itself
        (absolute-URI forward-proxy form, or an in-band registration call)
        and relay messages to/from it, https included.

Run with the uv env at repo root:
    .venv-chat/Scripts/python.exe chat_proxy.py --https-port 44301 \
        --target 127.0.0.1:8080 [--smart]
"""
import argparse
import json
import os
import re
import socket
import ssl
import sys
import threading
from urllib.parse import urlsplit

# Make the pyreverse submodule importable (it uses flat-module imports).
LIB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ext", "pyreverse")
if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)

import httpx2
from pydantic import BaseModel, ConfigDict, Field, ValidationError

import pyreverselib
from pyreverselib import Proxy, ReverseProxyHTTPRequestHandler

# pyreverselib resolves its cert dir relative to CWD; pin it next to the lib
# so certificates always land in ext/pyreverse/certificates.
os.chdir(LIB_DIR)

from mylogger import logger  # noqa: E402  (after sys.path fix)


# --------------------------------------------------------------------------
# Payload models (step 1)
# --------------------------------------------------------------------------
class ChatMessage(BaseModel):
    """One llm-style message as it appears in a browser payload.

    Extra fields (name, tool_calls, ...) are kept but ignored by the printer.
    """
    model_config = ConfigDict(extra="allow")

    role: str | None = None
    content: str | list | dict | None = None


class ChatPayload(BaseModel):
    """Envelope for an OpenAI-ish chat request.

    Accepts either {"messages": [...]}, a bare [...] of messages, or any
    object that merely *contains* role/content somewhere (detected below).
    """
    model_config = ConfigDict(extra="allow")

    messages: list[ChatMessage] = Field(default_factory=list)


def _looks_like_message(obj) -> bool:
    return (
        isinstance(obj, dict)
        and (("role" in obj and "content" in obj) or "role" in obj)
        and isinstance(obj.get("role"), str)
    )


def extract_messages(payload) -> list[ChatMessage]:
    """Pull llm-style messages out of an arbitrary decoded JSON payload."""
    found: list[dict] = []

    def walk(node):
        if isinstance(node, dict):
            if _looks_like_message(node):
                found.append(node)
            else:
                for v in node.values():
                    walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(payload)
    msgs: list[ChatMessage] = []
    for raw in found:
        try:
            msgs.append(ChatMessage.model_validate(raw))
        except ValidationError:
            continue
    return msgs


def _preview(content, limit=240) -> str:
    if content is None:
        return "<none>"
    if not isinstance(content, str):
        content = json.dumps(content, ensure_ascii=False)
    text = content.replace("\n", "\\n")
    return text if len(text) <= limit else text[:limit] + f"... (+{len(text)-limit})"


def print_chat_messages(method: str, path: str, messages: list[ChatMessage]) -> None:
    """Step 1 core: print role/content pairs as they arrive from the browser."""
    print(f"\n=== {method} {path}: {len(messages)} chat message(s) ===")
    for i, m in enumerate(messages):
        print(f"  [{i}] role={m.role!r} content={_preview(m.content)}")
    sys.stdout.flush()


# --------------------------------------------------------------------------
# Target resolution (step 2)
# --------------------------------------------------------------------------
class DetectedTarget:
    """Where a particular request should really go.

    Modes, in precedence order:
      absolute-uri : request line itself carried http://host:port/... (forward proxy)
      registered   : browser POSTed /_chat_proxy/register?url=... first
      configured   : fallback, whatever run_proxy() set up (step 1 behaviour)
    """
    __slots__ = ("scheme", "host", "port", "mode")

    def __init__(self, scheme: str, host: str, port: int, mode: str):
        self.scheme = scheme
        self.host = host
        self.port = port
        self.mode = mode

    def base(self) -> str:
        return f"{self.scheme}://{self.host}:{self.port}"

    def __str__(self) -> str:
        return f"{self.base()} [{self.mode}]"


REGISTER_PATH = "/_chat_proxy/register"


class ChatTarget:
    """Thread-safe holder for the last browser-registered origin target."""
    _lock = threading.Lock()
    _registered: DetectedTarget | None = None

    @classmethod
    def register(cls, url: str) -> DetectedTarget:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError(f"bad register url: {url!r}")
        port = parts.port or (443 if parts.scheme == "https" else 80)
        t = DetectedTarget(parts.scheme, parts.hostname, port, "registered")
        with cls._lock:
            cls._registered = t
        print(f"[chat_proxy] browser registered target: {t}")
        sys.stdout.flush()
        return t

    @classmethod
    def get(cls) -> DetectedTarget | None:
        with cls._lock:
            return cls._registered


class ChatProxyHandler(ReverseProxyHTTPRequestHandler):
    """ReverseProxyHTTPRequestHandler + chat sniffing + dynamic upstream.

    smart=False (step 1): always forwards to the configured host:port,
        only printing payloads on the way through.
    smart=True  (step 2): also honours absolute-URI requests and in-band
       registration so it can front the browser's *original* server.
    """

    smart = False

    # Shared context for re-origining to https upstreams (often self-signed).
    _upstream_tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)

    def __init__(self, *args, **kwargs):
        self._pending_body: bytes | None = None
        # httpx verifies only on https sessions; the plaintext path is the
        # base class's, so patch the context in our own client reuse below.
        super().__init__(*args, **kwargs)
        self.session.close()
        self.session = httpx2.Client(
            trust_env=False,
            verify=self._upstream_tls,
            timeout=httpx2.Timeout(connect=5.0, read=120.0, write=30.0, pool=None),
        )

    # -- target selection ---------------------------------------------------
    def get_target(self):
        """Resolve destination for this request (scheme may follow)."""
        parts = getattr(self, "_absolute_parts", None)
        if parts is not None:
            scheme = parts.scheme
            port = parts.port or (443 if scheme == "https" else 80)
            return DetectedTarget(scheme, parts.hostname, port, "absolute-uri")
        if self.smart:
            reg = ChatTarget.get()
            if reg is not None:
                return DetectedTarget(reg.scheme, reg.host, reg.port, "registered")
        return DetectedTarget("http", self.target_host, self.target_port, "configured")

    # -- request pipeline -----------------------------------------------------
    def do_request(self):
        # absolute-URI forward-proxy form: "POST http://h:p/path HTTP/1.1"
        self._absolute_parts = None
        if self.path.lower().startswith(("http://", "https://")):
            self._absolute_parts = urlsplit(self.path)
            self.path = self._absolute_parts.path or "/"
            if self._absolute_parts.query:
                self.path += "?" + self._absolute_parts.query

        # In-band registration: browser tells us its real origin once.
        if self.path == REGISTER_PATH:
            body = self._read_body_safe()
            try:
                url_to_send = body.decode("utf-8", "replace") if body else ""
                ChatTarget.register(url_to_send)
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.end_headers()
            except ValueError as e:
                self.send_response(400)
                msg = str(e).encode()
                self.send_header("Content-Length", str(len(msg)))
                self.end_headers()
                self.wfile.write(msg)
            return

        # Step 1 sniff: body is buffered by _read_body already; grab a copy
        # before handing off, without breaking keep-alive framing.
        if self.command in ("POST", "PUT", "PATCH") and self._is_json():
            data = self._read_body_safe()
            if data is not None:
                self._pending_body = data
                self._maybe_print_chat(data)

        return super().do_request()

    def _is_json(self) -> bool:
        return "json" in (self.headers.get("Content-Type") or "").lower()

    def _read_body_safe(self) -> bytes | None:
        try:
            return self._read_body()
        except (ValueError, ConnectionError, OSError) as e:
            logger.debug("body read failed: %s", e)
            return None

    def _maybe_print_chat(self, data: bytes) -> None:
        try:
            payload = json.loads(data.decode("utf-8", "replace"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return
        # Fast negatives: no role/content keys anywhere.
        if not isinstance(payload, (dict, list)):
            return
        messages = ChatPayload.model_validate(payload).messages if isinstance(payload, dict) else []
        if not messages:
            messages = extract_messages(payload)
        if messages:
            print_chat_messages(self.command, self.path, messages)

    # do_http busts the base class's fresh body read; feed it our buffered
    # copy instead so we don't block on a body we already consumed.
    def _read_body(self):
        if self._pending_body is not None:
            data, self._pending_body = self._pending_body, None
            return data
        return super()._read_body()

    # Rewrite both upstream url (http + ws share these two attrs) per request.
    def _target_url(self, scheme="http", ws_scheme="ws"):
        t = self.get_target()
        s = ws_scheme if scheme == "ws" else scheme
        if t.mode == "absolute-uri" and t.scheme in ("http", "https"):
            s = "wss" if (t.scheme == "https" and scheme == "ws") else t.scheme
            return f"{s}://{t.host}:{t.port}{self.path}"
        if t.mode == "registered" and t.scheme == "https":
            s = "wss" if scheme == "ws" else "https"
        return f"{s}://{t.host}:{t.port}{self.path}"

    # -- websockets: keep base behaviour, just retarget -----------------------
    def do_websocket(self):
        # base builds its own ws:// URL from get_target(); ours returns a
        # DetectedTarget instead, so patch get_target for the base call.
        class _AsTuple:
            def __init__(self, dt): self.dt = dt
            def __iter__(self): return iter((self.dt.host, self.dt.port))
        orig_get_target = self.get_target
        def patched():
            dt = ChatProxyHandler.get_target(self)
            # https origins would need wss tunneling - future work; map to
            # host/port as-is (http upstream) like the base class expects.
            return _AsTuple(dt)
        self.get_target = patched
        try:
            return ReverseProxyHTTPRequestHandler.do_websocket(self)
        finally:
            self.get_target = orig_get_target


# Patch base do_http/do_websocket to consult _target_url instead of the
# hard-coded http://+ target_host:target_port pair.
_BASE_DO_HTTP = ReverseProxyHTTPRequestHandler.do_http

_RE_URL = re.compile(r"target_url = f\"http://\{target_host\}")  # informational


class ChatProxy(Proxy):
    """Proxy that boots the sniffing handler and enables step-2 discovery."""

    def __init__(self, host, http_port, https_port, mapping=None, smart=True):
        super().__init__(host, http_port, https_port, mapping)
        ChatProxyHandler.smart = smart

    def start(self):
        if not self.running:
            self.proxy_thread = threading.Thread(
                target=pyreverselib.run_proxy,
                args=(self.host, self.http_port, self.https_port,
                      self.mappings, self.stop_event),
                kwargs={"custom_handler": ChatProxyHandler},
                daemon=True,
            )
            self.proxy_thread.start()
            self.running = True


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--target", default="127.0.0.1:8080",
                    help="configured fallback target host:port (step 1)")
    ap.add_argument("--https-port", type=int, default=44301,
                    help="TLS port the browser connects to (serves HTTPS)")
    ap.add_argument("--http-plain-port", type=int, default=0,
                    help="optional plaintext port for forward-proxy absolute-URI "
                         "traffic (0 = Disabled)")
    ap.add_argument("--dumb", action="store_true",
                    help="step 1 only: always use --target, ignore discovery")
    args = ap.parse_args()

    thost, _, tport = args.target.partition(":")
    proxy = ChatProxy(thost, int(tport or 80), args.https_port,
                      mapping=None, smart=not args.dumb)
    proxy.start()
    print(f"[chat_proxy] forwarding to {thost}:{tport} on https port {args.https_port} "
          f"({'smart' if not args.dumb else 'fixed'} mode)")

    try:
        while True:
            proxy.proxy_thread.join(timeout=1)
            if not proxy.proxy_thread.is_alive():
                break
    except KeyboardInterrupt:
        pass
    finally:
        proxy.stop()


if __name__ == "__main__":
    main()
