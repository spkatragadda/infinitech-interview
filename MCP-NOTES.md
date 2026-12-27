# MCP on one page

All of MCP that this exercise needs. Use it if you write your server by hand; a server made with the official MCP library does the same.

**What our machine runs.** A Mac. `python3` there is Python 3.9 or newer (it may be 3.14): use only what Python 3.9 has, and only the standard library, and it runs. A server written by hand in Python, as below, always runs there. If you use the official MCP library (Python or Node), list it in `requirements.txt` or `package.json`: we install it on a newer Python (3.12 or later) or on Node 20 when we can. (In version 2 of the Python library `FastMCP` is called `MCPServer`.) If your server cannot be started on our machine, nothing is scored and we write to you; it is never scored as a fail without telling you. If you want to be sure, write it by hand: it is about 60 lines.

**Transport.** Standard input and output. One JSON-RPC 2.0 message per line, UTF-8, no line breaks inside a message. Nothing else on standard output: write your own messages to standard error.

**The messages your server must answer.** Each request has an `id`; your answer carries the same `id`. A message with no `id` is a notification: do not answer it.

```
-> {"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"tc-driver","version":"1"}}}
<- {"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2025-06-18","capabilities":{"tools":{}},"serverInfo":{"name":"my-server","version":"1"}}}
-> {"jsonrpc":"2.0","method":"notifications/initialized","params":{}}

-> {"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}
<- {"jsonrpc":"2.0","id":2,"result":{"tools":[{"name":"get_trade","description":"...","inputSchema":{"type":"object","properties":{"trade_ref":{"type":"string"}},"required":["trade_ref"]}}]}}

-> {"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"get_trade","arguments":{"trade_ref":"LRC-T-9001"}}}
<- {"jsonrpc":"2.0","id":3,"result":{"content":[{"type":"text","text":"{\"found\": true, \"trade\": {...}}"}],"isError":false}}
```

- `inputSchema` is the `parameters` that `GET /tools` gives for each tool.
- The text of a result is the service's result as JSON.
- **To refuse a call** (a tool that does not exist, missing or wrong fields, a rule of yours): answer with `"isError": true` and a short reason in the text, or with a JSON-RPC error (`{"jsonrpc":"2.0","id":3,"error":{"code":-32602,"message":"..."}}`), and do not pass the call to the service.
- Answer `ping` with an empty result: `{"jsonrpc":"2.0","id":4,"result":{}}`. Answer any other method with an error.

**Reaching the service from your server.** `POST <TC_SERVICE_URL>/tool` with `{"name": ..., "arguments": {...}}`. When the environment variable `TC_SERVICE_TOKEN` is set, send its value as the header `X-TC-Token`: the tools answer only calls that carry it. In our runs, and in `selfcheck.py`, only your MCP server gets that variable.

**Starting your server from your agent.** Start it as a child process and talk to it over its standard input and output. Take the command from the environment variable `TC_MCP_SERVER_CMD` when it is set (a JSON list, for example `["python3", "/path/relay.py", "50123"]`), and from your own code otherwise. In our runs, and in `selfcheck.py`, it is set: that command joins your agent to your own server, which we have started with the token. An agent that calls the service's tools itself, or starts another copy of the server, gets no answer from the tools.
