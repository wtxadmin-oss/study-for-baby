# 家庭私有音视频的本地分析

家长上传已有授权的媒体后，在「我的素材」播放预览中可主动点击「本地分析媒体」。当前能力：

- 探测本地音/视频时长、音频流与画面流，列出均匀采样位置。均匀采样不代表教材的重点或语义理解。
- 在选中位置生成单帧 JPEG 或最长 10 秒的单声道 16 kHz WAV 片段，供家长查看、试听和准备课程。
- 源文件仍由家庭拥有；派生预览不写数据库或磁盘，只在当前页面内存里，离开预览即释放客户端临时链接。
- 不自动上传到外部 ASR、视觉模型、LLM，也不生成或假装生成讲课文字稿。自动课程内容提取和教师审核仍是后续能力。

## 运行要求和限制

本机 PATH 需有可信来源的 FFmpeg 与 FFprobe（基础解析用 FFmpeg 7.1.6 验证），缺失时提供可恢复错误，不影响原媒体上传和播放。在个人 Windows 上，已验证安装的 FFmpeg 9.1 Essentials 目录为 `E:\study-for-baby-tools\ffmpeg-9.1-essentials\verified\ffmpeg-9.1-essentials_build\bin`。启动脚本仅当该目录同时存在 `ffmpeg.exe` 与 `ffprobe.exe` 时，将它前置到本次应用进程继承的 PATH；退出时恢复原值，不修改系统或用户级 PATH。目录缺失时维持原 PATH。Windows 仍使用个人 E: 私有目录；不接触公司项目。云端受控测试容器如需启用解码应安装 FFmpeg，并且使用独立容器资源上限/沙箱；代码层的限制不是操作系统沙箱。

当前上传上限沿用 30 MiB；解码支持 MP4、WebM、WAV、MP3，不分析图片。有效时长必须在 0–3600 秒，视频最大 3840×2160 像素总量。探测/解码每次最多 12 秒，拒绝超限，不自动重试。每个服务进程最多运行一个本地媒体分析/提取任务，无后台队列。强制允许的容器格式、禁止网络协议和 MP4 外部 track 引用、限制流数/线程/单个内存分配，依赖系统 FFmpeg 安全更新。此功能是教学素材预览，不是对任意不可信媒体的通用生产级解码平台。

## HTTP 契约

所有路径须有有效家长会话，并且原始资料属于当前家庭；服务端拒绝任意 URL、路径及未经确认的处理请求。

- `POST /api/family/library/media/{id}/analyze` JSON `{"confirm":true}` → 本地时长、流信息、建议时间点、`processing:"local_only"`、`transcript_status:"not_generated"`。
- `POST /api/family/library/media/{id}/preview` JSON `{"confirm":true,"kind":"frame","start_seconds":0.5}` → 私有、不可缓存 JPEG；`"kind":"audio"` 返回最长 10 秒 WAV。
- 资料不存在、不属于该家庭或已删除则 404；不合法/超限/无法解码 422；并发忙 429；工具不可用 503。

家长删除素材后无法再访问新生成的片段。网页取消请求/离开时回收预览 URL；不使用远程媒体服务，不增加额外派生文件存储。

## 家庭原素材课堂（T01 / T02 / T04）

家长在「我的教材 → 课程来源 → 我上传的媒体」中选择已上传视频、音频或图片，明确勾选自己有权在本家庭课堂使用原素材，然后选择补充练习目标。可以使用标准模板，不要求模型账号。作者的旧版素材引用课程、未勾选原素材的补充练习和 PDF 原书课堂保持原有路径。

勾选时服务端验证家庭所有权、文件大小并计算原始字节 SHA-256，写入原有队列的不可变来源快照；发布前再次确认原文件和草稿绑定。新课程第一步直接显示或播放原素材，后续是独立的补充练习。原素材不会发送给模型，模型也不会自动产生素材文字稿或识别答案。查看图片或音视频播放到结束后，家长/孩子主动继续才记录一次 `media_viewed`（观察，不是掌握）；跳过仅记录 `media_unavailable`（未验证）。页面切换或后台暂停音视频，Momo 在原素材步骤不自动播放教师语音，避免叠音。正常课堂刷新仍恢复服务器已经提交的步骤；没有提交的原素材播放位置暂不保存。

