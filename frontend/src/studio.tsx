import {useEffect, useState, type FormEvent} from 'react';
import {
  ApiError, getStudioSession, signInStudio, signOutStudio, loadTemplates, previewCourse, publishCourse, rehearseCourse,
  type WorkflowKind, type WorkflowStep, type Attempt, type CourseFlow, type Classroom, type Draft, type DraftActivity, type Phase, type Template, type Preview,
} from './api';
import {LocalDraftControls} from './local-draft';
import {ReviewControls} from './review';
import {TeacherAvatar} from './teacher-avatar';
import {isVisionTarget,visionTargets,unitVisionTargets} from './vision-targets';
import {PilotTools} from './pilot-studio';
import {takeKnowledgeHandoff} from './knowledge-handoff';
import {Asset, assetLabels} from './toys';
import {Choices, roomPrompt, StageVisual, isListening} from './room-view';
import {isListeningChoice} from './room-view';
import {LessonAudio} from './room-view';
import './studio-layout.css';
import {StudioRouteAudit,routeEdgeKey} from './studio-route-audit';
import {branchFields,planWorkflowLayout,type LayoutAction,type LayoutProposal} from './studio-workflow-layout';

type PictureStage = 'listening'|'demo'|'picture'|'transfer';
const pictureStages: PictureStage[]=['listening','demo','picture','transfer'];
type Stage = 'listening'|'listening_choice'|'demo'|'vision'|'picture'|'transfer';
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
const stageLabels: Record<Stage,string> = {listening:'听音选图',listening_choice:'听音选图',demo:'示范',vision:'镜头找实物',picture:'图片选择',transfer:'换图再认'};

function describeError(error: unknown) {
  const code = error instanceof ApiError ? error.status : 0;
  if (code === 401 || code === 403) return '教研凭证未通过验证，或会话已过期。请重新登录。';
  if (code === 422) return '草稿或演练未通过校验，请检查必填项、选项和答案。';
  if (code === 409) return '正式版已变化，或预览已失效。请重新读取模板后再预览。';
  if (code === 503) return '教研服务未就绪。';
  return '连接失败，请重试。若刚确认发布，请先重新读取模板核对版本。';
}

type ApprovedImage = {id:string;name:string};
type ApprovedAudio = ApprovedImage & {transcript:string};
const branchLabels = {on_correct:'答对或识别到目标实物',on_other:'答错或识别到其他物体',on_skip:'跳过或未能识别'};
const feedbackFields = ['feedback_correct','feedback_other','feedback_skip','feedback_completed'] as const;
const feedbackLabels = {feedback_correct:'答对反馈',feedback_other:'答错反馈',feedback_skip:'跳过反馈',feedback_completed:'完成反馈'};
function AudioField({value,prompt,approved,onChange}: {value?:string|null;prompt?:string|null;approved:ApprovedAudio[];onChange:(id:string|null)=>void}) {
  const compatible=approved.filter(item=>item.transcript===prompt?.trim());
  return <label>匹配台词的已审核录音<select value={value??''} onChange={e=>onChange(e.target.value||null)}>
    <option value="">不绑定录音</option>
    {value && !compatible.some(item=>item.id===value) && <option value={value}>{value.startsWith('asset-')?'原绑定素材':'内置录音'}</option>}
    {compatible.map(item=><option key={item.id} value={item.id}>{item.name}</option>)}
  </select></label>;
}
function AssetField({value, onChange, caption, approved=[]}: {value: string; onChange: (id:string)=>void; caption:string; approved?:ApprovedImage[]}) {
  return <label>{caption}
    <select value={value} onChange={e=>onChange(e.target.value)}>
      <option value="">无</option>
      {Object.entries(assetLabels).map(([id,label])=><option key={id} value={id}>{label}</option>)}
    {approved.map(item=><option key={item.id} value={item.id}>{item.name}</option>)}
      {value.startsWith('asset-') && !approved.some(item=>item.id===value) && <option value={value}>已引用素材</option>}
    </select>
    {value && !value.startsWith("asset-") && <span className="stage-asset asset-thumb"><Asset id={value}/></span>}
  </label>;
}

