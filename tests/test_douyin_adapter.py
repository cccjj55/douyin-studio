import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import douyin_adapter as app
import dy_open as dy


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(dy, OUT=self.root / "out", INBOX=self.root / "inbox",
                                         LEDGER=self.root / "ledger"))
        self.enterContext(patch.dict(os.environ, {
            "DY_OPEN_ID": "self", "DY_CLIENT_SECRET": "not-real", "DY_CLIENT_KEY": "demo",
            "DY_IM_MODE": "approved-leads", "DY_IM_TOKEN": "fake-im", "DY_VIDEO_TOKEN": "fake-video",
            "DY_LLM_MODEL": "test", "DY_LLM_PORT": "11434",
        }))
        self.event = {"event": "im_receive_msg", "client_key": "demo", "from_user_id": "guest",
                      "to_user_id": "self", "content": {"message_type": "text", "text": "几点？",
                      "conversation_type": 1, "server_message_id": "s1", "conversation_short_id": "c1",
                      "create_time": int(time.time() * 1000)}}
        self.transport = self.enterContext(patch.object(dy, "post", side_effect=AssertionError("network")))

    def file(self, name, obj):
        path = self.root / name
        app.save(path, obj)
        return str(path)

    def callback(self, obj, invalid=False):
        raw = dy.encode(obj)
        signature = "bad" if invalid else hashlib.sha1(b"not-real" + raw).hexdigest()
        response = []
        body = dy.webhook({"wsgi.input": io.BytesIO(raw), "CONTENT_LENGTH": str(len(raw)),
                           "HTTP_X_DOUYIN_SIGNATURE": signature, "PATH_INFO": "/douyin/webhook",
                           "REQUEST_METHOD": "POST"}, lambda status, _: response.append(status))
        return response[0], b"".join(body)

    def test_subscription_and_echoes(self):
        check = {"event": "verify_webhook", "client_key": "demo", "content": {"challenge": 21}}
        self.assertEqual(self.callback(check), ("200 OK", b'{"challenge": 21}'))
        self.assertEqual(self.callback(self.event, invalid=True)[0], "400 Bad Request")
        self.assertEqual(self.callback(dict(self.event, to_user_id="another"))[0], "400 Bad Request")
        for event in ("im_send_msg", "im_enter_direct_msg"):
            self.callback(dict(self.event, event=event))
        for args in ({"message_type": "image"}, {"conversation_type": 2}):
            self.callback(dict(self.event, content=dict(self.event["content"], **args)))
        self.assertEqual(app.run(["inbox"])["events"], [])

    def test_verified_reply_bound_to_one_sender_once(self):
        self.callback(self.event)
        self.callback(dict(self.event, content=json.dumps(self.event["content"])))
        key, = app.run(["inbox"])["events"]
        json_path = self.file("selection.json", {"action": "reply", "text": "晚八点"})
        review = app.run(["reply", "--event", key, "--choice", json_path])
        self.assertFalse(review["submitted"])
        self.assertEqual(review["body"]["to_user_id"], "guest")
        self.assertEqual(review["body"]["conversation_id"], "c1")
        self.assertEqual(review["body"]["msg_id"], "s1")
        self.transport.assert_not_called()
        args = ["review", review["draft"], "--confirm", review["confirmation"]]
        self.transport.side_effect = [{"data": {"error_code": 0, "server_msg_id": "x"}}]
        self.assertEqual(app.run(args)["message_id"], "x")
        self.assertEqual(self.transport.call_args.args[0], "https://open.douyin.com/im/send/msg/?open_id=self")
        with self.assertRaises(ValueError):
            app.run(args)
        self.transport.assert_called_once()

    def test_expired_event_blocked(self):
        self.event["content"]["create_time"] -= 86400001
        self.callback(self.event)
        key, = app.run(["inbox"])["events"]
        draft = app.run(["reply", "--event", key, "--choice",
                         self.file("draft.json", {"action": "reply", "text": "test"})])
        self.assertIsNone(draft["confirmation"])
        with self.assertRaises(ValueError):
            app.run(["review", draft["draft"], "--confirm", "unused"])

    def test_local_model_sees_no_ids_and_cannot_send(self):
        self.transport.side_effect = [{"choices": [{"message": {"content": json.dumps(x)}}]}
                                     for x in ({"action": "reply", "text": "晚八点"},
                                               {"action": "human", "text": "资料不足"},
                                               {"action": "reply", "to_user_id": "other", "text": "x"})]
        args = ["reply", "--input", self.file("event.json", self.event), "--llm"]
        result = app.run(args)
        self.assertEqual(result["reply"], "晚八点")
        self.assertFalse(result["submitted"])
        with self.assertRaises(ValueError):
            app.run(["review", result["draft"], "--confirm", "test"])
        url, body, headers = self.transport.call_args.args
        self.assertEqual(url, "http://127.0.0.1:11434/v1/chat/completions")
        self.assertNotIn("guest", body.decode())
        self.assertNotIn("access-token", headers)
        self.assertEqual(app.run(args)["status"], "human")
        with self.assertRaises(ValueError):
            app.run(args)

    def test_dry_read_by_default(self):
        with patch.object(app, "cli", return_value='{"ok":true}') as cli:
            app.run(["read", "videos"])
            cli.assert_called_once_with("video", "list", "--count", "5", "--dry-run")
            with self.assertRaises(ValueError):
                app.run(["read", "favorites", "--count", "31"])
            app.run(["read", "text", "--id", "777", "--fetch"])
            cli.assert_called_with("video", "text", "--video-id", "777")

    def video_job(self):
        (self.root / "sample.mp4").write_bytes(b"source")
        track = {"authorized": True, "description": "示例音乐", "music_id": "9007199254740997",
                 "music_begin_time": 200, "music_end_time": 2300, "music_volume": 15}
        job = {"account": "self", "brief": "test", "source": "sample.mp4", "ai": False,
               "music": {"native": track, "not-cleared": dict(track, authorized=False)}}
        choice = {"music": "native", "look": "warm", "template": "fit", "title": "A"}
        return job, choice

    def render_draft(self, ai=False):
        job, choice = self.video_job()
        job["ai"] = ai
        with patch.object(app.media, "render", side_effect=lambda src, target, *a: target.write_bytes(b"mp4")):
            return app.run(["video", self.file("job.json", job), "--choice", self.file("choice.json", choice)])

    def test_video_api_preview_confirm_and_response(self):
        review = self.render_draft()
        self.assertEqual(review["body"]["private_status"], 1)
        self.assertEqual(review["body"]["music_id"], 9007199254740997)
        args = ["review", review["draft"], "--confirm"]
        with self.assertRaises(ValueError):
            app.run(args + ["wrong"])
        self.transport.assert_not_called()
        self.transport.side_effect = [{"data": {"error_code": "0", "video": {"video_id": "encrypted"}}},
                                     {"data": {"error_code": 0, "item_id": "ok"}}]
        self.assertEqual(app.run(args + [review["confirmation"]])["item_id"], "ok")
        upload, create = self.transport.call_args_list
        self.assertIn("upload_video/", upload.args[0])
        self.assertIn(b'name="video"', upload.args[1])
        self.assertIn("create_video/", create.args[0])
        self.assertEqual(json.loads(create.args[1])["video_id"], "encrypted")

    def test_unconfirmed_ai_or_altered_file_cannot_submit(self):
        review = self.render_draft(ai=True)
        self.assertIsNone(review["confirmation"])
        with self.assertRaises(ValueError):
            app.run(["review", review["draft"], "--confirm", "test"])
        Path(review["file"]).write_bytes(b"replacement")
        with self.assertRaises(ValueError):
            app.run(["review", review["draft"]])

    def test_failed_upload_not_replayed(self):
        draft = self.render_draft()
        self.transport.side_effect = [{"data": {"error_code": 0}, "extra": {"error_code": 3}}]
        for _ in range(2):
            with self.assertRaises(ValueError):
                app.run(["review", draft["draft"], "--confirm", draft["confirmation"]])
        self.transport.assert_called_once()

    def test_model_cannot_supply_paths_or_permissions(self):
        job, choice = self.video_job()
        path = self.file("job.json", job)
        self.assertNotIn("not-cleared", app.run(["video", path])["prompt"]["music"])
        for index, fields in enumerate([{"music": "not-cleared"}, {"look": "exec"}, {"music": "../x"},
                                        {"account": "third-party"}, {"visibility": 0}]):
            with self.assertRaises(ValueError):
                app.run(["video", path, "--choice", self.file(f"{index}.json", dict(choice, **fields))])

    def test_video_model_sees_descriptions_without_paths_or_platform_ids(self):
        job, choice = self.video_job()
        self.transport.side_effect = [{"choices": [{"message": {"content": json.dumps(choice)}}]}]
        with patch.object(app.media, "render", side_effect=lambda src, target, *a: target.write_bytes(b"mp4")):
            result = app.run(["video", self.file("job.json", job), "--llm"])
        self.assertFalse(result["submitted"])
        self.transport.assert_called_once()
        body = self.transport.call_args.args[1].decode()
        self.assertNotIn("sample.mp4", body)
        self.assertNotIn("9007199254740997", body)
        self.assertIn("示例音乐", body)

    def test_manual_and_avatar_inputs_are_preview_only(self):
        for index, obj in enumerate([{"text": "开播吗"}, {"message": {"role": 2, "content": {"content": "开播吗"}}}]):
            prompt = app.run(["reply", "--input", self.file(f"input{index}.json", obj)])
            self.assertEqual(prompt["prompt"]["incoming"], "开播吗")
            self.assertFalse(prompt["submitted"])
        self.transport.assert_not_called()
