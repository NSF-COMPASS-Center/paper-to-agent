"""A burst of 429s must be waited out, for direct calls and for the Agents SDK reviewer."""
import asyncio
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agents import Agent, Runner, set_tracing_disabled          # noqa: E402
from paperskill.config import Config                            # noqa: E402
from paperskill.coordinator import make_client                  # noqa: E402

OK = {"id": "r1", "object": "response", "created_at": 0, "status": "completed", "model": "m",
      "output": [{"id": "m1", "type": "message", "role": "assistant", "status": "completed",
                  "content": [{"type": "output_text", "text": "ok", "annotations": []}]}],
      "parallel_tool_calls": True, "tool_choice": "auto", "tools": [],
      "usage": {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2,
                "input_tokens_details": {"cached_tokens": 0},
                "output_tokens_details": {"reasoning_tokens": 0}}}


@pytest.fixture
def server(monkeypatch):
    """Answers 429 to the first five requests, then succeeds."""
    seen = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            seen.append(self.path)
            limited = len(seen) <= 5
            body = json.dumps({"error": {"message": "token rate limit"}} if limited else OK).encode()
            self.send_response(429 if limited else 200)
            if limited:
                self.send_header("retry-after-ms", "5")
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("OPENAI_BASE_URL", f"http://127.0.0.1:{srv.server_port}/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    set_tracing_disabled(True)
    yield seen
    srv.shutdown()
    srv.server_close()


def test_direct_call_waits_out_rate_limit(server):
    r = asyncio.run(make_client(Config()).responses.create(model="m", input="x"))
    assert r.output_text == "ok" and len(server) == 6


def test_agent_run_waits_out_rate_limit(server):
    async def go():
        make_client(Config())
        return await Runner.run(Agent(name="a", model="m"), "x")
    assert asyncio.run(go()).final_output == "ok" and len(server) == 6
