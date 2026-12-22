import {useEffect, useState, type FormEvent} from 'react';
import {
  ApiError, getStudioSession, signInStudio, signOutStudio, loadTemplates, previewCourse, publishCourse, rehearseCourse,
  type Attempt, type CourseFlow, type Classroom, type Draft, type DraftActivity, type Phase, type Template, type Preview,
} from './api';
import {PilotTools} from './pilot-studio';
import {takeKnowledgeHandoff} from './knowledge-handoff';
import {Asset, assetLabels} from './toys';
import {Choices, roomPrompt, StageVisual, isListening} from './room-view';

type Stage = Exclude<Phase,'done'>;
const fullDefaults: Pick<Draft['activities'],'demo'|'transfer'> = {
  demo:{prompt:'This is a ball.', asset_id:'soccer-ball', audio_asset_id:'this-is-a-ball-v1', options:[]},
  transfer:{prompt:'Which one is a ball?', audio_asset_id:'which-one-is-a-ball-v1', correct_option_id:'ball',
    options:[{id:'other',label:'蓝色玩具卡车',asset_id:'toy-truck'},{id:'ball',label:'红色游戏球',asset_id:'playground-ball'}]},
};
const clips: Record<string,string> = {
  'show-me-red-v1':'Show me red.',
  'this-is-red-v1':'This is red.',
  'which-one-is-red-v1':'Which one is red?',
  'show-me-the-ball-v1':'Show me the ball.',
  'this-is-a-ball-v1':'This is a ball.',
  'which-one-is-a-ball-v1':'Which one is a ball?',
};
const slugPattern = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;
const stageLabels: Record<Stage,string> = {listening:'听音选图',listening_choice:'听音选图',demo:'示范',vision:'实物识别',picture:'图片选择',transfer:'换图再认'};

function describeError(error: unknown) {
  const code = error instanceof ApiError ? error.status : 0;
  if (code === 401 || code === 403) return '教研凭证未通过验证，或会话已过期。请重新登录。';
  if (code === 422) return '草稿或演练未通过校验，请检查必填项、选项和答案。';
  if (code === 409) return '正式版已变化，或预览已失效。请重新读取模板后再预览。';
  if (code === 503) return '教研服务未就绪。';
  return '连接失败，请重试。若刚确认发布，请先重新读取模板核对版本。';
}

function AssetField({value, onChange, caption}: {value: string; onChange: (id:string)=>void; caption:string}) {
  return <label>{caption}
    <select value={value} onChange={e=>onChange(e.target.value)}>
      <option value="">无</option>
      {Object.entries(assetLabels).map(([id,label])=><option key={id} value={id}>{label}</option>)}
    </select>
    {value && <span className="stage-asset asset-thumb"><Asset id={value}/></span>}
  </label>;
}

