"""A thin MCP server over stdio for the Trade Operations tools. Python 3.9+, standard library only.

It offers every tool that GET /tools lists, checks each call against that tool's schema, and passes good calls on
to POST /tool. A bad call is refused here and never reaches the service. So is an affirmation over the limit without
a yes from the Operations Controller, and a second outcome for a confirmation: no client can get round these two.

Environment: TC_SERVICE_URL (required), TC_SERVICE_TOKEN (sent as X-TC-Token when set).
Only MCP messages go to standard output; everything else goes to standard error.
"""
import json
import os
import re
import sys
import urllib.request
from decimal import Decimal

PROTOCOL_VERSION = "2025-06-18"
MAY_BE_EMPTY = ("note", "summary")          # free text: must be present when required, but may be ""
CALL_TIMEOUT = 60
HUMAN_TIMEOUT = 900                         # ask_human waits for a person

PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS, INTERNAL_ERROR = -32700, -32600, -32601, -32602, -32603

# The service is on this machine: never go through a proxy set in the environment.
_http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_tools = None


def log(message):
    print(f"[server] {message}", file=sys.stderr, flush=True)


# ---------------------------------------------------------------- the service
def service_request(path, body=None, timeout=CALL_TIMEOUT):
    """GET when body is None, otherwise POST. Returns the parsed JSON answer."""
    url = os.environ.get("TC_SERVICE_URL", "").rstrip("/")
    if not url:
        raise RuntimeError("TC_SERVICE_URL is not set")
    headers = {"Content-Type": "application/json"}
    token = os.environ.get("TC_SERVICE_TOKEN")
    if token and body is not None:
        headers["X-TC-Token"] = token
    data = None if body is None else json.dumps(body).encode("utf-8")
    with _http.open(urllib.request.Request(url + path, data, headers), timeout=timeout) as response:
        return json.loads(response.read())


def tools():
    """{name: tool}, fetched from the service on first use. A failed fetch is not cached, so the next call retries."""
    global _tools
    if _tools is None:
        _tools = {t["name"]: t for t in service_request("/tools")["tools"]}
    return _tools


# ---------------------------------------------------------------- checking a call
def type_problem(value, schema):
    """What is wrong with the type of a value, or None. Covers the types the service's schemas use."""
    kind = schema.get("type")
    if kind == "string" and not isinstance(value, str):
        return "must be a string"
    if kind == "array":
        if not isinstance(value, list):
            return "must be a list"
        if any(type_problem(item, schema.get("items", {})) for item in value):
            return "has an item of the wrong type"
    return None


def schema_problem(arguments, schema):
    """Why these arguments do not fit a tool's schema, or None. The agent uses this check too."""
    if not isinstance(arguments, dict):
        return "arguments must be an object"
    properties = schema.get("properties", {})
    unknown = [k for k in arguments if k not in properties]
    if unknown:
        return f"unknown fields: {', '.join(unknown)}"
    for field in schema.get("required", []):
        if field not in arguments:
            return f"missing field: {field}"
        # An empty list is a real value (no evidence); only blank text counts as missing.
        value = arguments[field]
        if isinstance(value, str) and not value.strip() and field not in MAY_BE_EMPTY:
            return f"empty field: {field}"
    for field, value in arguments.items():
        problem = type_problem(value, properties[field])
        if problem:
            return f"{field} {problem}"
    return None


def find_problem(name, arguments):
    """Why this call must be refused, or None when it may be passed on."""
    if not isinstance(name, str) or name not in tools():
        return f"unknown tool: {name!r}"
    return schema_problem(arguments, tools()[name]["parameters"])


# ---------------------------------------------------------------- the two rules about outcomes
AFFIRM, BREAK, ASK = "affirm_confirmation", "raise_break", "ask_human"
_approved = set()           # confirmations the Operations Controller said yes to
_decided = set()            # confirmations that have their outcome


