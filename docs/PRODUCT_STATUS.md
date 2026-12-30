# Study for Baby — Full product implementation map

Personal project, isolated Windows E: development. No company services, credentials or data are used.

## Product boundaries

Three separate audiences use the same React/FastAPI modular backend: teaching Studio, learner classroom, guardian portal. PostgreSQL is the authority for immutable course releases, identity grants, learning events and due reviews. Local immutable content-addressed object folders store original teaching files/materials; this is not a running MinIO service. Providers are opt-in personal HTTPS services, never inherited from unrelated projects. Child media is processed only with explicit per-use confirmation plus the guardian's current server-verified consent; raw media/transcript is not persisted. This implementation is a local controlled release, not a publicly deployed children's production service.

## T01–T09 implementation

| ID | Implemented scope (current dev) | Remaining gates / gaps |
|---|---|---|
| T01 | Words, patterns, relationships, competency entries, versioned sources and approved publisher references; owned PDF native text or reviewed local English OCR, private media and English ASR one selected window (up to 90 s) or 2–3 independently signed disjoint windows (up to 180 s total), corrected or confirmed transcript cues, selected verified video frames and guardian descriptions, reviewed still-image source lessons, original bytes pinned | Licensed complete requested publisher unit, original pupil-recording exercise support, complex page layout / handwriting, multilingual and long multi-segment visual semantic analysis |
| T02 | Versioned ordered classroom workflow, guarded choices, reading every selected reviewed PDF page, referenced comprehension, ordered original-workbook activity list with scan region and optional pinned original audio; supplemental media-based exercises remain separate | Broader whole-unit types and competency mappings; no automatic publisher answer verification or pronunciation score |
| T03 | Teaching Studio step editor/rehearsal, approved assets, draft persistence, safe bidirectional activity ordering with explicit affected-branch repair, source preview, structural reachable-branch audit and manual rehearsal coverage; guardian paired unit editor with source evidence and original audio/scan review | Richer teaching authoring UX, animation assets, lesson simulator depth and teacher workflow evaluation |
| T04 | Durable bounded async authoring queue, optional consent-scoped model suggestions for 1–8 ordered original-page understanding checks; separate supplemental homework only for unpaired PDF units, guardian-reviewed private sources, durable revisioned paired-unit and ordinary PDF/range preparation drafts with safe cross-browser re-open and explicit re-review; same-tab opaque request and exact saved-revision recovery for both reader preparation lanes after lost request or response, deterministic template preparation and per-version source bindings; local OCR/ASR without providers | Automatic full-unit model plans for arbitrary verified materials, broader full-unit multi-source lesson preparation; actual original-workbook activities remain manually reviewed, not AI-generated, wider reviewed course set |
| T05 | Independent review, test → gray → formal, issue-version-pinned test/gray/formal invitations with stale-editor rejection and original-tab weak-network opening recovery, old sessions pinned; real Caddy TLS teacher/reviewer/browser V3/V6/V9 release and persistent pause tested; private family confirmation separate | Real multi-staff reviewer identities, release-cohort operational administration |
| T06 | Shared playback owner, animated cue states, exact room Back/Forward/refresh and stale family-room recovery, local device voice/text, guardian-controlled 5-second private offline ASR, editable transcript, exact local Momo requests (repeat/slow/help/wait/ready), guided passage-by-passage on the current approved pupil page with talking/waiting Momo and explicit next/previous passage requests; exact loaded-page and welcome-audio handoff before single automatic source narration attempt, separate explicit cloud option, no raw recording/transcript evidence; native Windows offline API/codec acceptance and explicit addressed English source-help turn (repeat/slow/help/wait), original-line collision stays editable; default-off private HTTPS server ASR with independent guardian consent and one-use exact-room ticket | Continuous duplex dialogue and richer teaching intent, real phone microphone/audibility, individual pronunciation validation |
| T07 | Approved local physical targets ball/book/cup/bottle/teddy bear; central single-object framing, continuous fresh-frame and spatial hold, explicit alternative-object confirmation, exact result guard, optional guardian-approved ball cloud snapshot, weak recognition remains unverified | Real handset camera and sufficient detection accuracy across objects and scenes; no unsupported category inference |
| T08 | Guardian and learner scope, consent, exact evidence, due 1/7-day retakes, review recovery/actual interval, alternate published exercises by approved competency, wrong-answer source recap, original-audio observation separate from attempts, recent original-unit progress per pinned classroom and separate retake, same-original private comprehension actual review intervals | Longitudinal family evaluation, differentiated exercise set, no inference of mastery from a single attempt; true multi-device test |
| T09 | Isolated real PostgreSQL tests, actual mobile-width browser, complete quiesced backup/restore incl pinned source bytes, tested native Windows PostgreSQL 18.7 independent build, old-schema migration and rollback; actual loopback Caddy TLS with route-specific request caps, 8,302,322-byte synthetic video native upload/seek, verified range bytes, family isolation, same-room continuation in two independent browser contexts across real PostgreSQL and API restart; actual TLS paired preparation acknowledgment loss, reload recovery, explicit confirmation and cross-browser pinned pupil/workbook classroom; actual independent HTTPS editor/reviewer staged release, version-pinned one-use invitations, all three opening network-loss boundaries, persistent pause and PostgreSQL/API restart | Actual E runtime cutover (native OCR dependency verified separately), physical phone test, independent persistent HTTPS backend and production identity, retention, operations; no account signup or paid provider without approval |

Status reflects implementation scope and does not equate simulated provider results with real provider validation. The local release keeps existing personal records and does not expose E-drive DB or third-party services. Real children are not needed for synthetic engineering tests.

## Local entry points

- /?mode=admin (teacher overview; login required)
- /?mode=studio (course editor, draft, materials, family provisioning, review)
- /?mode=knowledge (knowledge and AI authoring)
- /?mode=review (separate reviewer credential)
- /?mode=analytics (teacher aggregates)
- /?mode=family (guardian; learner records and reviews)
- / (learner)

Native Windows loopback: frontend 5173, API 8000, PostgreSQL 15432. Use scripts/start-local.ps1 to run migrations and API; frontend npm run build / npm run preview. The developer can read the personal Studio and Reviewer keys privately using -ShowEditorKey and -ShowReviewerKey; neither belongs in source control. Configure personal providers explicitly through scripts/configure-personal-providers.ps1, which stores encrypted Windows DPAPI settings outside the repository. Default external media/model integrations remain disabled. The release pipeline should not be skipped for real courses.

Cloud container recipe defaults to review-required policy, but actual public hosting and configured personal remote providers have not been deployed or verified. Set separate reviewer key and persistent private knowledge/material storage mounts before cloud use.

2026-12-22 integration: 72 PostgreSQL/backend tests passed after general topic support; production Vite build passed. The real Windows Chromium platform scenario covered repeated picture/speaking/listening, independent review, test/gray/formal release, guardian classroom, reports and analytics. The existing knowledge-center browser scenario also passed with real database and synthetic provider outputs. Actual provider and physical device validation remain open.