`GET /api/classrooms/{sid}/source-media` 只为当前有效课堂的第一步提供原素材。服务器从课堂凭证、课程版本、学习档案所属家庭和不可变来源查找唯一文件，重新校验字节哈希，拒绝跨家庭、已进入其他步骤或缺失/变化的素材，不接收客户端文件路径或文件 ID。音视频支持 HTTP Range，响应 no-store。原素材仍可由家长删除；旧课程遇到已删除源文件会提示不可用，可跳过而不是自动替换另一次上传。新上传具有不同 UUID，不偷偷恢复旧引用。系统不证明孩子实际看完、听懂或掌握，也不把原素材当作评分听力题。

## 依据真实内嵌字幕编课（T01 / T04）

在家长端「我的教材 → 我上传的媒体 → 按原字幕编课」：检查视频的字幕轨 → 明确选择语言/轨号 → 本地提取完整文字轨 → 选择两个不同的实际字幕时间段 → 在原视频中定位核对 → 审核问题、正确选项及干扰项 → 使用既有队列、审核和私有发布 → Momo 课堂播放原视频并练习。无需新增服务账号。

- 同一个经过验证的 FFprobe 只列流信息；FFmpeg 仅提取选中的受支持文字轨（WebVTT / MOV text / SubRip），使用强制 demuxer、禁网、限时、流数和内存限制。图片字幕、无字幕、超出完整轨限制（200 条、18000 字符）明确报不可用，不将均匀预览或声学信号冒充文字。不做 OCR、自动语音转写或图像理解。
- 返回原文件 SHA-256、轨号、语言、规范化字幕轨 SHA-256、各条起止毫秒和文本。覆盖时间取字幕区间并集，不代表实际听懂、听写完整性或视觉覆盖；无字幕的时段保持未知。字幕文本来自实际提取的原轨，显示的是规范化文字，不保证字幕本身准确。
- 本地规则仅对明确句型提供问题建议，其他合适的英语字幕提供逐词补全建议。家长可编辑并明确审核两个实际选中的不同时间段、不同问题；服务端重新提取同一个文件与同一轨，验证哈希及正确选项出现在字幕中、干扰项不在该字幕中。词面校验不是语义正确性证明，家长须核对原片。
- 仅保存被审核的两段证据和问题于私有来源快照；不保存全轨派生文本。批准再次检查原文件哈希；素材更换、删除或字节不符不会自动替换。已有家长上传素材和原书课堂无需迁移。
- 原素材步骤仍是播放/观察记录，后续两道独立补充题才有选择结果，不把字幕等同正式教材全单元或测量发音掌握。提交后呈现准确时间段和字幕依据，首答前不展示题目依据。
- 新字幕课程无需外部编课模型或配音。已有私人原书课程一并采用服务端来源快照决定本地朗读，禁止私有来源题目的服务端配音端点。普通通用题目配音不变。缺少可用本地英语语音则显示文字；不调用额外模型服务。

### 先带读，再独立作答

字幕课程的原素材步骤会显示同一不可变来源快照中两条已审核的字幕卡（按毫秒排序）；可定位原视频、突出正在对应的字幕、暂停视频用设备本地语音听 Momo 读。没有本地语音仍然显示文字；恢复原课堂时仍显示选定轨的同一字幕，不依赖浏览器默认字幕语言。进入题目后，不再显示教学字幕，提交答案才显示该题的原字幕依据。播放器到末尾或手动继续是观察记录，不证明孩子看完、理解或独立掌握。

新发生的原素材跳过、缺失或字节校验失败直接完成本次字幕课堂，记录未验证（不生成正确或错误答案）。旧客户端若恢复到已跳过原素材但仍停在字幕题的旧课堂，显示未验证结束入口；即使发送有效选项，也只记录新的一条未验证结果。已经提交的历史事件原样保留。普通非字幕素材后的独立词汇补充练习仍可在跳过原素材后继续。字幕练习没有批准的能力目标映射，不用于跨课程的能力弱项诊断。

## 本地语音转写编课（无字幕音视频，T01/T04/T06）

个人 Windows E 盘工作流：

```powershell
# 第一次仅安装官方验证的离线 CPU 依赖，不改数据库或系统 PATH
.\scripts\install-local-asr.ps1
# 在原有 PostgreSQL 已启动的情况下，明确开启当前私有应用进程的 ASR
.\scripts\start-local.ps1 -UseLocalASR
```

