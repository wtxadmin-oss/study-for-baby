import {useEffect,useState} from 'react';
import {familyRequest} from './family-api';
import './family-layout.css';

type Base={course_id:string;version:number;retake:number};
type Evidence=Base&{activity:string;correct:number;incorrect:number;unverified:number;observation:number;valid:number;advisory:string|null};
type Trend=Base&{day:string;started:number;completed:number;no_events:number};
type Detail={sources:{source_id:string;title:string;page:number|null}[]};
type Summary={days:number;evidence:Evidence[];trend:Trend[];versions:{course_id:string;version:number;has_provenance:boolean}[]};
const cohort=(days:number)=>days?'第 '+days+' 天复习':'常规课堂';

export function Analytics({embedded=false,editorKey=''}:{embedded?:boolean;editorKey?:string}={}){
  const [key,setKey]=useState('');
  const [days,setDays]=useState(30);
  const [data,setData]=useState<Summary|null>(null);
  const [detail,setDetail]=useState<{label:string;data:Detail|null}|null>(null);
  const [status,setStatus]=useState('');
  const [busy,setBusy]=useState(false);
  const credential=embedded?editorKey:key.trim();
  useEffect(()=>{
    if(!embedded)return;
    let active=true;
    setBusy(true);setStatus('');setData(null);setDetail(null);
    void familyRequest<Summary>('studio/analytics?days='+days,'GET',undefined,editorKey)
      .then(result=>{if(active)setData(result);})
      .catch(()=>{if(active)setStatus('暂时无法读取教研数据。请检查登录状态。');})
      .finally(()=>{if(active)setBusy(false);});
    return ()=>{active=false;};
  },[embedded,editorKey,days]);
  async function run(fn:()=>Promise<void>){
    setBusy(true);setStatus('');
    try{await fn();}catch{setStatus('读取失败。请检查工作台登录或教研密钥。');}
    finally{setBusy(false);}
  }
  const totals=data?.trend.reduce((a,r)=>({started:a.started+r.started,completed:a.completed+r.completed,missing:a.missing+r.no_events}),{started:0,completed:0,missing:0});
  const denominator=data?.evidence.reduce((sum,x)=>sum+x.valid,0);
  return <div className={'sfb-analytics'+(embedded?' is-embedded':'')}>
    {!embedded&&<header className="sfb-family-head"><div><span>STUDY FOR BABY</span><h1>教研数据分析</h1></div><a href="?mode=studio">返回教研工作台</a></header>}
    <section className="sfb-panel sfb-section-head"><div>
      <h2>教学概况</h2><p>根据课程记录汇总，不推断孩子的掌握程度。</p></div>
      <form className="sfb-actions" onSubmit={e=>{e.preventDefault();if(!embedded)void run(async()=>{
        setDetail(null);setData(null);setData(await familyRequest<Summary>('studio/analytics?days='+days,'GET',undefined,credential));
      });}}>
        {!embedded&&<label>教研密钥（已登录可留空）<input type="password" value={key} onChange={e=>{setKey(e.target.value);setData(null);setDetail(null);}}/></label>}
        <label>查看范围<select disabled={busy} value={days} onChange={e=>setDays(Number(e.target.value))}>{[7,30,90].map(n=><option key={n} value={n}>最近 {n} 天</option>)}</select></label>
        {!embedded&&<button disabled={busy}>读取汇总</button>}
      </form>
    </section>
    {busy&&<p role="status">正在读取教学记录…</p>}
    {status&&<p className="sfb-alert" role="status">{status}</p>}
    {data&&totals&&<>
      <div className="sfb-metrics" aria-label="教学概况摘要">
        <div className="sfb-panel"><span>开课</span><strong>{totals.started}</strong></div>
        <div className="sfb-panel"><span>完成</span><strong>{totals.completed}</strong></div>
        <div className="sfb-panel"><span>无事件课堂</span><strong>{totals.missing}</strong></div>
        <div className="sfb-panel"><span>有效作答</span><strong>{denominator}</strong></div>
      </div>
      <section className="sfb-panel">
        <h2>开课与完成</h2><p>按 UTC 开课日期归组。复习与常规课堂分别统计。</p>
        {!data.trend.length?<div className="sfb-empty">最近 {data.days} 天没有课堂记录。</div>:<div className="sfb-table-wrap"><table>
          <thead><tr><th scope="col">开课日</th><th scope="col">课程版本</th><th scope="col">类型</th><th scope="col">完成 / 开课</th><th scope="col">无事件</th></tr></thead>
          <tbody>{data.trend.map((x,i)=><tr key={i}><td>{x.day}</td><td>{x.course_id} · V{x.version}</td><td>{cohort(x.retake)}</td><td>{x.completed} / {x.started}</td><td>{x.no_events}</td></tr>)}</tbody>
        </table></div>}
      </section>
      <section className="sfb-panel"><h2>活动证据</h2>
        <p>有效作答＝答对＋答错。未验证、观察事件和缺失数据不计为答错。</p>
        {!data.evidence.length?<div className="sfb-empty">还没有活动证据。</div>:<div className="sfb-table-wrap"><table>
          <thead><tr><th scope="col">课程与活动</th><th scope="col">类型</th><th scope="col">答对 / 有效</th><th scope="col">答错</th><th scope="col">未验证</th><th scope="col">观察</th><th scope="col">建议</th></tr></thead>
          <tbody>{data.evidence.map((x,i)=><tr key={i}><td><strong>{x.activity}</strong><br/>{x.course_id} · V{x.version}</td><td>{cohort(x.retake)}</td><td>{x.correct} / {x.valid}</td><td>{x.incorrect}</td><td>{x.unverified}</td><td>{x.observation}</td>
            <td>{x.advisory?(x.advisory==='Review prompts and practice design.'?'核对提示和练习设计':'检查设备或媒体可用性'):'—'}</td></tr>)}</tbody>
        </table></div>}
      </section>
      <details className="sfb-panel"><summary>核对课程来源</summary>
        {data.versions.filter(x=>x.has_provenance).map(x=><button type="button" className="secondary" disabled={busy} key={x.course_id+':'+x.version}
          onClick={()=>void run(async()=>{setDetail({label:x.course_id+' V'+x.version,data:await familyRequest<Detail|null>('studio/knowledge/course-provenance/'+encodeURIComponent(x.course_id)+'/'+x.version,'GET',undefined,credential)});})}>查看 {x.course_id} V{x.version} 的备课来源</button>)}
        {!data.versions.some(x=>x.has_provenance)&&<p>这个时间范围内没有关联备课来源的课堂。</p>}
        {detail&&<section><h3>{detail.label}</h3>{detail.data?.sources.length?<ul>{detail.data.sources.map(x=><li key={x.source_id}>{x.title}{x.page===null?'':' · 第 '+x.page+' 页'}</li>)}</ul>:<p>暂无可显示的来源。</p>}</section>}
      </details>
    </>}
  </div>;
}
