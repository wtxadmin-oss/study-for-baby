# 独立 HTTPS 家庭试点部署

这是受邀请的小规模家庭开发试点方案，不是已上线的公共儿童服务。本机 E 盘继续是独立开发数据；不允许连接公司服务器、转发真实 E 盘 PostgreSQL 或把 API 密钥写到 Git、静态页面或浏览器。公网试点使用全新数据库与资产卷，仅先创建合成测试家庭。

## 服务边界

`手机 HTTPS → 受信反向代理（限流） → 127.0.0.1:8000 React + FastAPI → 私有 Docker 网络 → PostgreSQL`

`/data` 持久包含 `objects`、`materials`、`family-media`、`open-readers`、`narration`。应用以非 root 运行。PostgreSQL 不映射端口，应用只映射宿主 loopback。反向代理在同一宿主机运行，申请正常域名证书、设置上传体积/请求频率限制，不开放数据库；转发原始 Origin 与 WebSocket，禁止跨站复用认证。不要将应用端口绑定到公网。需要独立账号与 TLS 的托管数据库时，改用托管平台密钥配置，而非复用本地 DB。

## 启动前

1. 准备你自己的独立 Linux 宿主/云主机、Docker Compose、域名及 HTTPS 入口。不需要给公司 Windows 安装 Docker。先确认宿主资源和费用，未授权不购买。
2. 在私有环境配置（不要提交 .env）中设置 `SFB_DB_PASSWORD`、`STUDY_EDITOR_KEY`、`STUDY_REVIEWER_KEY`：分别使用长度至少 32 的随机 URL-safe 值（`python -c 'import secrets; print(secrets.token_urlsafe(32))'`），三个值不同；`STUDY_PUBLIC_ORIGIN` 为实际 HTTPS 域名，无斜杠。注意 postgres 密码进入 URL，因此必须 URL-safe。
3. 可选的模型、语音和搜索用个人独立应用 API。开发用的 Token Plan **不能**作为公开试点的凭证；默认不配置模型即可用模板、私有原页、离线音频和设备回退验证。任何外部模型调用须先确认许可和额度。
   - 私有原书 AI 建议默认关闭（`STUDY_HOSTED_PRIVATE_SUGGESTIONS=0`）。有实际个人普通应用 API、明确授权及费用/隐私政策审核后，运营者才可改为 `1`。拒绝 Token Plan 端点、订阅密钥、local prototype 标志；家长每次还需单独确认将选定教育原页文字发送给第三方应用模型。请求最多 16 页、6,000 字符，输出最多 900 token；每家庭滚动 24 小时最多三次尝试，失败亦计入，且只允许一个进行中的请求。建议仅填入可编辑表单，绝不会自动发布。关闭后仍可完整手动备课。此前个人开发 API/数据库不转移到试点。
4. 从仓库根目录运行 `docker compose -f deploy/compose.pilot.yml config --quiet`（不把含凭证的 config 输出到日志）及 `docker compose -f deploy/compose.pilot.yml up -d --build`。仅迁移全新试点数据库，已有数据先完整备份和恢复演练。
5. 配置反向代理 HTTPS、登录限流、上传及 WebSocket；先测本地 `/api/health`，再测域名。禁止公开裸 HTTP 或数据库端口。

## 发布前硬门槛

- 确认源代码版本和完整数据库/五类资产清单的可恢复备份；无生产信息进入测试。
- 使用两个独立家庭和一个教研账户逐项检查登录、权限隔离、合法教材/素材、完整单元发布、原页和 Momo 配音、学习事件去重、复习、退出/重启恢复。未授权的家庭不能读取其他家庭的教材、媒体、课堂。
- 在真实手机 HTTPS 页面验证一次手势上课、真实听音、摄像头权限拒绝/同意、后台返回和跨设备续课；不把浏览器事件等同儿童真实表现。
- 正式对外服务前单独落实身份、保留/删除政策、登记同意、限流、监控、告警和长期恢复演练。此模板本身不证明公网部署或联调成功。

### 语音练习的上线前检查

默认独立试点仍不配置 ASR；已有 TTS 不代表 ASR 已接通。可选语音练习只在获得当前家庭服务端授权、并经过本次确认后录制最多 5 秒。授权等待、录制、Blob 转换和连接尚未发送时，切换到后台、离开页面或取消录音都会作废这次操作并释放麦克风；返回后须再次主动开始。已发送的音频无法由客户端撤回，迟到转写不会覆盖新操作。转写结果可编辑，点击确认仅记录未验证的表达练习，不证明发音正确。真实手机及正式 ASR 服务需另行验收，当前不是实时双工对话。用 `tests/speech_capture_browser.py` 运行无真实麦克风及外部服务的生产前端浏览器回归。


## 专用 HTTPS 代理与真实视频验收

对于单独的试点主机，可使用仓库附带的 Caddy 配置（已验 Caddy 2.11.9）。不要替换其他产品的代理配置，亦不要把数据库端口、内部应用端口或 E 盘暴露到公网。

