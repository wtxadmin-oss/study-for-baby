import {useEffect, useMemo, useState, type FormEvent, type ReactNode} from 'react';
import {ApiError, getStudioSession, signInStudio, signOutStudio, type StudioSession} from './api';
import {
  knowledgeApi, type AuthoringJob, type Candidate, type Entry, type EntryKind, type KnowledgeApi,
  type KnowledgeDocument, type PreparedDraft, type SearchMode, type SearchResult, type Source,
} from './knowledge-api';
import {stageKnowledgeHandoff} from './knowledge-handoff';
import './knowledge-layout.css';

const modes: Record<SearchMode,string> = {local:'本地素材',web:'联网搜索',mixed:'本地 + 联网'};
const labels: Record<EntryKind,string> = {word:'单词',sentence:'句式',competency:'能力点',relationship:'关系'};
const states: Record<string,string> = {
  queued:'等待提取',pending:'待处理',processing:'处理中',ready:'可检索',failed:'处理失败',indexed:'可检索',
  candidate:'待审核',approved:'已通过',rejected:'已驳回',
};
const newCandidate = ():Candidate => ({kind:'word',term:'',meaning:'',metadata:{},source_ids:[]});
function errorText(err: unknown) {
  const status = err instanceof ApiError ? err.status : 0;
  return ({
    401:'请检查教研密钥，或退出后重新登录。',403:'此会话没有操作权限。',
    404:'这条记录不存在，或当前服务尚未提供此功能。',
    409:'记录已变化，请刷新后再操作。',413:'文件超过上传大小限制。',
    415:'不支持这种文件格式。',422:'内容未通过校验，请检查格式和必填项。',
    429:'请求较多，请稍后再试。',503:'依赖服务未配置或暂不可用；本地素材仍可单独使用。',
  } as Record<number,string>)[status] ?? '操作未确认，请检查网络后重试。';
}
function useAction() {
  const [busy,setBusy] = useState(false);
  const [message,setMessage] = useState('');
  async function run(task:()=>Promise<string | void>) {
    if (busy) return;
    setBusy(true);setMessage('');
    try {setMessage(await task() ?? '');}
    catch (err) {setMessage(errorText(err));}
    finally {setBusy(false);}
  }
  return {busy,message,run};
}
function Card({title,children,message}:{title:string;children:ReactNode;message?:string}) {
  return <section className="card knowledge-card">
    <h2>{title}</h2>
    {children}
    {message && <p role="status">{message}</p>}
  </section>;
}
function Mode({value,setValue,web,label}:{value:SearchMode;setValue:(mode:SearchMode)=>void;web:boolean;label:string}) {
  return <label>{label}<select value={value} onChange={ev=>setValue(ev.target.value as SearchMode)}>
    {Object.entries(modes).map(([id,title])=><option key={id} value={id} disabled={id!=='local' && !web}>{title}</option>)}
  </select></label>;
}
function sourceLink(url?: string|null) {
  if (!url) return '';
  try {const parsed = new URL(url);return ['https:','http:'].includes(parsed.protocol) ? parsed.href : '';}
  catch {return '';}
}
function Sources({sources,choose,selected}:{sources:Source[];choose?:(source:Source)=>void;selected?:string[]}) {
  if (!sources.length) return <p>没有返回可引用的来源。</p>;
  return <ul className="knowledge-list">{sources.map(source=>{
    const url = sourceLink(source.url);
    return <li key={source.source_id}>
      <strong>{source.title}</strong> · {source.source_type==='local' ? '本地素材' : '网页'}
      {source.page != null && <span> · 第 {source.page} 页</span>}
      {url && <span> · <a href={url} target="_blank" rel="noreferrer noopener">查看原网页</a></span>}
      <p>{source.text}</p>
      {choose && <label className="inline-field"><input type="checkbox"
        checked={selected?.includes(source.source_id) ?? false} onChange={()=>choose(source)}/>引用此来源</label>}
    </li>;
  })}</ul>;
}
function Documents({api,items,refresh,configured}:{api:KnowledgeApi;items:KnowledgeDocument[];refresh:()=>Promise<void>;configured:boolean}) {
  const action = useAction();
  const [file,setFile] = useState<File|null>(null);
  const [inputKey,setInputKey] = useState(0);
  function upload(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file || !configured) return;
    void action.run(async()=>{
      if (!file.size || file.size > 10 * 1024 * 1024) return '请选择 1 字节至 10 MiB 的文件。';
      const result = await api.upload(file);
      setFile(null);setInputKey(value=>value+1);
      await refresh();
      return result.status==='failed' ? '已保存原文件，但提取失败，可重试。':'素材已接收，状态见下方。';
    });
  }
  return <Card title="本地素材" message={action.message}>
    {!configured && <p>还未配置素材文件目录，暂不能上传。</p>}
    <form className="studio-form" onSubmit={upload}>
      <label>选择本地文件<input key={inputKey} type="file" accept=".pdf,.docx,.txt,.md"
        disabled={action.busy || !configured} onChange={ev=>setFile(ev.target.files?.[0] ?? null)}/></label>
      <button disabled={action.busy || !file || !configured}>上传并提取</button>
    </form>
    <button className="secondary" disabled={action.busy} onClick={()=>void action.run(refresh)}>刷新素材</button>
    {items.length ? <ul className="knowledge-list">{items.map(item=><li key={item.id}>
      <strong>{item.name}</strong> · {states[item.status] ?? item.status} · 修订 {item.revision}
      {item.error && <p>{item.error}</p>}
      {item.status==='failed' && <button disabled={action.busy} className="secondary" onClick={()=>void action.run(async()=>{
        await api.retry(item.id);await refresh();
      })}>重试提取</button>}
    </li>)}</ul> : <p>还没有本地素材。</p>}
  </Card>;
}
function Search({api,web,selected,toggle,onOrganize}:{api:KnowledgeApi;web:boolean;selected:string[];toggle:(source:Source)=>void;onOrganize:()=>void}) {
  const action = useAction();
  const [query,setQuery] = useState('');
  const [address,setAddress] = useState('');
  const [mode,setMode] = useState<SearchMode>('local');
  const [result,setResult] = useState<SearchResult|null>(null);
  function search(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void action.run(async()=>{setResult(null);setResult(await api.search(query.trim(),mode));});
  }
  function fetchPage(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void action.run(async()=>{
      const url = sourceLink(address.trim());
      if (!url.startsWith('https://')) return '请输入公开的 HTTPS 网页。';
      const fetched = await api.fetchPage(url);
      setResult({sources:[fetched.source],warning:null});
    });
  }
  return <Card title="查找参考资料" message={action.message}>
    <form className="studio-form" onSubmit={search}>
      <label>搜索内容<input value={query} maxLength={300} onChange={ev=>setQuery(ev.target.value)} required/></label>
      <Mode value={mode} setValue={setMode} web={web} label="搜索范围"/>
      {!web && <small>未配置联网搜索，当前只查本地。</small>}
      {mode!=='local' && <small>查询会发送给联网搜索服务，请勿输入孩子身份或私密内容。</small>}
      <button disabled={action.busy || !query.trim()}>查找来源</button>
    </form>
    <form className="studio-form" onSubmit={fetchPage}>
      <label>公开 HTTPS 网页<input type="url" value={address} maxLength={2048}
        placeholder="https://…" onChange={ev=>setAddress(ev.target.value)} required/></label>
      <button className="secondary" disabled={action.busy || !address.trim()}>提取网页正文</button>
    </form>
    {result && <>{result.warning && <p role="status">{result.warning}</p>}
      <Sources sources={result.sources} selected={selected} choose={toggle}/></>}
    {selected.length>0 && <div className="kc-next"><span>已选 {selected.length} 条引用</span>
      <button type="button" onClick={onOrganize}>用已选来源整理知识</button></div>}
  </Card>;
}
function Entries({api,items,refresh,candidate,update,sourceNames}:{
  api:KnowledgeApi;items:Entry[];refresh:()=>Promise<void>;candidate:Candidate;
  update:(candidate:Candidate)=>void;sourceNames:Record<string,string>;
}) {
  const action = useAction();
  const [editing,setEditing] = useState<string|null>(null);
  const [query,setQuery]=useState('');
  const [filter,setFilter]=useState('all');
  const visible=items.filter(item=>(filter==='all'||item.status===filter)&&(`${item.term} ${item.meaning}`).toLowerCase().includes(query.trim().toLowerCase()));
  const pending = (entry:Entry) => ['candidate','pending'].includes(entry.status);
  function upsert(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void action.run(async()=>{
      const entry = {...candidate,term:candidate.term.trim(),meaning:candidate.meaning.trim()};
      if (editing) await api.edit(editing,entry);
      else await api.propose(entry);
      setEditing(null);update(newCandidate());await refresh();
      return '候选已保存，审核通过前不会纳入已确认知识。';
    });
  }
  return <Card title="结构化知识候选" message={action.message}>
    <form className="studio-form" onSubmit={upsert}>
      <label>知识类型<select value={candidate.kind} onChange={ev=>update({...candidate,kind:ev.target.value as EntryKind})}>
        {Object.entries(labels).map(([id,label])=><option key={id} value={id}>{label}</option>)}
      </select></label>
      <label>词条、句式或能力点<input value={candidate.term} maxLength={160}
        onChange={ev=>update({...candidate,term:ev.target.value})} required/></label>
      <label>解释或关系说明<textarea value={candidate.meaning} maxLength={500}
        onChange={ev=>update({...candidate,meaning:ev.target.value})} required/></label>
      {candidate.kind==='relationship' && (['from','to'] as const).map((field,index)=><label key={field}>
        {index===0 ? '起点概念' : '终点概念'}
        <input value={typeof candidate.metadata[field]==='string' ? candidate.metadata[field] : ''} maxLength={100}
          onChange={ev=>update({...candidate,metadata:{...candidate.metadata,[field]:ev.target.value}})}/>
      </label>)}
      {candidate.source_ids.length > 0 && <ul className="knowledge-list" aria-label="已选引用">
        {candidate.source_ids.map(id=><li key={id}>{sourceNames[id] ?? id}
          <button type="button" className="secondary" disabled={action.busy}
            onClick={()=>update({...candidate,source_ids:candidate.source_ids.filter(other=>other!==id)})}>移除引用</button>
        </li>)}
      </ul>}
      <button disabled={action.busy || !candidate.term.trim() || !candidate.meaning.trim()}>
        {editing ? '保存候选修改' : '提交为待审核候选'}
      </button>
      {editing && <button type="button" className="secondary" disabled={action.busy}
        onClick={()=>{setEditing(null);update(newCandidate());}}>取消编辑</button>}
    </form>
    <div className="kc-filters">
      <label>查询知识记录<input value={query} onChange={e=>setQuery(e.target.value)} placeholder="搜索词条或解释"/></label>
      <label>审核状态<select value={filter} onChange={e=>setFilter(e.target.value)}>
        <option value="all">全部</option><option value="pending">待审核</option>
        <option value="approved">已通过</option><option value="rejected">已驳回</option>
      </select></label>
      <button className="secondary" disabled={action.busy} onClick={()=>void action.run(refresh)}>刷新知识候选</button>
    </div>
    {visible.length ? <ul className="knowledge-list">{visible.map(entry=><li key={entry.id}>
      <strong>{entry.term}</strong> · {labels[entry.kind]} · {entry.status==='pending' ? '待审核' : states[entry.status] ?? entry.status}
      <p>{entry.meaning}</p>
      {entry.source_ids.length > 0 && <small>来源：{entry.source_ids.map(id=>sourceNames[id] ?? id).join('、')}</small>}
      {pending(entry) && <div className="actions">
        <button className="secondary" disabled={action.busy} onClick={()=>{
          setEditing(entry.id);update({kind:entry.kind,term:entry.term,meaning:entry.meaning,metadata:entry.metadata,source_ids:entry.source_ids});
        }}>编辑候选</button>
        <button disabled={action.busy} onClick={()=>void action.run(async()=>{await api.review(entry.id,'approved');await refresh();})}>审核通过</button>
        <button className="secondary" disabled={action.busy}
          onClick={()=>void action.run(async()=>{await api.review(entry.id,'rejected');await refresh();})}>审核驳回</button>
      </div>}
    </li>)}</ul> : <p className="kc-empty">{items.length ? "没有匹配的知识记录。":"暂无知识候选。可从知识库选取引用后开始整理。"}</p>}
  </Card>;
}
function Prepare({api,web,configured,entries}:{api:KnowledgeApi;web:boolean;configured:boolean;entries:Entry[]}) {
  const action = useAction();
  const [objective,setObjective] = useState('');
  const [fullPlan,setFullPlan] = useState(false);
  const [stage,setStage]=useState<1|2>(1);
  const [manualTopic,setManualTopic]=useState(false);
  const [wordId,setWordId]=useState('');
  const [targetImage,setTargetImage]=useState('');
  const [foilImage,setFoilImage]=useState('');
  const [transferTarget,setTransferTarget]=useState('');
  const [transferFoil,setTransferFoil]=useState('');
  const [images,setImages]=useState<{id:string;name:string}[]>([]);
  const [imageError,setImageError]=useState(false);
  useEffect(()=>{
    if(!manualTopic)return;
    let active=true;
    setImageError(false);
    void api.materials().then(data=>{
      if(active)setImages(data.materials.filter(item=>item.kind==='image'&&item.status==='approved'));
    }).catch(()=>{if(active)setImageError(true);});
    return ()=>{active=false;};
  },[api,manualTopic]);
  const validTopic=!manualTopic || (Boolean(wordId&&targetImage&&foilImage) && targetImage!==foilImage &&
    ((!transferTarget&&!transferFoil) || (Boolean(transferTarget&&transferFoil)&&transferTarget!==transferFoil)));
  const selectImage=(label:string,value:string,change:(id:string)=>void,required:boolean=false)=>
    <label>{label}<select value={value} onChange={e=>change(e.target.value)} required={required}>
      <option value="">请选择</option>{images.map(item=><option key={item.id} value={item.id}>{item.name}</option>)}
    </select></label>;
  const [age,setAge] = useState(5);
  const [duration,setDuration] = useState(5);
  const [level,setLevel] = useState<'starter'|'beginner'|'elementary'>('starter');
  const [goals,setGoals] = useState('');
  const [listen,setListen] = useState(false);
  const [recap,setRecap] = useState(true);
  const [letter,setLetter] = useState(false);
  const [speaking,setSpeaking] = useState(false);
  const [mode,setMode] = useState<SearchMode>('local');
  const [courseId,setCourseId] = useState('');
  const validCourseId = /^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(courseId.trim());
  const [prepared,setPrepared] = useState<(PreparedDraft & {courseId:string})|null>(null);
  const [pending,setPending]=useState<{id:string;slug:string}|null>(()=>{
    try {
      const item=JSON.parse(sessionStorage.getItem('sfb-authoring-job') ?? 'null');
      return typeof item?.id==='string' && typeof item?.slug==='string' ? item : null;
    } catch { return null; }
  });
  const [job,setJob]=useState<AuthoringJob|null>(null);
  useEffect(()=>{
    if (!pending) return;
    let cancelled=false;
    let timer:ReturnType<typeof setTimeout>|undefined;
    async function poll(id:string,slug:string) {
      try {
        const row=await api.authorStatus(id);
        if(cancelled)return;
        setJob(row);
        if(row.status==='succeeded' && row.result)setPrepared({...row.result,courseId:slug});
        if(row.status==='queued'||row.status==='running')timer=setTimeout(()=>void poll(id,slug),1800);
      } catch {
        if(!cancelled)timer=setTimeout(()=>void poll(id,slug),3000);
      }
    }
    void poll(pending.id,pending.slug);
    return ()=>{cancelled=true;if(timer!==undefined)clearTimeout(timer);};
  },[api,pending]);
  function prepare(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const slug = courseId.trim();
    void action.run(async()=>{
      setPrepared(null);
      if(!fullPlan){
        setPrepared({...await api.prepare(objective.trim(),mode,slug),courseId:slug});
        return;
      }
      const id=crypto.randomUUID();
      const row=await api.author(objective.trim(),mode,slug,{age,level,duration,
        ...(manualTopic ? {topic:{word_id:wordId,target_image:targetImage,foil_image:foilImage,
          ...(transferTarget&&transferFoil ? {transfer_target:transferTarget,transfer_foil:transferFoil}: {})}} : {}),
        goals:goals.split(/\r?\n/).map(x=>x.trim()).filter(Boolean),
        interactions:["picture",...(listen ? ["listen" as const] : []),...(recap ? ["recap" as const] : []),...(letter ? ["letter" as const] : []),...(speaking ? ["speaking" as const] : [])]},id);
      const item={id:row.id,slug};
      sessionStorage.setItem('sfb-authoring-job',JSON.stringify(item));setJob(row);setPending(item);
    });
  }
  return <Card title="AI 备课预览" message={action.message}>
    <p>根据资料生成待审查的课程建议，不发布课程，也不写入学员课堂。</p>
    {!configured && <p>备课模型尚未配置，暂不能生成草稿。</p>}
    <ol className="kc-progress" aria-label="备课进度"><li aria-current={stage===1?'step':undefined}>1. 目标与范围</li>
      <li aria-current={stage===2?'step':undefined}>2. 教学偏好</li><li aria-current={prepared?'step':undefined}>3. 查阅草稿</li></ol>
    <form className="studio-form" onSubmit={prepare}>
      <div className="kc-form-step" hidden={stage!==1}>
      <label>新课程标识<input value={courseId} maxLength={40} placeholder="例如 lesson-red-1"
        autoCapitalize="off" spellCheck={false} onChange={ev=>setCourseId(ev.target.value)} required/></label>
      <small>使用尚未发布的标识。可先用 ball、car、red 示例；结构化备课也可选任意已审核英文词条。</small>
      <label>备课目标<textarea value={objective} maxLength={300} onChange={ev=>setObjective(ev.target.value)} required/></label>
      <Mode value={mode} setValue={setMode} web={web} label="备课参考范围"/>
      <button type="button" disabled={!validCourseId || !objective.trim()} onClick={()=>setStage(2)}>下一步：教学偏好</button>
      </div>
      <div className="kc-form-step" hidden={stage!==2}>
      <label><input type="checkbox" checked={fullPlan} onChange={e=>setFullPlan(e.target.checked)}/>生成结构化教学计划</label>
      {fullPlan && <fieldset>
        <legend>教学条件</legend>
        <label><input type="checkbox" checked={manualTopic} onChange={e=>setManualTopic(e.target.checked)}/>使用已审核自定义主题</label>
        {manualTopic && <>
          <label>目标英语词<select value={wordId} required onChange={e=>setWordId(e.target.value)}>
            <option value="">请选择</option>{entries.filter(item=>item.kind==='word'&&item.status==='approved')
              .map(item=><option key={item.id} value={item.id}>{item.term}</option>)}
          </select></label>
          {imageError && <span role="status">无法读取已审核素材。</span>}
          {selectImage('正确图片',targetImage,setTargetImage,true)}
          {selectImage('干扰图片',foilImage,setFoilImage,true)}
          {selectImage('迁移练习正确图片（选填）',transferTarget,setTransferTarget)}
          {selectImage('迁移练习干扰图片（选填）',transferFoil,setTransferFoil)}
        </>}
        <label>年龄<input type="number" min={3} max={12} value={age} required onChange={e=>setAge(e.target.valueAsNumber)}/></label>
        <label>时长（分钟）<input type="number" min={3} max={30} value={duration} required onChange={e=>setDuration(e.target.valueAsNumber)}/></label>
        <label>英语水平<select value={level} onChange={e=>{const v=e.target.value;if(v==='starter'||v==='beginner'||v==='elementary')setLevel(v);}}>
          <option value="starter">零基础</option><option value="beginner">入门</option><option value="elementary">初级</option>
        </select></label>
        <label>目标（每行一条，最多四条）<textarea required maxLength={400} value={goals} onChange={e=>setGoals(e.target.value)}/></label>
        <label><input type="checkbox" checked={listen} onChange={e=>setListen(e.target.checked)}/>希望加入听音建议</label>
        <label><input type="checkbox" checked={recap} onChange={e=>setRecap(e.target.checked)}/>希望加入复习建议</label>
        <label><input type="checkbox" checked={letter} onChange={e=>setLetter(e.target.checked)}/>加入字母选择</label>
        <label><input type="checkbox" checked={speaking} onChange={e=>setSpeaking(e.target.checked)}/>加入不计分的开口练习</label>
      </fieldset>}
      <small>生成时，目标和命中的素材摘录可能发送给配置的模型，不要提供儿童身份或私密内容。</small>
      <div className="kc-next"><button type="button" className="secondary" onClick={()=>setStage(1)}>上一步</button>
      <button disabled={action.busy || !configured || !validCourseId || !objective.trim() || (fullPlan&&!validTopic)}>生成备课草稿</button></div>
      </div>
    </form>
    {pending && <p role="status">{job?.status==='failed' ? '备课任务失败。' : job?.status==='succeeded' ? '备课任务已完成。' : '备课任务正在排队或生成，可刷新后查看。'}
      {job?.status==='failed' && job.attempt<3 && <button disabled={!configured||action.busy} onClick={()=>void action.run(async()=>{
        const row=await api.authorRetry(pending.id);setJob(row);setPending({...pending});
      })}>重试备课任务</button>}
      <button className="secondary" onClick={()=>{sessionStorage.removeItem('sfb-authoring-job');setPending(null);setJob(null);}}>关闭任务显示</button>
    </p>}
    {prepared && <section className="studio-current" aria-label="备课建议草稿">
      {prepared.warning && <p role="status">{prepared.warning}</p>}
      <h3>{prepared.draft.title} · 未发布</h3>
      <ul className="knowledge-list">{(prepared.draft.workflow?.map(step=>[step.id,step] as const) ?? Object.entries(prepared.draft.activities)).map(([id,activity])=><li key={id}>
        <strong>{id}</strong> {activity?.prompt}
        {activity?.options?.length ? <ul>{activity.options.map(option=><li key={option.id}>{option.label}
          {option.id===activity.correct_option_id ? '（建议答案）' : ''}</li>)}</ul>:null}
      </li>)}</ul>
      {prepared.lesson_plan && <>
        <h4>教学时长与反馈建议</h4>
        <ol>{prepared.lesson_plan.steps.map((step,index)=><li key={index}>{step.kind} · {step.seconds}秒 · {step.feedback}</li>)}</ol>
        <h4>复习建议（供教研核对）</h4>
        <ul>{prepared.lesson_plan.review_suggestions.map((suggestion,index)=><li key={index}>{suggestion}</li>)}</ul>
      </>}
      <h4>可核对的来源</h4><Sources sources={prepared.sources}/>
      <button className="secondary" disabled={action.busy} onClick={()=>void action.run(async()=>{
        stageKnowledgeHandoff({courseId:prepared.courseId,draft:prepared.draft,preparationId:prepared.preparation_id});
        location.assign('?mode=studio');
      })}>带到教研工作台继续编辑</button>
    </section>}
  </Card>;
}

