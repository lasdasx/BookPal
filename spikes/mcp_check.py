"""Talk MCP (stdio JSON-RPC) to `relate serve --mcp stdio --read-only` and run a bookmark-gated query."""
import json, subprocess, sys

RELATE, DB = sys.argv[1], sys.argv[2]
proc = subprocess.Popen([RELATE, "serve", "--database", DB, "--mcp", "stdio", "--read-only"],
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
_id = 0
def call(method, params=None, notify=False):
    global _id
    msg = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if not notify:
        _id += 1; msg["id"] = _id
    proc.stdin.write(json.dumps(msg) + "\n"); proc.stdin.flush()
    if notify: return None
    while True:
        line = proc.stdout.readline()
        if not line: raise RuntimeError("server closed: " + proc.stderr.read()[:500])
        resp = json.loads(line)
        if resp.get("id") == _id: return resp

init = call("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                           "clientInfo": {"name": "bookpal-spike", "version": "0"}})
print("server:", init["result"]["serverInfo"])
call("notifications/initialized", notify=True)
tools = call("tools/list")["result"]["tools"]
for t in tools:
    print(f"tool {t['name']}: {t.get('description','')[:110]}")
    print("   args:", list(t.get("inputSchema", {}).get("properties", {}).keys()))

q = ("MATCH (:Character {id: 'stapleton'})-[r]-(o:Character) "
     "WHERE r.revealed_at <= $b AND (r.superseded_at IS NULL OR r.superseded_at > $b) "
     "RETURN coalesce(r.type, type(r)) AS rel, o.name AS other ORDER BY rel")
for b in (200, 400):
    res = call("tools/call", {"name": "read_cypher", "arguments": {"statement": q, "parameters": {"b": b}}})
    content = res.get("result", {}).get("content", [{}])[0].get("text", res)
    print(f"read_cypher b={b}:", str(content)[:300])
w = call("tools/call", {"name": "read_cypher", "arguments": {"statement": "CREATE (:Hack)"}})
print("write attempt:", str(w.get("result", w))[:200])
proc.stdin.close(); proc.wait(timeout=10)
