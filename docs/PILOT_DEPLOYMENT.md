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
