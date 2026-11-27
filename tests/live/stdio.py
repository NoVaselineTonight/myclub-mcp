"""Talk to the real server process over stdio, the way Claude does."""

from __future__ import annotations

import json
import subprocess
import sys
import threading


class StdioServer:
    def __init__(self, timeout: float = 120.0):
        self.timeout = timeout
        self.process = subprocess.Popen(
            [sys.executable, "-m", "myclub_mcp", "serve"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8",
        )
        self._next_id = 0
        self.request("initialize", {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "live-test", "version": "0"},
        })
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _send(self, message: dict) -> None:
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def request(self, method: str, params: dict | None = None) -> dict:
        self._next_id += 1
        wanted = self._next_id
        message = {"jsonrpc": "2.0", "id": wanted, "method": method}
        if params is not None:
            message["params"] = params
        self._send(message)

        killer = threading.Timer(self.timeout, self.process.kill)
        killer.start()
        try:
            while True:
                line = self.process.stdout.readline()
                if not line:
                    raise RuntimeError(f"server stopped before answering {method}")
                reply = json.loads(line)
                if reply.get("id") == wanted:
                    return reply
        finally:
            killer.cancel()

    def call(self, name: str, **arguments) -> dict:
        """Call a tool. Returns {"is_error": bool, "text": str, "data": parsed JSON or None}."""
        result = self.request("tools/call", {"name": name, "arguments": arguments})["result"]
        text = result["content"][0]["text"] if result.get("content") else ""
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        return {"is_error": bool(result.get("isError")), "text": text, "data": data}

    def close(self) -> None:
        try:
            self.process.stdin.close()
            self.process.wait(timeout=10)
        except Exception:
            self.process.kill()

    def __enter__(self) -> "StdioServer":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