type KnowledgeTab='library'|'taxonomy'|'author';
const tabs:{id:KnowledgeTab;label:string;caption:string}[]=[
  {id:'library',label:'知识库',caption:'导入与检索资料'},{id:'taxonomy',label:'知识体系',caption:'整理与审核知识'},{id:'author',label:'AI备课',caption:'生成与核对草稿'},
];

export function KnowledgeCenter({embedded=false}:{embedded?:boolean}={}) {
  const [tab,setTab]=useState<KnowledgeTab>('library');
  const action = useAction();
  const [session,setSession] = useState<StudioSession|null>(null);
  const [key,setKey] = useState('');
  const [localKey,setLocalKey] = useState('');
  const [web,setWeb] = useState(false);
  const [documents,setDocuments] = useState<KnowledgeDocument[]>([]);
  const [entries,setEntries] = useState<Entry[]>([]);
  const [ai,setAi] = useState(false);
  const [storage,setStorage] = useState(false);
  const [candidate,setCandidate] = useState<Candidate>(newCandidate);
  const [sourceNames,setSourceNames] = useState<Record<string,string>>({});
  const [connected,setConnected] = useState(false);
  const api = useMemo(()=>knowledgeApi(localKey),[localKey]);
  async function connect(editorKey: string) {
    const client = knowledgeApi(editorKey);
    const [enabled,docs,items] = await Promise.all([
      client.status(),client.documents(),client.entries(),
    ]);
    setLocalKey(editorKey);setWeb(enabled.web_available);setDocuments(docs.documents);
    setEntries(items.entries);setAi(enabled.ai_available);setStorage(enabled.storage_configured);setConnected(true);
  }
  useEffect(()=>{
    void action.run(async()=>{
      const status = await getStudioSession();
      setSession(status);
      if (status.authenticated) await connect('');
    });
  },[]);
  function open(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!session || !key.trim()) return;
    void action.run(async()=>{
      try {
        await signInStudio(key.trim());
        await connect('');
      } catch (error) {
        if (session.pilot || !(error instanceof ApiError) || error.status!==404) throw error;
        await connect(key.trim());
      }
      setKey('');
    });
  }
  function toggle(source:Source) {
    setSourceNames(previous=>({...previous,[source.source_id]:source.title}));
    setCandidate(previous=>({...previous,source_ids:previous.source_ids.includes(source.source_id)
      ? previous.source_ids.filter(id=>id!==source.source_id) : [...previous.source_ids,source.source_id]}));
  }
  return <main className="knowledge-center">
    {!embedded && <header><span>STUDY FOR BABY</span><a href="?mode=studio">返回教研工作台</a></header>}
    <section className={embedded?"kc-heading kc-heading-embedded":"kc-heading"}>
      {!embedded&&<><p className="kc-eyebrow">教研工具</p>
      <h1>知识中心</h1>
      <p>上传资料、核对来源、整理知识候选，再用它们辅助备课。</p></>}
      {!session && <button className="secondary" disabled={action.busy} onClick={()=>location.reload()}>重新连接</button>}
      {session && !connected && !embedded && <form className="studio-form" onSubmit={open}>
        <label>教研密钥<input type="password" value={key} autoComplete="current-password"
          onChange={ev=>setKey(ev.target.value)} disabled={action.busy}/></label>
        <button disabled={action.busy || !key.trim()}>进入知识中心</button>
      </form>}
      {connected && !embedded && <button className="secondary" disabled={action.busy} onClick={()=>void action.run(async()=>{
        if(!localKey)await signOutStudio();
        setConnected(false);setLocalKey('');setKey('');setDocuments([]);setEntries([]);
        setCandidate(newCandidate());setSourceNames({});
      })}>退出教研登录</button>}
      {embedded&&!connected&&action.busy&&<p role="status">正在载入知识中心…</p>}
      {action.message && <p role="status">{action.message}</p>}
    </section>
    {connected && <>
      <nav className="kc-tabs" aria-label="知识中心分区">
        {tabs.map(item=><button key={item.id} type="button" aria-current={tab===item.id?'page':undefined} onClick={()=>setTab(item.id)}>
          <strong>{item.label}</strong><small>{item.caption}</small>
        </button>)}
      </nav>
      <div className="kc-section" hidden={tab!=='library'}>
        <div className="kc-columns">
          <Search api={api} web={web} selected={candidate.source_ids} toggle={toggle} onOrganize={()=>setTab('taxonomy')}/>
          <Documents api={api} configured={storage} items={documents} refresh={async()=>setDocuments((await api.documents()).documents)}/>
        </div>
      </div>
      <div className="kc-section" hidden={tab!=='taxonomy'}>
        <Entries api={api} items={entries} candidate={candidate} update={setCandidate} sourceNames={sourceNames}
          refresh={async()=>setEntries((await api.entries()).entries)}/>
      </div>
      <div className="kc-section" hidden={tab!=='author'}>
        <Prepare api={api} web={web} configured={ai} entries={entries}/>
      </div>
    </>}
  </main>;
}