- `deploy/Caddyfile.pilot` 为专用进程入口，默认绑定 loopback，后台管理端口关闭，不自动监听 HTTP 跳转端口。实际已获授权的试点由运维配置独立域名、可信证书、入口绑定、访问控制及限速，再明确开放相应 HTTPS 端口。`STUDY_PUBLIC_ORIGIN` 与应用完全一致；上游 `SFB_HTTP_PORT` 默认为 8000 且仅监听 127.0.0.1。
- `deploy/Caddyfile.pilot-routes` 为可复用的请求路由；精确匹配家庭媒体（32 MiB）、原书 PDF（10 MiB）、教研知识文档（14 MiB）、教研素材（7 MiB）的整包上限，其他请求 2 MiB。预留 multipart 元数据空间；原有应用文件上限分别仍为 30/8/12/5 MiB。未配置其他缓存插件，不对私有 API 媒体做共享缓存，也不取消原文件校验。
- 使用专属 Caddy 进程时，请先执行 `caddy validate --config deploy/Caddyfile.pilot --adapter caddyfile`，再通过该配置启动 `caddy run`；系统服务、域名证书与入口的生产配置另行审批。HTTP/1.1 客户端如果收到提前拒绝仍持续发送超大请求，可能遇到连接重置；先检查内容大小，不无限重试。

### 隔离回归（不面向公网）

`tests/pilot_https_media_browser.py` 使用真实 Chromium、Caddy、PostgreSQL 和 ffmpeg。先构建前端；只在独立临时目录启动专用 PostgreSQL `127.0.0.1:25592/sfb_native_test`，其 `pgdata` 必须在 `SFB_PILOT_WORK` 目录下。回归自己启动/重启 loopback API 18090 和 HTTPS 18443；重启该数据库前核对实际数据目录与端口。运行前确保这两个应用端口未使用。

环境变量：`SFB_DISPOSABLE_PILOT=1`、`SFB_PILOT_WORK`、`STUDY_TEST_DATABASE_URL`、`SFB_PILOT_PGDATA`、`SFB_PILOT_PGCTL`、`SFB_PILOT_CADDY`、`SFB_PILOT_OPENSSL`、`SFB_CHROME`，以及 PATH 中的 ffmpeg。测试目录须有新生成的 `tls-cert.pem`、`tls-key.pem`（短期自签名，仅包含 IP SAN 127.0.0.1）。可使用 OpenSSL 生成；不用安装全局 CA。Python 使用该测试证书验证 TLS，Chromium 仅为该证书的公钥 SPKI 设置测试例外，不使用全局忽略证书错误。外部提供方、实时联网和实际家庭数据均未参与。执行 `python tests/pilot_https_media_browser.py`。

验收覆盖大于 1 MiB 的合成 WebM 浏览器上传、应用 30 MiB 限制与代理整包限制、拒绝后不留孤立文件或重复记录、真实视频解码和拖动、授权 206 原始字节匹配及 no-store、陌生家庭/无 Cookie 拒绝、新浏览器家庭登录恢复原课堂、独立 PostgreSQL 和 API 重启、刷新后只保留一次观看观察。关闭的语音/视觉能力不可借 WebSocket 启用。此演练不是真机手机、真实教材授权、真实公网证书/流量或完整语音可用性验收。原始文件每次范围读取均重新校验；局域本机响应耗时不代表外部手机拖动体验。


配对原书的 HTTPS 门槛也纳入同一回归：使用一对合成 PDF 和另一合成家庭，通过已校验证书的 TLS 转发真实浏览器准备请求，再故意丢弃回执及任务查询；同标签页重载并重新打开固定配对，验证仅恢复一个原任务（没有再次自动提交），确认前没有课程，明确确认后发布家庭私有版。两独立浏览器在同一家庭继续固定课堂，另一家庭无法读取任务和原页，理解题及原练习册记录分开。测试仅在 loopback 及合成资料进行。

独立教研和审核员也纳入同一 HTTPS 回归：教研保存草稿、完成演练并提交，不得直接发布或使用教研凭证审批；独立审核员读取快照、批准后按 V1 测试、V2 灰度、V3 正式顺序发布，只有正式版进入普通目录。真实浏览器分别进入一次性邀请，保存版本与课堂身份；暂停后既有未兑换邀请失效，禁止新签发测试、灰度或正式邀请，已有课堂仍可重启后继续原版本。重新开课后可另发邀请；审核员使用独立请求头凭证，而非教研 Cookie。此项仅验证本机合成课程，不代表公共试点已开通。

### 单次邀请弱网恢复

受邀入口点击前在当前浏览器标签页的会话存储生成并保留独立随机开启证明；刷新页面不自动发起开课。点击“继续受邀课堂”使用相同证明和原邀请，若首次请求未送达则首次进入，若已提交则在 15 分钟内返回同一已创建课堂及稳定的 HttpOnly Cookie，不重开课。成功绑定课堂历史后清除暂存证明。邀请本身仍只可兑换一次；原始链接、另一独立浏览器或不匹配证明均不能恢复已创建课堂。数据库只保留服务器独立随机种子和已提交的课堂关联、Cookie 哈希，不保存原始证明或 Cookie 值。恢复窗口不延长既有课堂访问期限，不重新启用暂停前未兑换的邀请。

