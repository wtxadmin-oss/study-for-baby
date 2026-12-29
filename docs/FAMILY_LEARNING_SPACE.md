# 家长学习空间：教材发现与私有素材

## 用户真正要完成的任务

家长说「我要学 Power Up」，不要求先成为教研管理员、上传教材或手工维护知识库。家长端是独立的学习空间：查找教材并确认版本与级别，保存真实来源和可核实的学习主题，随后围绕这些主题制定原创活动。教研的全局课程模板和人工审核机制保留，不自动将某一家庭的资料发布给其他家庭。

## 目标链路

```text
家长（自然语言输入教材名称）
    -> 教材发现（受控 Web Search / 已核实的公开目录）
    -> 识别版本、级别、官方来源与信息完整度
    -> 家长确认具体教材
    -> 私有学习书架（family_id 从登录会话获取）
    -> 后续：按学习主题生成原创课堂草稿 -> 安全校验 -> 练习
家长（已有授权的课程视频、音频、图片）
    -> 私有素材上传 -> 内容校验 -> 本地对象文件
    -> PostgreSQL 元数据 -> 家长自己的素材列表与回放
```

两类输入互补，不要求上传教材才能发现教材。教材的版权正文、数字课本、付费资源不能因为被搜索到就自动下载、复制或上传；保留出版社链接、原始来源和简短学习主题。家长可通过合法授权的资源学习。公开目录仅提供课程框架，不声称已经获得全部教材。搜索结果不足时明确提示，无虚构章节。

## 已核实的 Power Up 示例（非完整教材）