2026-12-23: Family-owned authoring joins T01/T04/T05/T08 to the same classroom engine, not a separate preview app. The family portal links a saved publisher reference or private media to a bounded lesson, asynchronous generation, guardian confirmation, family-only version, evidence, review and cross-browser resume. The search adapter supports Qwen provider-returned search sources; the optional TTS adapter caches fixed MP3 prompts. Real TTS synthesis verified; real Qwen returned a plan that failed the earlier duration contract, so the family plan contract was simplified and tested with a deterministic provider fixture. All 81 backend tests passed, Vite production build passed, and the real 390px Chromium browser verified discovery, queue, refresh, publication, classroom, evidence and independent-browser resume. E-drive PostgreSQL migration 019 applied after a verified backup; no synthetic family/classroom records were added to the normal schema. Revalidate the revised contract with an ordinary authorized application API key. Independent HTTPS hosting, automatic video extraction, true duplex ASR, physical phone validation and broader curriculum coverage are still outstanding. See FAMILY_LEARNING_SPACE.md.


### 2026-12-28 integrated development

The current integration started from dev `3a1d46d`; Windows E: could not be connected, so all new implementation and verification used an isolated synthetic cloud checkout, not the real family database or employer resources.

- T01: correct edition-specific Power Up Second Edition Level 1 paired official links. Both publisher-listed Unit 1 demos reached a BlinkLearning login; no actual textbook pages/workbook access were established, and no pages were copied from the publisher. Private PDF upload accepts owned authorized content, pins each revision by family and SHA-256, renders current page only. Local FFmpeg media probe and preview are opt-in and do not create a transcript or send media externally.
- T02/T03/T04: full bounded unit range, approved exact-page text, source-evidence checks, distinct supplemental homework, durable family preparation and confirmation. Optional consent-scoped local model suggestions (16 pages/6000 chars, no learner record or binary) are validated before guardian review; unavailable model retains manual workflow. Optional hosted suggestions remain default-off and require an explicitly enabled application provider (not Token Plan), per-use consent, a 3-attempt rolling daily family quota, exact evidence and review. Original publisher workbook questions are not implied.
- T06/T07: same-document family Start, one persistent audio element, audio cue linked to playback with explicit retry/fallback, approved local vision targets with exact server evidence rules. Audio event completion is not proof of human audibility. Synthetic target tests are not real accuracy claims.
- T08: due action history split, explicit resume of unfinished retake, same session ID, token rotation, pinned version and previous evidence.
- T09: complete quiesced full-lesson restore tests and independent HTTPS pilot configuration. See RECOVERY.md and PILOT_DEPLOYMENT.md. Do not expose or overwrite E data.

**Acceptance gates not yet met:** live Windows E sync/backup/migration, real handset audio/camera and complete original source entitlement for the requested publisher book, validated real-time duplex teacher/ASR and arbitrary semantic media extraction, actual private HTTPS pilot deployment, production identity/retention/security and long-term learning evaluation. Current prototype is not an all-complete production product.

**Integrated regression:** 108 backend tests using a disposable PostgreSQL 17.12 instance, 15 backup/restore tests, 7 frontend audio/vision controller tests, required vision-assets production build, and five 390px browser scenarios passed (private PDF unit, family authoring, review recovery, media analysis, audio handoff). Final source-lane UX change was retested with production build plus private PDF and family authoring browser scenarios. Compose YAML parsed and private database/loopback binding/volumes inspected; Docker is unavailable in this environment, so actual compose build/HTTPS remains unverified. No live external provider or real child used in these new tests.

Follow-up integration: 110 backend tests, 15 recovery tests, 7 frontend controller tests, required-vision production build and private unit browser regression all passed after the hosted gate/quota change. The E-drive original backup restored 20 asset files, one existing classroom and two events; migration 021 and Windows build succeeded. FFmpeg 9.1 verified and six Windows media checks passed. No new ordinary API or hosted service has been enabled.

### 2026-12-29: 原素材进入课堂

公网 Render 托管暂缓（无需注册账号），继续独立本地和合成数据测试。T01/T02/T04 新增家庭上传原视频、音频、图片直接进入已认证的课堂：家长授权 → 原文件 SHA-256 固定 → 队列编课与审核 → 原素材播放/显示 → 独立补充练习 → 持久化观察。旧版本无需迁移和重编。语义转录、自动视频内容分析与自动出题仍未完成；素材播放结束不是听懂或掌握证据。T06 上一轮统一了 Momo 播放、练习朗读、录音许可交接。真实手机设备和可选外部语音模型验收仍待完成。

T01/T04 补充字幕内容驱动编课：家长选择支持的内嵌字幕轨，本地解析精确时间与文本并核对两个依据，生成经审核的实际内容题目，不强制任何外部服务。字幕区间之间的视觉/语音信息没有被理解；没有字幕时明确报告无依据。T06 私有原书和字幕派生题目由服务端来源快照决定本地语音或文字，拒绝外部配音缓存访问。真正的自动语音转写、无字幕画面理解、完整教材单元和实际真机验证仍未完成。

T02/T06 字幕课堂补齐先教后测：两条固定审核的原字幕可在教学时定位、显示、由 Momo 本地带读；进入题目后隐藏教学卡，提交才显示对应依据。跳过/缺失固定源不计独立理解答对或答错，旧未完成的源跳过课堂也按未验证结束，不改历史。字幕补充题尚无已批准的能力目标映射，不能据此推断跨课程掌握程度。

T01/T04/T06 增加默认关闭、私有本机 CPU Whisper 英语短素材转写：模型及可执行文件哈希校验、选择实际音轨、90 秒完整短素材/限时执行、带时间戳的待审核草稿签名凭证、所选两段审核后进入私有课堂，不发送素材/转写/派生题给外部编课或配音服务。实际离线 tiny.en 在合成语音 WAV 和无字幕 WebM 验证成功；仍需扩大视频长度、多语言、纠正转写稿、真实自然语音与视觉-only 内容验收。公网部署和物理手机暂缓。

T08/T06 个性化复习再补一层：复习中上次答错的原书/字幕/本地转写活动，必须先独立提交本次答案；仍答错时，Momo 按固定复习计划和刚提交的活动提供可选原始依据陪讲，而非按已经前进的当前步骤取依据。PDF 回看沿用当前已提交题对应的原页授权，时间文本使用该题审核后的时间段与本地朗读；素材缺失给出中性恢复提示。陪讲时下一道题暂时隐藏，返回后继续原流程，不额外评分、记录掌握或调用外部模型；跳过与未验证不触发错题陪讲。仅支持已审核的源材料回顾，不是变式题或长期掌握评估。

T08 家长端区分计划复习天数与实际间隔：仅统计同一原课堂、同版本、同题、同能力点的已提交计分选择题，使用与上一条同题计分答题的实际时间差（满 24 小时 / 不足 24 小时），并展示最近间隔、题次结果和复习课堂数。未完成或未验证的结果不进入间隔报告；先前已提交的计分答题仍是间隔参考，避免把补做当作独立长间隔。不同课程或版本、镜头识别及未评分陪练不混入该指标。镜头识别成功只算观察（保留原结果码），不进入家长或教研计分正确率，只有独立计分选择证据才触发计分复习。该报告不证明掌握、没有练过或不同例子迁移，也不改变复习计划及评分规则。

T08 家长端新增基于真实答题的同能力点拓展练习：仅从仍有效的正式发布课程中推荐已批准能力点的图片/字母活动，排除该档案曾打开的课程和已使用的正确答案图片 ID，优先最近答错的能力点。每次最多三项，点击时服务端重新核验所属档案、推荐、有效能力点和固定发布版本；课程暂停、更新、重复开始或推荐失效时要求刷新。拓展仍走常规课堂和已有答题记录，不提前消费第 1/7 天复习、不使用生成答案或外部服务。不同图片 ID 不是语义新颖、独立迁移或掌握的证明；若没有合适的已发布课程，不自动生成替代题。

