"""Narrow Douyin API transport. No credentials or HTTP calls at import time."""
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import time
import urllib.parse
import urllib.request
from wsgiref.simple_server import make_server

ROOT = Path(os.getenv("DY_STUDIO_HOME") or Path.home() / ".douyin-studio").expanduser().resolve()
INBOX = ROOT / "private" / "douyin" / "inbox"
OUT = ROOT / "out" / "douyin"
LEDGER = ROOT / "private" / "douyin" / "operations"
VIDEO = "/api/douyin/v1/video/"
IM = "/im/send/msg/"


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def env(key):
    value = os.getenv(key, "").strip()
    require(value, f"缺少环境变量 {key}")
    return value


def encode(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def string(value, limit=1024):
    require(isinstance(value, str) and 0 < len(value.strip()) <= limit and
            all(c in "\n\t" or ord(c) >= 32 for c in value), "文本为空、过长或格式无效")
    return value.strip()


def field(obj, name):
    value = obj.get(name)
    if isinstance(value, str):
        value = json.loads(value)
    require(isinstance(value, dict), f"无效对象 {name}")
    return value


def incoming(obj):
    """Parse an incoming, private, text-only message. Never treat echoes as input."""
    if obj.get("event") != "im_receive_msg":
        return None
    body = field(obj, "content")
    if body.get("conversation_type") != 1 or body.get("message_type") != "text":
        return None
    return dict(sender=string(obj.get("from_user_id")), account=string(obj.get("to_user_id")),
                conversation=string(body.get("conversation_short_id")),
                msg=string(body.get("server_message_id")), time=int(body["create_time"]),
                text=string(body.get("text"), 8000))


def verified(raw, signature):
    expected = hashlib.sha1(env("DY_CLIENT_SECRET").encode() + raw).hexdigest()
    require(hmac.compare_digest(expected, signature), "回调签名无效")
    obj = json.loads(raw)
    require(isinstance(obj, dict) and obj.get("client_key") == env("DY_CLIENT_KEY"), "应用不匹配")
    if obj.get("event") == "verify_webhook":
        return {"challenge": field(obj, "content")["challenge"]}
    msg = incoming(obj)
    if msg:
        require(msg["account"] == env("DY_OPEN_ID") and msg["sender"] != msg["account"],
                "回调账号不匹配")
    return msg


def queue_event(raw, signature):
    msg = verified(raw, signature)
    if not msg or "challenge" in msg:
        return msg or {}
    key = digest(encode([msg["account"], msg["msg"]]))
    INBOX.mkdir(exist_ok=True, parents=True)
    # Keep the original signed bytes for another verification at approval time.
    try:
        with (INBOX / (key + ".event")).open("xb") as f:
            f.write(signature.encode("ascii") + b"\n" + raw)
    except FileExistsError:
        pass
    return {}


def read_message(key):
    require(re.fullmatch("[a-f0-9]{64}", key), "来信编号格式错误")
    signature, raw = (INBOX / (key + ".event")).read_bytes().split(b"\n", 1)
    msg = verified(raw, signature.decode("ascii"))
    require(msg and "msg" in msg and key == digest(encode([msg["account"], msg["msg"]])),
            "来信编号不匹配")
    return msg


def webhook(environ, respond):
    if environ.get("PATH_INFO") != "/douyin/webhook" or environ.get("REQUEST_METHOD") != "POST":
        respond("404 Not Found", [])
        return [b""]
    try:
        size = int(environ.get("CONTENT_LENGTH") or 0)
        require(0 < size <= 1024 * 1024, "请求体长度无效")
        result = queue_event(environ["wsgi.input"].read(size), environ.get("HTTP_X_DOUYIN_SIGNATURE", ""))
    except (ValueError, KeyError, TypeError, OverflowError):
        respond("400 Bad Request", [])
        return [b""]
    respond("200 OK", [("Content-Type", "application/json")])
    return [encode(result)]


def listen(port):
    for name in ("DY_CLIENT_KEY", "DY_CLIENT_SECRET", "DY_OPEN_ID"):
        env(name)
    with make_server("127.0.0.1", port, webhook) as server:
        server.serve_forever()


def reply_body(msg, reply):
    return {"to_user_id": msg["sender"], "msg_id": msg["msg"],
            "conversation_id": msg["conversation"], "scene": "im_reply_msg",
            "channel": 2, "content": {"msg_type": 1, "text": {"text": string(reply, 500)}}}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def post(url, body, headers):
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    # Never forward the token/body to a redirect or send local LLM traffic to a proxy.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with opener.open(request, timeout=90) as response:
        result = json.load(response)
    require(isinstance(result, dict), "响应格式不符")
    return result


def api(path, account, token, payload):
    if isinstance(payload, bytes):
        boundary = secrets.token_hex(20)
        mime = "multipart/form-data; boundary=" + boundary
        data = (f'--{boundary}\r\nContent-Disposition: form-data; name="video"; '
                'filename="video.mp4"\r\nContent-Type: video/mp4\r\n\r\n').encode()
        data += payload + f"\r\n--{boundary}--\r\n".encode()
    else:
        mime, data = "application/json", encode(payload)
    url = "https://open.douyin.com" + path + "?" + urllib.parse.urlencode({"open_id": account})
    result = post(url, data, {"Content-Type": mime, "access-token": token})
    data = field(result, "data")
    extra = result.get("extra", {})
    codes = [data.get("error_code"), extra.get("error_code", 0), extra.get("sub_error_code", 0)]
    require(all(str(c) == "0" for c in codes), f"平台业务错误 {codes}，请先核对后台")
    return data


def review(plan, folder, confirm=None):
    """Build a review from fixed fields only. Commit only the exact reviewed plan."""
    # On Windows, a newly created directory can arrive via a short TEMP path.
    folder = folder.resolve(strict=True)
    kind = plan["kind"]
    account = string(plan["account"])
    record = {"kind": kind, "account": account}
    blocked = ""
    if kind == "reply":
        key = plan.get("event_key")
        if not key:
            require(confirm is None, "本地导入的私信只能人工复制回复")
            return {"kind": kind, "submitted": False, "manual": "复制草稿到原会话回复",
                    "reply": string(plan["text"], 500)}
        msg = read_message(key)
        require(msg["account"] == account, "非目标账号")
        record.update(body=reply_body(msg, plan["text"]), incoming=msg["text"])
        if not 0 <= time.time() * 1000 - msg["time"] < 86400000:
            blocked = "消息时间无效或已超出回复窗口"
        identity = [kind, account, msg["msg"]]
    elif kind == "video":
        video = folder / "render.mp4"
        require(video.is_file() and not video.is_symlink(), "请先生成成片")
        with video.open("rb") as handle:
            sha = hashlib.file_digest(handle, "sha256").hexdigest()
        require(sha == plan["sha256"], "成片已变更，请重新生成方案")
        body = {"text": string(plan["title"], 1000), "private_status": plan["visibility"]}
        require(type(body["private_status"]) is int and body["private_status"] in (0, 1, 2), "可见范围错误")
        native = plan.get("native_music", {})
        require(isinstance(native, dict) and set(native) <= {"music_id", "music_begin_time",
                "music_end_time", "music_volume"} and all(type(n) is int for n in native.values()),
                "原生音乐参数错误")
        body.update(native)
        record.update(body=body, file=str(video), sha256=sha, ai=plan.get("ai", True),
                      visibility_name=["公开", "仅自己", "好友"][body["private_status"]])
        if record["ai"] is not False:
            blocked = "请在抖音发布页完成 AI 声明并发布，未确认 API 支持声明"
        elif video.stat().st_size > 50_000_000:
            blocked = "当前仅实现小文件上传，超过 50 MB 请在抖音发布页上传或使用分片接口"
        identity = [kind, account, sha]
    else:
        raise ValueError("只允许审核单条私信或单个成片")

    if plan.get("demo") or account == "DEMO":
        blocked = "演示数据不可发送"
    code = digest(encode(record))[:16]
    if confirm is None:
        return dict(record, submitted=False, blocked=blocked, confirmation=None if blocked else code)
    require(not blocked, blocked)
    require(confirm.isascii() and hmac.compare_digest(code, confirm), "内容已改变或确认码不匹配")
    require(account == env("DY_OPEN_ID"), "请检查授权账号")
    if kind == "reply":
        require(env("DY_IM_MODE") == "approved-leads", "仅限已获批的企业线索私信应用")
        token = env("DY_IM_TOKEN")
    else:
        token = env("DY_VIDEO_TOKEN")
        data = video.read_bytes()
        require(digest(data) == sha, "成片已变更")

    LEDGER.mkdir(parents=True, exist_ok=True)
    lock = LEDGER / (digest(encode(identity)) + ".json")
    # Exclusive reservation prevents duplicates, even on process failures or timeouts.
    try:
        with lock.open("xb") as handle:
            handle.write(encode({"status": "pending", "confirmation": code}))
    except FileExistsError as exc:
        raise ValueError("此消息或成片已有提交记录，请核对后台，禁止自动重试") from exc
    if kind == "reply":
        result = api(IM, account, token, record["body"])
        receipt = {"status": "api_accepted", "message_id": result.get("server_msg_id")}
    else:
        uploaded = api(VIDEO + "upload_video/", account, token, data)
        video_id = string(field(uploaded, "video").get("video_id"))
        result = api(VIDEO + "create_video/", account, token, dict(body, video_id=video_id))
        receipt = {"status": "submitted_for_review", "item_id": string(result.get("item_id"))}
    lock.write_bytes(encode(receipt))
    return receipt