export function Studio({embedded=false}:{embedded?:boolean}={}) {
  const [activeStep,setActiveStep]=useState<string|null>(null);
  const [approvedImages,setApprovedImages] = useState<ApprovedImage[]>([]);
  const [approvedAudio,setApprovedAudio] = useState<ApprovedAudio[]>([]);
  const [competencies,setCompetencies] = useState<Array<{id:string;term:string}>>([]);
  async function refreshCompetencies() {
    try {
      const headers=key.trim() && !pilot ? {'X-Editor-Key':key.trim()} : undefined;
      const response=await fetch('/api/studio/knowledge/entries',{headers,cache:'no-store'});
      if(!response.ok){setCompetencies([]);return;}
      const body:{entries:Array<{id:string;term:string;kind:string;status:string}>}=await response.json();
      setCompetencies(body.entries.filter(item=>item.status==='approved' && item.kind==='competency'));
    } catch {setCompetencies([]);}
  }
  async function refreshImages() {
    try {
      const headers=key.trim() && !pilot ? {'X-Editor-Key':key.trim()} : undefined;
      const response=await fetch('/api/studio/materials',{headers,cache:'no-store'});
      if(!response.ok){setApprovedImages([]);setApprovedAudio([]);return;}
      const body:{materials:Array<ApprovedImage & {status:string;kind:string;transcript?:string}>}=await response.json();
      setApprovedImages(body.materials.filter(item=>item.status==='approved' && item.kind==='image'));
      setApprovedAudio(body.materials.filter((item):item is typeof item & {transcript:string} =>
        item.status==='approved' && item.kind==='audio' && typeof item.transcript==='string'));
    } catch {setApprovedImages([]);setApprovedAudio([]);}
  }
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
  const [coveredRoutes,setCoveredRoutes] = useState<string[]>([]);
  const [pendingLayout,setPendingLayout] = useState<LayoutProposal|null>(null);
  const [busy,setBusy] = useState(false);
  const [stale,setStale] = useState(false);
  const [status,setStatus] = useState('');
  const [preparationId,setPreparationId] = useState<string|undefined>(undefined);

  function clearPreview() {setPreview(null);setRoom(null);setHistory([]);setCoveredRoutes([]);setPendingLayout(null);}
  function select(next: Template|null) {
    setActiveStep(null);setNewSlug(null);setTemplate(next);setDraft(next?.draft ?? null);clearPreview();setStale(false);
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
      if (session.authenticated) {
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
    const order=draft.order ? (enabled ? [...draft.order,'listening' as const] : draft.order.filter(stage=>stage!=='listening')) : draft.order;
    edit({...draft,activities,order});
  }

  function applyLayout(proposal:LayoutProposal) {
    if(!draft)return;
    edit({...draft,workflow:proposal.workflow});
    setActiveStep(proposal.selectedId);
    setStatus(proposal.repairs.length?'已按确认调整顺序和受影响分支，请重新预览演练。':
      '已调整活动，保留有效分支；默认下一步跟随新顺序，请重新预览演练。');
  }
  function requestLayout(id:WorkflowStep['id'],action:LayoutAction) {
    if(!draft?.workflow||busy)return;
    const plan=planWorkflowLayout(draft.workflow,id,action);
    if(plan.kind==='noop')return;
    if(plan.kind==='blocked'){
      setPendingLayout(null);
      setStatus({source_bound:'原书、原素材及其关联检查的顺序由来源固定，请在来源备课入口调整。',
        last_activity:'课程至少保留一个活动。',last_scored:'至少保留一个可计分的选择、字母、听力或理解活动。'}[plan.reason]);
      return;
    }
    if(plan.kind==='repair'){setPendingLayout(plan.proposal);setStatus('');return;}
    applyLayout(plan.proposal);
  }

  function configureStage(stage: PictureStage, action: 'add'|'remove'|'up'|'down') {
    if (!draft || draft.flow !== 'picture') return;
    const activities={...draft.activities};
    const order=[...(draft.order ?? pictureStages.filter(item=>Boolean(activities[item])))];
    const index=order.indexOf(stage);
    if(action==='add' && index===-1) {
      const source=activities.picture;
      if(!source || stage==='picture') return;
      if(stage==='listening') {toggleListening(true);return;}
      const illustrative=source.options.find(option=>option.id===source.correct_option_id)?.asset_id;
      if(stage==='demo' && !illustrative) return;
      activities[stage]=stage==='demo' ? {prompt:source.prompt,asset_id:illustrative,options:[]} : {...source};
      order.push(stage);
    } else if(action==='remove' && stage!=='picture' && index>=0){
      delete activities[stage];order.splice(index,1);
    } else if(action==='up' || action==='down'){
      const next=index+(action==='up'?-1:1);
      if(index<0 || next<0 || next>=order.length) return;
      [order[index],order[next]]=[order[next],order[index]];
    } else return;
    edit({...draft,activities,order});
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
    if (!draft || !template || busy || stale || slugInvalid || pendingLayout) return;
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
      if(rehearsed.result){
        const edge={stage:room.phase,result:rehearsed.result,target:rehearsed.phase};
        if(preview.route_audit?.edges.some(item=>routeEdgeKey(item)===routeEdgeKey(edge)))
          setCoveredRoutes(previous=>[...new Set([...previous,routeEdgeKey(edge)])]);
      }
    } catch (err) {setStatus(describeError(err));}
    finally {setBusy(false);}
  }

  async function publish() {
    if (!preview || !template || busy || stale || pendingLayout) return;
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

  const Root = embedded ? 'section' : 'main';
  const workflowNames: Record<WorkflowKind,string>={demo:'示范',picture:'选图',letter:'字母',speaking:'跟读',vision:'摄像头找物',listening:'听音选图',reading:'原书带读',comprehension:'理解检查',exercise:'课后练习',media:'私有素材观察',workbook:'原练习册陪伴',pupil_activity:'学生用书课堂原题'};
  const outline = draft?.workflow?.map(step=>({id:step.id,label:workflowNames[step.kind],activity:step})) ??
    (draft ? (draft.order ?? (draft.flow==='picture' ? pictureStages : (draft.flow==='full' ? ['demo','vision','picture','transfer'] as Stage[] : ['vision','picture'] as Stage[])))
      .flatMap(stage=>{const activity=draft.activities[stage];return activity?[{id:stage,label:stageLabels[stage],activity}]:[];}) : []);
  const selected=outline.find(item=>item.id===activeStep)??outline[0];
  const selectedId=selected?.id;
  const draftRoom:Classroom|undefined=draft && selected ? {session_id:'rehearsal',
    course:{course_id:template?.course_id??'draft',version:template?.version??0,step_id:'S04',title:draft.title,timeout_seconds:draft.timeout_seconds,prompt:selected.activity.prompt??''},
    phase:selected.id as Phase,result:null,activity:{id:selected.id as Phase,prompt:selected.activity.prompt,asset_id:selected.activity.asset_id,options:selected.activity.options,audio_asset_id:selected.activity.audio_asset_id}} : undefined;
  return <Root className={embedded?'studio-product studio-embedded':'studio-product'}>
    {!embedded && <header><span>STUDY FOR BABY</span><nav aria-label="教研导航"><a href="?mode=admin">教研首页</a> · <a href="?mode=knowledge">知识中心</a> · <a href="?mode=review">审核发布台</a> · <a href="?mode=analytics">教学分析</a> · <a href="?mode=family">家长端</a> · <a href="?">返回课堂</a></nav></header>}
    <section className="studio-product-body">
      <header className="studio-product-header">
        <div><span className="studio-kicker">课程设计</span><h1>课程编辑器</h1><p>编辑教学活动、演练课堂，并提交审核或发布。</p></div>
        {template && draft && <div className="studio-product-actions"><span className="studio-version">{newSlug!==null?'新课程草稿':template.version?'正式 V'+template.version:'未发布'}</span>
          {!pilot && <LocalDraftControls editorKey={key.trim()} courseId={newSlug?.trim() ?? template.course_id} baseVersion={newSlug===null?template.version:0} draft={draft} onRestore={edit} compact disabled={busy||slugInvalid||stale}/>}
          <button type="button" onClick={buildPreview} disabled={busy || stale || slugInvalid || !!pendingLayout || !draft.title.trim()}>生成预览</button></div>}
      </header>
      {pilot === null && <p>正在检查教研服务… <button className="secondary" onClick={()=>location.reload()}>重新连接</button></p>}
      {!embedded && pilot !== null && !authenticated && <form className="studio-form" onSubmit={load}>
        <label>教研密钥<input value={key} type="password" autoComplete="current-password" disabled={busy}
          onChange={e=>{setKey(e.target.value);if (!pilot) {setTemplates([]);select(null);}}}/></label>
        <button disabled={busy || !key.trim()}>{pilot ? '登录教研工作台' : templates.length ? '重新读取模板' : '读取模板'}</button>
      </form>}
      {!embedded && authenticated && <div className="actions">
        <button className="secondary" disabled={busy} onClick={()=>void load()}>重新读取模板</button>
        <button className="secondary" disabled={busy} onClick={()=>void logout()}>退出登录</button>
      </div>}
      {status && <p className="studio-alert" role="status">{status}</p>}
      {template && draft && <div className="studio-grid">
        <aside className="studio-panel studio-sidebar" aria-label="课程与活动">
          <h2>课程</h2>
        <fieldset className="studio-editor-form" disabled={busy}>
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
          {draft.activities.vision && <label>镜头识别等待秒数<input type="number" min={1} max={60} step={1}
            value={draft.timeout_seconds} onChange={e=>edit({...draft,timeout_seconds:e.target.valueAsNumber || 1})}/></label>}
          {draft.flow === 'picture' && <label className="inline-field"><input type="checkbox"
            checked={Boolean(draft.activities.listening)} onChange={e=>toggleListening(e.target.checked)}/>启用听音选图</label>}
</fieldset>
          <div className="studio-section-title"><h2>活动大纲</h2><span>{outline.length} 步</span></div>
          <ol className="studio-outline">{outline.map((step,index)=><li key={step.id}><button type="button" aria-current={selectedId===step.id?'step':undefined} onClick={()=>setActiveStep(step.id)}>
            <span className="studio-step-index">{index+1}</span><span><strong>{step.label}</strong><small>{step.activity.prompt}</small></span>
          </button></li>)}</ol>
          <details className="studio-details" open><summary>添加 / 排序活动</summary>
          {draft.flow==='picture' && <section aria-label="多步骤课堂">

            <button type="button" onClick={()=>{
              if(draft.workflow) {edit({...draft,workflow:null});return;}
              const picture=draft.activities.picture;
              if(!picture)return;
              edit({...draft,workflow:[{...picture,id:'w-picture',kind:'picture'}]});
            }}>{draft.workflow ? '停用多步骤模式' : '启用多步骤模式'}</button>
            {draft.workflow && <div className="studio-activity-add">
              {(['demo','picture','letter','speaking','vision','listening'] as WorkflowKind[]).map(kind=><button key={kind} type="button" disabled={draft.workflow?.length===16} onClick={()=>{
                const picture=draft.activities.picture;
                if(!picture || !draft.workflow)return;
                const correct=picture.options.find(option=>option.id===picture.correct_option_id);
                const id = ('w-'+crypto.randomUUID().slice(0,12)) as WorkflowStep['id'];
                const step:WorkflowStep = kind==='picture' ? {...picture,id,kind} :
                  kind==='listening' ? {id,kind,prompt:'Show me red.',audio_asset_id:'show-me-red-v1',options:[{id:'red',label:'红色',asset_id:'red-circle'},{id:'blue',label:'蓝色',asset_id:'blue-circle'}],correct_option_id:'red'} :
                  kind==='letter' ? {id,kind,prompt:'Which letter is B?',options:[{id:'b',label:'B',asset_id:'soccer-ball'},{id:'c',label:'C',asset_id:'car'}],correct_option_id:'b'} :
                  {id,kind,...(kind==='vision'?{target:'ball' as const}:{}),prompt:kind==='speaking'?'Say the word aloud.':kind==='vision'?visionTargets.ball.prompt:picture.prompt,asset_id:kind==='demo'?correct?.asset_id:null,options:[]};
                edit({...draft,workflow:[...draft.workflow,step]});
              }}>添加{kind==='demo'?'示范':kind==='picture'?'选图':kind==='letter'?'字母':kind==='vision'?'摄像头找物':kind==='listening'?'听音选图':'跟读'}</button>)}
            </div>}
          </section>}
          {draft.flow==='picture' && !draft.workflow && <>
            {selectedId && pictureStages.includes(selectedId as PictureStage) && <div className="studio-step-toolbar">
              <button type="button" onClick={()=>configureStage(selectedId as PictureStage,'up')}>上移步骤</button>
              <button type="button" onClick={()=>configureStage(selectedId as PictureStage,'down')}>下移步骤</button>
              {selectedId!=='picture' && <button type="button" onClick={()=>configureStage(selectedId as PictureStage,'remove')}>移除步骤</button>}
            </div>}
            {pictureStages.filter(stage=>!draft.activities[stage] && stage!=='listening').map(stage=><button key={stage} type="button" onClick={()=>configureStage(stage,'add')}>添加{stageLabels[stage]}</button>)}
          </>}
          </details>
        </aside>
        <article className="studio-panel studio-canvas" aria-label="课堂预览">
          <div className="studio-section-title"><h2>课堂预览</h2><span>{preview?'演练中':'当前步骤'}</span></div>
          {!preview && draftRoom && <section className="studio-live">
            <span className="studio-kicker">草稿预览 · 不计分</span><h3>{draft.title || '未命名课程'}</h3>
            <TeacherAvatar/><StageVisual room={draftRoom} editorKey={pilot ? undefined : key.trim()}/>
            <p className="prompt" lang="en">{selected?.activity.prompt || '为当前步骤填写台词'}</p>
            {selected?.activity.audio_asset_id && <LessonAudio room={draftRoom} id={selected.activity.audio_asset_id} editorKey={pilot ? undefined : key.trim()} key={selectedId}/>}
            <p className="studio-preview-note">生成预览后可按课堂流程试做。</p>
          </section>}
      {preview && room && <section className="studio-live" aria-label="待发布演练">
        <h3>{room.course.title ?? draft?.title} · 预览演练</h3>
        <p>演练不写入正式数据，也不会打开摄像头。</p>
        {room.feedback && <p role="status">{room.feedback}</p>}
        {room.activity?.kind === 'vision' && <div className="actions">
          <button disabled={busy||!room.activity.target} onClick={()=>rehearse("vision",room.activity?.target??'ball',.9)}>模拟找到{room.activity.target?unitVisionTargets[room.activity.target].label:'目标'}</button>
          <button disabled={busy} onClick={()=>rehearse("vision","other",.9)}>模拟其他物体</button>
          <button disabled={busy} onClick={()=>rehearse("camera_unavailable")}>模拟摄像头不可用</button>
          <button disabled={busy} onClick={()=>rehearse("vision",room.activity?.target??'ball',.3)}>模拟置信度不足</button>
          <button disabled={busy} onClick={()=>rehearse("timeout")}>模拟超时</button>
        </div>}
        <TeacherAvatar action={room.activity?.teacher_action}/><StageVisual room={room} editorKey={pilot ? undefined : key.trim()}/>
        <p className="prompt" lang="en">{roomPrompt(room)}</p>
        {room.activity?.audio_asset_id && <LessonAudio room={room} id={room.activity.audio_asset_id}
          editorKey={pilot ? undefined : key.trim()} key={room.activity.id}/>}
        {(room.activity?.kind === 'demo'||room.activity?.kind==='reading') && <button disabled={busy} onClick={()=>rehearse('continue')}>继续</button>}
        {(room.activity?.kind === 'picture' || room.activity?.kind === 'letter' || room.activity?.kind==='comprehension' || room.activity?.kind==='exercise') &&
          <Choices room={room} editorKey={pilot ? undefined : key.trim()} disabled={busy} choose={id=>rehearse('picture',id)}/>}
        {room.activity?.kind === 'speaking' && <div className="actions">
          <button disabled={busy} onClick={()=>rehearse('practice_done')}>模拟跟读（不判分）</button>
          <button disabled={busy} onClick={()=>rehearse('practice_skip')}>模拟跳过跟读</button>
        </div>}
        {isListening(room) && <div className="actions">
          {!isListeningChoice(room) && <button disabled={busy}
            onClick={()=>rehearse('audio_played')}>模拟播放完成</button>}
          <button className="secondary" disabled={busy} onClick={()=>rehearse('audio_fallback')}>模拟跳过听音题</button>
        </div>}
        {isListeningChoice(room) && <Choices room={room} editorKey={pilot ? undefined : key.trim()} disabled={busy} choose={id=>rehearse('listening',id)}/>}
        {room.phase === 'demo' && <button disabled={busy} onClick={()=>rehearse('continue')}>继续</button>}
        {room.phase === 'vision' && <div className="actions">
          <button disabled={busy} onClick={()=>rehearse('vision','ball',.8)}>模拟识别到球</button>
          <button disabled={busy} onClick={()=>rehearse('vision','other',.8)}>模拟其他物体</button>
          <button disabled={busy} onClick={()=>rehearse('camera_unavailable')}>模拟摄像头不可用</button>
          <button disabled={busy} onClick={()=>rehearse('timeout')}>模拟超时</button>
        <button disabled={busy} onClick={()=>rehearse("vision","ball",.3)}>模拟置信度不足</button>
        </div>}
        {(room.phase === 'picture' || room.phase === 'transfer') && <Choices room={room} editorKey={pilot ? undefined : key.trim()} disabled={busy}
          choose={id=>rehearse(room.phase === 'picture' ? 'picture' : 'transfer',id)}/>}
        {room.result && <p role="status">
          {({demo_viewed:'示范完成',physical_correct:'镜头识别到目标（观察）',picture_correct:'图片选择正确',picture_other:'选了另一张图片',
            transfer_correct:'换图辨认正确',transfer_other:'换图选了另一张图片',camera_unavailable:'摄像头不可用，转入图片',
            listening_correct:'模拟听音选择正确',listening_other:'模拟听音选了另一张图片',audio_unavailable:'模拟跳过听音题',
            timeout:'识别超时，转入图片',other_object:'识别到其他物品，转入图片'} as Record<string,string>)[room.result] ?? room.result}
        </p>}
        <div className="actions">
          <ReviewControls editorKey={pilot ? '' : key.trim()} previewToken={preview.preview_token} history={history} done={room.phase==='done'} busy={busy||!!pendingLayout} onPublish={publish}/>
          <button disabled={busy} className="secondary" onClick={()=>{setRoom(preview.room);setHistory([]);}}>重新演练</button>
          <button disabled={busy} className="secondary" onClick={clearPreview}>取消预览</button>
        </div>
      </section>}

          {preview?.route_audit&&<StudioRouteAudit audit={preview.route_audit} covered={coveredRoutes}
            labels={Object.fromEntries(outline.map((item,index)=>[item.id,(index+1)+'. '+item.label+' · '+(item.activity.prompt??'')]))}/>}
          {preparationId && <small>备课来源：{preparationId}</small>}
          <details className="studio-details studio-draft-actions" open hidden={!pilot}><summary>草稿与发布管理</summary>

        {pilot && <PilotTools key={template.course_id+'-'+template.version} template={template} draft={draft}
          newSlug={slugInvalid ? '' : newSlug?.trim() ?? null} disabled={busy} onRestoreDraft={edit}
          onCourseChanged={async ()=>{
            const next=await loadTemplates('');
            setTemplates(next);select(next.find(item=>item.course_id===template.course_id) ?? next[0] ?? null);
          }} />}

          </details>
        </article>
        <aside className="studio-panel studio-inspector" aria-label="步骤配置">
          <div className="studio-section-title"><h2>步骤配置</h2><span>{selected?.label}</span></div>
          {pendingLayout&&<section className="studio-layout-review" aria-label="调整活动前核对分支">
            <strong>这次{pendingLayout.action==='remove'?'移除':'移动'}会使 {pendingLayout.repairs.length} 条原有分支失效</strong>
            <p>原草稿和演练尚未改变。确认后，以下分支改为新顺序的下一步；其他显式分支保留。</p>
            <ul>{pendingLayout.repairs.map(repair=>{
              const name=(id:string)=>id==='done'?'结束课堂':outline.find(item=>item.id===id)?.activity.prompt??id;
              return <li key={repair.source+':'+repair.field}>
                <b>{name(repair.source)} · {branchLabels[repair.field]}</b>
                <span>{name(repair.oldTarget)} → {name(repair.nextTarget)}（{repair.reason==='removed'?'原目标被移除':'原目标在当前活动之前，不能回跳'}）</span>
              </li>;
            })}</ul>
            <div className="studio-step-toolbar">
              <button type="button" className="secondary" onClick={()=>setPendingLayout(null)}>取消调整</button>
              <button type="button" disabled={busy} onClick={()=>applyLayout(pendingLayout)}>确认调整分支</button>
            </div>
          </section>}
          <div className="studio-step-toolbar">
            <button className="secondary" type="button" onClick={()=>void refreshImages()}>载入已审核图片与录音</button>
            {draft.workflow && <button type="button" className="secondary" onClick={()=>void refreshCompetencies()}>载入已审核能力目标</button>}
          </div>
          {draft.workflow ? <>
              <div>{draft.workflow.map((step,index,list)=>{
                if(step.id!==selectedId)return null;
                const revise=(change:Partial<WorkflowStep>)=>edit({...draft,workflow:list.map(item=>item.id===step.id?{...item,...change}:item)});
                const scored=step.kind==='picture'||step.kind==='letter'||step.kind==='vision'||step.kind==='listening';
                const skips=step.kind==='speaking'||step.kind==='vision'||step.kind==='listening';
                const destinations=list.slice(index+1);
                return <fieldset className="studio-editor-form" disabled={busy} key={step.id}>
                  <label>步骤台词<input disabled={step.kind==="listening"} value={step.prompt??''} maxLength={160} onChange={ev=>revise({prompt:ev.target.value,audio_asset_id:null})}/></label>
                  <details className="studio-details"><summary>教学设置</summary>
                  <label>老师动作<select value={step.teacher_action??''} onChange={ev=>{
                    const id=ev.target.value;
                    revise({teacher_action:id==='wave'||id==='show'||id==='listen'||id==='celebrate'?id:null});
                  }}>
                    <option value="">默认</option><option value="wave">挥手</option><option value="show">展示</option>
                    <option value="listen">倾听</option><option value="celebrate">鼓励</option>
                  </select></label>
                  <label>能力目标<select value={step.competency_id??''} onChange={e=>revise({competency_id:e.target.value||null})}>
                    <option value="">不关联</option>
                    {step.competency_id && !competencies.some(item=>item.id===step.competency_id) && <option value={step.competency_id}>已关联能力目标</option>}
                    {competencies.map(item=><option key={item.id} value={item.id}>{item.term}</option>)}
                  </select></label>
                  </details>
                  {step.kind==='listening' ? <label>固定听力录音<select value={step.audio_asset_id??''}
                    onChange={ev=>revise({audio_asset_id:ev.target.value,prompt:clips[ev.target.value]})}>
                    {Object.entries(clips).map(([id,prompt])=><option value={id} key={id}>{prompt}</option>)}</select></label> :
                    <AudioField value={step.audio_asset_id} prompt={step.prompt} approved={approvedAudio} onChange={id=>revise({audio_asset_id:id})}/>}
                  {step.kind==='demo' && <AssetField caption="步骤示范素材" value={step.asset_id??''} approved={approvedImages} onChange={id=>revise({asset_id:id||null})}/>}
                  {step.kind==='vision' && <><label>检测目标<select value={step.target??'ball'} onChange={e=>{
                    const target=e.target.value;
                    if(isVisionTarget(target))revise({target,prompt:visionTargets[target].prompt,audio_asset_id:null});
                  }}>
                    {Object.entries(visionTargets).map(([id,option])=><option key={id} value={id}>{option.label}</option>)}
                  </select></label><small>仅支持列表中的本地识别类别。权限不给、超时或置信度不足不计为答错。非球目标不会调用球类云端识别。</small></>}
                  {step.options.map(option=><fieldset key={option.id}>
                    <label>选项名称<input value={option.label} maxLength={160} onChange={ev=>revise({options:step.options.map(o=>o.id===option.id?{...o,label:ev.target.value}:o)})}/></label>
                    {step.kind!=='letter' && <AssetField caption="步骤选项素材" value={option.asset_id} approved={approvedImages} onChange={id=>{if(id)revise({options:step.options.map(o=>o.id===option.id?{...o,asset_id:id}:o)});}}/>}
                    <label><input type="radio" name={'correct-'+step.id} checked={step.correct_option_id===option.id} onChange={()=>revise({correct_option_id:option.id})}/>设为正确选项</label>
                  </fieldset>)}
                  <details className="studio-details"><summary>分支与反馈</summary>
                  {branchFields.filter(field=>field==='on_skip'?skips:scored).map(field=><label key={field}>{branchLabels[field]}
                    <select value={step[field]??''} onChange={ev=>{
                      const next=destinations.find(item=>item.id===ev.target.value);
                      revise({[field]:ev.target.value==='done'?'done':next?.id??null});
                    }}>
                      <option value="">下一步骤</option><option value="done">结束课堂</option>
                      {destinations.map((item,offset)=><option key={item.id} value={item.id}>第 {index+2+offset} 步：{item.prompt}</option>)}
                    </select>
                  </label>)}
                  {feedbackFields.filter(field=>field==='feedback_completed' || (field==='feedback_skip'?skips:scored)).map(field=>
                    <label key={field}>{feedbackLabels[field]}<input value={step[field]??''} maxLength={160} onChange={ev=>revise({[field]:ev.target.value.trim()?ev.target.value:null})}/></label>)}
                  </details>
                  <div className="studio-step-toolbar">
                    <button type="button" disabled={index===0} onClick={()=>requestLayout(step.id,'up')}>上移活动</button>
                    <button type="button" disabled={index===list.length-1} onClick={()=>requestLayout(step.id,'down')}>下移活动</button>
                    <button type="button" disabled={list.length===1} onClick={()=>requestLayout(step.id,'remove')}>移除活动</button>
                  </div>
                  <small>默认下一步跟随活动顺序；无效的显式分支需要单独确认。</small>
                </fieldset>;
              })}</div>
          </> : <>
          {((draft.order ? draft.order.map(stage=>[stage,draft.activities[stage]]) : Object.entries(draft.activities)) as [Stage,DraftActivity][]).filter(([phase])=>phase===selectedId).map(([phase,activity])=><fieldset key={phase} className="studio-editor-form" disabled={busy}>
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
            <AudioField value={activity.audio_asset_id} prompt={activity.prompt} approved={approvedAudio} onChange={id=>editActivity(phase,{...activity,audio_asset_id:id})}/>
            <small>{activity.audio_asset_id ? '已配固定英语音频，修改台词后会取消该音频。' : '未配固定录音，课堂可使用本地英语语音或阅读台词。'}</small>
            </>}
            {phase === 'demo' && <AssetField approved={approvedImages} caption="示范素材" value={activity.asset_id ?? ''}
              onChange={id=>editActivity(phase,{...activity,asset_id:id || null})}/>}
            {activity.options?.map((option,index)=><fieldset key={option.id} className="studio-form">
              <legend>选项 {index+1}</legend>
              <label>选项名称<input value={option.label} onChange={e=>editActivity(phase,{
                ...activity,options:activity.options.map(o=>o.id===option.id ? {...o,label:e.target.value} : o)
              })}/></label>
              <AssetField approved={approvedImages} caption="选项素材" value={option.asset_id} onChange={id=>editActivity(phase,{
                ...activity,options:activity.options.map(o=>o.id===option.id ? {...o,asset_id:id} : o)
              })}/>
              <label className="inline-field"><input type="radio" name={'correct-'+phase} checked={activity.correct_option_id===option.id}
                onChange={()=>editActivity(phase,{...activity,correct_option_id:option.id})}/>设为正确答案</label>
            </fieldset>)}
          </fieldset>)}

          </>}
        </aside>
      </div>}
      {pilot!==null && !template && (embedded || authenticated) && <p className="studio-panel">{busy?'正在读取课程…':'暂无已加载的课程。'} <button type="button" className="secondary" disabled={busy} onClick={()=>void load()}>重新读取模板</button></p>}
    </section>
  </Root>;
}