028 迁移新增关联及每邀请独立服务端种子，已使用的旧邀请没有关联，仍不可再次兑换；仍有明确固定版本的未使用旧邀请可按新入口首次进入；正式链接无固定版本时见下节。回滚前先按 RECOVERY.md 备份并演练，仅对明确独立的试点数据库迁移。不要在日志、URL、截图或静态站点中披露邀请或开启证明。真实 TLS 回归分别模拟请求未到达、服务器提交后未收到任何响应头、收到真实 Set-Cookie 但响应体不可解析，均刷新后由明确点击恢复；提交后暂停/重启仍只恢复原课堂，另一浏览器被拒、只保留一个课堂和一次学习事件。这不是实际公网/物理手机弱网测试。

### 正式邀请与开课状态

教研工作台生成正式邀请时提交当前所选版本，服务端在同一课程锁内核对版本与开课状态，再写入固定发布版本。页面忘记刷新、已被另一审核发布更新时返回 409，不会悄悄签发新版。新正式邀请在有效期内只可开启其签发版本，即使后续发布新版；测试、灰度仍固定各自版本。先前无固定版本的未兑换链接不可判断签发时版本，必须重新生成；已经进入的旧课堂或已绑定的弱网恢复不受影响。

暂停开课撤销所有未使用的邀请，包括测试、灰度、正式。新审核正式发布及历史版重新发布只更新正式版本，不解除暂停；已有课堂保留旧版本。操作员须明确恢复开课，随后生成新版邀请。清理历史暂停期间异常签发的链接后才恢复；对已开放课程重复恢复不会撤销随后正常签发的邀请。真实 TLS 演练连续审核发布 V3、V6、V9，V3 旧链接在 V6 发布后仍进入 V3，陈旧教研页无法误签 V6，暂停后发布 V9 仍不开放，实际 PostgreSQL/API 重启后仅显式恢复才能进入 V9。

### 本机英文原书语音求助验收

仅在原书阅读页且个人电脑本机离线麦克风服务已授权时，显示单次求助按钮。受限自动回应不等于普通录音确认，不是评分或连续双工；默认公开/手机站没有此本机能力，只提供文字和按钮。tests/momo_voice_request_browser.py 使用实际 PostgreSQL、Chromium、固定本机 ASR 模型和人为生成的英文文件（不是儿童录音），明确设置 SFB_DISPOSABLE_FAMILY_AUTHORING=1、SFB_NATIVE_MOMO_REQUEST=1、SFB_MOMO_REQUEST_WAV、SFB_MOMO_REPEAT_WAV、SFB_MOMO_NOISE_WAV 及既有本地模型、可执行文件哈希环境。以本机英文 TTS 分别生成 “Momo, please wait.” 和 “Momo, please repeat.”，在 5 秒片段前添加短静音、末尾补静音，重复至约 45 秒并输出 PCM 48kHz 单声道 WAV；噪音文件独立低幅合成，不引入外部服务。测试通过真实离线服务，教师输出由浏览器测试回调观察，不说明人耳实际听音或模型识别普遍准确。

### 可选：独立私有 HTTPS 试点服务器英文转写

默认关闭。只在独立、受邀请的私有试点和明确配置的 HTTPS 入口验证，不是公开语音服务。家长档案的“本机离线录音转写”不会继承到此方式；另行勾选“允许私有试点服务器离线转写”，每次录音仍明确告知最长 5 秒、目的地是私有服务器、不是手机本地、无外部语音模型、不保存录音/转写、不评分。未启用/未授权/退出家长身份/试点票据过期时保留图文快捷互动，不退回外部语音服务。

仅在受控运行宿主完成依赖校验后配置以下环境：

- STUDY_PILOT_MODE=1、STUDY_PUBLIC_ORIGIN 为专有 HTTPS 域名（无尾斜杠）、STUDY_PILOT_PRIVATE_LOCAL_ASR=1。
- STUDY_LOCAL_CLASSROOM_ASR=1、STUDY_LOCAL_ASR_ENABLED=1，以及固定绝对路径的 STUDY_LOCAL_ASR_EXECUTABLE / STUDY_LOCAL_ASR_MODEL 及各自 _SHA256。个人媒体长音频转写仍禁止在 pilot/public 环境启用；这里只允许原书、跟读、原练习册和独立授权的文字选择题短录音。
- Caddy 和应用共同持有独立随机 SFB_PRIVATE_ASR_EDGE_KEY（43–128 个 URL-safe 字符；至少 32 字节随机数），仅通过服务器受保护环境设置。Caddy 专用路由覆盖任何客户端提交的同名内部请求头，不将其作为客户端凭证，也不返回响应。不要将此值写入仓库、站点、调试截图或访问日志。
- 后端内部地址仅对专有反向代理可达，原始 Host 和 HTTPS/WSS scheme 必须精确匹配已配置 origin；反向代理的 forwarded header 信任范围仅设真实代理地址，绝不设通配。原 E 服务仍保持 loopback，不修改防火墙或暴露任何端口。

每次确认后家长路径签发 2 分钟、一次性的随机票据（数据库仅保留摘要），绑定当前家庭会话、课堂 cookie 摘要和当前未计分活动；票据消费与授权核对在事务中进行，模型调用返回前再核对家长会话及档案授权。撤回会删未用票据，退出会话级联删除；另一家庭、无房间 cookie、旧票据、错误 Origin/Host、直接伪造入口不得调用模型。浏览器获取票据失败时不启动麦克风。浏览器只协商明确的 WebM/Opus、Ogg/Opus、MP4/AAC-LC 录制格式；不使用浏览器不确定的默认编码。不兼容时在授权前提示文字/快捷按钮，录制过程中报告的格式与选择不符则停止且不发送；后端仍按实际容器与音频编码严格探测，不依赖 MIME 声明。029 迁移为独立授权字段默认 false 和短期票据表；先在隔离数据备份恢复环境验收，真实 E 库不切换。票据不作为长久备份恢复凭证，重新进入由家长签发新的票据。