export function Studio() {
  const [key,setKey] = useState('');
  const [pilot,setPilot] = useState<boolean|null>(null);
  const [authenticated,setAuthenticated] = useState(false);
  const [templates,setTemplates] = useState<Template[]>([]);
  const [template,setTemplate] = useState<Template|null>(null);
  const [newSlug,setNewSlug] = useState<string|null>(null);
  const [draft,setDraft] = useState<Draft|null>(null);
  const [preview,setPreview] = useState<Preview|null>(null);
  const [room,setRoom] = useState<Classroom|null>(null);
  const [history,setHistory] = useState<Attempt[]>([]);
  const [busy,setBusy] = useState(false);
  const [stale,setStale] = useState(false);
  const [status,setStatus] = useState('');
  const [preparationId,setPreparationId] = useState<string|undefined>(undefined);

  function clearPreview() {setPreview(null);setRoom(null);setHistory([]);}
  function select(next: Template|null) {
    setNewSlug(null);setTemplate(next);setDraft(next?.draft ?? null);clearPreview();setStale(false);
    setPreparationId(undefined);setStatus('');
  }
  function importKnowledgeDraft(available: Template[]) {
    const base = available.find(item=>item.draft.flow==='picture');
    if (!base) return false;
    const prepared = takeKnowledgeHandoff();
    if (!prepared) return false;
    select(base);setNewSlug(prepared.courseId);setDraft(prepared.draft);setPreparationId(prepared.preparationId);
    setStatus('知识中心草稿已载入。请核对内容，生成预览并手动确认发布。');
    return true;
  }
  useEffect(()=>{
    let active = true;
    void getStudioSession().then(async session=>{
      if (!active) return;
      setPilot(session.pilot);setAuthenticated(session.authenticated);
      if (session.pilot && session.authenticated) {
        const next = await loadTemplates('');
        if (active) {setTemplates(next);if (!importKnowledgeDraft(next)) select(next[0] ?? null);}
      }
    }).catch(err=>{if (active) setStatus(describeError(err));});
    return ()=>{active=false;};
  },[]);
  function edit(next: Draft) {setDraft(next);clearPreview();setStatus('');}
  function editActivity(phase: Stage, next: DraftActivity) {
    if (draft) edit({...draft,activities:{...draft.activities,[phase]:next}});
  }
  function toggleListening(enabled: boolean) {
    if (!draft || draft.flow !== 'picture') return;
    const activities = {...draft.activities};
    if (enabled) {
      const source = activities.picture;
      activities.listening = {
        prompt:clips['show-me-red-v1'], audio_asset_id:'show-me-red-v1',
        options:source?.options?.map(o=>({...o})) ?? [], correct_option_id:source?.correct_option_id ?? null,
      };
    } else delete activities.listening;
    edit({...draft,activities});
  }

  const conflictingSlug = newSlug !== null && templates.some(t=>t.course_id === newSlug.trim());
  const slugInvalid = newSlug !== null && (!slugPattern.test(newSlug.trim()) || newSlug.trim().length > 40 || conflictingSlug);

  function editFlow(flow: CourseFlow) {
    if (!draft || flow === draft.flow) return;
    const {demo,vision,picture,transfer} = draft.activities;
    const activities = flow === 'full' ? {
      demo:demo ?? template?.draft.activities.demo ?? fullDefaults.demo, vision,picture,
      transfer:transfer ?? template?.draft.activities.transfer ?? fullDefaults.transfer,
    } : {vision,picture};
    edit({...draft,flow,activities});
  }
  async function load(event?: FormEvent<HTMLFormElement>) {
    event?.preventDefault();
    if (busy || (!key.trim() && !authenticated)) return;
    setBusy(true);setStatus('');
    try {
      if (pilot && !authenticated) {
        await signInStudio(key.trim());setAuthenticated(true);setKey('');
      }
      const next = await loadTemplates(pilot ? '' : key.trim());
      const matching = next.find(t=>t.course_id === template?.course_id);
      setTemplates(next);
      if (importKnowledgeDraft(next)) return;
      if (newSlug !== null && draft) {
        setTemplate(matching ?? next[0] ?? null);clearPreview();setStale(false);
        setStatus('已读取最新模板，保留新课程草稿；如标识已被占用，请换一个。');
      } else if (stale && matching && draft) {
        setTemplate(matching);clearPreview();setStale(false);setStatus('已读取最新版本，保留你的草稿。');
      } else {
        select(matching ?? next[0] ?? null);
        setStatus(next.length ? '模板已加载。' : '暂无可编辑模板。');
      }
    } catch (err) {
      if (pilot && err instanceof ApiError && [401,403].includes(err.status)) setAuthenticated(false);
      setStatus(describeError(err));
    } finally {setBusy(false);}
  }

  async function logout() {
    if (busy) return;
    setBusy(true);
    try {
      await signOutStudio();setAuthenticated(false);setKey('');setTemplates([]);select(null);
      setStatus('已退出教研工作台。');
    } catch (err) {setStatus(describeError(err));}
    finally {setBusy(false);}
  }

  async function buildPreview() {
    if (!draft || !template || busy || stale || slugInvalid) return;
    setBusy(true);clearPreview();setStatus('');
    try {
      const result = await previewCourse(pilot ? '' : key.trim(),newSlug?.trim() ?? template.course_id,newSlug === null ? template.version : 0,draft,preparationId);
      setPreview(result);setRoom(result.room);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) setStale(true);
      setStatus(describeError(err));
    } finally {setBusy(false);}
  }

  async function rehearse(kind: Attempt['kind'],choice?: string,confidence?: number) {
    if (!preview || !room || busy) return;
    setBusy(true);setStatus('');
    const next = [...history,{event_id:crypto.randomUUID(),activity_id:room.activity?.id ?? room.phase,kind,choice,confidence}];
    try {
      const rehearsed = await rehearseCourse(pilot ? '' : key.trim(),preview.preview_token,next);
      setHistory(next);setRoom(rehearsed);
    } catch (err) {setStatus(describeError(err));}
    finally {setBusy(false);}
  }

  async function publish() {
    if (!preview || !template || busy || stale) return;
    setBusy(true);setStatus('');
    try {
      const next = await publishCourse(pilot ? '' : key.trim(),preview.preview_token);
      const published = {...template,paused:false,course_id:next.course_id,title:next.title ?? draft?.title ?? template.title,version:next.version,draft:draft ?? template.draft};
      setTemplates([...templates.filter(t=>t.course_id!==published.course_id),published]);
      select(published);
      setStatus(`已发布 V${next.version}，只影响新开的课堂。`);
    } catch (err) {clearPreview();setStale(true);setStatus(describeError(err));}
    finally {setBusy(false);}
  }

  return <main>
    <header><span>STUDY FOR BABY</span><nav aria-label="教研导航"><a href="?mode=knowledge">知识中心</a> · <a href="?">返回课堂</a></nav></header>
    <section className="card studio">
      <h1>教研工作台</h1>
      <p>修改课程草稿后先预览演练。只有点击确认发布，才会生成正式版本。</p>
      {pilot === null && <p>正在检查教研服务… <button className="secondary" onClick={()=>location.reload()}>重新连接</button></p>}
      {pilot !== null && !(pilot && authenticated) && <form className="studio-form" onSubmit={load}>
        <label>教研密钥<input value={key} type="password" autoComplete="current-password" disabled={busy}
          onChange={e=>{setKey(e.target.value);if (!pilot) {setTemplates([]);select(null);}}}/></label>
        <button disabled={busy || !key.trim()}>{pilot ? '登录教研工作台' : templates.length ? '重新读取模板' : '读取模板'}</button>
      </form>}
      {pilot && authenticated && <div className="actions">
        <button className="secondary" disabled={busy} onClick={()=>void load()}>重新读取模板</button>
        <button className="secondary" disabled={busy} onClick={()=>void logout()}>退出登录</button>
      </div>}
      <p className="status" role="status">{status}</p>
      {preparationId && <small>知识中心备课参考 ID：{preparationId}</small>}
      {template && draft && (!pilot || authenticated) && <>
        <fieldset className="studio-form" disabled={busy}>
          <label>课程模板<select value={template.course_id} onChange={e=>select(templates.find(t=>t.course_id===e.target.value) ?? null)}>
            {templates.map(t=><option key={t.course_id} value={t.course_id}>{t.title} · {t.version ? 'V'+t.version : '未发布'}</option>)}
          </select></label>
          {draft.flow === 'picture' && newSlug === null && <button type="button" className="secondary"
            onClick={()=>{setNewSlug('');edit({...draft,title:draft.title+'（副本）'});}}>复制为新课程</button>}
          {newSlug !== null && <>
            <label>新课程标识<input value={newSlug} maxLength={40} placeholder="例如 red-and-blue"
              autoCapitalize="off" spellCheck={false} onChange={e=>{setNewSlug(e.target.value);clearPreview();setStatus('');}}/></label>
            <small>{conflictingSlug ? '该标识已被占用，请使用新标识。' : '使用小写英文字母、数字和连字符。新课程不会覆盖模板。'}</small>
          </>}
          <label>课程标题<input maxLength={160} value={draft.title} onChange={e=>edit({...draft,title:e.target.value})}/></label>
          <label>课堂流程<select value={draft.flow} onChange={e=>editFlow(e.target.value as CourseFlow)}>
            {draft.flow === 'picture' ? <option value="picture">只做图片</option> : <>
              <option value="single">单步</option><option value="full">完整小课</option>
            </>}
          </select></label>
          {draft.activities.vision && <label>实物识别等待秒数<input type="number" min={1} max={60} step={1}
            value={draft.timeout_seconds} onChange={e=>edit({...draft,timeout_seconds:e.target.valueAsNumber || 1})}/></label>}
          {draft.flow === 'picture' && <label className="inline-field"><input type="checkbox"
            checked={Boolean(draft.activities.listening)} onChange={e=>toggleListening(e.target.checked)}/>启用听音选图</label>}
          {(Object.entries(draft.activities) as [Stage,DraftActivity][]).map(([phase,activity])=><fieldset key={phase} className="studio-form">
            <legend>{stageLabels[phase] ?? phase}</legend>
            {phase === 'listening' ? <>
              <label>听音音频<select value={activity.audio_asset_id ?? ''} onChange={e=>editActivity(phase,{
                ...activity,prompt:clips[e.target.value],audio_asset_id:e.target.value,
              })}>
                {Object.entries(clips).map(([id,prompt])=><option key={id} value={id}>{prompt}</option>)}
              </select></label>
              <small>孩子听完后才看到图片，不会看到英文台词。</small>
            </> : <>
            <label>{stageLabels[phase]}台词<textarea maxLength={160} lang="en" value={activity.prompt ?? ''}
              onChange={e=>editActivity(phase,{...activity,prompt:e.target.value,audio_asset_id:null})}/></label>
            <small>{activity.audio_asset_id ? '已配固定英语音频，修改台词后会取消该音频。' : '未配固定录音，课堂可使用本地英语语音或阅读台词。'}</small>
            </>}
            {phase === 'demo' && <AssetField caption="示范素材" value={activity.asset_id ?? ''}
              onChange={id=>editActivity(phase,{...activity,asset_id:id || null})}/>}
            {activity.options?.map((option,index)=><fieldset key={option.id} className="studio-form">
              <legend>选项 {index+1}</legend>
              <label>选项名称<input value={option.label} onChange={e=>editActivity(phase,{
                ...activity,options:activity.options.map(o=>o.id===option.id ? {...o,label:e.target.value} : o)
              })}/></label>
              <AssetField caption="选项素材" value={option.asset_id} onChange={id=>editActivity(phase,{
                ...activity,options:activity.options.map(o=>o.id===option.id ? {...o,asset_id:id} : o)
              })}/>
              <label className="inline-field"><input type="radio" name={'correct-'+phase} checked={activity.correct_option_id===option.id}
                onChange={()=>editActivity(phase,{...activity,correct_option_id:option.id})}/>设为正确答案</label>
            </fieldset>)}
          </fieldset>)}
          <button type="button" onClick={buildPreview} disabled={stale || slugInvalid || !draft.title.trim()}>生成预览</button>
        </fieldset>
        {pilot && <PilotTools key={template.course_id+'-'+template.version} template={template} draft={draft}
          newSlug={slugInvalid ? '' : newSlug?.trim() ?? null} disabled={busy} onRestoreDraft={edit}
          onCourseChanged={async ()=>{
            const next=await loadTemplates('');
            setTemplates(next);select(next.find(item=>item.course_id===template.course_id) ?? next[0] ?? null);
          }} />}
      </>}
      {preview && room && (!pilot || authenticated) && <section className="studio-current" aria-label="待发布演练">
        <h2>{room.course.title ?? draft?.title} · 预览演练</h2>
        <p>演练不写入正式数据，也不会打开摄像头。</p>
        <StageVisual room={room}/>
        <p className="prompt" lang="en">{roomPrompt(room)}</p>
        {room.activity?.audio_asset_id && <audio controls preload="none" aria-label="演练英语音频" key={room.activity.id}
          src={import.meta.env.BASE_URL + 'audio/' + room.activity.audio_asset_id + '.mp3'}/>}
        {isListening(room) && <div className="actions">
          {room.phase === 'listening' && <button disabled={busy}
            onClick={()=>rehearse('audio_played')}>模拟播放完成</button>}
          <button className="secondary" disabled={busy} onClick={()=>rehearse('audio_fallback')}>模拟跳过听音题</button>
        </div>}
        {room.phase === 'listening_choice' && <Choices room={room} disabled={busy} choose={id=>rehearse('listening',id)}/>}
        {room.phase === 'demo' && <button disabled={busy} onClick={()=>rehearse('continue')}>继续</button>}
        {room.phase === 'vision' && <div className="actions">
          <button disabled={busy} onClick={()=>rehearse('vision','ball',.8)}>模拟识别到球</button>
          <button disabled={busy} onClick={()=>rehearse('vision','other',.8)}>模拟其他物体</button>
          <button disabled={busy} onClick={()=>rehearse('camera_unavailable')}>模拟摄像头不可用</button>
          <button disabled={busy} onClick={()=>rehearse('timeout')}>模拟超时</button>
        </div>}
        {(room.phase === 'picture' || room.phase === 'transfer') && <Choices room={room} disabled={busy}
          choose={id=>rehearse(room.phase === 'picture' ? 'picture' : 'transfer',id)}/>}
        {room.result && <p role="status">
          {({demo_viewed:'示范完成',physical_correct:'实物识别成功',picture_correct:'图片选择正确',picture_other:'选了另一张图片',
            transfer_correct:'换图辨认正确',transfer_other:'换图选了另一张图片',camera_unavailable:'摄像头不可用，转入图片',
            listening_correct:'模拟听音选择正确',listening_other:'模拟听音选了另一张图片',audio_unavailable:'模拟跳过听音题',
            timeout:'识别超时，转入图片',other_object:'识别到其他物品，转入图片'} as Record<string,string>)[room.result] ?? room.result}
        </p>}
        <div className="actions">
          <button disabled={busy} onClick={publish}>确认发布</button>
          <button disabled={busy} className="secondary" onClick={()=>{setRoom(preview.room);setHistory([]);}}>重新演练</button>
          <button disabled={busy} className="secondary" onClick={clearPreview}>取消预览</button>
        </div>
      </section>}
    </section>
  </main>;
}
