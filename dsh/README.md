# 在 DeepSeek Harness 使用 Douyin Studio

这个包给 [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness) 的 Web 或 Desktop 宿主添加一组对话工具。它通过宿主自带的 [MCP 管理器](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/mcp/mcp-manager/README.md) 启动插件自带的 Python 服务，与其他客户端共用同一套工具定义。它可与第三方 `dsh-douyin` 工作台共存，双方的数据目录和工具名称各自独立。

## 安装

准备好可用的 `dsh`、`pnpm` 和 Python 3.11 以上版本。先检查插件来源。可在源码根目录执行下列命令，将插件挂到 Web 配置中。

```powershell
dsh plugin --profile web add .
```

从公开仓库安装则改用以下命令，二选一。

```powershell
dsh plugin --profile web add github:cccjj55/douyin-studio
```

在 Windows 上默认运行 `python`，其他平台默认运行 `python3`。需要指定解释器时，在启动宿主的终端中先设置 `DY_STUDIO_PYTHON` 为可执行文件路径。PowerShell 示例见下方。已运行的宿主需要重启以接收新的环境变量。

```powershell
$env:DY_STUDIO_PYTHON = (Get-Command python.exe).Source
dsh web
```

使用桌面客户端时，先确认桌面宿主实际使用的配置。若通过客户端的插件管理安装，可选择相同的插件源。在同一个宿主中仅注册一次 `douyin_studio`。独立手工配置过同名 MCP 的用户需要先检查是否重复。

## 验证

在新的对话中输入「调用 studio_catalog 列出本地模板和滤镜，不读取我的抖音账号」。工具完整名称以 `mcp__douyin_studio__` 开头。没有新增独立工作台面板。还可以在插件源码根目录运行 `node --test dsh/plugin.test.js`，检查注册、MCP 握手、工具列表和离线查询。

| 工具 | 用法 |
| --- | --- |
| `studio_status` | 查看本机工具就绪情况 |
| `studio_catalog` | 查看模板和滤镜。可选的额外素材查询依赖本机素材目录 |
| `studio_demo` | 生成本地示例 |
| `studio_read` | 预览作品、收藏或作品文本查询。真实读取需宿主预设 `DY_STUDIO_ALLOW_FETCH=1` 并在调用时使用 `fetch=true` |
| `studio_reply` | 根据提供的来信和事实拟回复，保存本地草稿 |
| `studio_edit` | 选择本地任务、模板、滤镜、音乐与标题，生成本地视频 |
| `studio_review` | 查看草稿内容和投稿方案 |

渲染需要 FFmpeg。读取抖音数据需要另行安装[官方抖音 CLI](https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/douyin-open-cli-installation-guide.md) 并由本人扫码授权。插件包不附带该程序或登录凭据。以上工具均不提供发送私信或发布作品的操作。对话输入和工具结果可能传给当前模型服务，请先去除私人信息。

默认工作区为 `~/.douyin-studio`。可在启动宿主前将 `DY_STUDIO_HOME` 设为其他绝对目录。多个客户端可以共用代码，若处理不同账号，建议分别设置工作区。同一任务不要同时从多个客户端修改。

## 移除

```powershell
dsh plugin --profile web remove dsh-douyin-studio
```

卸载后重启宿主。工作区中的草稿和视频会保留。[官方 CLI 插件管理说明](https://github.com/deepseek-ai/deepseek-harness/blob/master/apps/cli/reference/README.zh.md)说明了其他配置名称和本地目录的处理方式。
