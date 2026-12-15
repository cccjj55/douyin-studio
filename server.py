"""Douyin Studio — newline-delimited JSON-RPC over MCP stdio. No HTTP listener."""
import argparse
import json
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import douyin_adapter as app
import dy_media as media
import dy_open as dy

INFO = {"name": "douyin-studio", "version": "0.1.0"}
LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
MODERN = "2026-07-28"
VERSION_KEY = "io.modelcontextprotocol/protocolVersion"
CAPABILITIES = {"tools": {"listChanged": False}}


def obj(properties, required=()):
    return {"type": "object", "properties": properties, "additionalProperties": False,
            "required": list(required)}


def text(n, **params):
    return {"type": "string", "minLength": 1, "maxLength": n, **params}


def tool(name, description, schema, *, local_write=False, online=False):
    return {"name": name, "description": description, "inputSchema": schema,
            "annotations": {"readOnlyHint": not local_write, "destructiveHint": False,
                            "idempotentHint": not local_write, "openWorldHint": online}}


CHOICE = obj({"template": text(24, enum=list(media.TEMPLATES)),
              "look": text(24, enum=list(media.FILTERS)), "music": text(100),
              "title": text(1000)}, ("template", "look", "music", "title"))
TOOLS = [
    tool("studio_status", "Check local tools and the jobs directory without opening an account.", obj({})),
    tool("studio_catalog", "List local filters and templates. Optional query searches a configured Jianying index.",
         obj({"query": text(100)})),
    tool("studio_demo", "Render synthetic media and drafts with FFmpeg. No Douyin access.", obj({}),
         local_write=True),
    tool("studio_read", "Preview the official CLI request. Fetch only on explicit request and local opt-in.",
         obj({"what": text(12, enum=["videos", "favorites", "text"]), "id": text(20, pattern="^[0-9]+$"),
              "count": {"type": "integer", "minimum": 1, "maximum": 30},
              "fetch": {"type": "boolean", "default": False}}, ["what"]), online=True),
    tool("studio_reply", "Get drafting instructions for an incoming message, or save a proposed reply locally.",
         obj({"text": text(8000), "facts": text(8000), "reply": text(500)}, ["text"]), local_write=True),
    tool("studio_edit", "Get the brief and choices for a job, or render its MP4 with a validated choice.",
         obj({"job": text(100), "choice": CHOICE}, ["job"]), local_write=True),
    tool("studio_review", "Preview a local draft by draft_id. Cannot send or publish.",
         obj({"draft": text(100)}, ["draft"])),
]
SCHEMAS = {x["name"]: x["inputSchema"] for x in TOOLS}


def validate(value, schema):
    kind = schema["type"]
    typ = {"object": dict, "string": str, "integer": int, "boolean": bool}[kind]
    dy.require(type(value) is typ, "Invalid argument type")
    if kind == "object":
        fields = schema["properties"]
        dy.require(set(schema["required"]) <= value.keys() <= fields.keys(), "Missing or unknown arguments")
        for key, item in value.items():
            validate(item, fields[key])
    elif kind == "string":
        dy.string(value, schema["maxLength"])
        if "enum" in schema:
            dy.require(value in schema["enum"], "Unknown option")
        if "pattern" in schema:
            dy.require(re.fullmatch(schema["pattern"], value), "Invalid identifier")
    elif kind == "integer":
        dy.require(schema["minimum"] <= value <= schema["maximum"], "Number out of range")


def local_file(root: Path, key: str, filename: str):
    dy.require(re.fullmatch(r"[\w-]{1,100}", key), "Provide a name, not a file path")
    path = root / key / filename
    dy.require(path.resolve() == path and path.is_file(), "Unknown job or draft")
    return path