真实功能验收：tests/pilot_private_speech_browser.py 仅用内部测试域名、短期测试证书的准确 SPKI、Caddy、390px Chromium、合成 PDF/英文 WAV、真实 PostgreSQL 及固定 Whisper 文件，验证关闭默认、旧本机同意不继承、实际独立家长同意、真实 WSS 离线指令、一次票据、撤回/退出后拒绝、伪造来源、跨家庭和外部服务禁用。可用 SFB_PILOT_RECORDER_TEST=mp4 验收实际 Chromium 生成的分片 MP4/AAC-LC、编码不匹配和构造器失败；默认 webm 验收真实 WebM/Opus。SFB_PILOT_RECORDER_TEST=webkit 是当前 Windows Playwright WebKit 不提供 MediaRecorder 的真实回退验证，不代表 Safari/iPhone 的录制能力；独立测试浏览器允许测试证书，Python 仍校验证书。如合成语音未被识别为明确称呼 Momo 的指令，可用 SFB_PILOT_UNMATCHED_REQUEST=1 与明确含 wait 的未匹配录音验证安全回退（只展示待核对转写，不自动执行；用户显式输入 Please wait. 再回应），不是自动语音指令验收。实际 Safari 录制与 Ogg/Opus 真机链路仍待验。此为独立回环验证，不是公开服务、真实证书/域名或物理手机；现有 Compose 默认不启用此功能，尚未验证 Linux 容器的模型装载与可信代理部署，不应仅凭此测试开放公网。

教研概览分别显示外部语音、本机离线语音和私有试点离线语音的实际入口配置状态；私有模式锁定时外部语音不显示已启用。不展示代理密钥或模型路径。取消等候票据也不会打开麦克风。

### 私有试点文字选择题语音确认（迁移 036）

仅在上述私有 HTTPS ASR 已正确配置且当前档案额外勾选「允许私有试点服务器语音选择题确认」时显示。与现有本机选择题及试点未计分录音授权互不继承；关闭服务后仍能撤回旧授权。家长的路径限定 Cookie 签发独立 `/api/family/classrooms/{sid}/private-choice-speech-ticket`，课堂 Cookie 消费 `/api/classrooms/{sid}/media/choice-speech` 的单次票据。旧未计分票据无效；当前活动、授权版本、家长会话和精确来源必须仍有效。撤回再重新授权不会让旧转写恢复。浏览器明确提示目的地，不默默改变为本机或外部语音；只有儿童确认可见选项才按原事件计分。

使用同一独立 TLS 回归脚本 `tests/pilot_private_speech_browser.py`，在既有隔离配置上额外设置 `SFB_PILOT_CHOICE_SPEECH=1`、`SFB_MOMO_REQUEST_WAV` 指向合成 PCM 48kHz 单声道英文 “The book is on the table.”（补静音到约 5 秒），默认实际 Chromium WebM/Opus。验证授权隔离、TLS/WSS、识别后核对及确认、取消、重放拒绝、撤回和普通点选；不使用真实孩子或商业教材、不调用收费服务。实际 iPhone/Safari、服务器容器与正式外部域名仍需分别验收。

### 独立教研员 / 审核员账号（迁移 037，默认关闭）

仅用于已配置 HTTPS、独立 PostgreSQL 和强制审核的受邀试点。环境变量 `STUDY_PILOT_NAMED_STAFF=1` 开启；同时必须 `STUDY_PILOT_MODE=1`、`STUDY_REQUIRE_REVIEW=1`。现有共享教研/审核密钥和旧共享 Cookie 不再是登录凭证；保留高熵随机 `STUDY_EDITOR_KEY` 作为服务端预览签名根密钥，不发送给员工。Compose 仍要求既有随机配置密钥，但命名账号模式不使用共享审核密钥认证。默认保持旧本机和试点行为，不自动切换正在使用的部署。

**独立试点服务的可信运维终端**配置明确的 `STUDY_DATABASE_URL` 后先执行迁移，再分别创建教研员和审核员：

```bash
cd backend
python migrate.py
python manage_staff.py --confirm-independent-pilot issue editor "Teacher A"
python manage_staff.py --confirm-independent-pilot issue reviewer "Reviewer B"
python manage_staff.py --confirm-independent-pilot list
python manage_staff.py --confirm-independent-pilot revoke <staff-uuid>
```

