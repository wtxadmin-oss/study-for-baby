# study-for-baby

儿童英语 AI 教学平台，包含教研、孩子课堂、家长端。以下 S04 为早期基线与兼容性说明；当前完整架构和验收边界见 [产品实施图](docs/PRODUCT_STATUS.md)、[家庭学习空间](docs/FAMILY_LEARNING_SPACE.md)、[独立 HTTPS 试点](docs/PILOT_DEPLOYMENT.md) 和 [完整恢复](docs/RECOVERY.md)。

## Git 分支

- `upstreammain`：保留已对齐的上游基线；目前没有独立上游，先从初始提交建立。
- `main`：稳定主线，验证通过后再合并。
- `dev`：日常开发和集成，首版代码放这里。
- `fixed/<简短描述>`：从对应目标分支切出的修复分支，例如 `fixed/camera-timeout`。没有修复任务时不创建空分支。

## 架构与课程闭环

```text
React 教研端 → FastAPI 预览 / 演练 / 发布 ─┐
                                          ├─ 共用课堂状态机
React 手机端 → FastAPI 开课 / 事件 / 恢复 ─┘
                         ↓
                 PostgreSQL 版本、会话、事件

图片、英语音频、识别模型由前端同源提供；图像帧留在浏览器。
```

- 前后端分离，浏览器只调用同源 `/api`。一个 FastAPI 服务按模块组织，不拆微服务。
- 教研使用 `/?mode=studio`。加载模板后修改标题、台词、图卡素材和答案，生成预览。演练用正式课堂同一个规则函数，不创建正式会话或学习记录。修改草稿会使当前预览失效；确认发布只接受该预览的快照，已发布版本发生变化时返回 409，不覆盖。
- My Toys 可用单步或完整课；启动时的已有版本不变。My Colors 是独立的图片课模板，默认未发布，通过工作台确认发布后才进课堂列表。生成新素材或活动类型仍是开发工作，不提供任意流程编排。
- 已发布课程不覆盖；旧会话继续绑定原版本，只有新学员拿到新版本。服务端按快照校验活动和答案；正式返回不包含正确选项 ID。相同事件 ID 与相同内容重复发送不会重复记录；同 ID 不同内容会拒绝。
- 新课堂恢复绑定发起浏览器的 HttpOnly cookie（持续 24 小时，不支持跨设备）。旧版本已经签发的会话仍可用原 ID 恢复至过期。网络失败可重试同一课堂；刷新只恢复已经提交到数据库的进度，不会假装未送达的点击已保存。
- 「镜头不清、无摄像头、超时、其他物体、图片答对」是不同证据；不推断听懂或长期掌握。不记录学员姓名，不上传画面和录音。

### 开发环境验收

1. 教研选择 My Toys 完整课，分别模拟球、其他物体、无摄像头和超时。演练不改变版本，也不增加正式会话/事件数。确认发布同一草稿后，正式规则应与演练一致。
2. 教研单独发布 My Colors：找红色圆形，再找另一边的红色方形。发布一个修改了答案的新版，旧 Colors 仍用旧答案，新 Colors 用新答案；My Toys 版本与行为不受影响。
3. 在独立测试数据库验证重启和断网：答题请求送达前失败，重载保留原活动且没有答题行；服务端提交后响应丢失，重载恢复下一活动且仅有一条答题行。
4. 托管的静态手机试玩与这里的真实后端不同，不连接本机数据库。本项目当前只适合本机或受控开发预览。正式多人部署仍需人员认证、数据保留与删除策略、HTTPS 及目标设备验收；不要直接公开本机数据库或教研入口。

### Windows 本机（不用 Docker）

先确认本机 PostgreSQL 正常运行；项目实例为 `127.0.0.1:15432`，库名 `study_for_baby`。如果 Windows 重启后它没启动，用项目实例的 `pg_ctl`：

```powershell
& 'E:\study-for-baby-postgres\pgsql\bin\pg_ctl.exe' -D 'E:\study-for-baby-postgres\data' -l 'E:\study-for-baby-postgres\postgresql.log' -w start
```

后端（从仓库根目录，首次创建虚拟环境使用已安装的 `uv`）：

```powershell
uv venv --python 3.12 backend/.venv
uv pip install --python .\backend\.venv\Scripts\python.exe -r backend/requirements.txt
.\scripts\start-local.ps1
```

脚本使用当前 Windows 账号的 DPAPI 凭据，首次运行建立教研密钥，不把密码或密钥写进 Git。需要输入教研密钥时，可在**自己的本机终端**执行 `.\scripts\start-local.ps1 -ShowEditorKey`，不要把结果发到聊天或日志。数据目录和凭据不属于仓库。

前端（另开一个终端）：

```powershell
cd frontend
npm.cmd ci
npm.cmd run dev
```

打开 `http://localhost:5173`，点「教研工作台」。如果脚本使用其他 API 端口，给 Vite 进程设置 `STUDY_API_TARGET`；开发代理默认使用 `http://127.0.0.1:8000`。若终端不允许执行脚本，请遵循该设备的 PowerShell 策略，不需要关闭系统策略。