def invoke(name, args):
    dy.require(name in SCHEMAS, "Unknown tool")
    validate(args, SCHEMAS[name])
    if name == "studio_status":
        report = app.doctor()
        return {"server": INFO, "jobs": str(dy.ROOT / "jobs"), "cli": report.get("version"),
                "ffmpeg": report["ffmpeg"] != "未发现", "jianying_index": bool(os.getenv("JY_SKILL_ROOT")),
                "fetch_enabled": os.getenv("DY_STUDIO_ALLOW_FETCH") == "1", "can_submit": False}
    if name == "studio_catalog":
        return app.catalog(args.get("query"))
    if name == "studio_demo":
        return app.demo()
    if name == "studio_read":
        fetch = args.get("fetch", False)
        dy.require(not fetch or os.getenv("DY_STUDIO_ALLOW_FETCH") == "1",
                   "Account access disabled. Set DY_STUDIO_ALLOW_FETCH=1 only for trusted hosts.")
        return app.read_cli(SimpleNamespace(what=args["what"], count=args.get("count", 5),
                                           id=args.get("id"), fetch=fetch))
    if name == "studio_reply":
        if "reply" not in args:
            return {"prompt": app.reply_prompt(args["text"], args.get("facts", "")), "submitted": False}
        return app.finish(app.folder("reply"), {"kind": "reply", "account": "manual",
                                                "text": args["reply"], "event_key": None})
    if name == "studio_edit":
        job = local_file(dy.ROOT / "jobs", args["job"], "job.json")
        result = app.video(SimpleNamespace(job=job, choice=args.get("choice"), llm=False))
    elif name == "studio_review":
        path = local_file(dy.OUT, args["draft"], "review.json")
        plan = app.load(path)
        dy.require(not plan.get("event_key"), "Review signed messages in the separate operator CLI")
        result = dy.review(plan, path.parent)
    result.pop("confirmation", None)
    result.pop("account", None)
    return result


def run_tool(name, args):
    try:
        return {"ok": True, "data": invoke(name, args)}
    except (ValueError, FileNotFoundError) as error:
        reason = str(error) if isinstance(error, ValueError) else "Missing local file or executable"
        return {"ok": False, "error": reason}
    except Exception as error:
        # Keep one bad job from breaking the other clients. No stack trace or env on stdout.
        return {"ok": False, "error": type(error).__name__}


def rpc(msg):
    def error(code, reason, data=None):
        detail = {"code": code, "message": reason}
        if data is not None:
            detail["data"] = data
        return {"jsonrpc": "2.0", "id": request_id, "error": detail}

    request_id = msg.get("id") if isinstance(msg, dict) else None
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return error(-32600, "Invalid request")
    if "id" not in msg:
        return None
    method, params = msg["method"], msg.get("params", {})
    if not isinstance(params, dict) or not isinstance(params.get("_meta", {}), dict):
        return error(-32602, "Invalid params")
    requested = params.get("_meta", {}).get(VERSION_KEY)
    modern = method == "server/discover" or requested == MODERN
    if requested is not None and requested not in (MODERN, *LEGACY):
        return error(-32022, "Unsupported protocol version",
                     {"supported": [MODERN, *LEGACY], "requested": requested})
    if method == "initialize":
        version = params.get("protocolVersion")
        result = {"protocolVersion": version if version in LEGACY else LEGACY[0],
                  "serverInfo": INFO, "capabilities": CAPABILITIES}
    elif method == "server/discover":
        result = {"supportedVersions": [MODERN, *LEGACY], "capabilities": CAPABILITIES}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        name = params.get("name")
        if not isinstance(name, str) or name not in SCHEMAS:
            return error(-32602, "Unknown tool")
        output = run_tool(name, params.get("arguments", {}))
        result = {"content": [{"type": "text", "text": dy.encode(output).decode()}],
                  "isError": not output["ok"]}
    else:
        return error(-32601, "Method not found")
    if modern:
        result.update(resultType="complete", _meta={"io.modelcontextprotocol/serverInfo": INFO})
        if method in ("tools/list", "server/discover"):
            result.update(ttlMs=0, cacheScope="private")
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def main():
    parser = argparse.ArgumentParser(description="Douyin Studio MCP stdio server")
    parser.add_argument("--invoke", choices=list(SCHEMAS), help="Run one tool with JSON from stdin")
    args = parser.parse_args()
    if args.invoke:
        try:
            result = run_tool(args.invoke, json.load(sys.stdin.buffer))
        except ValueError:
            result = {"ok": False, "error": "Invalid JSON"}
        sys.stdout.buffer.write(dy.encode(result) + b"\n")
        return 0 if result["ok"] else 1
    for line in sys.stdin.buffer:
        try:
            response = rpc(json.loads(line))
            if response is None:
                continue
            data = dy.encode(response)
        except (ValueError, RecursionError):
            data = dy.encode({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
        sys.stdout.buffer.write(data + b"\n")
        sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
