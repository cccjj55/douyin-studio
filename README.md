<img src="assets/icon.png" width="80" height="80" alt="">

# Douyin Studio

**在 DeepSeek Harness、Claude Code 和 Google Antigravity 里，用自然语言准备抖音短片和私信草稿。** 一个本地 MCP 服务，三种插件入口。独立社区项目，采用 [MIT](LICENSE) 许可，与抖音、DeepSeek、Anthropic 和 Google 没有隶属关系。

Douyin Studio is a local MCP plugin for preparing portrait videos and drafting replies. It runs on Python 3.11 or later and uses FFmpeg for rendering. Try the synthetic demo without signing into Douyin. The host model selects from a limited set of choices. No MCP tool publishes media or sends messages.

> 试试对助手说「先运行 studio_demo。用同一素材再做一个黑白杂志版，保留原声，不加音乐。把两个文件的位置给我，别发到抖音。」

## 安装

准备 Python 3.11+。Claude Code 和 Antigravity 的启动环境里应能运行 `python`。渲染需要带 libx264 和 AAC 的 FFmpeg，放在 PATH 即可，也可以在这个 Python 环境安装 `imageio-ffmpeg`。基本的草稿、查询预演与工具发现使用 Python 标准库。只有抖音数据查询需要另装[官方 CLI](https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/douyin-open-cli-installation-guide.md)。

### DeepSeek Harness

需要带 MCP Manager 的 DSH Web 或 Desktop 和 pnpm。以下示例安装到 web 配置。在 Windows 上如果 `dsh` 与其他程序重名，可写成 `dsh.cmd`。

```sh
dsh plugin --profile web add github:cccjj55/douyin-studio
dsh web
```

以 [DSH 原生插件](dsh/README.md)注册 MCP 服务，在对话中使用工具。DSH 可用 `DY_STUDIO_PYTHON` 指定解释器。已配置同名 MCP 的用户只需保留一个入口。

### Claude Code

以下命令将这个 GitHub 仓库作为自托管的单插件市场。

```sh
claude plugin marketplace add cccjj55/douyin-studio
claude plugin install douyin-studio@douyin-studio-plugins
```