### 其他环境与验证

在后端进程设置 `STUDY_DATABASE_URL`，或设置 PostgreSQL 标准的 `PGHOST`、`PGPORT`、`PGDATABASE`、`PGUSER`、`PGPASSWORD`。教研端另需配置随机的 `STUDY_EDITOR_KEY`（至少 24 字符），否则教研关闭。运行 `python -m migrate` 后，用 `python -m uvicorn main:app --host 127.0.0.1 --port 8000` 启动。迁移可重复执行，不会把当前版本重置为 V1。

后端测试：安装 `backend/requirements-test.txt`，设置 `STUDY_TEST_DATABASE_URL` 指向**测试库**后执行 `python -m pytest -q`。测试用随机临时 schema，不修改正式 schema。前端：`npm ci && npm run build`。

摄像头需要 HTTPS 或 localhost、且需要手动授权；移动端优先后置镜头。只有点击后才开启，不申请麦克风。构建或开发启动时从已锁定的 npm 依赖复制 WASM、打包独立本地识别 Worker，并准备固定版本的检测模型；课中从同一站点加载这些文件。识别每次仅传递一帧至设备本地 Worker，退出、跳过和超时独立于推理线程。设备不支持 Worker 或 ImageBitmap 时走未验证/图卡回退。离线构建可用 `STUDY_DETECTOR_MODEL_FILE` 提供相同模型，必须通过固定摘要校验。`STUDY_REQUIRE_VISION=1` 可在视觉资源准备失败时阻止构建；否则图卡回退仍可用。受控环境可通过 `VITE_DETECTOR_MODEL_URL` 和 `VITE_VISION_WASM_URL` 指向自管同源资产。原 My Toys V2 保持只用球做实物确认的规则；通用教研视觉仍限定球、书、杯子、瓶子、泰迪熊，配对原书可额外选择已核对原页实物词 apple，且仅作为本地镜头观察、不计分。不确定、权限拒绝、超时或模型不可用时不声称实物找对。

`frontend/public/audio/` 含六条本地合成的短台词（FFmpeg / Flite）。台词和音频 ID 必须精确匹配。更新台词时清除不匹配的录音，改用可用的本机英语语音或文字；修改音频或图卡需要新的资源 ID，不能覆盖旧版所引用的资源。托管走 HTTPS 时，按部署方式传递受信协议或设 `STUDY_SECURE_COOKIE=1`。

### 从模板复制新课、加一道听音题

教研工作台选一门图卡课（例如 My Colors），点「复制为新课程」，写独立标识（如 `colors-listening`），编辑标题、素材和选项。生成预览、演练并确认后才发布为新课 V1；草稿留在此页，刷新教研页面不会恢复未发布草稿。每门课分别发布和版本化，不改模板原课。没有上传素材或新增相机模板的功能。

勾选「启用听音选图」后，可从已打包的台词挑一条；选项应能明确匹配这条台词。听力题放在示范前，正式课不显示台词，音频播放到结尾才开放选图。播放失败时可重播或跳过；跳过单独记为未验证，不算答错。记录来自浏览器报告的播放完成和本次选图，不能证明音量、实际注意力或长期掌握。普通活动的文字辅助不变；听力题可跳过继续。

部署验收必须使用独立的远程测试数据库和 HTTPS，不能公开本机 E 盘数据库。静态试玩不连后台；多人试课或跨设备结果是单独的上线范围，需先接入人员认证及记录归属、权限和保留策略。

## 独立云端课堂（受邀试点）

原本的 Windows 开发环境及静态手机试玩不需要改地址或数据库。试点仍是 React + FastAPI
前后端分离开发；部署时 FastAPI 可附带构建后的静态文件，使页面、媒体和 API 共用一个 HTTPS 域名。
不要把家用或办公机器的 PostgreSQL 端口开放到公网。

1. 创建**独立的试点 PostgreSQL**，启用平台要求的 TLS/私网配置，先只使用合成测试数据。
2. 从仓库根目录运行 `docker build -f deploy/Dockerfile.pilot -t study-for-baby-pilot .`。
   选择能运行容器且提供 HTTPS 的托管环境；容器仅接收入口转发的流量，不单独公开数据库或 HTTP 应用端口。
3. 在部署平台的秘密配置中设置 `STUDY_DATABASE_URL` 和高熵 `STUDY_EDITOR_KEY`（至少 32 字符，可用
   `python -c "import secrets; print(secrets.token_urlsafe(32))"` 生成）。设置
   `STUDY_PUBLIC_ORIGIN=https://实际域名`，不能带路径或结尾斜杠；容器默认端口是 8000，
   平台需要时可指定 `PORT`。在托管入口限制登录接口的请求速率。
   容器启动应用迁移，`GET /api/health` 同时检查数据库。已有数据库迁移前应先备份并验证恢复。
4. 打开 `/?mode=studio`，登录，发布已预览的课程，生成 24 小时内有效、只可使用一次的邀请；
   在独立手机浏览器打开邀请。不要把教师密钥、邀请或会话令牌记录到日志。