容器中在 app 的 `/app` 目录使用相同 Python 命令，不需要到公司或真实 E 盘数据库执行。命令必须有独立 DSN、三项模式配置及明确确认；issue 会生成随机个人凭证，仅首次在可信终端返回，数据库只保存哈希。请运维人员通过安全私有渠道分别交付；不要写入 Git、命令参数、网页、公共日志或截图。list 只返回别名、角色、ID、创建和撤回状态；revoke 使该账号所有已登录会话失效，若需替换凭证创建独立新别名。账号不是实名认证、不支持自行注册；先创建独立运维人员管理的至少一个教研和审核账号，再开启试点入口。教研工作台 `?mode=studio` 登录独立教研凭证，审核台 `?mode=review` 登录独立审核凭证。教研只能送审，不能直接发布；审核只能处理已归属个人账号的送审记录。审核前置、发布顺序和原课堂版本锁保持原规则。旧共享审核记录不自动附会到任何人员，若需继续发布需重新演练送审。旧版回滚通过更新前完整备份，不将新版数据交给旧程序冒充已兼容。备份含凭证哈希和审核归属，属于敏感数据。恢复较早备份可能恢复旧账号状态或有效会话；重新开放前必须清理恢复库的 staff_sessions（以及旧模式 studio_sessions），复核并重新应用备份后发生的撤回记录。不要直接开放恢复库。

验收：`tests/pilot_named_staff_browser.py` 复用既有临时 TLS/PG 配置，使用独立测试域/证书、合成课程和独立账号。真实 HTTPS 登录、角色拒绝、另一教研凭证无法复用预览、同一发布幂等且不改归属、撤回/退出、API 重启和 V1/V3 固定课堂实测；物理设备、实际员工运营、外部域名信任、SSO 与生产安全策略仍需单独验收，未启用真实试点。

#### Original pupil-book classroom activities

The optional classroom-activity lane uses the same private pupil-book revision but a distinct activity kind, page route and ungraded evidence. Listening activities with a numbered printed marker can be explicitly added and bound to an owned unmodified WAV/MP3 (or marked missing). The activity label must include its own printed locator. Page-reading audio and homework audio are separately bound and cannot automatically unlock this activity. Playback is only a non-scoring observation. No additional service, proxy exposure, provider or migration is needed. The family still reviews original PDF labels, hints, activity order and the actual matching recording before publication. As with other new workflow kinds, take an independent pre-feature backup before publishing the first course that uses it; an older application version cannot interpret that course.

Run `tests/pupil_activity_browser.py` alongside the existing paired-source browser tests with a disposable PostgreSQL instance and the built frontend. The optional `SFB_PUPIL_ACTIVITY_TLS=1` mode requires the same isolated `SFB_DISPOSABLE_PILOT=1`, `SFB_PILOT_WORK`, `SFB_PILOT_PGDATA` (port 25592, database `sfb_native_test`), `SFB_PILOT_OPENSSL`, `SFB_PILOT_CADDY` and dedicated self-signed fixture certificate used by the HTTPS acceptance scripts. Set `SFB_PUPIL_ACTIVITY_LISTENING=1` for the listening lane: import a numbered candidate without auto-selection, upload synthetic WAV, explicitly bind it, save/reopen/re-review, use the same private HTTPS origin, verify actual player pause and ended callbacks, and recover exact ungraded evidence. Add `SFB_PUPIL_ACTIVITY_MP3=1` for the same synthetic test using a locally encoded MP3 (FFmpeg). The recovery bundle includes the independent original audio pin. The browser verifies HTTPS using the exact test certificate, secure scoped classroom cookies, original page rendering and attempted/skipped evidence; no real child, publisher content or live customer deployment is part of this test.

#### Original-page three-turn private teaching conversation (migration 038)

Use the existing native offline configuration and the separate learner voice grant for either the same computer or the explicitly enabled private HTTPS pilot. The additional read-only room/phase-bound conversation capability reports the current consent revision only to that room. A fresh per-turn capture requires it, the existing guardian ticket when remote, and explicit user acknowledgement; speech is not retained. Apply migration 038 before running the new app. It preserves both existing ungraded consent booleans; any subsequent consent update increments its respective revision, so a withdrawn/re-granted permission cannot revive an earlier capture or draft. Pre-release full backup/independent rollback is required for the old app. The typed three-turn helper is always local and never calls a provider. This mode does not alter the frozen source/course, original audio or scored completion.

With the existing disposable TLS fixture settings, `SFB_PILOT_CONVERSATION=1` selects the real native-WSS conversation lane of `tests/pilot_private_speech_browser.py` (use a synthetic phrase WAV such as “The book is on the table.”). It tests multiple explicit captures, confirmation, revoke/re-grant, pause/resume, hidden and closing cleanup, and independent page events. Real phone audio and production account/privacy operation still need independent acceptance.

### 可选：私有 HTTPS 家长扫描教材识别（迁移 039，默认关闭）

这是一条独立的**家长备课**入口，仅处理当前已认证家庭有权使用的已上传 PDF 原页；不是儿童摄像头识别、手机本机 OCR、公开 OCR 平台或连续语音。只返回待核对英文草稿，家长必须对照原图另行确认才能保存。文字与原页不发送给外部模型，不替代出版社课文或答案。已授权扫描 PDF 的页数、大小、渲染尺寸、字符与 20 秒 OCR 进程上限沿用本机限制；原件哈希、模型和可执行文件摘要必须匹配。

仅在**独立受邀试点的运维宿主**确认本地 Tesseract 和 `eng.traineddata` 实际可用后配置：