在现有会话中运行 `/reload-plugins`，再用 `/mcp` 查看工具，也可以在仓库根目录运行 `claude --plugin-dir .` 临时试用。[Claude Code 插件文档](https://code.claude.com/docs/en/plugins/install)

### Google Antigravity

需要支持插件的本地 Agent 及 agy CLI。使用远程 Agent 时，本机进程和素材不可直接访问。

```sh
agy plugin install https://github.com/cccjj55/douyin-studio
agy plugin list --json
```

重启会话后检查插件状态。也可在仓库根目录使用 `agy plugin validate --strict .` 后本地安装。参阅 [Google 插件文档](https://antigravity.google/docs/build-plugins/)。

### Codex、Cursor 或其他 stdio MCP 客户端

```sh
git clone https://github.com/cccjj55/douyin-studio.git
cd douyin-studio
python server.py --help
python douyin_adapter.py demo
```

将下面的路径换成克隆后的绝对路径。系统只有 python3 命令时，可替换 command。不要向 MCP 服务传递应用的投稿令牌或客户凭据。

```json
{
  "mcpServers": {
    "douyin-studio": {
      "command": "python",
      "args": ["-B", "-u", "/absolute/path/douyin-studio/server.py"]
    }
  }
}
```

Codex CLI 可以直接注册这个本地服务。

```sh
codex mcp add douyin-studio -- python -B -u /absolute/path/douyin-studio/server.py
```

## 七个工具

工具名前缀由客户端决定。引号中的示例是可交给助手的任务。

| 工具 | 示例 | 结果 |
|---|---|---|
| `studio_status` | 检查本地环境 | 版本、FFmpeg 状态、任务目录、读取开关 |
| `studio_demo` | 不登录，做一个合成样片 | 3 秒测试片、原创测试音、草稿与可复用的 job 名 |
| `studio_catalog` | 有什么滤镜和画幅可选 | 4 种滤镜、3 种模板，可选剪映本地索引 |
| `studio_reply` | 用这些已确认的营业时间拟回复 | 起草指引，或把助手的回复保存到本地 |
| `studio_edit` | 为 nightwalk 选用冷色、完整画面和授权配乐 | 第一次返回可选项，提供 choice 后输出 MP4 和草稿 |
| `studio_review` | 用 draft_id 检查标题和可见范围 | 只显示本地预览和发布限制 |
| `studio_read` | 预演查询 3 条自己的作品 | 默认使用官方 CLI 的 dry-run，真实读取需要另行开启 |

## 使用自己的素材

默认工作目录为 `~/.douyin-studio`，Windows 下是 `%USERPROFILE%\.douyin-studio`。如需更换，请在启动宿主前设置绝对路径 `DY_STUDIO_HOME`。每个客户端都会在本机启动自己的进程，使用相同目录的客户端能看到相同任务。不同账号建议分别设置目录。

在工作目录下建立 `jobs/nightwalk/`，将 `source.mp4` 和以下 `job.json` 放在一起。没有配乐时把 music 设为 `{}`。只有确认有权使用配乐时才将它放入 authorized 清单。

```json
{
  "account": "DEMO",
  "brief": "雨夜街景，保留画面左右两边，用冷色调和轻音乐",
  "source": "source.mp4",
  "visibility": 1,
  "ai": true,
  "music": {
    "piano": {
      "description": "已授权的轻钢琴",
      "file": "piano.wav",
      "volume": 0.15,
      "authorized": true
    }
  }
}
```

让助手先调用 `studio_edit({"job":"nightwalk"})`。助手根据简介挑选组合，第二次调用可使用下面的参数。

```json
{
  "job": "nightwalk",
  "choice": {"template": "fit", "look": "cool", "music": "piano", "title": "下班后，走一段雨中的路"}
}
```

成片位于工作目录的 `out/douyin/video-…/render.mp4`。FFmpeg 处理本地素材，不会自动看懂视频内容。杂志留边、满屏裁切、模糊背景是本地模板。可选的 `JY_SKILL_ROOT` 仅用于读取本地 `data/filters.csv`、`data/cloud_music_library.csv`，没有下载剪映资产或应用云端模板。使用 `music_id` 代替本地音频文件时，只会生成抖音投稿参数，本地样片听不到这首音乐。

## 权限与隐私

- MCP 工具只生成草稿和预览。回复由当前对话模型撰写。工具参数、来信、查询结果可能传给所用的模型服务，先确认授权并做脱敏。输出以明文保存在本地。只使用可信的任务文件和媒体。
- 官方 CLI 可通过 PATH 或 `DY_CLI` 指向。本地查询默认预演。若要把抖音数据交给可信宿主，在官方程序中自行扫码授权，并在启动宿主前设置 `DY_STUDIO_ALLOW_FETCH=1`，调用时还需明确设置 `fetch=true`。这项授权涉及个人内容和收藏。
- 单独的 [Python 操作员 CLI](OPERATOR.md) 保留有权限的应用进行联调的接口。它与 MCP 工具分开，真实提交要求逐条人工确认。此代码没有获得平台背书或自带账号权限。AI 内容需在抖音发布页核对声明。账号密钥与发布凭据不要放进仓库或聊天。

## 本地验证

```sh
python -m unittest discover -s tests -v
node --test dsh/plugin.test.js
claude plugin validate . --strict
agy plugin validate --strict .
```

测试使用合成数据和模拟平台响应。两套宿主校验命令需要各自的 CLI。协议参考 [MCP stdio](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports) 与 [MCP 服务发现](https://modelcontextprotocol.io/specification/2026-07-28/server/discover)。
