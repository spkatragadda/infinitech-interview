"""How the agent reaches the outside: the tools through our MCP server, the model through the service."""
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
MCP_TIMEOUT = 90
HUMAN_TIMEOUT = 900         # ask_human waits for a person
MODEL_TIMEOUT = float(os.environ.get("TC_MODEL_TIMEOUT", "120")) + 30     # the service stops a slow model first
RETRY_WAITS = (2, 4, 8, 16, 32, 60, 60)     # seconds before each retry of a busy model: about 3 minutes, as rate limits are per minute


# ---------------------------------------------------------------- the MCP server
class McpError(Exception):
    """The MCP server is gone or does not answer."""


class McpClient:
    def __init__(self):
        command = os.environ.get("TC_MCP_SERVER_CMD")
        command = json.loads(command) if command else [sys.executable, os.path.join(HERE, "server.py")]
        self._process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self._answers, self._id = queue.Queue(), 0
        threading.Thread(target=self._read, daemon=True).start()
        self._request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                     "clientInfo": {"name": "break-investigator", "version": "1.0"}})
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})

    def _read(self):
        for line in self._process.stdout:
            try:
                self._answers.put(json.loads(line))
            except ValueError:
                pass
        self._answers.put(None)                                  # the server closed its output

    def _send(self, message):
        try:
            self._process.stdin.write(json.dumps(message).encode("ascii") + b"\n")
            self._process.stdin.flush()
        except OSError as e:
            raise McpError(f"the MCP server is gone: {e}")

    def _request(self, method, params, timeout=MCP_TIMEOUT):
        self._id += 1
        self._send({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params})
        deadline = time.monotonic() + timeout
        while True:
            try:
                answer = self._answers.get(timeout=max(0.0, deadline - time.monotonic()))
            except queue.Empty:
                raise McpError(f"no answer to {method}")
            if answer is None:
                raise McpError("the MCP server stopped")
            if isinstance(answer, dict) and answer.get("id") == self._id:
                return answer

    def tools(self):
        """{name: tool} in the form the model call takes."""
        listed = self._request("tools/list", {})["result"]["tools"]
        return {t["name"]: {"name": t["name"], "description": t.get("description", ""), "parameters": t["inputSchema"]}
                for t in listed}

    def call(self, name, arguments):
        """The tool's result as a dict. A refused or failed call is {"error": ...}."""
        answer = self._request("tools/call", {"name": name, "arguments": arguments},
                               HUMAN_TIMEOUT if name == "ask_human" else MCP_TIMEOUT)
        if "error" in answer:
            return {"error": str(answer["error"].get("message", "refused"))}
        text = "".join(c.get("text", "") for c in answer["result"].get("content", []))
        try:
            result = json.loads(text)
        except ValueError:
            result = None
        if answer["result"].get("isError") and not (isinstance(result, dict) and "error" in result):
            return {"error": text or "refused"}
        return result if isinstance(result, dict) else {"error": "the result is not an object"}

    def close(self):
        try:
            self._process.stdin.close()
            self._process.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            self._process.kill()


# ---------------------------------------------------------------- the model
_http = urllib.request.build_opener(urllib.request.ProxyHandler({}))     # the service is on this machine


def call_model(confirmation_id, messages, tools, kind="investigate"):
    """The service's answer, or {"error": ...}: this never raises."""
    body = {"task": {"kind": kind, "confirmation_id": confirmation_id}, "messages": messages, "tools": tools}
    try:
        request = urllib.request.Request(os.environ["TC_SERVICE_URL"].rstrip("/") + "/model", json.dumps(body).encode(),
                                         {"Content-Type": "application/json"})
        with _http.open(request, timeout=MODEL_TIMEOUT) as response:
            reply = json.loads(response.read())
        return reply if isinstance(reply, dict) else {"error": "the reply is not an object"}
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}


def retry_waits(error):
    """How long to wait before each retry of a failed model call. Empty: a retry cannot help."""
    status = re.search(r"HTTP Error (\d{3})", str(error))
    if status:
        code = int(status.group(1))
        return RETRY_WAITS if code == 429 or code >= 500 else ()    # any other 4xx fails the same way every time
    return RETRY_WAITS[:1]                                          # a time-out or an odd answer: one more try, as each can take minutes


def with_retries(ask, trace, sleep=time.sleep):
    """ask() until the model answers, waiting longer each time. -> (the reply, or the last error; how many calls failed)"""
    failed = 0
    while True:
        reply = ask()
        if not reply.get("error"):
            return reply, failed
        trace(f"model error: {reply['error']}")
        waits = retry_waits(reply["error"])
        if failed >= len(waits):
            return reply, failed + 1
        trace(f"trying again in {waits[failed]} seconds")
        sleep(waits[failed])
        failed += 1


def clean_calls(reply):
    """The reply's tool calls as [{"name": str, "arguments": anything}], whatever the model wrote."""
    calls = reply.get("tool_calls")
    return [{"name": str(c.get("name")), "arguments": c.get("arguments")}
            for c in (calls if isinstance(calls, list) else []) if isinstance(c, dict)]


def clean_arguments(arguments):
    """Small models write numbers for text and null for a field they leave out. The meaning is clear, so accept it."""
    if not isinstance(arguments, dict):
        return arguments
    return {k: str(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v
            for k, v in arguments.items() if v not in (None, "")}