T08 拓展课程启动在移动网络中断时重新读取学习进度与最近课堂，不自动重发创建请求。若同档案出现唯一可继续、同课程同版本且之前列表中没有的课堂，提供显式恢复入口，使用原课堂 ID 和已有进度；非唯一、过期或版本不同仅展示真实的最近课堂，不推测匹配。切换档案不泄露前一个档案的恢复入口；没有新课堂且推荐仍有效时，家长可以自己重试。

T01/T04 扫描版教材：原页无 PDF 文字层时可逐页以本机英文 Tesseract 识别草稿或手工录入，必须家长逐字对照原页后保存。默认 OCR 关闭，仅配置可信本机依赖、校验可执行文件和英文模型摘要后使用；不发给外部服务。迁移 025 保存当前家长校对文字，队列与发布快照独立固定其内容，修改不影响旧课，原 PDF 字节仍按 SHA-256 验证。整单元必须全部有原生或已校对文字；理解与补充练习仅依据已校对文字，回看明确区分；配套教材首标题仍要求原生文字（后续记录已增加扫描内页练习册活动），图片语义理解、手写识别、长页及真实 Windows 依赖安装未完成。

T02/T04 配套练习册支持已核验配对的扫描内页：内联本机 OCR/家长校对、唯一原题短语、原图两角选区；练习册 SHA、选区与校对文字独立固定，儿童课堂突出该原题范围，仍是原题陪做未评分。每扫描页最多一道，禁止以 OCR 线性文本推断同页题序；原生文字配套题序和首标题匹配不变。全扫描首页匹配、复杂布局及手写/音视频原题验收仍未完成。

T01/T02/T04 长影音素材选段：家长可在最多一小时的授权私有影音里选 0.1–90 秒音轨窗口，FFmpeg 裁剪后仅本机 Whisper 处理选段，保持原媒体绝对毫秒时间戳，窗口与审核后的两处证据固定于课程来源。儿童由 Momo 带读、定位原素材选段并在选段结束后进入独立理解检查、补充练习；其余内容未转写。短素材完整流程保持不变，仍需真实长影音、语音准确性、多个选段组织及真机验收；无自动整部教材理解或外部语音服务。

T06 私有本机课堂语音单轮：独立家长录音许可（迁移 026，默认拒绝）、每次允许、仅有效 speaking 活动和回环本机；真实 WebM/Opus、MP4/AAC、Ogg/Opus 经 bounded pipe 与 Whisper stdin/stdout 生成可编辑文本草稿，不使用外部服务、不保存录音或转写、不评分。浏览器取消/后台释放，后端断连取消和处理后复核授权，显式确认后仅产生未验证表达事件。真实设备、Windows 运行验证、连续双向语音和发音证据仍未完成。


T01/T04 语音转写可在两段选定的签名时间依据上进行家长校对。原模型文字和审核文字均固定于私人课程快照，题目与选项按校对文字重新验证；儿童课堂仅投影审核后的依据。修改新课不会变更之前发布或复习的版本。原字幕路径维持原文。

T02/T04/T08 原练习册听音题：家长选择原页印刷轨号和已有私人单音轨 WAV/MP3，或声明未取得原音。固定音轨与原题版本独立绑定。儿童可停止、重播、完成原音后独立报告尝试；缺失原音只跳过该题，原书知识题证据及后续原题不被覆盖。播放结束只算观察，不声称听懂或作答正确。恢复验收包括原音字节、同文件名不替换、数据库单独恢复缺失能力与原始证据。

T06 Momo 本地课堂陪练：重读、慢读、帮助、等待和准备好等固定可控指令可直接点击或通过已确认文字触发。私有本机 5 秒 ASR 可转写英语请求，但需要孩子/家长明确核对并点击本地回应；仅使用固定支持语和本节已发布提示，未识别内容仅中性鼓励，不自动跳过、计分或改变流程。独立云端反馈在本机 ASR 模式不显示，且非本机模式仍逐次明确授权。实际合成语音转写、移动宽度浏览器、慢速本地设备朗读控制与等待取消验收通过；本机音频输出使用测试设备语音状态，并非真实手机听感测试。

T01/T02/T04/T08 教材请求与已拥有来源衔接：Power Up 版次/Level/Unit 独立解析，中英文 Unit 编号，防止 Unit 2 当作 Level 2；已核对的书目与目录必须对应用于本次请求的印刷单元，未核实不自动选 Unit 1。先查询本家庭已保存配对来源和已发布家庭课堂，多个候选明确供家长选择；可直接打开匹配原书编辑器，或显式选择学习档案和固定发布课开始。开始事务重核家长/学习档案/原文版本和音轨字节，部分课明确注明，不自动联网（已有匹配时可另选联网查参考）、发布或覆盖旧课。实际授权教材、真实手机和 E 盘部署仍未完成。

T04/T05/T08 精确单元继续备课与上课：教材搜索同时提供同家庭、同来源摘要的未发布备课（排队、处理中、失败或等待家长确认），可定位该任务并查看审核预览，即使它已不在最近 50 条。查看不会重编或发布，家长仍需明确确认。选择学习档案后单独核对该孩子同单元的未过期、未完成普通课堂，显示原版本、开始时间和恢复入口；复习课、他人档案、完成/过期记录不作为可继续课堂。开始操作在事务中核对固定源并按档案串行防止同版本重复创建；响应丢失仅重新读取实际课堂，不重发创建。继续操作重核家长、学习档案、来源文件/原音和精确版本，轮换浏览器令牌，保留已完成页及证据。其他入口的既有普通课堂和到期复习策略不变；尚未进行真实设备或 Windows E 盘运行版本验收。

T02/T04/T06/T08 学生用书原音与练习册音频分开编排：家长可按原书 PDF 实际页码、该页印刷音轨编号独立绑定已拥有的 WAV/MP3（每页最多一条），也可标记该页原音尚未获得。审核任务及发布版本固定原文件摘要、家庭所有权、音轨编号和原页；课堂仅当前学生用书页可访问对应私有录音。实际播放结束保存观察事件，停止不算完成，重新进入仍保留已提交记录；未取得或损坏的原音可显式跳过后继续读原书和理解检查，单独记录未验证，不替换为 Momo 配音或推断听懂。家长记录分别显示学生用书原音和练习册原音。恢复包核对两类固定音轨文件；真实教材录音须由家庭提供并核对，不代表取得出版社授权。仍需真实手机听感与实际 E 盘应用切换验收。

T02/T08 已有单元恢复的原音缺失降级：家长从教材架继续同一未完成、未过期的普通课堂时，如果两份固定原书仍有效、每条原音所有权与固定摘要元数据完整，而且注册文件所在家庭目录仍在、只有精确叶文件明确不存在，可显式选“继续这一版课堂（原音缺失）”。原课堂 ID、版本、进度和已提交证据不变，轮换令牌；到缺失原音所在活动时仍需明确跳过，绝不替换文件或增加评分。精确单元新开课堂、审核发布仍严格检查所有已绑定原音；同尺寸篡改、失效所有权、无效摘要、缺原书、指向缺失文件的链接或无法确认的文件系统状态均不允许这种恢复。普通到期/完成课堂及复习课不在该恢复入口。真实手机和 E 盘正式运行版待验。