- [第一版 Level 1 官方目录](https://www.cambridge.org/eh/files/8815/6768/4872/Power_Up_Power_Up_L1_Scope_And_Sequence_9781108413749_Scope_and_Sequence.pdf)：例如第一单元教室物品、方位表达和单复数；第五单元玩具及物品归属表达。
- [第一版 Level 2 官方目录](https://www.cambridge.org/us/files/3815/6768/5029/Power_Up_Power_Up_L2_Scope_And_Sequence_9781108413763_Scope_and_Sequence.pdf)：例如第一单元日常作息与时间表达。
- [第二版 Level 1 官方产品页](https://shop.cambridge.org/english/product/2700248230)：产品介绍可核实，不能将第一版目录当成第二版。
- 一般搜索使用个人配置的搜索服务。未配置时只显示明确标注的已核实目录匹配，其他教材提示无法联网，不伪造搜索或模型结果。

## 数据与权限

- PostgreSQL 保存已确认书架条目、来源与学习主题、素材元数据（家庭所有者），对象内容独立保存在个人 E 盘。
- 所有家庭 API 从现有 HttpOnly 家长会话确定 family_id，不接收客户端声明的家庭 ID。查询、保存、播放、删除均实施服务端范围隔离。
- 搜索只提交教材标题/版本级别相关关键词，不将孩子姓名、课堂内容、个人媒体或学习档案作为搜索参数。
- 支持授权媒体的有限尺寸上传，文件类型检查与私有回放。不自动解析或向外部模型上传视频。自动视频转录/关键片段、私有课程生成与课程进度关联属于下一阶段，不冒充此次已完成能力。
- 不引入公司服务器或向量库；保留原发布和审核流程。

## 验收条件

1. 两位家长独立登录；A 查询 Power Up，能区分版本/级别及来源，确认添加后刷新仍在 A 书架。B 看不到 A 的数据。
2. 真实联网未配置时呈现公开目录/不可用状态；配置真实搜索服务后可尝试任意教材。不把检索摘要冒充全文。
3. A 上传授权样例视频，刷新后能回放；B 不可读取或删除；非法文件拒绝，删除限于 A。
4. 原有学习档案、公开课程、教学编排和学习事件不受影响；窄屏不横向溢出。
# Family private authoring (2026-12-23)

Guardian portal → textbook discovery or private uploaded resource → explicit vocabulary objective → durable authoring job → guardian confirms reviewed draft → immutable family course version → existing classroom engine → evidence and 1/7-day review.

* The same queue claims both teacher and family jobs, fenced by attempt number and lease. A family ID comes only from the authenticated cookie. Family jobs have a daily cap of six; retry is explicit and bounded.
* Family versions are never inserted into the public active-course catalog or teacher release pipeline. They can only be started by a learner owned by that family. Evidence, review tasks and resumable sessions use the existing shared PostgreSQL tables. A new authenticated browser may resume a room by rotating its browser credential.
* Snapshots retain exact selected source URL, title, edition, level, syllabus topic and a metadata digest (not a hash of the publisher's textbook bytes). A private media snapshot references the owned upload; no filename or media content is sent to the model. It is not automatic video transcription.
* The structured model proposal selects the title and order of a bounded sequence of demo, picture, optional speaking, and transfer activities. Approved illustrations and correct answers are built server-side. Five vocabulary topics are currently supported: ball, car, red, book and pencil. A parent-selected vocabulary objective is supplemental practice, not a guarantee of exact textbook coverage.
* Optional Volcengine Seed TTS 3.0 prepares and caches the fixed instructional utterances in private object storage. Classroom access is authenticated; playback requires no inference request. Unavailable audio falls back to local device speech or text, and is never considered measured listening/pronunciation mastery. Browser autoplay can still require one user gesture.
* The owner's local-only prototype switch is `scripts/start-local.ps1 -UseTokenPlanPrototype`. It uses the explicitly configured subscription endpoint and never falls back to the ordinary billed Key. Public pilot mode refuses subscription credentials. Confirm the provider's allowed-use terms before any deployment. Textbook discovery can use the independent Open Library adapter without model charges.

## Full original-reader unit

Book bibliographic metadata is not the book itself. Oxford Reading Tree's Stage 1+ work record contains multiple 2007 editions; the later official progress chart is linked only as a same-series reference. Its letter activities are explicitly supplementary recognition practice, not reading the Oxford book or proof of phoneme mastery. The official free eBook library requires a publisher account for the original reading experience.

The full-reader pilot uses **I like to read!** (Letta Machoga; illustrated by Wiehan de Jager, African Storybook / Storybooks Canada, [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/), [original source](https://www.storybookscanada.ca/stories/en/0087/)). The original PDF is fetched only from the registered official URL, stored under independent E-drive reader storage and pinned by byte hash in the family source snapshot. PDFium renders its eight complete story pages, rather than inventing replacement scenes. The model proposes a short teacher guide for each original page; source text and reviewed comprehension answer keys remain server-controlled. Two comprehension checks appear during reading, followed by a separately labelled supplemental after-reading exercise. Original publisher workbook exercises are not claimed when the book does not supply them. Reading progress, comprehension outcomes and review remain in the shared classroom event store. Original-page delivery requires the current authenticated classroom activity and exact reader revision. True arbitrary publisher textbook retrieval/rights, user-uploaded original PDF/page binding, original workbook answer keys, and duplex spoken tutoring remain subsequent implementation gates.

## Authorized private PDF complete-unit reader (T01/T04)

A guardian may upload an unencrypted, privately authorized PDF (up to 8 MiB / 40 pages) in the family course area, inspect the real PDF page and extracted text, explicitly identify the complete unit's inclusive physical page range and objective, and review one comprehension question and one distinct end-of-unit homework question. Each question links to an actual source page and an exact short extracted quote. These are guardian-authored supplemental checks, not a claim to reproduce publisher answer keys or automatic textbook understanding. The local-only authoring job runs through the existing durable queue and explicit approval; every selected page is included in order, comprehension is interleaved and the final exercise remains separate. A selected page must have 1–1800 native PDF characters or a guardian-reviewed transcription of an image-only page. Long/dense pages, PDF books over 40 pages and automatic video/worksheet recognition are not implemented. See the scan lane below. Local browser speech can read extracted text. Private text and question content are not sent to cloud AI/TTS by ordinary authoring or playback. Optional AI suggestions are explicitly consented per request: all selected educational page text up to 16 pages / 6000 characters is sent to the configured HTTPS model, without a file binary, title or family/learner identifiers. The output is validated for an exact quote on each referenced page, then offered as an editable suggestion only. A guardian must still review the meaning, answers, range and rights before queueing/approving a complete draft; a suggestion creates no job or released course. Larger units or an unavailable/invalid model retain the manual workflow. The suggestion route is denied by default in a hosted pilot. The owner's local prototype still uses only its configured personal model. A hosted lane requires an explicit operator opt-in `STUDY_HOSTED_PRIVATE_SUGGESTIONS=1`, pilot mode, valid configured public HTTPS origin, a suitable ordinary application provider, and same-origin guardian consent explicitly scoped to hosted use; Token Plan endpoints, subscription keys and local-prototype flags are rejected. Both lanes reserve each provider attempt in PostgreSQL with a per-family rolling limit of three per 24 hours (including failed calls), one active request with a five-minute recovery lease, and no raw educational text or provider response in the quota ledger. The service sends no child profile data; guardians must confirm that the selected original pages themselves contain no private information. The operator must review provider permissions, retention, cost and privacy policies before enabling hosted use. A complete unit outside the bound stays manual rather than silently sending a truncated unit.

The same authenticated classroom reader route serves **only the current pinned page** after room authorization and matching family course ownership. Original PDF objects are stored by SHA-256 under the existing configured E: reader root (`private/<family>/<digest>.pdf`); the new SQL table records private metadata. The registered open-license story also archives approved bytes under `licensed/<digest>.pdf`. An old fixed-filename cache can migrate only if its hash exactly matches a missing published revision; missing or damaged pinned bytes return a recoverable 409 rather than downloading a newer edition. Backups must include these independent object roots as well as PostgreSQL. Family reader-object deletion/retention policy must be completed before production use (not provided by this local prototype).

Use synthetic PDFs in `backend/test_private_reading.py` for acceptance: two different revisions, exact restore, complete range and knowledge-check sequence, wrong evidence/range rejection, second-family access denial, current-page enforcement, and observation versus assessment evidence. No external credentials or provider calls are needed.

### Original-page readiness and local narration acceptance

The learner's Continue action stays disabled until the actual pinned page image has loaded with nonzero natural width. If a disposable filesystem loses the PDF bytes, show the missing-page state and an explicit retry; the guardian can return to restore the exact source without treating the text or a greeting as a page observation. Already submitted event retries preserve their idempotency. This is a UI guard, not proof of what a child read. A private PDF page uses only a device-reported local English speech voice; an empty voice list or remote-only voice leaves text available, and the learner can deliberately tap Replay when a local voice appears. The synthetic mobile-width browser test removes and restores the same PDF bytes, checks that no event is recorded on the missing page, and verifies exact pinned English utterances for the first and second pages, no private-page narration HTTP request, and no unsolicited playback when voices arrive. Actual audio audibility and hardware remain separate phone checks.

For the verified Power Up Second Edition Level 1 Unit 1 pair, the family shelf now provides a separate [Cambridge One learner web sign-in](https://www.cambridgeone.org/login) for existing entitlements as well as the two BlinkLearning demos. Access must be checked independently for the Pupil's Book eBook, Practice Extra online activities, and original Activity Book pages. The [Pupil's Book listing](https://shop.cambridge.org/english/product/2700248230) and [Activity Book Digital Pack listing](https://shop.cambridge.org/english/product/2700248231) describe different entitlements; [Cambridge One's code explanation](https://cambridgeonehelp.cambridge.org/hc/en-gb/articles/41606489238034-What-is-the-difference-between-the-Student-s-Book-code-and-the-Workbook-code) distinguishes online workbook activities from a workbook eBook. No family entitlement or original pages are assumed. Links open separately without sharing the app's room token or marking learning completion; returning to the application preserves the existing room. Device/browser sign-in and actual entitled unit access remain external checks.

Review slots are scheduled from the original completed classroom. A family can complete overdue Day 1 and Day 7 tasks on the same day, retaining the original version and independent task IDs. The parent view labels these as **planned** review slots and displays the actual retake start/completion timestamps supplied by the existing classroom and event records. A completed legacy row without event timestamps shows that its actual completion time is unknown. Evidence aggregates remain grouped by planned slot; they do not show independently measured retention intervals. A later retention evaluation must use actual elapsed time and prior exposures to the same item, rather than treating two catch-up retakes in one visit as independent recall at day 1 and day 7.

Newly prepared private-reader units retain a structured link from each reviewed comprehension/homework question to its earlier immutable reading step. After the response commits, the latest question offers **和 Momo 回看原书第 N 页**. The protected reader-review endpoint chooses the source from the committed question and room-pinned PDF digest (not a caller-selected page), reuses existing family ownership checks, and returns only that page with no cache. Review mode can read the exact page via local device speech after it loads; returning leaves the next classroom step and existing score/evidence unchanged. If pinned bytes are missing, show a retry/return without awarding evidence or substituting another file. Older immutable releases without a structured source reference still work with their original feedback. New family approvals are separately published courses, not in-place replacement of existing family versions. This is coached review, not new independent assessment or mastery evidence; no original workbook questions are implied.

### Review eligibility and unverified endings

Day-1/day-7 tasks require a terminal original classroom with at least one
scored event (including incorrect answers). Observation, skipped media and
unverified responses alone do not qualify. A source-dependent classroom ending
with `caption_unverified` also cannot establish a completed review. Previously
created but unstarted ineligible tasks stay in storage and cannot be launched;
already-started attempts and their immutable evidence remain accessible.
A terminal retake without qualifying evidence is displayed in ended review
history as “已结束 · 未验证,” with its recorded end time rather than a claimed
completion time. This does not indicate mastery or delete any prior evidence.

### Whole-unit source pairing (T01/T02/T04 source preparation)

The guardian may save a private immutable unit-source manifest using two
separately uploaded, authorized PDFs: pupil book and optionally activity book.
The component identity (series, edition, level, role-specific ISBN where
known), physical PDF page range, optional printed first page and
guardian-declared coverage are recorded independently. The selected first
PDF page must contain the unit number and title together; the guardian
confirms this is the actual unit opening, not a contents page. This is a
local textual gate, **not** proof of publisher authenticity, complete unit
coverage, rights, official exercise answers or audio availability.

For Power Up Second Edition Level 1, the known ISBNs are 9781009810029
(pupil) and 9781009810081 (activity). Cambridge Spain's
[Components](https://www.cambridge.es/en/catalogue/primary/courses/powerup2ed/components)
page links public excerpts which are not a matching Unit 1 pair: the pupil
excerpt starts Unit 1 (printed 6–13, physical PDF 3–10); the workbook excerpt
is Unit 5 (printed 56–67). Their separately listed Unit 1 digital demos are
not the public PDFs. No publisher content is downloaded or bundled by this
feature. The first-edition and wrong-unit sources cannot substitute for the
second-edition Unit 1 pair.

`family_unit_sources` migration 023 stores immutable family-owned manifests
with exact reader SHA-256 and a canonical manifest digest. Identical saves
return the same manifest. Missing workbook is explicit, and a selected
manifest can verify both bytes independently after a newer upload or after
recovery. The existing recovery bundle already verifies all family reader
objects; database backup includes the new table. No external provider calls,
no child data, and no publishing or scoring are triggered by saving a
manifest. The original single-PDF authoring flow retains its supplemental questions.

### Original workbook companion (T02/T04/T07/T08)

A usable pair can be selected for a family-private lesson. The guardian
checks a reading comprehension question against the pupil PDF and selects
one to twelve original workbook exercises by physical PDF page, optional printed page,
a short exact label/phrase visible on that page, and a reviewed hint.
The app compiles the entire selected pupil-page range, one distinct scored
reading check and the selected sequence of **ungraded** workbook companions. Partial pupil sample
coverage is labelled in the title; no claim that a selected workbook
activity covers all unit exercises or is an official answer key. No
automatic conversion of a drawing, handwritten or real-world observation
exercise into a multiple-choice question.

The source is validated at enqueue, worker compilation and approval.
Both page roles are independently pinned. A room can only view its active
workbook page; the existing reading and committed reading-question review
routes never substitute workbook bytes, even at the same physical page
number. Momo reads the selected label and can repeat the reviewed hint on
the device; no external provider receives the PDF, derived prompt or hint.
The child can report an attempt only when the page has loaded, or end the
workbook segment unverified. The server rechecks workbook bytes before
recording an attempt. This is self-report, not a correctness or completion
judgment. Multiple selected exercises must have unique non-overlapping exact
labels in PDF text order; same-page tasks have separate immutable step IDs,
separate hints and independent outcomes. Each skip/unavailable activity
advances only that step; exact bytes may be restored before a later task.
The parent sees counts of attempted and unverified activities, not a
workbook score. Existing single-exercise snapshots retain their original
step ID and request shape. If reading comprehension was skipped and only the workbook
was attempted, no scored review is scheduled. An unavailable workbook
does not erase an earlier valid reading answer. No new audio material,
publisher answer key, handwriting assessment or real device speech
accuracy is implied. Backup validation includes the independently pinned
workbook revision.

The authoring UI shows selectable local extracted page text to avoid
retyping the original exercise label. Selection is optional; the server
checks every label against its own pinned page. The initial release is
bounded to 12 selected activities per lesson, not a claim of exhaustive
workbook coverage.

### Evidence-guided review recommendation and pinned Momo focus (T08/T09)

The guardian's learning tab now recommends one next actionable review.
First resume an already-started retake, including expired unfinished rooms
that the existing authorized resume route can reopen. Otherwise choose from
the 20 oldest eligible pending review tasks: a task more than seven days
overdue takes priority; among other currently due tasks, prefer one with
recent scored mistakes, then the oldest due task. Future due tasks are
shown as a schedule only, never launched early.

Focus is derived from the latest scored response **per stage** in the exact
original classroom and its eligible completed retakes (same learner, course
and version). Correct and incorrect scored responses count; reading
observations, unverified sensing, skipped source and ungraded workbook
attempts do not change a scored response. This is a small deterministic
instructional choice, not a mastery classification. No other child's
evidence, unrelated course or newer version is substituted.

Migration 024 adds an optional pinned focus plan to new retakes. At launch,
the server stores which previously scored stages need practice. Later
answers in other sessions do not rewrite the retake's plan. When Momo
reaches one of those stages, a gentle reminder invites the learner to try
independently before checking. It reveals no answer and changes neither
the published original pages nor the independently scored questions,
objectives, feedback rules or scheduled review slots. Existing historical
retakes without a plan remain usable. The recommendation is recalculated on
the next family-page read. A separate adaptive coached-practice lane and
new example selection are future work, not implied by this cue.

### Local scan transcription lane (migration 025)

For an image-only private PDF page, the family portal shows the original image and offers entry of a guardian-reviewed transcription, optionally seeded by real local English Tesseract OCR. OCR defaults off, never runs on a public pilot, and does not call web or model services. To enable on a personal native installation, set `STUDY_LOCAL_READER_OCR=1`, `STUDY_LOCAL_OCR_EXECUTABLE` / `STUDY_LOCAL_OCR_EXECUTABLE_SHA256` to the trusted absolute Tesseract binary and its digest, and `STUDY_LOCAL_OCR_MODEL` / `STUDY_LOCAL_OCR_MODEL_SHA256` to the trusted absolute `eng.traineddata` file and its digest. On Windows, both paths must be on E:. The operator supplies installed compatible binaries and DLLs; this change does not install them or enable the service automatically.

One local OCR request at a time per worker, explicit confirmation, deadline and bounded raster/output; only English. No draft is persisted before guardian review. Saved scan text is family-scoped, bound to the original PDF digest and physical page; native text cannot be overridden. Each completely selected unit pins the current reviewed text into the immutable authoring request/source snapshot; later edits do not update queued/released lessons. Worker and approval revalidate original bytes and evidence against the reviewed transcription. Original images are still served per current authenticated room; local speech and recap explicitly use the guardian-reviewed transcription, not independently verified machine truth. A scan with missing review cannot silently become a partial unit, and scanned text is not sent to the optional external AI suggestions route.

This supports standalone scanned pupils' books and mixed native/scan interior pupil pages in an already valid paired manifest; the paired edition-heading gate still requires native text. See the scanned interior workbook locator below. Does not understand illustrations, read handwritten answers, certify OCR accuracy, or imply publisher exercise keys. Database backup includes reviewed text and existing reader-root hash verification covers original PDF bytes.

### Original scanned workbook activity locator

For a paired workbook whose first page passes the existing native-text unit/edition gate, the paired editor can now review an image-only interior page in place. Optional configured local OCR produces a text draft; a guardian must correct/confirm and save the page text, choose a unique short label from that transcription, and mark two corners of the actual exercise region on the full page. Normalized coordinates and the workbook's own reviewed text are pinned under its original digest in the course source (not the pupil text). The classroom displays the original page and the highlighted location, with the existing independent guardian-reviewed hint and ungraded attempt/skip evidence. Updating the editable transcription does not change queued or published locations. Missing pinned bytes are unverified; prior reading evidence is preserved. One selected exercise per scanned physical page; duplicate labels still require a more specific unique label. Native text pages keep their original ordered-label flow, including multiple activities per page. No automatic layout/reading-order, handwritten-answer or original listening/media correctness is claimed. Entirely scanned opening pages do not bypass the unit identity gate.

### Original workbook activities with an original listening dependency

The guardian may designate a selected original exercise as audio-dependent by entering the printed track label from its reviewed workbook page and explicitly choosing a family-owned WAV/MP3 upload (or recording that the audio is not provided). The exact exercise, label, original upload UUID, MIME, byte count and SHA-256 are pinned; same-name uploads or other-family media cannot substitute. FFprobe verifies a single audio stream locally before queueing. This is guardian-confirmed association, not publisher verification or licensing acquisition. The existing workbook order, passage evidence and ungraded paper attempts stay intact.

An active authenticated classroom can request only its current exercise's pinned original recording. Momo's shared audio player stops its narration before original playback; only its actual completed clip callback sends a separate, ungraded playback observation. The API rechecks the exact original page and bytes before recording playback and before an attempt. A pause, failure, skipped or missing original must not count as a successful attempt; the child can skip just this exercise and continue. Playback does not establish audibility, understanding, correct answers, or mastery. New or replaced media cannot change old rooms. Recovery validates still-registered pinned bytes; intentionally deleted family uploads stay unavailable rather than being replaced.

### Textbook request identity and matching owned unit

The family discovery request parses the Power Up series, edition, level and printed unit independently. For example, `Power Up Unit 2` leaves level unspecified, while `Power Up 1 Unit 2` selects Level 1, Unit 2. A generic title or an unknown source is not inferred from a unit number; conflicting/invalid explicit identity is rejected. Chinese numbered units are supported. The requested unit remains in the web query; a curated book-level reference only exposes a known unit-specific link or reviewed syllabus topic if it corresponds to that request. A Unit 1 demo is not a Unit 5 match. Saving a generic book retains its full catalog metadata; the active selected unit uses its explicit printed unit number, not an array offset or the first default unit. Same-tab reload retains that explicit choice only if its book remains in the authenticated family's shelf; manual changes clear the saved request selection.

For an explicit Power Up unit, the app first checks the authenticated family's matching saved source manifests and recently released private classrooms, with exact series/edition/level filters wherever given. If a local match exists, it does not perform a network lookup by default; the guardian may explicitly request additional web references when configured. Missing edition/level or multiple owned matches are shown as choices rather than automatically selected. The UI distinguishes guardian-attested full original-page range, partial source, and missing/mismatched source; a published classroom has selected reviewed exercises, not proof of every publisher exercise. The chosen manifest can open its existing paired editor without re-entering identity. Starting a specific released family lesson requires an explicit learner and course selection, and `POST /api/family/learners/{id}/unit-classrooms` rechecks the owner's manifest, version, original PDF bytes and provided original workbook audio within the start transaction. A declared missing recording/partial range remains honestly partial, a corrupted pinned source cannot start on this path, and other editions, units or families cannot substitute. No search acquires publisher access automatically, publishes a new lesson, or changes an older classroom's pinned version.