- `STUDY_PILOT_MODE=1`、`STUDY_REQUIRE_REVIEW=1`、专有 `STUDY_PUBLIC_ORIGIN=https://...`（无尾斜杠）和 `STUDY_PILOT_PRIVATE_READER_OCR=1`。本机 `STUDY_LOCAL_READER_OCR` 不会自动启用此入口。两种模式不互相降级。
- `STUDY_LOCAL_OCR_EXECUTABLE`、`STUDY_LOCAL_OCR_MODEL` 分别是已验证的原生可执行文件和 `eng.traineddata` 绝对路径；各自 `_SHA256` 为独立核对的十六进制摘要。不要信任任意上传的程序或运行时。保留系统依赖的正常更新与校验。
- 独立随机 `SFB_PRIVATE_OCR_EDGE_KEY`（至少 32 字节随机数、43–128 个 URL-safe 字符），只放在专用 Caddy 与后端受保护的服务环境，同私有 ASR edge、教研员和审核员密钥均不同。专用 Caddy 路由仅在 OCR capability 和具体 OCR 页路径覆盖此请求头，其余路径剥离；不要传到浏览器。应用仅信任真实反代地址的 forwarded scheme（例如在同宿主 loopback 绑定的 Uvicorn 指定 `--forwarded-allow-ips=127.0.0.1`），不开放内部端口。实际外部监听、访问控制、真实证书和宿主仍需单独授权/验收。
- 迁移 039 后，私有 OCR 每家庭滚动 24 小时最多 60 次尝试，整个试点最多 240 次；认证、明确目的地和原页范围通过后，忙碌/失败也计入以防不断重试。仅保存家庭 ID 和尝试时间，过期行在下次尝试时清理，不记录原页、识别文字或儿童身份。数据库非阻塞工作锁与本地原生 OCR 单槽共同防止同一试点数据库内多进程并行提取。授权失效、原件删除或配置关闭会拒绝迟到结果，人工输入校对仍可使用。

默认 Compose 镜像当前没有配置 Tesseract、该密钥或此开关。上述配置经过独立 Linux **原生** FastAPI/PostgreSQL + Caddy 的实际回环 HTTPS 验证；不要理解为 Compose OCR 镜像、物理手机或公网上线已经验收。部署容器必须在专有环境另行安装并验证运行时、持久卷和代理信任范围，再验收。任何失败都保留人工校对，不退回外部模型。

验证入口 `tests/pilot_private_ocr_browser.py`：与既有独立 Caddy 试点回归相同的 25592/sfb_native_test 环境及隔离数据目录，TLS 证书 SAN 包含 sfb-ocr.test 和 127.0.0.1，显式 `SFB_TEST_OCR_EXECUTABLE` / `SFB_TEST_OCR_MODEL` 指向本地 English Tesseract。只使用合成扫描学生用书、配套练习册和合成家庭，实际确认/取消、错误代理及其他家庭拒绝、识别草稿不自动保存、原书理解与原练习册分别验收。不开启儿童语音或外部提供方。

### 可选：私有 HTTPS 家长原音选段转写（迁移 040，默认关闭）

适用范围是**配对原书与配套练习册的家庭补充原音**；家长在已上传、自己有权使用的音/视频中选定音轨及 0.1–90 秒的时间段，单独确认处理目的地；不会自动分析整段长视频、调用外部模型或启动儿童麦克风。最多三个依时间排序、不重叠的审核片段/累计 180 秒。旧本机转写仍走原路径；独立媒体课堂的转写、合并、自动编课在试点仍关闭。

在受邀独立试点的原生 HTTPS 运维宿主明确启用：

- `STUDY_PILOT_MODE=1`、`STUDY_REQUIRE_REVIEW=1`、`STUDY_PUBLIC_ORIGIN=https://...`、`STUDY_PILOT_PRIVATE_SOURCE_ASR=1`。
- `STUDY_LOCAL_ASR_ENABLED=1` 以及已独立校验的 `STUDY_LOCAL_ASR_EXECUTABLE` / `STUDY_LOCAL_ASR_MODEL` 绝对路径和对应 `_SHA256`。英语模型、固定 CPU 处理，120 秒转写限时，FFmpeg 原样校验；可信本地程序并不等于 OS 沙箱。模型目录需允许受限运行账号创建临时 WAV/JSON，正常处理结束后清除；实际宿主需在私有文件系统隔离，并配置异常退出后的清理和磁盘限制。
- 独立随机 `SFB_PRIVATE_SOURCE_ASR_EDGE_KEY`（至少 32 字节随机数、43–128 个 URL-safe 字符，与教研、审核、儿童 ASR、家长 OCR 密钥都不同）。Caddy 仅在能力询问与配对原音的 transcribe/segment/review 精确路由覆盖请求头、其他路径剥离；仅可信代理可达内部 API，原始 Host 和 HTTPS scheme 必须匹配专有 origin。不要向浏览器发此密钥。
- 迁移 040 保存家庭 ID、尝试时间及处理毫秒数，不保存草稿原音、转写结果或儿童数据。滚动 24 小时每家庭最多 36 次/累计 30 分钟、试点总计 144 次/120 分钟（识别、选段复听 PCM 核对、固定审核时重新核对均计入；忙碌及失败也计入），以 PostgreSQL 锁串行计量并单槽执行私有原音操作。未审核的签名草稿仅对当前家长会话、原件及模型版本有效，最长 30 分钟，退出或重登失效；本机和其他备课入口不能兑换。家长确认后才产生原有不可变审核版本，可在关闭转写后继续使用。没有能力或额度时保留已有审核版本和原音素材，不自动降级到其他服务。

