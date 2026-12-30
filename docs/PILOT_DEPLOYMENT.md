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
