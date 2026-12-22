import {useState} from 'react';
import {familyRequest} from './family-api';
type Base={course_id:string;version:number;retake:number};
type Evidence=Base&{activity:string;correct:number;incorrect:number;unverified:number;observation:number;valid:number;advisory:string|null};
type Trend=Base&{day:string;started:number;completed:number;no_events:number};
type Detail={sources:{source_id:string;title:string;page:number|null}[]};
type Summary={evidence:Evidence[];trend:Trend[];versions:{course_id:string;version:number;has_provenance:boolean}[]};
const cohort=(days:number)=>days?'第 '+days+' 天复习':'常规课堂';

export function Analytics(){
  const [key,setKey]=useState('');
  const [days,setDays]=useState(30);
  const [data,setData]=useState<Summary|null>(null);
  const [detail,setDetail]=useState<Detail|null>(null);
  const [status,setStatus]=useState('');
  const [busy,setBusy]=useState(false);
  async function run(fn:()=>Promise<void>){
    setBusy(true);setStatus('');
    try{await fn();}catch{setStatus('读取失败。请确认教研密钥或在工作台登录。');}
    finally{setBusy(false);}
  }
  return <main><header><span>STUDY FOR BABY</span><a href="?mode=studio">返回教研工作台</a></header>
    <section className="card"><h1>教研数据分析</h1>
      <p>按课程版本和活动汇总观察结果，不代表孩子掌握程度。只按 UTC 开课日归组。</p>
      <form onSubmit={e=>{e.preventDefault();void run(async()=>{
        setDetail(null);setData(await familyRequest<Summary>('studio/analytics?days='+days,'GET',undefined,key.trim()));
      });}}>
        <label>教研密钥（已登录试点可留空）<input type="password" value={key} onChange={e=>{setKey(e.target.value);setData(null);setDetail(null);}}/></label>
        <label>查看天数<select value={days} onChange={e=>setDays(Number(e.target.value))}>{[7,30,90].map(n=><option key={n}>{n}</option>)}</select></label>
        <button disabled={busy}>读取汇总</button>
      </form>
      {status&&<p role="status">{status}</p>}
      {data&&<>
        <h2>开课及完成趋势</h2>
        {!data.trend.length&&<p>暂无记录。</p>}
        {data.trend.map((x,i)=><p key={i}>{x.day} · {x.course_id} V{x.version} · {cohort(x.retake)}：完成 {x.completed}/{x.started} 节；没有记录到任何事件 {x.no_events} 节。</p>)}
        <h2>活动证据</h2>
        <p>有效分母＝答对＋答错。未验证、观察事件和缺少记录均不计为答错。</p>
        {!data.evidence.length&&<p>暂无活动证据。</p>}
        {data.evidence.map((x,i)=><div key={i}>
          <p>{x.course_id} V{x.version} · {cohort(x.retake)} · {x.activity}：答对 {x.correct}，答错 {x.incorrect}，有效 {x.valid}，未验证 {x.unverified}，观察 {x.observation}。</p>
          {x.advisory&&<small>待教研核对的提示：{x.advisory==='Review prompts and practice design.'?'检查提示语和练习设计。':'检查设备或媒体可用性。'}</small>}
        </div>)}
        <h2>课程来源</h2>
        {data.versions.filter(x=>x.has_provenance).map(x=><button type="button" disabled={busy} key={x.course_id+':'+x.version}
          onClick={()=>void run(async()=>{setDetail(await familyRequest<Detail>('studio/knowledge/course-provenance/'+encodeURIComponent(x.course_id)+'/'+x.version,'GET',undefined,key.trim()));})}>查看 {x.course_id} V{x.version} 的备课来源</button>)}
        {detail&&<ul>{detail.sources.map(x=><li key={x.source_id}>{x.title}{x.page===null?'':' · 第 '+x.page+' 页'}</li>)}</ul>}
      </>}
    </section></main>;
}
