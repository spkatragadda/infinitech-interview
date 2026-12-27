"""A small Python client for the Trade Operations service (optional: any language can POST the same JSON).

Standard library only. It reads the service address from TC_SERVICE_URL. See FORMATS.md.

    import tc_tools
    tc_tools.tool("get_trade", trade_ref="LRC-T-5501")          -> the tool's result
    tc_tools.call_model(task, messages, tools)                    -> {"content": "...", "tool_calls": [...]}
    tc_tools.tool_list()                                          -> every tool with its parameters

Your MCP server calls tool(). Your agent calls its tools through your MCP server, and the model through call_model().
"""
import json, os, urllib.request


def _url():
    url = os.environ.get("TC_SERVICE_URL", "").rstrip("/")
    if not url:
        raise RuntimeError("TC_SERVICE_URL is not set. Start service/tc_service.py and export the address it prints.")
    return url


def _post(path, body):
    headers = {"Content-Type": "application/json"}
    if os.environ.get("TC_SERVICE_TOKEN"):                 # only your MCP server gets this, in our runs
        headers["X-TC-Token"] = os.environ["TC_SERVICE_TOKEN"]
    req = urllib.request.Request(_url() + path, json.dumps(body).encode(), headers)
    return json.loads(urllib.request.urlopen(req, timeout=900).read())


def tool(name, **arguments):
    """Call one tool of the service. Returns its result (a dict). A refused call returns {"error": ...}."""
    return _post("/tool", {"name": name, "arguments": arguments})["result"]


def call_model(task, messages, tools=None):
    """One model call. task says what the call is for: see FORMATS.md.
    Returns {"content": str, "tool_calls": [{"name": str, "arguments": dict}]}. A model can answer badly:
    arguments may be missing, of the wrong kind or not an object at all, and the tool may not exist."""
    return _post("/model", {"task": task, "messages": messages, "tools": tools or []})


def tool_list():
    """Every tool of the service: [{"name", "description", "parameters": JSON schema}]."""
    return json.loads(urllib.request.urlopen(_url() + "/tools", timeout=60).read())["tools"]