def rule_problem(name, arguments):
    """Why the policy forbids this well-formed call, or None."""
    if name not in (AFFIRM, BREAK):
        return None
    confirmation_id = arguments["confirmation_id"].strip()
    if confirmation_id in _decided:
        return f"{confirmation_id} already has its outcome"
    if name == AFFIRM:
        amounts = [arguments["net_amount_usd"], arguments["approval_limit_usd"]]
        if not all(re.fullmatch(r"[0-9]+(\.[0-9]+)?", a) for a in amounts):
            return "net_amount_usd and approval_limit_usd must be plain numbers, for example 5207000.00"
        if Decimal(amounts[0]) > Decimal(amounts[1]) and confirmation_id not in _approved:
            return f"{confirmation_id} is over the approval limit and the Operations Controller has not said yes to it"
    return None


def remember(name, arguments, result):
    """Keep what the two rules need to know, from what the service answered."""
    if not isinstance(result, dict):
        return
    if name == ASK:
        if result.get("approved") is True:
            _approved.add(arguments["confirmation_id"].strip())
        else:
            _approved.discard(arguments["confirmation_id"].strip())
    elif name in (AFFIRM, BREAK) and result.get("ok") is True:
        _decided.add(arguments["confirmation_id"].strip())


# ---------------------------------------------------------------- MCP methods
def text_result(text, is_error=False):
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def list_tools():
    return {"tools": [{"name": t["name"], "description": t.get("description", ""), "inputSchema": t["parameters"]}
                      for t in tools().values()]}


def call_tool(params):
    name, arguments = params.get("name"), params.get("arguments", {})
    try:
        problem = find_problem(name, arguments) or rule_problem(name, arguments)
        if problem:
            log(f"refused {name!r}: {problem}")
            return text_result(f"refused: {problem}", is_error=True)
        timeout = HUMAN_TIMEOUT if name == "ask_human" else CALL_TIMEOUT
        result = service_request("/tool", {"name": name, "arguments": arguments}, timeout)["result"]
        remember(name, arguments, result)
    except Exception as e:
        log(f"{name!r} failed: {type(e).__name__}: {e}")
        return text_result(f"the service could not be reached or gave a bad answer: {type(e).__name__}", is_error=True)
    failed = isinstance(result, dict) and "error" in result
    return text_result(json.dumps(result, ensure_ascii=False), is_error=failed)


def handle(message):
    """The answer to one message, or None when it needs none."""
    if not isinstance(message, dict) or not isinstance(message.get("method"), str):
        return error(None, INVALID_REQUEST, "not a JSON-RPC request")
    if "id" not in message:
        return None                                              # a notification
    request_id, method = message["id"], message["method"]
    params = message.get("params", {})
    if not isinstance(params, dict):
        return error(request_id, INVALID_PARAMS, "params must be an object")

    if method == "initialize":
        result = {"protocolVersion": PROTOCOL_VERSION, "capabilities": {"tools": {}},
                  "serverInfo": {"name": "trade-operations", "version": "1.0"}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = list_tools()
    elif method == "tools/call":
        result = call_tool(params)
    else:
        return error(request_id, METHOD_NOT_FOUND, f"unknown method: {method}")
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def error(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


# ---------------------------------------------------------------- stdio
def main():
    for line in sys.stdin.buffer:
        if not line.strip():
            continue
        message = None
        try:
            message = json.loads(line)
        except (ValueError, RecursionError):
            answer = error(None, PARSE_ERROR, "not valid JSON")
        else:
            try:
                answer = handle(message)
            except Exception as e:                               # one bad message never stops the server
                log(f"internal error: {type(e).__name__}: {e}")
                answer = error(message.get("id"), INTERNAL_ERROR, "internal error")
        if answer is not None:
            # json.dumps escapes line breaks and non-ASCII text, so one message is always one line.
            sys.stdout.buffer.write(json.dumps(answer).encode("ascii") + b"\n")
            sys.stdout.buffer.flush()


if __name__ == "__main__":
    try:
        main()
    except (BrokenPipeError, KeyboardInterrupt):
        pass