独立测试入口：`tests/unit_voice_browser.py` 的 `SFB_UNIT_VOICE_TLS=1 SFB_UNIT_VOICE_SERIES=1 SFB_UNIT_VOICE_PRIVATE_PILOT=1` 模式，要求既有 25592/sfb_native_test 独立 PostgreSQL 和临时 TLS/Caddy 配置、原生 Whisper 与哈希、实际 Chromium 390/320 宽度。使用两段合成英文音频，验证选段确认/取消、旧入口禁用、跨家庭/代理/会话的拒绝、家长复听审核、配对课堂发布、刷新恢复和每段未计分观察。仅用于回环 TLS；实际 iPhone、真实证书以及长期运行环境仍需单独确认。默认 Compose 没有启用这些选项或配置本地 ASR 运行时。

## 原生 Linux 单机交付（不需要 Docker）

适用于自己控制的独立 Linux 主机、非 root 专用运行账号、Python 3.12+、Node/npm、FFmpeg/FFprobe、PostgreSQL 原生完整工具链、Caddy。**这条交付入口默认不开放任何公网端口**：自建 PostgreSQL、FastAPI 和 Caddy HTTPS 都仅监听 127.0.0.1；不连接现有数据库、公司服务器、E 盘、Token Plan 或第三方模型。它是受邀试点的可复现起点，不是公网已上线。实际公网域名、可信证书、外部接入、限流、防火墙、长期进程监督、真实家庭和设备同意必须有独立授权和上线验收；不要把私有 Caddy/数据库端口直接暴露或以不安全隧道绕过这些门槛。

### 1. 固定版本，新建隔离试点

先在独立 checkout 拉取确认的提交 SHA，安装 Python 虚拟环境依赖并准备前端 `npm ci`（确保 `prepare:vision` 能验证固定本地资源）。自己的 TLS 证书/私钥由运维提前准备，完整可信证书链才可作真实域名验收；回环演练可用短期自签证书及显式同一测试 CA，仅在该测试客户端信任。以下目录和端口均是示例；根目录必须不存在、父目录已由专用账号控制且不能是链接：

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -r backend/requirements.txt
(cd frontend && npm ci)
python scripts/native_pilot.py init \
  --root /srv/sfb-pilot \
  --revision "$(git rev-parse HEAD)" \
  --origin https://127.0.0.1:8443 \
  --pg-port 25432 --http-port 18000 \
  --pg-bin /usr/lib/postgresql/18/bin --caddy /usr/bin/caddy \
  --cert /home/sfb/pilot-cert.pem --key /home/sfb/pilot-key.pem \
  --ca /home/sfb/pilot-ca.pem --confirm-new-independent-pilot