T01/T02/T04/T06 原影音课从两条固定依据扩展为可审核的多段课程：家长从内嵌字幕或签名的离线转写稿选择最多 12 个不同原始时间段，其中 1–7 道理解检查、一道末尾补充练习，其余可只作带读。按原始时间线显示全部审核段落，Momo 可定位或在本机逐段朗读；理解题按原时间排序，独立提交后才展示该题原始依据，末尾补充练习保留。转写带读段同样支持逐段校对、保留模型原稿和时间戳；未选段不进入发布来源或课堂，旧两段课不变。未播放原素材不开始计分问题，不能把所选段落或原素材播放当作全片理解、发音验证或掌握。现仍限制单个 ASR 选段最长 90 秒，复杂视频画面、多个独立选段及实机听感仍待验。


### 2026-12-30: 无字幕原视频的审核画面课堂

T01/T02/T04/T06：家长选 2–4 个不同的实际解码原视频画面，核对英文描述、独立理解题和最后的补充练习。精确原文件与 JPEG 摘要固定；教室按原图再解码并校验，只有教学阶段或已提交对应题才能读取。删除或更换原视频、解码结果变化时不会从其他素材补图。没有保存派生截图、没有语义识别或外部模型调用；Momo 带学和播放完成/画面显示只是观察，独立问题才记补充题结果。原视频和所有所选画面实际加载后，界面才开放理解检查；事件提交时服务器再次验证源文件和全部固定截图，解码繁忙可重试，原素材跳过保持未验证。T09 恢复额外核验已发布且仍登记的原影音文件摘要，原视频恢复后可重新得到相同截图。无法自动识别任意无字幕视频内容、静态图片的审核题编排、真实手机及正式 E 盘服务仍待验证。

验收：独立 PostgreSQL 等真实后端 165 项（含已校验 Whisper CPU）、15 项完整备份恢复、9 项前端控制器、TypeScript/Vite 生产构建、390px 原画面/多字幕/实际多段 ASR 共三个浏览器流程通过。原画面测试使用合成红/绿/蓝无声视频，通过像素与摘要核验、不同家庭权限、原文件替换、解码结果不一致、繁忙重试、历史错题回顾及恢复。未使用真实儿童数据、教材受限原件、外部付费服务或实际 E 盘数据库。

### 2026-12-30: Native Windows independent release rehearsal

The exact dev source a7e3752 (tree a3d684356870e2bca4dab14ae9e36e46fc7dd36a) was checked out separately on the personal E drive. The previous application checkout and real database were not changed or opened. A fresh loopback-only PostgreSQL 18.7 instance used entirely synthetic records, separate storage roots and ports; all test services were stopped afterward.

- Windows TypeScript/Vite production build with the verified local vision asset and all 9 frontend controller tests passed. Broad backend run: 159 passed, 5 skipped (native OCR and opt-in Flite-based recognizer fixtures), 1 intentionally deselected (FFmpeg Essentials lacks Flite). Three real Chrome 390px flows passed: reviewed original silent-video frames, extended captions, and paired original pupil/workbook sources.
- Native Whisper CPU integration was tested independently with actual pinned executable/model and the existing synthetic voice clips in place of the unavailable Flite fixture generator. Real fileless WebM/MP4/Ogg microphone API/WebSocket, silence, cancellation, permission and no persisted raw speech evidence passed. A separate owned audio upload transcribed only the selected 95–105 second window into two actual cues, "The book is on the table." and "This is red."; signed receipt, private course, independent choices, refresh and wrong-family denial passed. This is synthetic audio, not a physical microphone or audibility test.
- Full recovery: 14 passed, one skipped because Windows symlink creation was unavailable. Native upgrade rehearsal from the exact old 8135318 archive, ledger 022 to 026, migration re-run, active old-room/retake resume, original pinned page bytes, idempotent event history, new workbook completion, 390px browser and independent old-version rollback all passed. No actual family data, ordinary billed calls, company services, or restricted publisher files were used.

The tested exact candidate is ready for an authorized local rollout rehearsal using the user's independent backup, but the real E service/database has deliberately not been cut over. Native Tesseract OCR, actual handset audio/camera and persistent HTTPS deployment remain separate acceptance gates.


### 2026-12-30 — reviewed original still images

A family can now prepare a single uploaded PNG/JPEG/WebP as a private source lesson instead of selecting an unrelated template: exact original bytes are previewed and SHA-256 pinned, with 1–3 distinct guardian-reviewed understanding checks and one separate homework question. Momo shows the original image and reads each reviewed description locally; a child independently chooses answers after teaching, with the exact same image and the committed question's reviewed description available during recap/retake. Source deletion or tampering cannot supply substitute material or record an unverified observation as correct. Image viewing is not attention, machine visual understanding, or mastery. Family/course ownership, no-store and current-phase replay guards are shared with the original-video lane. No provider or public disclosure; no migration.

Independent E-drive Windows PostgreSQL 18.7 test: final image API/retake regression passed; broad backend 160 passed, 5 skipped (native OCR and optional Flite-dependent ASR), 1 deselected (native Flite-unavailable codec fixture; previously independently verified with native Whisper). Nine controllers and production TypeScript/Vite build passed; actual 390px Chrome original-image and prior silent-video flows passed, including original source, sequential reviewed teaching, independent choices, refresh, and missing source. Recovery suite 14 passed, 1 Windows symlink test skipped: same-size original image tamper fails snapshot, DB-only recovery cannot serve image, complete restore retains original bytes and the committed question's evidence. Formal E app/database unchanged; actual handset, audibility, OCR and persistent HTTPS pilot still not verified.


### 2026-12-30 — disjoint original audio windows

The guardian can now select two or three separated original-media windows (each 0.1–90 seconds, total up to 180 seconds), transcribe each independently with the verified local English Whisper model, and combine only same-owner, same-file, same-track, same-engine receipts. The signed union retains individual original PCM and transcript digests, earliest expiry and non-overlapping timestamps; each window needs at least one reviewed teaching cue. Unselected gaps are never transcribed or played. Guardian review and learner teaching replay bounded WAV from the exact selected audio track, not the default video audio stream. Multi-window lessons are explicitly audio-only; existing single-window transport and video/caption teaching remain unchanged. There is no stored derived WAV or cloud model. Browser requires each selected original audio to end before moving to the next or answering; this is a playback observation, not proof of listening or comprehension. Source and decoder mismatches fail closed, busy decoder retries without evidence, and per-session routes cannot replay after the teaching phase. Fixed ranges remain visible when reviewing a draft.

Independent E-drive PostgreSQL 18.7 and actual verified Whisper CPU: 3 targeted tests (actual two separated source clips, exact PCM from selected rather than default real WebM audio track, overlap/size/owner/receipt/model/decoder guards), actual 390px Chrome family selection, both bounded original previews, approval, sequential playback, local Momo speech and independent scored choices passed. Final broad backend 163 passed, 5 skipped (native OCR and Flite-dependent opt-in speech tests), 1 deselected (native Flite-unavailable codec fixture previously independently tested); nine controllers, TypeScript/Vite and 14 recovery tests passed, one Windows symlink test skipped. The browser audio playback test does not establish physical phone audio audibility. Formal E runtime/database unchanged; no company services, new paid calls, public deployment or actual handset test.


2026-12-30: T08 家长端最近课堂按实际固定发布版本展示原书单元学习证据。配套原书清单严格按家庭、清单 ID、摘要和课程版本关联；同一事务快照最多最近 20 次课堂，按计划活动 ID 去重，区分原页浏览、独立理解题答对/答错/未验证/未答、原练习册尝试（未评分）/未验证/未尝试及原音播放观察。常规课堂与计划复习独立呈现，不合并不同课堂或版本；范围由家长核对、不是出版社核验，不声称全部原题或学习掌握。接口不返回教材原文、完整课程定义、录音或答案。原有恢复入口与计分、复习规则不变。Windows E 盘独立 PostgreSQL 18.7：真实 390px 浏览器通过两次原书课堂、不同结果、未完成复习、换档案、跨家庭拒绝、刷新和布局；164 项后端测试通过、5 跳过、1 项本机无 Flite 的测试未选，9 项控制器通过，14 项恢复通过、1 项 Windows 符号链接权限跳过，TypeScript/Vite 通过。原 E 正式服务/数据未切换，真实手机、原教材授权及持久 HTTPS 仍待验。


