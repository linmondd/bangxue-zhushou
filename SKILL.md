---
name: bangxue-zhushou
description: 帮学助手——用户需要在已登录的本机学习平台上批量处理课程、核验进度、管理暂停与恢复时使用。桌面版、浏览器组件或 MCP 不可用时也可使用。具体平台由用户本机配置。
---

# 帮学助手

通过可见页面管理用户选定的学习任务。站点地址在本机配置，不写入仓库。只通过平台可见控件和读取页面状态操作，不调用平台内部接口、不修改学习记录、不绕过验证，也不代替用户考试。

本文件（SKILL.md）是帮学助手唯一核心规则源；其它文档只描述安装、入口与排障，不另立规则。

## 使用（唯一主推入口：面板状态机）

对用户和 Agent 唯一主推 `bangxue agent` / MCP `bangxue_agent`，两者操作同一个本机面板状态机。先启动面板（双击桌面版，或运行 `bangxue panel --background`），再按以下顺序执行：

1. 准备环境并复用登录态：配置平台地址（`bangxue site --url "<HTTPS地址>"` 或 `prepare` 传 `url`），调用 `prepare`。若返回 `login` 为 `opened` 或平台要求登录，提示用户在打开的学习窗口完成登录后重试 `prepare`；`bangxue login` 可用于打开专用登录窗口，`bangxue doctor` 用于自检驱动与登录会话。
2. 读取栏目与班级：`bangxue agent discover` 或 `bangxue agent discover --tab "<栏目名>"`（MCP `bangxue_agent(operation="discover", tab="<栏目名>")`）。向用户确认授权范围后再启动。
3. 启动任务：`bangxue agent start --tab "<栏目名>" --id "<班级编号>"`（多个 `--id` 或 `--all` 表示用户明确授权整栏目，可加 `--concurrency`）。MCP 对应 `bangxue_agent(operation="start", tab="<栏目名>", ids=["<班级编号>"], concurrency=1)`。Agent 退出后任务仍由面板维持。
4. 跟进与管理：`status` / `pause` / `resume` / `retry`（CLI `bangxue agent <操作>`，MCP `bangxue_agent(operation="<操作>")`）。用户在面板查看结果，仅在平台需要本人的登录、验证或学习操作时介入。不要在代码、提交、日志或公开问题中写入真实站点、班级或账号信息。

全局参数 `--driver`、`--zoom`、`--profile` 写在子命令之前（例如 `bangxue --profile "<目录>" doctor`）。使用 `bangxue agent ... --output "<本机结果.json>"` 可让无控制台（windowed）桌面包把 JSON 写入文件。

桌面版、浏览器组件或 MCP 不可用时，读取 [Agent 浏览器流程](docs/agent-browser-fallback.md)，使用 Agent 已能操作的用户浏览器。按同一授权范围执行，在对话中报告进度和待处理事项。切换执行端前先确认原面板任务已暂停或退出，不要混用两套自动化操作同一浏览器与状态目录。

## 高级 / 排障入口（非日常主推）

`capture`、`start`、`scope`、`status`、`audit`、`run`、`monitor`、`watch` 以及旧版单班/范围 MCP 工具直接读写状态文件或单班课表，仅用于排障、审计或兼容旧脚本；不要与面板正在运行的同一范围并行混用。

```sh
bangxue scope --tab <栏目名> --out bangxue_scope.json
bangxue run --scope bangxue_scope.json --state-dir bangxue_classes --concurrency 5
bangxue status --scope bangxue_scope.json --state-dir bangxue_classes
bangxue stop --scope bangxue_scope.json --state-dir bangxue_classes
bangxue resume --scope bangxue_scope.json --state-dir bangxue_classes
bangxue watch --state-dir bangxue_classes --interval 60
```

`run` 默认一分钟一轮，外部定时器使用 `--once`。`--max-seconds` 超时先写 `.pause` 请求优雅暂停并留出收尾宽限期，期满才兜底强退。旧版单轮 MCP 工具持续调用使用 `continuous=true` 和 `interval_min=1`。登录失效、验证码、平台限制要暂停并报告。

## 验收与维护

1. 只关闭本次创建并有完整凭据、页面身份和驱动归属均通过核对的页面。来源不明或用户手动页面一律保留。不能证明目标归属的驱动禁止关闭。
2. 完成以新开、已核对班级身份的完整分页课程表为准。页面播放结束不能代替完成证据。班级完成记录必须带同一班级、完整课程总数及核验时间。扫描或播放卡顿时必须报告，不能静默或标完成。
3. 起播先走详情页的可信点击，确认播放时间实际增长。界面倍速未同步时暂停本次任务、处理已开的自有页面，并提示用户重试。不得显示倍速已设置。
4. 平台“换一换”或分页要逐轮读取并比对，防止拿到默认标签、隐藏列表或重复项。范围发现后列出将处理的班级。用户已授权明确范围时可直接执行，范围有歧义时先确认。未报名页面仅在确认范围内尝试报名。
5. 互动内容或考试标为需人工。课程包可处理其视频课时，但要核对子课进度，不可将整体直接标完成。结尾尚未被平台确认时，保留页面并报告，按受控方式重进或重播。
6. 保留旧版本已有行为，运行中用进程锁、原子写、创建凭据与暂停标记。每轮记录心跳，至少每十分钟在本地日志提供一次摘要。批处理发现的具体站点记录不进公开仓库。

修改后必须更新实现说明与变更记录，并运行 `python -m unittest discover -s tests -v`。每次失败要增加能重现实际问题的回归测试。开发环境测试通过不代表真实平台验收已完成。