```

`init` 严格检查 Git 提交和 tracked 文件、专用端口，重新构建必需视觉资源的生产前端；从提交归档后端和代理规则到私有根，封存全部运行文件摘要。只创建全新的本机 PostgreSQL cluster，随机独立管理员与普通应用角色、独立 DB `sfb_pilot`，强制 SCRAM、仅 TCP 回环（不创建共享 Unix socket）；启动后校验实际数据目录/cluster ID，迁移到该提交的准确 ledger，再关闭。正式密钥和独立代理密钥自动生成到 0600 的 pilot.json（不出现在命令行、网页或日志）。根目录及五类资产仅专用账号可读写。运行配置从明确白名单生成，拒绝继承 PGHOST/PGSERVICE、模型/搜索/TTS 等配置；普通外部提供方默认不启用。若初始化中断，不重用残留目录、不自动删库，人工检查私有 logs，并改用全新目录。不要手工改 seal/cluster ID 或迁移记录。

### 2. 启动、账号与状态

```bash
python scripts/native_pilot.py check --root /srv/sfb-pilot
python scripts/native_pilot.py serve --root /srv/sfb-pilot
# 上述命令前台运行；另一个私有终端执行：
python scripts/native_pilot.py status --root /srv/sfb-pilot
python scripts/native_pilot.py staff --root /srv/sfb-pilot issue editor "Teacher A"
python scripts/native_pilot.py staff --root /srv/sfb-pilot issue reviewer "Reviewer B"
```

check 校验封存文件、TLS、明确启用的离线依赖，不启动数据库/服务；serve 先校验独立 cluster、非超级用户、准确迁移 ledger，拒绝端口已占用、重复启动、未知旧版/新版数据库或篡改文件，**不自动执行升级**。独立 Caddy 通过精确路由规则转发到 loopback FastAPI（只信任 127.0.0.1 代理）。真实 TLS health + no-store 通过才打印 READY（不是手机公网 URL）。Ctrl-C / SIGTERM 只关闭此进程拥有的代理、API 和本机专属 PostgreSQL。异常退出时先检查本试点日志和 PID 文件，不清理其他服务。长期运行需独立运维监督；不是自动注册系统服务。个人教研/审核凭证仅在私有运维终端首次输出，每次独立发放；共享启动密钥不是登录凭证。家长凭证在教研工作台创建，默认没有真实家庭。

### 3. 可选原生 OCR、ASR

默认三个私有能力全关。初始化时可显式传入 `--offline-config /secure/pilot-offline.json`（需由运行账号拥有、0600），字段严格如下，省略未启用的 OCR 或 ASR 项；两个 ASR 开关均不需要则省略 `asr`。使用实际绝对路径、独立核验的 64 位 SHA-256 字符串，例中的占位符不可直接使用：

```json
{
  "ocr": {"executable": "/path/to/tesseract", "executable_sha256": "<sha256>",
          "model": "/path/to/eng.traineddata", "model_sha256": "<sha256>"},
  "source_asr": true, "child_asr": false,
  "asr": {"executable": "/path/to/whisper-cli", "executable_sha256": "<sha256>",
          "model": "/secure/model/ggml-tiny.en.bin", "model_sha256": "<sha256>"}
}
```

启动前逐一核对运行时摘要；ASR 模型目录须专用账号 0700 可写以存放短期临时文件，设置磁盘限制和异常退出清理。启用家长原音不启用儿童麦克风；开启儿童模式仍须由家长逐档案授权、每次确认、有效房间票据。代理仅收到各专用入口密钥，不收到数据库、教研或审核凭证。禁止在配置中附带 API Key、非本地端点、公司资料。未测试可选能力的真实宿主不能直接用于真实儿童。

### 4. 停机备份与变更

```bash
# 在 serve 终端 Ctrl-C，确认它已退出
python scripts/native_pilot.py backup --root /srv/sfb-pilot --name before-upgrade
python scripts/native_pilot.py check --root /srv/sfb-pilot
python scripts/native_pilot.py serve --root /srv/sfb-pilot
```

backup 必须持有独占运行锁：若服务已运行直接拒绝，不自动停止它。仅启动自己的数据库，验证 cluster/ledger，核对原件引用、完整五类资产和 PG dump 的摘要；输出到根目录的全新 `backups/<name>`，验证后关闭数据库。备份敏感，只在专用私有存储保留并管理 retention。升级或恢复到新 release **必须另建独立恢复库和空资产根**，按 RECOVERY.md 验证完整备份、在独立环境演练升级及回滚，复核撤回授权和会话后才切换真实入口；启动器不进行原地迁移、自动切换或公共暴露。pilot.json、私有 TLS 及运维密钥不在数据备份内，需独立加密保存/按运维方案轮换。

验收入口 `tests/native_pilot_browser.py` 只允许显式一次性独立测试目录和端口（25593、18093、18443），新建集群、编译并封存开发快照、真实 TLS Chromium 390px、两独立家庭和教研/审核账号、合成配对原书与练习册、原步骤证据、重新启动 PostgreSQL/API/Caddy、复习数据以及实际备份。还测试运行时备份拒绝、篡改拒绝、继承模型/DB 配置不生效；可选 `SFB_NATIVE_OPTIONAL=1` 用独立固定的 OCR/ASR 文件实际识别合成扫描页与短原音。完整备份独立恢复、旧版回滚另由既有回归覆盖。外部端口、公网证书、实际手机真机和授权出版社材料仍是独立验收门槛。


### 标准 HTTPS 域名与本地端口必须分开

手机/浏览器的规范 Origin 是用户最终访问的地址：标准 HTTPS 443 必须写成 `--origin https://pilot.example.com`（不写 `:443`，无斜杠）；原生试点的 TLS 监听仍然只能为本机非特权端口，例如 `--edge-port 18443`。标准 Origin 未指定本地端口时默认为 8443；旧的非标准 HTTPS 地址如 `https://127.0.0.1:18443` 未指定监听端口时沿用 18443，已初始化的旧非标准端口配置也继续兼容。显式 `:443`、非规范大小写及尾斜杠拒绝初始化。三个本机监听端口仍必须各异且未被占用。

此设计不改变认证或授权：FastAPI 只接收真实规范 Origin，私有 OCR、ASR 与 WebSocket 还要校验真实 Host、HTTPS/WSS scheme 和专用边缘凭证。健康探针连接本机 TLS 端口，使用外部规范主机名作为 SNI 和 Host，完整验证证书；不把本机端口伪装成浏览器 Origin，也不改写浏览器发来的 Origin/Host。真实外部入口仍需独立批准并配置 TLS（例如将专用域名的 443 安全地转发到本机 TLS 端口，保留原始规范 Host、Origin 和 WSS）。原生启动器本身不会监听公网或绑定 443，不会自动发布域名。

额外验收 `SFB_NATIVE_STANDARD_HTTPS=1 python tests/native_pilot_browser.py`：独立测试域名 `https://sfb-pilot.test`，Chromium 仅将该域名的 443 连接路由到临时 Caddy 18443；浏览器地址、实际登录请求 Origin 与 WSS 保持标准端口省略。完整私有配对课堂真实登录、写入、重启恢复、独立复习和备份，并拒绝错误/缺失 Origin；与原非标准端口用例分别验证。另开 `SFB_NATIVE_OPTIONAL=1` 配置经校验离线运行时，验证实际 OCR、家长原音以及独立儿童语音授权的一次性 WSS 票据和合成成人英文录音（无真实孩子，无外部模型），错误 Origin 和重放拒绝，语音草稿不产生评分。这不是外部公网/真机验收，实际入口需另行验证后才能给用户链接。