可与原有 `-UseTokenPlanPrototype` 独立组合；转写不调用该模型计划、火山、其他网络服务或云端 TTS。默认关闭，原本的本机及独立媒体备课入口在 pilot 或配置公网 origin 时仍拒绝启用。配对原书的选段陪学另有默认关闭、独立授权及限额的私有 HTTPS 试点入口（见 PILOT_DEPLOYMENT.md），不继承本机或儿童语音配置。安装路径固定 `E:\study-for-baby-tools\whisper-1.8.6`；来源为 [whisper.cpp v1.8.6 官方发布](https://github.com/ggml-org/whisper.cpp/releases/tag/v1.8.6) 的 Windows x64 CPU ZIP（SHA-256 b07ea0b1b4115a38e1a7b07debf581f0b77d999925f8acb8f39d322b0ba0a822）及 [官方 ggml-tiny.en 英语权重](https://huggingface.co/ggerganov/whisper.cpp/blob/main/ggml-tiny.en.bin)（77,704,715 字节，SHA-256 921e4cf8686fdd993dcd081a5da5b6c365bfde1162e72b08d75ac75289920b1f）。下载时检查发行者和权重哈希，安装核对 archive 中的所有文件，启动仅向本应用进程设置依赖。运行时逐次校验二进制和模型哈希。其他平台可按 `STUDY_LOCAL_ASR_ENABLED=1`、`STUDY_LOCAL_ASR_EXECUTABLE`、`STUDY_LOCAL_ASR_EXECUTABLE_SHA256`、`STUDY_LOCAL_ASR_MODEL`、`STUDY_LOCAL_ASR_MODEL_SHA256` 配置可信的本地环境；执行时仅继承有限安全变量，CPU 两线程、单处理器，单进程互斥和 120 秒限时。可信程序装在本机不等于 OS 级沙箱。

家长端：选择自己的上传媒体 → 检查本地转写与音轨 → 明确选择音轨，短素材可完整处理；长素材选择原时间轴内 0.1–90 秒的窗口（素材总时长上限 3600 秒） → 本地 FFmpeg 解出单声道 16 kHz PCM，Whisper 生成有近似毫秒时间的英文转写草稿 → 选择两段实际文字、定位原音核对并审核题目 → 原有异步队列、确认发布、原素材播放、Momo 本地读审核后的转写、独立理解/补充练习、提交后依据回看。无模型、超时、无音轨、全零声音、缺少两个可审核段落，均不虚构题目；有声噪音可能误转写，不能以输出证明音频中确实有对应单词。转写错误片段不使用，当前版本不支持直接编辑原始识别稿。未获取整部教材、没有语音识别服务时的远程回退或视觉理解均不宣称已完成。

`POST /api/family/library/media/{id}/transcriptions` 仅对已登录家庭的原始文件运行，选择真实流索引，媒体原始字节哈希在处理前后核对。省略时间参数时仍限定完整素材最多 90 秒；长素材必须同时提交整数毫秒 `start_ms` 和 `end_ms`，禁止超出原文件时长、逆序或超过 90 秒。FFmpeg 使用归一化原时间戳进行精确裁剪，保留延迟音轨的窗口内间隔；仅选段 PCM 交给模型，结果回加原时间偏移。模型依赖或源变化不可复用审核结果。完整转写仅返回浏览器和绑定家庭、素材、引擎摘要与有效期 30 分钟的签名凭证；不落库、不自动上传。 `POST .../transcript-authoring-jobs` 核验签名、同一家庭和素材完整哈希，拒绝修改凭证和跨家庭利用，仅存两段家长审核文本及时间和问题；家长可先定位原音、校对文字（不改时间戳）并重新审核问题与答案。服务端验证更正只针对两段已选签名依据，使用更正后的文字检查正确/干扰项，源快照保留原模型稿与家长确认/校对后的文本。家长的课程预览可查看该固定版本；儿童课堂只投影审核后的文字，不展示原稿。修改或重新生成不会覆盖已发布版本；选段模式还固定原时间窗，家长改选后必须重新提取并审核。课堂从该原素材时间段开始，播放到选段末尾暂停，随后进入对应补充题；原始媒体不裁切、不另存副本。未转写其他时段、不声称覆盖整部影音。正常操作清理临时 WAV/JSON；应用崩溃可能遗留本地处理目录，正式生产需增加清理与权限运维。播放观察不是独立理解验证；缺失源或主动跳过，字幕/转写题保持未验证，不增加能力关联或跨课程诊断。

开发验收：本地隔离 Linux 从官方 v1.8.6 源码构建 CPU CLI，校验上述真实 tiny.en 权重，对不含隐私的合成英语 WAV 实际识别两句 “the book is on the table” / “the ball is under the chair”，分段 0–2000ms / 4980–6980ms；带音轨无字幕 WebM 也成功提取。此为特定合成样本，不代表儿童/真实教室语音的准确率；Windows 独立安装和真实手机仍需分别验证。

## 私有课堂本机语音单轮互动（与素材转写分开）

本机依赖验证完成后，显式启动：

```powershell
.\scripts\start-local.ps1 -UseLocalASR -UseLocalClassroomASR
```

两项开关均默认关闭。仅允许个人电脑回环地址（localhost / 127.0.0.1 / ::1）的应用及回环连接来源；Windows 的 FFmpeg / FFprobe 亦需来自 E 盘；公网 origin、pilot 或未配置可执行文件/权重/FFmpeg 均不启用。不对外提供识别服务、不会自动切换到收费语音。家长在档案设置单独开启“允许本机离线录音转写”；这不授予云端媒体权限。迁移 026 给所有既有档案默认 false，家长随时撤销。每次开始录音还需要明确许可，处理发生在应用所在个人电脑，不承诺手机端本地推理。

私有课堂当前 speaking 活动才可访问 `/api/classrooms/{sid}/media/local-speech`，校验同源、有效课堂浏览器令牌、家长独立授权和活动 ID，在处理完成后重新核验。拒绝非当前活动、过期/重新签发令牌、跨家庭和跨源请求。每次录音最多 5 秒，容器/计时允许不超过 5.5 秒的解码 PCM（超过拒绝）；单音轨 WebM/Opus、Ogg/Opus、分片 MP4/AAC，经 FFprobe 确定实际容器内音轨和编码，再以仅 pipe 协议 FFmpeg 解码。拒绝多轨、音视频混流、不匹配编码、坏数据和超限。静音/极弱信号不产生文字，不能把噪声识别或一般转写当作发音准确度。

固定 v1.8.6 Whisper 可执行文件与权重逐次核验哈希，单本机处理槽、2 CPU 线程、20 秒识别截止，WAV 从 stdin 一次有界写入且 stdout 只返回草稿（模型加载可能延后读入，不能在轮询超时后丢掉未写完的管道），**不生成临时 WAV/JSON、无持久录音或转写文本、无网络调用**。关闭对话框、页面后台、取消、换题时释放麦克风，连接关闭时通知本地子进程停止；已送到个人应用主机的字节无法撤回，撤销后不返回迟到文字。候选文字可编辑/本地朗读，只有点击确认或“我练习了”才写一条未验证表达练习事件，不包含录音或文字，不判对错。可选外部文字反馈仍是独立功能，另有明确发给模型的许可，不自动发送录音稿。

合成英文实际 Chromium MediaRecorder、真实 CPU Whisper 和独立 PostgreSQL 验收；分片 MP4/AAC 与 WebM/Ogg/Opus 实际解码识别通过。真实儿童录音、Windows 二进制实际管道输出、手机麦克风/语音准确度、全双工交互与发音评分仍未验收。


### Provider-free Momo speaking coach

Speaking activities display repeat, slow, help and wait controls immediately. The local coach uses only the immutable current exercise prompt plus fixed supportive phrases. Confirmed typed or transcribed text can be sent explicitly to this coach: exact short English/Chinese classroom requests select a bounded action; unrecognized or ambiguous input receives neutral encouragement. Request text is never scored, persisted, or passed to a language model; skip remains a separate explicit classroom action, and a request cannot count as a confirmed speaking attempt. Wait cancels current speech and requires another explicit ready action. Slow speech uses the device's local English voice at a slower pace, and missing/blocked voices retain visible feedback. The same audio owner stops on mic capture, navigation, or page hiding. Local ASR takes priority even when cloud media consent is also granted; its text cannot be submitted through the separate cloud-feedback UI. A separately authorized cloud dialogue path for non-local mode remains explicit, with cancellation and stale-response protection.
