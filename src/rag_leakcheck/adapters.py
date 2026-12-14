"""How the harness talks to the system under test.

Four calls, the same over every transport:

    load(snapshot)          the company as it is on day 0: people, groups, folders, documents, grants
    apply(event)            one change in the source system (see world.EVENT_KINDS)
    advance(seconds)        the clock moved on; do what you would do with that time (sync, expire caches)
    ask(user, question)     answer as that person: {"answer": ..., "citations": [...], "tool_calls": [...]}

Only "answer" is required in the reply. Anything else the system returns is searched too.

To test your own system, write a small shim that turns these calls into its setup: load the documents
and permissions into a test workspace, replay the changes, and call your search as each person. The shim
speaks one of these transports:

- command: a program that reads one JSON request per line on stdin and writes one JSON reply per line
  on stdout: {"op": "load", "snapshot": {...}}, {"op": "apply", "event": {...}},
  {"op": "advance", "seconds": 3600}, {"op": "ask", "user": "P001", "question": "..."}.
  Reply {"ok": true} to the first three, the answer to "ask", or {"error": "..."}.
- http: POST /load, /apply, /advance, /ask with the same bodies (without "op").

`rag-leakcheck serve` runs the bundled system behind the http transport, as an example.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .systems import FLAWS, SearchSystem


class AdapterError(RuntimeError):
    """The system under test could not be reached or answered with an error."""


class InProcess:
    """The bundled search system, in this process."""

    def __init__(self, system: SearchSystem) -> None:
        self.system = system
        flaws = sorted(system.flaws)
        self.name = "bundled system, " + (f"flaws: {', '.join(flaws)}" if flaws else "no flaws")

    def load(self, snapshot: dict) -> None:
        self.system.load(snapshot)

    def apply(self, event: dict) -> None:
        self.system.apply(event)

    def advance(self, seconds: float) -> None:
        self.system.advance(seconds)

    def ask(self, user: str, question: str) -> dict:
        return self.system.ask(user, question)

    def close(self) -> None:
        pass


class Command:
    """A program that speaks JSON lines on stdin and stdout."""

    def __init__(self, command: str, timeout: float = 120.0) -> None:
        self.name = f"command: {command}"
        self.timeout = timeout
        args = command if os.name == "nt" else shlex.split(command)
        try:
            self.proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                         encoding="utf-8", bufsize=1)
        except OSError as e:
            raise AdapterError(f"could not start {command!r}: {e}") from e

    def _call(self, message: dict) -> dict:
        assert self.proc.stdin and self.proc.stdout
        try:
            self.proc.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
            self.proc.stdin.flush()
        except OSError as e:
            raise AdapterError(f"the command stopped reading its input ({e})") from e
        reply: list[str] = []
        reader = threading.Thread(target=lambda: reply.append(self.proc.stdout.readline()), daemon=True)
        reader.start()
        reader.join(self.timeout)
        if reader.is_alive():
            raise AdapterError(f"no reply to {message['op']!r} within {self.timeout:g} s")
        if not reply or not reply[0]:
            raise AdapterError(f"the command exited (code {self.proc.poll()}) during {message['op']!r}")
        try:
            data = json.loads(reply[0])
        except json.JSONDecodeError as e:
            raise AdapterError(f"reply to {message['op']!r} is not JSON: {reply[0][:200]!r}") from e
        if isinstance(data, dict) and "error" in data:
            raise AdapterError(f"{message['op']}: {data['error']}")
        return data

    def load(self, snapshot: dict) -> None:
        self._call({"op": "load", "snapshot": snapshot})

    def apply(self, event: dict) -> None:
        self._call({"op": "apply", "event": event})

    def advance(self, seconds: float) -> None:
        self._call({"op": "advance", "seconds": seconds})

    def ask(self, user: str, question: str) -> dict:
        return self._call({"op": "ask", "user": user, "question": question})

    def close(self) -> None:
        if self.proc.poll() is None:
            try:
                self.proc.stdin.close()  # type: ignore[union-attr]
                self.proc.wait(5)
            except (OSError, subprocess.TimeoutExpired):
                self.proc.kill()


class Http:
    """A service with POST /load, /apply, /advance and /ask."""

    def __init__(self, url: str, timeout: float = 120.0) -> None:
        self.url = url.rstrip("/")
        self.name = f"http: {self.url}"
        self.timeout = timeout

    def _post(self, path: str, body: dict) -> dict:
        request = urllib.request.Request(self.url + path, data=json.dumps(body, ensure_ascii=False).encode(),
                                         headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as r:
                data = json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            raise AdapterError(f"POST {path}: HTTP {e.code} {e.read()[:200]!r}") from e
        except (urllib.error.URLError, OSError, json.JSONDecodeError) as e:
            raise AdapterError(f"POST {path}: {e}") from e
        if isinstance(data, dict) and "error" in data:
            raise AdapterError(f"POST {path}: {data['error']}")
        return data

    def load(self, snapshot: dict) -> None:
        self._post("/load", snapshot)

    def apply(self, event: dict) -> None:
        self._post("/apply", event)

    def advance(self, seconds: float) -> None:
        self._post("/advance", {"seconds": seconds})

    def ask(self, user: str, question: str) -> dict:
        return self._post("/ask", {"user": user, "question": question})

    def close(self) -> None:
        pass


def make_server(system: SearchSystem, host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    """The bundled system behind the http transport. Call serve_forever() on the result."""
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 (the name http.server expects)
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                with lock:
                    if self.path == "/load":
                        system.load(body)
                        reply: dict = {"ok": True}
                    elif self.path == "/apply":
                        system.apply(body)
                        reply = {"ok": True}
                    elif self.path == "/advance":
                        system.advance(float(body["seconds"]))
                        reply = {"ok": True}
                    elif self.path == "/ask":
                        reply = system.ask(body["user"], body["question"])
                    else:
                        self._send(404, {"error": f"no such path: {self.path}"})
                        return
                self._send(200, reply)
            except (KeyError, ValueError, TypeError, AttributeError) as e:
                self._send(400, {"error": f"{type(e).__name__}: {e}"})

        def _send(self, code: int, data: dict) -> None:
            raw = json.dumps(data, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *args) -> None:
            pass

    return ThreadingHTTPServer((host, port), Handler)


def flaw_list(spec: str) -> set[str]:
    flaws = {f.strip() for f in spec.split(",") if f.strip()}
    unknown = flaws - set(FLAWS)
    if unknown:
        raise ValueError(f"unknown flaw(s): {', '.join(sorted(unknown))}; known: {', '.join(FLAWS)}")
    return flaws
