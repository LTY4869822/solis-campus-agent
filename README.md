# 竞野 FIELDWORK

## 序光个人 Agent

序光的任务服务运行在本机。可以使用已登录的 Codex CLI，也可以在「我的 → 模型设置」选择 Pydantic AI，配置支持 Chat Completions 工具调用的模型。远程接口收到任务及必要资料。使用本地模型时，模型服务需单独运行。[Pydantic AI](https://github.com/pydantic/pydantic-ai) · [Codex CLI](https://github.com/openai/codex)

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python solis_server.py
```

打开[模型设置](http://127.0.0.1:8793/?view=model)。Codex 路径需要官方 CLI 和当前系统账号的 `codex login`。自定义模型填写服务商的 API 基础地址、模型 ID 和密钥。本机地址如 `http://127.0.0.1:11434/v1` 可免密钥。模型选择按浏览器工作区保存，密钥只保留在序光进程内，服务重启后需要重填。切换接口地址需要重新提供对应的密钥。

两个执行器共享资料读取、CSV 验算、文档生成、待办、显式记忆、竞野目录和 Devpost 赛事查询。Codex 还支持通用网页搜索。标准、快速和深度模式控制 Codex 的推理强度或自定义模型的调用上限。模型执行期间可以停止，刷新后能查看任务进展和产物。对明确要求的文件格式会检查文件是否写入。时效性答复会核对本次查阅的来源，竞野监控记录保留核验日期和主办方链接。

在「空间 → 竞赛」可以查看竞野赛事与报名截止记录，进入日历、组队和项目工作台。启动序光会复用已运行的竞野，或在本机启动它。两处使用同一套竞野数据库和账号。在同一浏览器中以相同主机名访问两个入口即可沿用登录，序光首页的 Agent 也能查询当前账号的收藏和参赛计划。竞野默认端口为 8765，自定义端口时设置 `SOLIS_COMPETITION_PORT`。[打开序光竞赛空间](http://127.0.0.1:8793/?view=contest) · [打开独立竞野](http://127.0.0.1:8765/)

浏览器保存界面、未发送的文字草稿和学生实际填写的资料。在「我的 → Agent 记忆」可停用跨聊天记忆，或移除查看过的具体赛事。项目聊天右侧的文件或附件详情提供「保存到项目资料」，其他项目内聊天即可读取选定版本。项目列表的「项目资料」可移除共享。服务绑定回环地址，数据默认位于用户目录的 `.solis`，可用 `SOLIS_DATA` 指定。清除浏览器 Cookie 会失去对原工作区服务端记录的访问。

在竞野登录后，可以在首页要求加入参赛计划、创建带截止时间和提醒的赛事事项。事项在竞野日历和序光竞赛待办中可见。序光页面打开时会提示到期事项，离开后未确认的提醒在回来时显示。需要关掉序光后仍收到提醒，可在事项下选择「导入系统日历」，文件携带提醒时间，通知由使用的日历应用和设备权限决定。

### 新发现的竞赛

启动序光后，「空间 → 竞赛 → 新发现的竞赛」会展示近 90 天内识别的参赛线索。默认读取 Datawhale、机器之心的公众号订阅、山东大学（威海）商学院通知明确引用的公众号原帖、西安交大与上海师大竞赛公告、Major League Hacking 的 DEV 订阅，以及面向 MLHacks、Devpost、大广赛和蓝桥杯的 X / 抖音公开新闻索引。每条线索保留赛事类别、学生参赛依据与来源地址。高校公告从正文识别报名期限，遇到单列的校内报名日按校内期限处理。已知过期的线索自动退出列表，期限不明确的会单独标注。公开索引仅覆盖已被收录的原帖；高校通知可能只面向本校。采集状态显示每个来源的最近检查，零条匹配也会如实显示。

默认每 300 秒检查各来源，页面打开时每 5 秒获取新线索。可通过 `SOLIS_DISCOVERY_SECONDS` 调整采集间隔（最低 60 秒）。授权过期、限流与读取失败会显示在采集状态中，服务重启后保留记录。上游订阅的更新节奏也影响发现时间。

| 渠道 | 可选增强接入 |
| --- | --- |
| X | 在运行序光的进程环境中设置 `SOLIS_X_BEARER_TOKEN`，启用有近期搜索权限的开发者项目。可用 `SOLIS_X_QUERY` 修改关键词。依据 [X 搜索分页](https://docs.x.com/xdks/python/pagination)。 |
| 抖音 | 具备 `video.list` 权限的应用可设置 `SOLIS_DOUYIN_ACCESS_TOKEN` 和相应的 `SOLIS_DOUYIN_OPEN_ID`，读取该授权账号发布的视频标题。纯视频口播或海报文字需要另行转写。依据 [抖音授权账号视频列表](https://open.douyin.com/platform/resource/docs/openapi/video-management/douyin/search-video/account-video-list/)。 |
| 公众号及 RSS | 可使用 [WeChat2RSS](https://wechat2rss.xlab.app/list/)、[wewe-rss](https://github.com/cooderl/wewe-rss) 或 [RSSHub](https://github.com/DIYgod/RSSHub) 导出的 RSS/Atom 地址。每个平台也可用 `SOLIS_WECHAT_FEED`、`SOLIS_DOUYIN_FEED` 或 `SOLIS_X_FEED` 增加一条可信订阅。 |

多个账号可以配置在 `SOLIS_DATA` 指向目录的 `competition-feeds.json`。例如 `{"feeds":[{"platform":"wechat","name":"机器之心订阅","url":"https://wechat2rss.xlab.app/feed/51e92aad2728acdd1fda7314be32b16639353001.xml"}],"default_wechat":false}`。此文件由本机管理员管理，采集服务会重新读取；进程环境变量的修改在重启后生效。平台密钥只放在服务环境中。

自动回归覆盖模拟模型、工具失败后纠错、交付检查、停止和访问隔离。真实任务测评用临时数据库和合成学生资料，消耗所选模型的额度。以下命令从项目目录运行。

```powershell
.\.venv\Scripts\python -m unittest discover -s tests -p 'test_*.py'
.\.venv\Scripts\python tools/eval_solis.py --provider codex
.\.venv\Scripts\python tools/eval_solis.py --provider compatible --endpoint https://api.deepseek.com --model deepseek-flash --key-env DEEPSEEK_API_KEY
```

竞野帮助大学生发现竞赛、安排赛程、组队、推进项目和留存获奖证明。五个页面共用账号和数据库。页面文字、图片、字体和图标均由本机服务提供。

## 本机启动

使用 Python 3.12。在项目目录的 PowerShell 中运行以下命令。

```powershell
python -m pip install -r requirements.txt
python server.py
```

打开 [竞野本机工作区](http://127.0.0.1:8765/)。访客可以浏览赛事和公开招募，点击左栏底部创建自己的账号。程序运行期间会持续检查来源。已安装 Chrome 的机器可以直接采集动态网页，其他机器可执行 `python -m playwright install chromium` 安装配套浏览器。

- `FIELDWORK_DATA` 指定持久化目录，默认使用用户主目录中的 `.fieldwork`。SQLite 数据库包含账号、会话、项目、聊天、上传文件和监控历史。停服后复制整个数据目录即可备份与恢复。

运行中的竞野可以通过 SQLite 在线备份保存账号、项目、所有文件版本、队聊、获奖证明、Agent 记录和监控数据。下面的 PowerShell 示例会新建备份目录和独立的恢复目录。命令会检查数据库完整性、外键以及恢复文件的 SHA-256。模型权重、运行时和环境配置单独管理。

```powershell
python tools/fieldwork_data.py backup --source "$env:USERPROFILE\.fieldwork" --to ".\trial-backup"
python tools/fieldwork_data.py restore --source ".\trial-backup" --to ".\trial-restored"
```

在另一个 PowerShell 窗口中，可将 `$env:FIELDWORK_DATA` 设为恢复目录的绝对路径，使用 `python server.py --port 8766 --no-monitor` 打开恢复实例。两条命令都要求新目标路径，已有数据目录会得到保护。
- `FIELDWORK_POLL_SECONDS` 指定每轮检查结束后的等待秒数，默认 300，最小 60。同一域名内顺序检查，最多同时处理 10 组来源。
- `python server.py --no-monitor` 单独运行网站。`python monitor.py` 可以在同一数据目录下单独运行采集进程。`python monitor.py --once` 检查一次后退出。同一套数据只需一个常驻采集进程。
- `python server.py --host 0.0.0.0 --port 8765` 可在受信任的局域网提供团队访问，成员使用服务主机的局域网地址。默认只监听本机。互联网部署需配置域名、HTTPS 和进程托管。
- 官网页面通常按北京时间展示。国际赛事有明确时区的起止时间会换算为北京时间。

## 参赛流程

1. 在竞赛总览按类别、报名状态或高校竞赛目录筛选。详情展示已确认的报名区间、时间依据、最近检查时间和来源公告。
2. 选择「加入参赛计划」后，系统为当前账号创建私人项目，将已确认的截止日期写入日历。也可以添加排练、讨论等个人安排。实际报名仍需在主办方入口完成。
3. 在组队大厅发布招募或找队需求。队长可向同场赛事的求组队者发送站内邀请，收到邀请的同学可加入或婉拒。加入同场赛事的队伍后，成员获得共享项目空间，组队前的个人任务和文件可从「个人草稿」查看。抢最后一个席位时由数据库事务校验人数。
4. 在项目推进页同步任务、聊天与附件。项目仓库按同名文件保留版本、上传者和时间，各文件可以选定最终版并一起导出 ZIP。项目仓库提供文件版本管理，代码分支与合并需使用独立的 Git 仓库。
5. 在「我的项目」记录作品名称、个人贡献，上传 PDF、PNG、JPEG 或 WebP 获奖证明。团队文件仅对该工作区成员开放，个人证明仅所属账号可下载。单个文件上限为 10 MB。

## 项目 Agent 与团队协作

点击「项目推进」顶栏的项目名称，打开可滚动的项目面板。可以按赛事、作品或队名搜索，用方向键和 Enter 选择。浏览器会记住该账号上次打开的项目。

每个项目可以新建多条 Agent 聊天。点击当前对话名称可以切换，团队成员共享对话记录，各自选择正在处理的对话。Enter 发送、Shift+Enter 换行。输入「进度简报」或「交付检查」可以查看当前看板、文件和赛事节点。自由问答可跟进当前聊天最近三次对话，也可引用本项目的资料。Agent 对支持的文本和 PDF 读取摘录，对其余格式只接收文件信息。

个人项目右侧显示「项目产物」，团队项目在产物区下方显示队聊。窄屏通过「产物」和「队聊」页签查看。队聊附件可拖入产物区收录，也可拖入 Agent 输入框引用。将产物拖回队聊可以转发同一版本，手机上可在预览窗口执行这些操作。将已完成的 Agent 答复拖入产物区会保存为 Markdown 文件。

点击文件可以放大预览、在浏览器新标签打开、在项目仓库定位或下载。支持图片、PDF、常见音视频、文本、静态 HTML，以及 Word、Excel、PowerPoint 的文字预览。通过本机地址访问服务时，「系统文件夹」会把所选版本导出至数据目录的 `产物` 子目录并打开文件管理器。

产物区的「变更」可查看每次上传或归档的具体版本。服务从 SQLite 读取同名文件的前后两份原件，对文本生成逐行差异，对图片、压缩包等文件展示大小、SHA-256 和原件预览入口。已归档的 Agent 答复可展开生成记录，回看当时的问题、答复以及已记录的输入文件版本。也可通过产物卡片的「···」收录当前对话最近完成的答复。

「来源」汇集赛事官网、项目成员保存的网页链接，以及当前 Agent 对话实际读取或引用过的文件。添加链接时可以填写说明，最近五条成员来源的标题、链接和备注会提供给 Agent。成员之间共享项目链接，工具读取记录按对话区分。旧运行仅在能够确认具体文件版本时关联来源。

运行器把请求、工具步骤、结果、提议和队员的处理结果写入 SQLite。每条对话同时处理一个请求。队员点击「加入看板」后，提议写入共享看板。运行历史可查看执行步骤和此前已归档的答复。服务重启后重新排队尚未开始的请求，并标明已中断的运行。

可为竞野配置 Qwen2.5-1.5B-Instruct GGUF，启用自由对话。模型约 1.12 GB，保存在数据目录的 `models` 子目录。下列命令可在新的 Python 3.12 环境配置 CPU 推理。下载器支持断点续传，并核对发布方的 SHA-256。

```powershell
python -m pip install --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu --only-binary=llama-cpp-python llama-cpp-python==0.3.19
python tools/install_agent_model.py
python server.py
```

Windows x64 可使用 Vulkan 显卡加速。将官方压缩包内的 `llama-server.exe` 和同目录 DLL 解压到数据目录下的 `runtime/llama-vulkan`，也可用 `FIELDWORK_AGENT_VULKAN` 指定可执行文件路径。竞野在有请求时启动仅监听本机、使用临时密钥的推理服务，答复结束后释放显存。显卡启动失败时会尝试已安装的 CPU 运行库。[llama.cpp b12726 官方发布](https://github.com/ggml-org/llama.cpp/releases/tag/b12726)

也可以通过 `FIELDWORK_AGENT_GGUF` 指定本地模型文件。要使用实现 Chat Completions 接口、支持 JSON 输出的模型服务，可在服务端配置 `FIELDWORK_AGENT_BASE_URL`（包含版本前缀）、`FIELDWORK_AGENT_MODEL` 和可选的 `FIELDWORK_AGENT_API_KEY` 并重启。选择远程模型后，提问、当前项目上下文和所引用的资料摘录会发送至配置的服务。未配置模型时仍可使用两个本地项目工具。

项目沿用 Flask 和 SQLite，自行实现适配队伍权限的轻量 harness。计划与工具组织参考 [Deep Agents](https://github.com/langchain-ai/deepagents)，持久化运行与人工确认参考 [LangGraph](https://github.com/langchain-ai/langgraph)，执行记录的呈现参考 [assistant-ui](https://github.com/assistant-ui/assistant-ui)。本机推理依赖 [llama-cpp-python](https://github.com/abetlen/llama-cpp-python) 与 [Qwen 官方量化模型](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF)。

## 官网监控与目录维护

修改 `data/catalog.json` 并重启网站及监控进程即可调整来源。每条记录使用稳定的 `id` 关联已有参赛记录。可配置赛事名称、分类、方向、别名、来源 URL 和官网入口。部分赛事共用一个站点，监控按 URL 去重。初始目录含 84 项高校目录赛事、3 项黑客松和 3 个有独立报名安排的蓝桥杯赛道。

采集器支持公开 HTML、同站公告索引、页面声明的 RSS / Atom、部分 JavaScript 渲染站点及蓝桥杯通知 PDF。它会记录新条目、最近跟踪的公告正文变动、报名时间变更，以及缺少公告索引时的页面变化。首次收录与后续更新分开显示。爬取遵循 robots 规则，使用条件请求，保留最后成功记录及本轮错误状态。

官网采集每轮完成后默认等待 5 分钟。共用竞赛平台的 8 个主办方域名按赛事身份读取公开公告接口、附件和赛程；睿抗使用赛事自己的公告接口。混合发布多个比赛的来源按赛事过滤。「查看监控 → 逐项状态」分别列出每项的官方检查、新闻订阅和赛氪检索结果。仅有首页变动、仅跟踪指定公告、来源异常均有相应标记。

新闻 RSS 和赛氪公开赛事目录按赛事名称每小时查询一次，另外轮询高校公开竞赛栏目。每个渠道独立记录检查时间、最近成功和匹配条数。赛氪展示平台所列报名期，包含往届记录；高校公告保留学校名称和原文链接。报名徽标和个人日历只采用官网证据。服务持续运行才能持续采集。

中国国际大学生创新大赛从教育部公开栏目发现最新举办通知，每轮核对创业服务网报名项目的截止时刻。市场调查与分析大赛从中国商业统计学会首页进入当届专题，分别核对本科与专科、研究生与在华留学生的报名日期。日历按组别标记两项截止时间。进入新一届后，上一届的日期不会作为新一届的截止时间展示。

报名时间来自赛事专用解析、匹配赛事的带时区结构化报名信息，或同名赛事官方公告中的明确报名区间。遇到多赛区、多赛道、缺少年份、仅有比赛日等歧义时显示「待核实」。超过 24 小时未成功读取，或最近一次检查失败，也会显示「待核实」。校内选拔期限可能早于国赛期限，请结合本校通知。需要登录、仅通过公众号发布或更换网址的来源需要逐站维护。「来源状态」展示当前覆盖情况。

## 开源基础和数据出处

- 赛事名录以开源竞赛日历使用的公开目录资料为起点，重新核对了部分迁移网址。高校目录序号对应中山大学中法核工程与技术学院网站转载的 2025 年清单。历史年份的惯例月份未用于判断当前报名状态。[contest-ddl](https://github.com/Nemoyuzx/contest-ddl) · [目录数据项目](https://github.com/xcg1125/college-competition-ddl) · [高校转载目录](<https://ifcen.sysu.edu.cn/sites/default/files/2026-01/2025年教育部认可的全国大学生学科竞赛目录清单.pdf>)
- 官方案例可从报名证据追溯原文。[绿联 AI NAS 黑客松](https://hackathon.ugnas.com/index.php) · [第十八届蓝桥杯官方通知](https://x-static.lanqiao.cn/upload/202610/courseimg/bba5ad62-84ee-40be-bb68-362924f64470.pdf)
- 服务端使用 Flask、Waitress 和 SQLite，采集采用 Requests、Beautiful Soup、Playwright 与 pypdf。项目协作流程参考开源黑客松平台的项目与团队组织方式。[Flask](https://github.com/pallets/flask) · [Dribdat](https://github.com/dribdat/dribdat)
- 界面沿用竞野原型的玻璃侧栏、海报和项目工作台，使用 Impeccable 的信息层级、交互反馈与适配检查。图标与字体许可文件保存在 `assets`。[Impeccable](https://github.com/pbakaus/impeccable) · [Tabler Icons](https://github.com/tabler/tabler-icons)
- 动效选型参考 Frontend Animation Patterns，玻璃海报、导航移动和任务换列通过原生 CSS 与 Web Animations API 实现。触屏提供缩略图切换，系统的减少动态效果偏好沿用竞野原有设置。[Frontend Animation Patterns](https://github.com/domedad/frontend-animation-patterns)

## 验证

**学生试用。** 请三位正在准备比赛的学生各自选择真实赛事，用自己的设备找到报名依据、加入参赛计划，并从日历返回官方原文。观察者只记录完成时间、第一次停顿的位置，以及学生能否解释“待复核”。每位结束后再询问“你会按这个日期安排报名吗，为什么？”。学生自己的校内截止可另建个人安排。

**日期与交付检查。** 访客从赛事详情登录或注册后会接着加入该赛事。官网失联、核验过期或本轮缺少日期时，日历保留曾核实的截止节点并注明待复核。读到新日期后，详情显示上次与本次时间及官方依据。团队可直接问“交付还缺什么”，或选择一版章程后提问。交付检查会从文本、可提取文字的 PDF 和 Word 文档引用提交条款，并核对项目中的同名文件；条件条款、内容质量和不同文件名需要队员复核。

**可重复演练。** `python -X utf8 tests/browser_flow.py` 在隔离账号中验证官网失联、延期、跨账号交付和两版章程。`python -X utf8 tests/recovery_drill.py` 启动两个先后运行的真实服务，核对恢复时点、两版附件、最终版 ZIP、个人获奖证明和访问权限，并输出耗时。

```powershell
python -m unittest discover -s tests -v
python tests/browser_flow.py
```

测试使用临时数据库。接口测试覆盖并发入队、团队附件权限、个人证明权限、会话恢复、文件版本、归档以及监控去重与失败恢复数据保留。浏览器测试使用两个隔离账号走完五页流程，在五档视口宽度下检查布局。