2026-12-30: T03 教研工作台分支检查使用真实课堂 transition，在已验证预览草稿内按阶段遍历可达结果边（不是指数级排列全路径），标识不可达活动和可不经计分证据结课的示例路线；听力播放/选项分阶段，摄像头低置信度、超时、不可用和跟读跳过均独立，不能伪装为答错。编辑器手动演练只记录当前预览的不同结果边覆盖，重新演练保留覆盖、编辑草稿或新预览清除，独立审核和发布条件不变。检查不访问教材、设备、模型或学习数据，未验证结构明确提示；无需创建任何课堂。E 盘独立 PostgreSQL 18.7：25 项专项 API 测试、真实桌面与 390px 浏览器 5 种听力分支手动覆盖/编辑作废/无写入，以及完整教研、独立审核、测试→灰度→正式发布、家长和课堂流程均通过；166 项后端、9 项控制器、14 项恢复测试通过（5 后端跳过、1 本机缺 Flite 未选、1 Windows 符号链接权限跳过）；TypeScript/Vite 构建通过。未切换正式 E 服务或数据，真实设备与原教材授权待验。


2026-12-30: T08 原书单元复习证据不再依赖公共知识库能力 ID。最近课堂中仅对固定配套原书版本的已结束复习，比较同一学习档案、同一原课堂、同一版本、同一道理解题；原课堂有有效计分回答才有可比较基线。实际间隔按最近此前提交且无冲突的同题计分事件计算（不是计划第 1/7 天）；此前未完成复习也可能已答过，不能夸大间隔；其他独立课堂、原页浏览、原音播放、未评分练习册、未验证及矛盾记录不作为可比较分数。家长卡片明确显示上次/本次对错、满 24 小时或不足 24 小时的实际间隔区分，不据此判定能力掌握。无迁移、无重算历史证据、无改变复习排程。E 盘独立 PostgreSQL 18.7 和真实 390px 浏览器：两次真实复习提交，合成 48 小时/10 分钟历史时间夹具、独立原课堂排除、未结束/缺原始计分/矛盾证据拒绝、移动显示及家庭隔离通过；166 后端、9 控制器、14 恢复、TypeScript/Vite 通过（5 后端跳过、1 缺 Flite 未选、1 Windows 符号链接权限跳过）。原 E 正式服务和真实数据未改；真实设备、教材授权与持久 HTTPS 待验。


2026-12-30: T01/T04/T09 Windows E 盘本机 OCR 依赖真实安装替代方案与验收完成：官方 Tesseract 5.5.3.20260724 发布包和 7-Zip 26.06 发布摘要固定，使用已核对的解包工具仅提取程序/DLL/许可文档到个人 E 盘，英语模型 tessdata_fast 4.1.0 核对 Git blob、SHA-256 与大小；不执行安装器、不注册服务、不更改全局 PATH。固定 60 个运行文件摘要，启动和每次启用锁的 OCR 复核；未知 DLL、同尺寸替换、锁摘要篡改均拒绝。默认关闭，新增显式 -UseLocalOCR 启动参数（尚未切换正式 E 服务）。真实 Windows Tesseract 成功识别合成扫描 PDF 英文，扫描练习册出现实际一字误识别 (“chatr”) 后，由家长原页校对、确认和保存正确文字，再固定原题区域、发布、刷新与未评分练习通过。4 项专项、168 后端、9 控制器、14 恢复及 390px 浏览器通过（4 后端跳过、1 缺 Flite 的测试未选、1 Windows 符号链接权限跳过）。从独立新目录重放提取脚本、锁校验通过；全程无真实教材/儿童数据、付费 API 或公司服务；实际设备、原教材授权及持久 HTTPS 仍待验。见 LOCAL_OCR_WINDOWS.md。