5. Studio 的课堂记录不显示姓名、照片、录像，不把听音未播放完当作答错或掌握。学员刷新在同一
   浏览器标签页恢复已提交进度；邀请不提供跨设备恢复。换设备重新发邀请会开启新课堂。

已发布课程的旧版本保持不可变。暂停只限制新建课堂并作废未使用邀请，不影响旧课堂。
重新发布历史版本会生成一个新版本。数据库中的答题记录和浏览器 24 小时访问窗口是两件事；
试点使用合成数据，实人试用前另行确认保留期和删除流程。此版本的教研登录是单一试点管理员，
不要当成学校多租户、正式人员账号或开放注册。

### 开发者验收

设置 `STUDY_TEST_DATABASE_URL` 为专用测试库（测试创建并删除自己的临时 schema），在
`backend/` 安装 `requirements-test.txt` 后运行 `python -m pytest -q`。前端用
`npm ci` 和 `STUDY_REQUIRE_VISION=1 npm run build`；模型下载失败可提供已校验的
`STUDY_DETECTOR_MODEL_FILE`。部署后用 HTTPS 浏览器验：发布、一次性邀请、听音答题、
刷新与重启、提交前断线和提交后丢应答、教研记录、未授权访问、不同课程版本互不影响。

### 可选：AI 辅助编草稿

默认关闭。按需把 `STUDY_DRAFT_MODEL_URL`（信任的 HTTPS Chat Completions 端点完整地址）、
`STUDY_DRAFT_MODEL_ID`、`STUDY_DRAFT_MODEL_KEY` 放入试点服务的配置与秘密管理。
这是受限的红色图卡编课辅助：老师明确提交教学目标，模型生成标题和三句短台词，
图片、选项与正确答案仍由固定模板提供。AI 台词不复用旧录音；不自动保存、发布或判分。
不把学员数据、真实课堂记录、原始音视频送给模型。未配置模型时，手工编课流程完全可用。

## Personal knowledge center / 教研知识中心

Windows local setup: source project E:\study-for-baby, native PostgreSQL E:\study-for-baby-postgres (127.0.0.1:15432), local object directory E:\study-for-baby-knowledge\objects. All project data and fixtures are separate from employer services. No Docker required; the local adapter stores immutable content-addressed bytes, not a running MinIO server. PostgreSQL stores versioned document metadata, text, provenance, structured entries and preparation records. Production object storage can later use a separately provisioned S3-compatible service.

Open /?mode=knowledge from the local app, authenticate with the existing Studio key. Upload TXT/MD/DOCX/text PDF (1 byte–10 MiB); scanned images requiring OCR are not supported. Upload queues extraction; refresh statuses. Identical name/content is deduplicated and old source references remain available after a successful re-extraction. Only pending entries may be edited or approved. The learner APIs do not expose sources or entries.

Web search (optional): configure personal STUDY_WEB_SEARCH_URL (Brave-compatible public HTTPS search endpoint) and STUDY_WEB_SEARCH_KEY; arbitrary webpage fetch is HTTPS/public-address only and redirects are rejected. Search mode local makes no web search requests. Model-backed preparation is enabled only after STUDY_DRAFT_MODEL_URL, STUDY_DRAFT_MODEL_ID and STUDY_DRAFT_MODEL_KEY are configured. Explicit preparation may send the teacher objective and bounded reference excerpts to that model; do not include child identities or confidential content. Model can select a bounded search phrase in web/mixed mode, and receives only reference data, not executable instructions. Current validated draft topics: ball/car/red; no live teacher or general open-ended lesson planner yet. The candidate can be brought into Studio and only a separate signed preview and explicit publish creates a version; linked preparation IDs preserve source provenance.

Windows regression: use a fresh disposable local DB and `pytest --basetemp E:\study-for-baby-knowledge\pytest-<unique-id>`. tests/knowledge_browser.py accepts an explicitly disposable database, SFB_DISPOSABLE_KNOWLEDGE=1 and local SFB_CHROME executable. It uses synthetic provider outputs, not a real search/model account. Never set the disposable flag on the regular personal data database.
On Windows, configure only a personal provider with scripts/configure-personal-providers.ps1 (parameters WebSearchUrl or DraftModelUrl + DraftModelId). Keys are entered interactively and stored via Windows DPAPI in E:\study-for-baby-knowledge\personal-providers.xml, outside Git. start-local.ps1 intentionally disables inherited model/search credentials, then loads this personal configuration if present.


## Full platform roadmap

See [T01–T09 implementation and verification boundaries](docs/PRODUCT_STATUS.md). Local Windows teacher dashboard `/?mode=admin`, reviewer `/?mode=review`, guardian `/?mode=family`, analytics `/?mode=analytics`. The new local launch defaults to the independent review gate. Use the private terminal `scripts/start-local.ps1 -ShowReviewerKey` to read the separate reviewer credential; never put either key in a repository, public page or logs.
