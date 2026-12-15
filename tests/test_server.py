import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import dy_media
import dy_open as dy
import server

PROJECT = Path(__file__).resolve().parents[1]


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.multiple(dy, ROOT=self.root, OUT=self.root / "out"))
        self.enterContext(patch.dict(os.environ, {"DY_STUDIO_ALLOW_FETCH": "0"}))

    def test_no_write_api_and_unknown_fields_rejected(self):
        self.assertEqual(set(server.SCHEMAS), {
            "studio_status", "studio_catalog", "studio_demo", "studio_read", "studio_reply",
            "studio_edit", "studio_review"})
        for name, args in [
            ("studio_publish", {}), ("studio_read", {"what": "videos", "fetch": True}),
            ("studio_read", {"what": "text", "id": "--help"}),
            ("studio_read", {"what": "videos", "count": True}),
            ("studio_review", {"draft": "draft", "confirm": "send"}),
            ("studio_edit", {"job": "../private"}), ("studio_review", {"draft": "a/b"}),
            ("studio_reply", {"text": "消息", "event_key": "guest"}),
        ]:
            with self.subTest(name=name, args=args), patch.object(dy, "post") as post:
                self.assertFalse(server.run_tool(name, args)["ok"])
                post.assert_not_called()

    def test_signed_reply_draft_unavailable_to_host(self):
        folder = dy.OUT / "reply-signed"
        folder.mkdir(parents=True)
        (folder / "review.json").write_text('{"kind":"reply","event_key":"private"}')
        with patch.object(dy, "read_message") as read:
            result = server.run_tool("studio_review", {"draft": "reply-signed"})
            self.assertFalse(result["ok"])
            read.assert_not_called()

    def test_reply_and_review(self):
        args = {"text": "几点？", "facts": "晚上八点"}
        self.assertEqual(server.invoke("studio_reply", args)["prompt"]["facts"], args["facts"])
        reply = server.invoke("studio_reply", dict(args, reply="晚上八点。"))
        result = server.invoke("studio_review", {"draft": reply["draft_id"]})
        self.assertEqual(result["reply"], "晚上八点。")
        self.assertFalse(result["submitted"])
        self.assertNotIn("confirmation", result)

    def test_sample_job_edit_and_review(self):
        try:
            dy_media.get_ffmpeg()
        except ValueError as exc:
            self.skipTest(str(exc))
        demo = server.invoke("studio_demo", {})
        args = {"job": demo["job"]}
        self.assertIn("light", server.invoke("studio_edit", args)["prompt"]["music"])
        args["choice"] = {"template": "magazine", "look": "mono", "music": "none", "title": "示例"}
        output = server.invoke("studio_edit", args)
        self.assertTrue(Path(output["file"]).stat().st_size > 0)
        result = server.invoke("studio_review", {"draft": output["draft_id"]})
        self.assertNotEqual(result["sha256"], demo["video"]["sha256"])
        self.assertNotIn("confirmation", result)
        self.assertFalse(result["submitted"])
        self.assertEqual(result["body"]["text"], "示例")

    def test_stdio_legacy_modern_and_missing_tool(self):
        calls = [
            ("initialize", {"protocolVersion": "2025-06-18"}),
            ("tools/list", {}),
            ("tools/call", {"name": "studio_catalog", "arguments": {}}),
            ("tools/call", {"name": "publish", "arguments": {}}),
            ("server/discover", {"_meta": {server.VERSION_KEY: server.MODERN}}),
            ("tools/list", {"_meta": {server.VERSION_KEY: server.MODERN}}),
            ("tools/list", {"_meta": {server.VERSION_KEY: "unknown"}}),
        ]
        requests = [dict(jsonrpc="2.0", id=i, method=m, params=p) for i, (m, p) in enumerate(calls)]
        requests.insert(1, dict(jsonrpc="2.0", method="notifications/initialized"))
        lines = b"\n".join(dy.encode(x) for x in requests) + b"\n"
        result = subprocess.run([sys.executable, "-B", str(PROJECT / "server.py")], input=lines,
                                cwd=self.root, capture_output=True, timeout=25, check=True)
        responses = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual([r["id"] for r in responses], list(range(len(calls))))
        self.assertEqual(responses[0]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(len(responses[1]["result"]["tools"]), 7)
        self.assertFalse(responses[2]["result"]["isError"])
        self.assertEqual(responses[3]["error"]["code"], -32602)
        self.assertIn(server.MODERN, responses[4]["result"]["supportedVersions"])
        self.assertEqual(responses[5]["result"]["cacheScope"], "private")
        self.assertEqual(responses[6]["error"]["code"], -32022)