2026-12-30: 精确 Power Up 第二版 Level 1 Unit 1 教材发现卡同时提供[出版社公开学生用书部分样章](https://assets.cambridge.org/97810098/10029/excerpt/9781009810029_excerpt.pdf#page=3)。匿名访问出版社 PDF 已核验：ISBN 9781009810029，PDF 第 3–10 页对应印刷页 6–13，仅部分 Unit 1 原页；公开练习册 ISBN 9781009810081 为 Unit 5 印刷页 56–67，不是 Unit 1 配套。仅外链另页打开，no-referrer/no-opener，不下载、复制或嵌入教材，不生成教师朗读/练习、不写学习证据；保留 BlinkLearning 与 Cambridge One 授权入口。如手机阅读器未跳页，按印刷页号定位；完整单元、配套练习册及原音仍未核实授权。独立 Windows E 盘 PostgreSQL 18.7 和真实 390px 浏览器通过：精确版次/单元范围、外链目标和无 referrer/opener（拦截为合成导航页，不复制教材）、无课堂/备课/证据写入、返回同一课堂同一页；168 后端、9 控制器、14 恢复及 TypeScript/Vite 通过（4 后端跳过、1 Flite 未选、1 Windows 符号链接权限跳过）。真实手机网络 PDF 渲染及正式 E 应用切换未验证。


2026-12-30: T03 教研工作台活动上移/下移/移除通过纯布局检查，显式有效的活动 ID 跳转保持不变。移动形成逆向跳转或删除分支目标时，先展示原跳转、新顺序的下一步与原因；取消不修改草稿或演练，明确确认才更新草稿并作废旧预览，其他分支不清除；教师编辑其他草稿字段也使未确认调整失效。保护固定原书/原素材来源顺序和至少一个可计分活动，不用普通编辑器破坏专用来源课堂。发布仍由原预览及独立审核流程控制。E 盘独立 PostgreSQL 18.7、真实桌面/390px Studio 双向排序、可见分支调整、取消和确认、删除保护、原审核发布、家长课堂流程通过；168 后端、12 控制器（含新 3 项布局测试）、14 恢复、TypeScript/Vite 通过（4 后端跳过、1 缺 Flite 未选、1 Windows 符号链接权限跳过）。不修改正式运行 E 服务或真实学习记录。


2026-12-30: T02/T04/T06/T08 完整原书单元支持 1–8 道家长审核的理解检查。每题必须对应所选范围内的原页短语，按实际页码非降序编排，同一页可有不同问题；阅读完该页后才依次独立答题，然后继续完整原书。配套练习册最多 12 道原题、仍在全部带读后执行且不自动评分；单独 PDF 保留独立的末尾补充练习。40 页学生用书 + 8 道理解题 + 12 道练习册活动可达 60 步，普通工作流仍限 16 步。新多题活动拥有稳定的编号、和当前原页绑定，旧单题请求、已发布 ID/版本与队列结构保持兼容。编辑端添加/移除、真实页码顺序、再次确认和预览来源标签；原书多题课堂分别计答对/需复习/未验证，并展示当前题号。父母的固定版本证据、复习和实际间隔按具体题目比较；跳过不会成为错误，纸笔活动不评分，未声称自动理解教材或掌握能力。AI 建议仍是明确授权后单题建议，其他手工题保留；本次无模型调用。修复收藏书目请求迟到时夺回原书表单的问题，用阻塞并释放真实收藏请求确认手工选择、文件、产权确认及输入保留。

独立 E 盘 Windows PostgreSQL 18.7：3 项新后端回归（多道不同页/同页题目、无效证据/顺序/重复/越界、工作流篡改与审核拒绝、错题原页权限、重试幂等、单题旧兼容、逐题真实复习、两种原书流程、60 步上限）通过；完整后端 171 通过、4 可选跳过、1 Flite 依赖用例未选，14 控制器及 14 恢复（1 Windows 符号链接权限跳过）通过，TypeScript/Vite 构建通过。真实 390px Chrome 四场景：新增多题与单独 PDF 备课、旧原书课堂/迟到收藏、旧原书练习册与真实复习、教材发现及既有课堂恢复。全部使用合成原件和隔离库；无真实儿童数据、付费 API、公司服务或受限教材原件。原 E 盘正式服务未切换，真实手机摄像头/音频、完整授权教材和独立持久 HTTPS 仍需验证。

### Consent-scoped multi-check suggestions (2026-12-30)

The existing native-PDF suggestion lane now accepts a strict integer count from 1–8. The single-check API and response shape remain unchanged. Multiple checks must match the exact requested count, follow physical page order, contain distinct question prompts and cite excerpts on the actual selected pages; the supplemental homework must differ. One model request, unchanged 16-page/6000-character input bound, 32 KiB response limit, and 900–3700 output-token allowance; the existing per-family daily limit, lease, explicit consent and hosted/local scope gate remain in force. Scanned-page corrections and workbook text are not sent. The guardian sees replacement scope before requesting, failed suggestions keep draft questions, and successful suggestions require renewed review before authoring; no automatic publication.

Independent native Windows PostgreSQL 18.7: 22 focused and 184 full backend tests passed (4 skips and 1 native Flite-only codec test deselected); 14 controller tests; production TypeScript/Vite build; 14 recovery tests (1 Windows symlink skip). Real 390px Chromium against the actual React/FastAPI/PG app exercised both paired manual and unpaired multi-check forms, invalid provider response preserving draft, explicit renewed consent, successful suggestion replacement, guardian edit and queued full original-page workflow. Provider output was synthetic with all model networking blocked by the fixture; no paid or Token Plan request or real pupil material. No change to the original E runtime or database; paired AI suggestion lane and true phone/hosted tests remain.

### Paired original textbook suggestions (2026-12-30)

A fixed family unit manifest with two available owned PDFs can now request 1–8 pupil-book comprehension checks and an objective, bound to manifest ID and digest, component hashes and exact physical page range. Only the selected native pupil-book page text is sent; the workbook's pinned file is locally verified but its text, selected original exercises, hints, pupil/workbook audio, scan corrections and family identifiers are not sent. The response schema rejects workbook, homework and other extraneous fields. Suggestions share the pre-existing consent, service-origin gate, 16-page/6000-character bounds, rolling three-attempt family limit, one active lease, 32 KiB response bound and original evidence validation; output allowance is 550–3350 tokens. Guardian explicitly requests replacement of pupil checks (including single check) and objective, then independently reviews them; selected original workbook activities, confirmation and audio bindings remain unchanged. No automatic course creation or release.

Native independent PostgreSQL 18.7: 31 focused and 191 broad backend tests passed (4 skips, 1 native Flite-only codec exclusion), 14 controller tests, 14 recovery tests (1 Windows symlink skip), TypeScript/Vite production build. Real 390px Chromium exercised paired AI replacement, preserved original workbook selections/review, manual final review, original classroom with independent choices and workbook, plus unpaired failure and successful suggestion workflow sharing the same quota. Synthetic provider and PDFs only; no fee, live provider request, publisher originals or changes to the original E runtime. Physical phone, complete entitled publisher materials and persistent independent HTTPS deployment remain outstanding.

### Mobile multi-room history and recovery (2026-12-30)

Reproduced on unmodified dev cd85b6e in real 390px Chromium/FastAPI/PostgreSQL: start synthetic learner A, skip camera (one observation), return to guardian, open learner B, then Back twice. The earlier A history entry showed B's initial camera stage instead of A's picture stage. The new per-entry history stores only the opaque room UUID and entry origin, not session credentials, a learner identifier, lesson snapshot or room URL parameter. Back/Forward and refresh request the exact entry through unchanged cookie-protected API; a response for another room is refused. Transient failure retries that same ID. Expired or inaccessible family room replaces the stale entry with the guardian learning list and a clear message; another room's compatibility pointer is never adopted or deleted. Legacy bare-path history with no identity resolves to the neutral classroom picker, not the last room. Direct starts bind their exact room, and valid unredeemed invitations use a separate opaque history nonce to prevent a newer pending invitation from being reused on an older entry; no bearer in history or URL. Same-document gesture greeting and playback cleanup remain, with revision guards on stale navigation callbacks.

Native independent PostgreSQL 18.7: 191 backend tests passed (4 skips, 1 native Flite-only codec exclusion), 17 controller tests, 14 recovery tests (1 Windows symlink skip), TypeScript/Vite production build. Five real 390px browser suites passed: two actual learners/rooms (Back/Forward, reload, failed GET then exact retry, unknown legacy entry, expired A, B preserved, two separate unredeemed synthetic invitations, zero duplicate/cross-room events); teacher audio one shared element, one-tap greeting, blocked clip replay and listening gate; family review recovery; multi-check paired and unpaired; private reader complete unit. Synthetic data only, no production grants or paid API; not a physical iOS/Android phone test or proof of human audibility. Original E runtime and database not changed.


### Original-page classroom help, multiple private turns (2026-12-30)

T06 now exposes a compact, expandable Momo help panel on a successfully rendered original reading or workbook page. Repeat and slow read the visible reviewed pupil-page text with the local English voice; workbook and help responses use fixed non-answer coaching, not workbook contents, answer keys or an LLM. Wait persists across request editing, recording and further assistance until explicitly ready or the panel/stage is left. Confirm an editable typed or locally transcribed classroom request; the command never completes an activity, scores an answer, or triggers a model. No coach is offered during independent scored comprehension/listening. The existing loopback-only, guardian-authorized five-second local speech service now binds to the exact current speaking/reading/workbook activity and rechecks consent and stage before returning a transcription. The source panel never uses provider voice or dialogue fallback. Starting capture stops narration and original audio; manual advancement, skipping and new original audio are blocked while capture is active. Closing the panel cancels capture, closes the socket and stops its own speech; explicit other primary lesson actions still control progression. Original audio completion and reading/workbook evidence remain separate.

Native independent E-drive PostgreSQL 18.7: 2 focused/192 broad backend tests passed (4 optional skips, 1 Flite-only codec test deselected), 18 controllers, 14 recovery tests (1 Windows symlink skip), TypeScript/Vite production build. Real 390px paired and unpaired original-unit browser flow used actual local Whisper with synthetic fake-device audio (bundled greeting), guardian authorization, corrected repeated classroom requests, wait/ready, source-specific response, workbook capture cancellation and repeat recording, no dialogue/score/advance from requests. Other real mobile-width flows: private reader, teacher audio/listening gate, multi-room history, family review; existing fake-recorder race suite passed. Browser speech output was instrumented (not proof of human audibility). No real child's audio, paid provider, Token Plan, publisher originals or changes to original E runtime/DB. Natural full-duplex voice, physical phone and persistent independent HTTPS remain outstanding.


### Evidence-prioritized short review route (2026-12-30)

T08 guardian progress now shows a read-only sequence of up to three distinct due courses, with original version, planned interval, latest scored misses and the approved competency labels actually attached to eligible evidence. The first recommendation still resumes the exact unfinished room or selects the oldest review overdue by at least seven days. Otherwise it uses the existing oldest-window miss priority; if that candidate's course has a scored, terminal retake with actual evidence during the last 24 hours, prefer a different due course and, among equal priority, a different observed competency. All unselected due tasks remain visible. A chronological 20-task window plus a bounded one-earliest-per-course expansion prevents a repeated lesson from crowding out other courses; one batched latest-stage query computes exact-original, same-version, same-learner focus. Unverified-only endings are not scored evidence, revoked targets are not advertised, and a different original does not overwrite a pinned task. Subsequent suggestions diversify courses and competencies without automatically starting or marking anything complete. The route disappears while an unfinished review is pending, and recalculates on return. Due dates, separate 1/7-day tasks, actual same-item elapsed intervals, pinned versions, explicit launch/resume authorization and independent assessment remain unchanged; a single performance is not mastery.

Independent native E-drive PostgreSQL 18.7 verified more than 20 due tasks for the same course plus multiple distinct competency-bound courses, recent scored retake (including wrong answer), aged evidence, severe overdue priority, preserved due dates, another family isolation and exact unfinished resume. Ten focused, 193 broad backend tests passed (4 optional skips and 1 native Flite-only codec test deselected), 18 controllers, 14 recovery (1 Windows symlink skip), TypeScript/Vite. Five real 390px Chromium/FastAPI/PostgreSQL flows passed: new short route with real scored choice/resume/refresh and learner switching, adaptive recommendation/interval/alternate recovery, historical family pagination, two-room browser history, paired/unpaired original unit. Synthetic materials and accounts only; no paid API, Token Plan, publisher originals or changes to original E runtime/db. True handset and stable private HTTPS remain pending.


T07 实物互动：使用实际视频像素尺寸而非 CSS 裁剪坐标，镜头中央有框和 Momo 等待提示。单个完整目标必须在中央、面积至少 4.5%，连续至少三帧、总跨度至少 500ms、相邻框交并比至少 0.45，且媒体时间与可用解码帧计数推进；550ms 无新帧清除暂存。强非目标只提供再找提示，须仍持有新鲜检测并明确确认才进入已配置的 other 分支；弱目标、背景、移开、交替类别和小边缘物品不会自动计错。默认本地循环不传输画面，退出和后台暂停释放视频。

实际离线验证：固定 EfficientDet Lite0 WASM 模型与公开 CC0 球照片（夹具附来源、原文件与衍生文件摘要）、390px Chromium 合成视频输入、FastAPI 和隔离 PostgreSQL。该模型对其中普通足球照片没有稳定高置信识别，课堂超时保留未验证、切到图片答对不声称实物正确，刷新不重复写入，未发送画面或外部请求。高置信目标与显式其他物品分支通过控制检测输出的浏览器回归；不把合成高分当实际检测准确率。真实手机、真实多类物体的精度与普适性仍需验收。现有模型不能被描述成任意物品可靠识别。


T07 低速设备保护：识别间隔从“推理耗时 + 180ms”改为目标起始间隔 180ms（至少让出 40ms），不改变 550ms 新鲜度、500ms 连续观察和置信阈值。推理或分类完成后再次检查时间，已超新鲜度只提示设备较慢、已超课堂截止时间只记录未验证；其他物品确认也不能跨越截止时间。解码帧计数冻结和模型耗时过长是不同于类别置信不足的本地提示。确切回归：受控 400ms 高置信输出在旧代码中始终重置（间隔 580ms），新代码三帧接受一次；600ms 过期、第三帧跨课堂截止、媒体时钟继续但解码计数停止均无实物评分。真实 Windows 测试只对 CC0 物体夹具采集内存中的数值诊断，不上传视频或诊断，不持久化真实用户信息；一次 390px 运行 44 帧、中心 35 帧均为弱目标而非时序超限（最大采样起始间隔 190ms；一次推理中位数 65.4ms）。这说明该次夹具未识别主要是模型置信不足，不是本次设备节奏问题；不是手机性能或普适准确率承诺。未来模型比较必须保持原阈值，以相同合法物体及混淆场景进行类别、位置、时间分离的检验。


T09 独立 HTTPS 演练：校验官方 Caddy 2.11.9 便携发布包，在独立 E 盘测试实例使用测试证书和实际 TLS（不修改系统信任）。真实移动宽度浏览器上传并拖动 8,302,322 字节的合成视频；应用 30 MiB 单文件上限和代理各路由整包上限独立生效，超限后无新增文件或记录。原课堂媒体范围响应 206 与实际字节一致且 no-store；陌生家庭、无 Cookie、旧课堂凭证均拒绝；跨来源写入拒绝；未配置媒体服务时 WSS 不开放。另一独立浏览器用同家庭凭证通过学习记录继续原课堂并重发课堂 Cookie；真实 PostgreSQL 和 API 重启后继续原课、视频播放结束只记录一次不计分的观看。该演练没有使用真实儿童、教材、公共模型或原 E 盘数据，不代表公网或物理手机验收。


T06 原书课堂分句带读：当前固定原页实际加载成功后，Momo 在读完继续按钮之前提供分句（长句按词分短段）带读；仅从当前已核对原文确定顺序，不替换原书、不生成新句子或答案。小 Momo 与主头像复用同一音频控制器的说话/等待状态；支持前后句、听当前句、慢读、等一下、准备好了、恢复整页带读。仅在分句带读模式识别完整明确的 Next sentence / Previous sentence 等中英文请求；录音转写仍须本人确认文字才响应，不自动翻页，不自动得分。原练习册不开放分句带读或原书答案，理解检查仍独立。分句位置仅当前交互临时使用，刷新后可重新选择；课堂版本、原页、证据与完成规则不变。真实移动宽度浏览器与本机离线语音转写验证，音频提示和动画由可控浏览器语音事件验证，不代表手机扬声器可听或发音准确。


T06 书页与 Momo 开口同步：家长开始课堂的一次点击仍可启动通用欢迎语；原书或原练习册尚未加载对应原页时，通用播放英语按钮、分句/原音与完成按钮均不允许提前带读或记录。自动带读仅在该课堂阶段的对应原图已实际加载且欢迎语已经结束后尝试一次。源页加载失败、重试加载、用户手动改播、进入回看、切换后台或离开课堂均取消旧自动资格；修复原页或晚到语音能力不能自行重新开口，仍可明确点播放英语或静默阅读。真实移动宽度浏览器以有效本地英语语音和可控欢迎语重现旧版提前开口，修复后两种到达顺序、手动打断、晚到图像、失败恢复和原页切换、语音跟读均验证。未改变学习事件、原音判定或计分。事件时序已验，不代表实际手机听感。


T04 配对教材备课草稿：迁移 027 为每个固定配对来源保存一份家长私有的未完成草稿。可以在教学单元的任意备课步骤显式保存学习目标、多道理解题、练习册已选原题/提示、框选区域及学生用书和练习册原音选择，空白题目也可暂存。再次进入或在同家庭独立浏览器打开时读取原草稿，审核勾选及本次模型发送同意不保存，必须重新确认。版本比较和同一来源行锁避免另一设备覆盖较新编辑，相同请求重试幂等；冲突保留本地输入，明确读取服务器版本后才可继续保存/准备。家长不同、版本不一致、超出固定页码与不属于当前家庭的原音均拒绝，草稿不是课程，不触发生成、发布、学习事件或外部模型。真实 PostgreSQL 迁移、备份/恢复和移动宽度多浏览器确认流程验收。当前仍是手动显式保存，不保证未保存的输入在关闭页面后恢复；不意味着取得原书授权、开放公网或真实手机验证完成。


T04/T09 配对原书准备任务弱网恢复：一次明确核对的准备动作分配一个任务 UUID；浏览器标签页只暂存该固定来源的 opaque 编号和已保存的草稿版本，不保存原书文字、题目答案或审核/模型同意。发送前中断可重新核对并用原编号重试；已提交但回执或查询丢失则用该编号按家庭权限查询已有任务，重载时只查询，不自动发新 POST。不同或未能证明相同的表单需再次明确确认使用原编号，服务端不会覆盖同编号的其他请求。创建成功但课程列表刷新失败时提示已确认，单独查询/刷新，不请求第二次准备。真实 Caddy TLS 验收提交一份合成配对原书后丢失回执及查询，同一标签页重载只恢复唯一 job，确认前无课程、确认后进入固定原书，另一独立浏览器登录同家庭续课，原练习册未评分；其他家庭无法访问原题和任务。另有真实浏览器发送前中断重载、重新核对并使用同 UUID、丢回执、列表刷新失败回归。不是跨设备全局去重（独立新准备动作仍可创建），未声称任何真实公网部署、真机听音或正式教材授权。

T03/T05/T09 independent HTTPS release regression: separate synthetic editor/reviewer authenticate with different credentials; incomplete rehearsal/direct editor publication/unauthorized approval and skipped stages denied. Real browser accepts an invitation only once; test V1 and gray V2 remain outside public course catalog, formal V3 enters it. The original paused-course bug allowed issuing a new historical test/gray invitation after pause. Both API issuance and stale invitation redemption now reject a paused course, review list displays disabled controls, and the classroom versions already entered stay pinned. Existing unused gray/formal invitations are revoked, while restart/refresh preserves existing V1/V2/V3 and evidence, and resume permits new invitations. No migration, actual phone, persistent public host or true publisher source entitlement implied.

T05/T09 单次受邀课堂弱网恢复：当前标签页在明确开课前生成独立随机开启证明并暂存在邀请记录中。服务端原子兑换邀请、创建课堂并绑定关联；同一证明与原邀请可在 15 分钟内恢复同一已提交课堂及稳定 HttpOnly Cookie，原链接或陌生证明不能再次开课。无响应头（没有课堂 Cookie）、真实 Cookie 已到但体不可解析、请求尚未送达三种情况独立验收；刷新仅显示继续按钮，不自动发送开课。成功清除暂存，其他浏览器不能仅凭邀请或课堂 ID 访问。期间暂停新课或重启数据库/API 不影响已有课堂。028 迁移保持旧邀请规则，实际备份恢复检查同一课堂关联；原 E 盘运行库未迁移。仍未完成物理手机、实际教材授权、独立持久公网 HTTPS 等门槛。

T03/T05/T09 正式邀请发布合同：邀请创建与课程版本核对在同一课程锁内进行，正式邀请保存签发时批准版本，旧页面版本冲突不签发；测试/灰度维持版本固定。旧未使用的无版本链接不作推测性补绑、要求重新生成，已进入的旧课堂和已有弱网恢复关联不受影响。审核发布新正式版及历史版重新发布不得解除暂停。暂停与恢复保持原有课堂并撤销暂停期间异常签发的链接，重复恢复已开放课程不会撤销新邀请。真实 HTTPS 教研与独立审核连续 V3/V6/V9、旧链接固定、陈旧页面拒绝、暂停下发布、实际数据库/API 重启与显式恢复均通过；无新迁移、物理手机、真实原 E 数据或公网部署。

T06 原书专用语音求助：本机离线 ASR 已配置且家长授权的原书阅读页，Momo 互动内提供独立“向 Momo 语音求助”按钮，不必展开转写面板或再次点击回应。每次仍明确确认个人电脑本机英文转写、最多五秒、非手机本地、非云端、不保存原始录音与转写。只有本次显式求助中完整称呼 Momo 后的有限英文重复/慢读/帮助/等待指令自动回应；与当前已核对原页文字重合的输入、普通朗读录音、模糊或不支持的内容不自动执行，保留可修改草稿及手动操作。自动回应不评分、不翻页、不改变带读句序、无需推理服务。录音前停止教师播放，尝试浏览器回声抑制（不证明消除真实声学回声），取消、离开、后台及旧回调无效。离线服务不可用时不显示录音求助，保留中文文字、快捷按钮。Windows 本地 SAPI 合成英文与实际固定 Whisper tiny.en、Chromium 麦克风文件输入、PDF 双页、真实 PostgreSQL 验收；噪音与忙状态单独测试。不是实时双工、中文麦克风识别、儿童发音或物理手机验收。

T06/T09 独立私有 HTTPS 英文短语音转写：试点管理员显式启用、精确已验证 HTTPS/WSS 入口、内部代理覆盖认证请求头、固定本机模型依赖；家长独立于本机电脑同意及云端媒体同意的授权，默认 false。一次确认通过家长 Cookie 的范围签发短时单次票据，再以课堂 Cookie 和当前活动核对消费，附加家长会话及档案授权返回前重新校验。退出、撤回、错误课/活动/来源/票据均不能调用或获取结果，私有模式不自动使用外部语音服务。实际 DNS alias 测试证书、Caddy TLS/WSS、Chromium 的合成英文录音、真实 PostgreSQL/固定离线模型及 Momo 等待指令通过；没有手机真实麦克风、真实外部 HTTPS 服务、Linux 容器或原 E 库的部署结果。

T04 普通私有 PDF 完整原书（无配套练习册）准备任务也支持单标签页的弱网恢复：按原书 ID 与固定摘要保存不含原文、题目或审核许可的随机请求编号，失败先读同家庭原任务。明确未找到才允许家长重新审核后用原编号重试；查询不可用不发新请求，任务已确认而列表刷新失败不重复创建。刷新或重新进入该原书会查询原任务，若任务尚未创建，表单与审核仍需重新填写和核对（未保存草稿时）。已确认任务仍走独立的家庭课程确认，不自动发布；复用现有后端幂等和权限，无迁移。实际移动宽度浏览器、FastAPI、独立 PostgreSQL 验证丢首次请求、丢成功响应、任务查询及列表刷新失败、重载重新找到原任务。

T04 普通原书备课草稿（迁移 030）：家长可以按已授权原书 ID、固定 SHA-256 与实际 PDF 首页/末页独立保存未完成的名称、目标、多道理解检查和课后补充题。一份原书的不同页码范围互不覆盖；再次打开恢复最近草稿，若有弱网待确认请求则优先恢复其精确保存范围。可显式选择另一范围草稿，未保存输入需确认后替换。服务端按家庭所有权检查、独立范围乐观修订与相同内容回执丢失幂等；冲突保留本次输入并拒绝覆盖。草稿不保存原书授权复核状态、AI 发送许可、儿童档案、已发布内容或任务；重新进入须再次核对，后端准备仍核验原页及题目证据。当前标签页仅保存随机请求 ID、保存版本及整数范围，重载后只有相同范围与未修改版本可直接重新审核重试，否则需要明确核对；任务仍须独立课堂确认。真实移动宽度双浏览器、独立 PostgreSQL 迁移和备份恢复覆盖。未改原 E 盘生产部署。
