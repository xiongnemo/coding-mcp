"""Local, bounded request and response diagnostics without exposing URL keys."""
from datetime import datetime, timezone
import hmac
import json
import time
import uuid

LIMIT = 262144
REQUEST_HEADERS = {b"host", b"accept", b"content-type", b"mcp-protocol-version"}
RESPONSE_HEADERS = {b"content-type", b"content-length", b"mcp-protocol-version"}


class Body:
    def __init__(self, enabled):
        self.enabled = enabled
        self.size = 0
        self.buf = bytearray()
        self.complete = False

    def receive_chunk(self, data, complete):
        self.size += len(data)
        self.complete = complete
        if self.enabled and self.size <= LIMIT:
            self.buf += data
        elif self.buf:
            self.buf.clear()

    def describe(self):
        info = {"observed_bytes": self.size, "complete": self.complete}
        if not self.enabled:
            info["payload"] = "omitted by logging policy"
        elif self.size > LIMIT:
            info["payload"] = "omitted above 256 KiB"
        elif not self.complete:
            info["payload"] = "incomplete or not read by application"
        elif self.buf:
            try:
                info["body"] = json.loads(self.buf)
            except (ValueError, UnicodeError, RecursionError):
                info["payload"] = "non-JSON body omitted"
        else:
            info["body"] = None
        return info


class Audit:
    def __init__(self, app, endpoint, *, log_payloads):
        self.app = app
        self.endpoint = endpoint.encode("ascii")
        self.key = endpoint.removeprefix("/mcp/") if endpoint.startswith("/mcp/") else None
        self.log_payloads = log_payloads

    @staticmethod
    def headers(message, allowed):
        return {k.decode("ascii"): v[:4096].decode("latin-1")
                for k, v in message.get("headers", []) if k in allowed}

    def emit(self, trace, event, **fields):
        entry = dict(ts=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                     trace=trace, event=event, **fields)
        try:
            line = json.dumps(entry, ensure_ascii=True, separators=(",", ":"))
            if self.key:
                # JSON is parsed before logging to also catch JSON-escaped secrets.
                line = line.replace(self.key, "[REDACTED]")
            print("MCP_TRACE " + line, flush=True)
        except (OSError, ValueError, RecursionError):
            # Unavailable stdout must not turn a successful tool into an error.
            pass

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        trace = uuid.uuid4().hex[:12]
        start = time.monotonic()
        matched = hmac.compare_digest(scope.get("raw_path") or scope["path"].encode("utf-8"), self.endpoint)
        detailed = self.log_payloads and matched
        received, sent = Body(detailed), Body(detailed)
        status, response_headers, disconnect, failure = None, {}, False, None
        request_logged = False
        self.emit(trace, "request", http_method=scope["method"],
                  route="/mcp/<redacted>" if matched and self.key else "/mcp" if matched else "<unmatched>",
                  headers=self.headers(scope, REQUEST_HEADERS))

        async def recv():
            nonlocal disconnect, request_logged
            message = await receive()
            if message["type"] == "http.request":
                received.receive_chunk(message.get("body", b""), not message.get("more_body", False))
                if received.complete and not request_logged:
                    self.emit(trace, "request_body", **received.describe())
                    request_logged = True
            elif message["type"] == "http.disconnect":
                disconnect = True
            return message

        async def reply(message):
            nonlocal status, response_headers
            if message["type"] == "http.response.start":
                status = message["status"]
                response_headers = self.headers(message, RESPONSE_HEADERS)
            await send(message)
            if message["type"] == "http.response.body":
                sent.receive_chunk(message.get("body", b""), not message.get("more_body", False))

        try:
            await self.app(scope, recv, reply)
        except BaseException as exc:
            failure = type(exc).__name__
            raise
        finally:
            if not request_logged:
                self.emit(trace, "request_body", **received.describe())
            self.emit(trace, "response", status=status, headers=response_headers,
                      elapsed_ms=round((time.monotonic() - start) * 1000, 1),
                      disconnect_observed=disconnect, exception=failure, **sent.describe())
