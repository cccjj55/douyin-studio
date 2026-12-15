# 独立 Python CLI

本文面向自己维护抖音开放平台应用的操作者。公开文档核对日期为 2026-12-15。宿主只加载 `server.py` 中列出的七项 MCP 工具。以下开发与写入命令需要另行运行。客户端若另有终端权限，请按该客户端的安全设置管理终端访问。不要把令牌放进插件配置、源码或模型对话。

## 离线试用

在仓库根运行以下命令。FFmpeg 可执行文件需在 PATH 中，或通过当前 Python 环境的 imageio-ffmpeg 提供。

```sh
python douyin_adapter.py doctor
python douyin_adapter.py catalog
python douyin_adapter.py demo
python douyin_adapter.py read videos --count 3
```

最后一条要求另装[抖音官方 CLI](https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/douyin-open-cli-installation-guide.md)。未传 `--fetch` 时只做预演。当前实测的 1.0.12 公开命令包括作品、收藏和文稿查询，未发现投稿和私信入口。登录使用官方 CLI 的 `auth login`，核对扫码授权范围后操作。

## 起草与剪辑

`demo` 返回样例目录。将下面的路径换成返回的实际路径，支持 Windows 和类 Unix 系统。

```sh
python douyin_adapter.py reply --input sample/incoming.json --faq sample/faq.txt
python douyin_adapter.py reply --input sample/incoming.json --faq sample/faq.txt --choice sample/reply-choice.json
python douyin_adapter.py video sample/job.json --choice sample/video-choice.json
python douyin_adapter.py review path/to/review.json
```

去掉 `--choice` 可取得提示和候选项。使用 `--choice -` 从标准输入读 JSON。回复支持 `{"action":"reply","text":"草稿"}` 或 `{"action":"human","text":"转交原因"}`。仅从文件导入的来信只能生成手动回复草稿。

也可用 `--llm` 替换 `--choice 文件`，在调用进程设置 `DY_LLM_MODEL`，可选 `DY_LLM_PORT`（默认 11434）。程序向 `http://127.0.0.1:端口/v1/chat/completions` 发送消息正文和资料，或视频简介和音乐描述。仅使用获准处理该数据的本地服务，确认服务不会转发资料。该选项不影响 MCP 客户端自身所选模型。

## 线上联调条件

**企业线索私信**。特定的[线索私信能力](https://partner.open-douyin.com/docs/resource/zh-CN/dop/ability/enterprise-account-open-ability/leads-b2c-im-ability/clue-component-open)已停止新增准入，仅供已有权限的应用联调。设置 `DY_OPEN_ID`、`DY_CLIENT_KEY` 和 `DY_CLIENT_SECRET`，执行 `python douyin_adapter.py listen`。本机开发用接收器默认监听 `127.0.0.1:8712/douyin/webhook`。真实部署另需生产 WSGI 服务、HTTPS、事件订阅和数据保留策略。接收器[验证签名](https://developer.open-douyin.com/docs/resource/zh-CN/dop/develop/webhooks/summarize)，校验目标账号，保存入站单聊文本，按消息编号去重。只入队，不自动回复。

运行 `python douyin_adapter.py inbox` 查看已验签事件的编号，再运行 `python douyin_adapter.py reply --event 事件编号 --faq 资料文件 --llm`。获批操作者另行设置 `DY_IM_MODE=approved-leads` 和 `DY_IM_TOKEN`。仅支持 24 小时内的来信，使用 channel 2、scene 为 im_reply_msg。该字段以官方参数表为准，文档示例存在拼写差异，尚待生产环境验证。

**视频投稿**。目标应用须获批 `video.create.bind` 并取得目标账号 OAuth 许可，代发用于[企业内部或签约账号等规定场景](https://developer.open-douyin.com/docs/resource/zh-cn/dop/operation-standard/platform-capabilities/usage-spec)。在独立操作员环境中设置 `DY_OPEN_ID` 和 `DY_VIDEO_TOKEN`。job 的 account 与 open_id 对应，visibility 的 0、1、2 分别为公开、仅自己、好友。默认仅自己。接口只支持小于等于 50 MB 的普通[上传](https://developer.open-douyin.com/docs/resource/zh-CN/dop/develop/openapi/video-management/douyin/create-video/upload-video)和[创建视频](https://developer.open-douyin.com/docs/resource/zh-CN/dop/develop/openapi/video-management/douyin/create-video/video-create)。原生 music_id 用十进制字符串，可选 music_begin_time、music_end_time（毫秒）与 music_volume（整数）。本地混音与平台曲目二选一。

**逐条确认**。用 `python douyin_adapter.py review 草稿路径` 核对账号、目标、文案、成片、音乐及可见范围。人工确认后，操作者才可追加 `--confirm 本次确认码` 发送或投稿。该命令可真实改变账号状态。确认码只用于检查内容是否变化。演示数据及需要 [AI 声明](https://trust.douyin.com/article/7151778480801102) 的作品无法走自动投稿路径，请在抖音发布页完成对应操作。仅在确定无需声明时，才将 job 里的 ai 设为 false。

提交会预留防重复记录。超时、断网或错误后先核查后台，避免重复发送。平台受理后仍有审核。程序不负责令牌申请和刷新。

工作目录中的 `jobs/`、`private/douyin/inbox/`、`out/douyin/`、`private/douyin/operations/` 均为明文文件。设置访问权限和保留期限。不要把工作目录放到公共仓库。测试仅验证模拟的线上响应和本地处理逻辑。
