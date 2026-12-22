import {useEffect,useState,type FormEvent} from 'react';
import {getStudioSession,signInStudio} from './api';

type Status={counts:Record<string,number>;providers:Record<string,boolean>;
  policy:{pilot:boolean;review_required:boolean;reviewer_configured:boolean}};
const metrics:Record<string,string>={courses:'在用课程',drafts:'已存草稿',sources:'可追溯来源',
  approved_entries:'已审核知识',materials:'已审核素材',classrooms:'课堂总数',families:'家庭数',pending_reviews:'待审课程'};
const providers:Record<string,string>={draft:'AI 编课',web:'联网检索',speech:'语音服务',vision:'云端视觉'};
const links=[['studio','课程编辑、素材、家庭管理'],['knowledge','知识中心与备课'],['review','课程审核'],
  ['analytics','教学数据'],['family','家长端'],['','浏览器课堂']];

export function AdminHome(){
  const [key,setKey]=useState('');
  const [pilot,setPilot]=useState<boolean|null>(null);
  const [status,setStatus]=useState<Status|null>(null);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  async function read(editorKey:string){
    const response=await fetch('/api/studio/admin/status',{cache:'no-store',
      headers:editorKey?{'X-Editor-Key':editorKey}:{}});
    if(!response.ok) throw new Error(response.status===401?'教研密钥无效或会话已过期。':'无法读取系统状态。');
    setStatus(await response.json());
  }
  useEffect(()=>{
    void getStudioSession().then(async s=>{setPilot(s.pilot);if(s.authenticated)await read('');})
      .catch(()=>setError('无法连接教研服务。'));
  },[]);
  async function login(event:FormEvent){
    event.preventDefault();setBusy(true);setError('');
    try{if(pilot) await signInStudio(key.trim());await read(pilot?'':key.trim());setKey('');}
    catch(e){setError(e instanceof Error?e.message:'登录失败。');}
    finally{setBusy(false);}
  }
  return <main><header><span>STUDY FOR BABY</span><a href="?">返回课堂</a></header>
    <section className="card">
      <h1>教研首页</h1>
      {!status&&pilot!==null&&<form className="studio-form" onSubmit={login}>
        <label>教研密钥<input type="password" autoComplete="current-password"
          value={key} onChange={e=>setKey(e.target.value)}/></label>
        <button disabled={busy||!key.trim()}>进入教研首页</button>
      </form>}
      {error&&<p role="status">{error}</p>}
      {status&&<>
        <h2>教学概览</h2><dl>{Object.entries(metrics).map(([id,label])=>
          <div key={id}><dt>{label}</dt><dd>{status.counts[id]}</dd></div>)}</dl>
        <h2>工作入口</h2><ul>{links.map(([mode,label])=>
          <li key={label}><a href={mode?'?mode='+mode:'?'}>{label}</a></li>)}</ul>
        <h2>模型与系统状态</h2><ul>{Object.entries(providers).map(([id,label])=>
          <li key={id}>{label}：{status.providers[id]?'已配置（未检测服务可用性）':'未配置'}</li>)}</ul>
        <p>正式审核：{status.policy.review_required?'必须审核后发布':'本地开发允许直接发布'}；
          独立审核员凭证：{status.policy.reviewer_configured?'已配置':'未配置'}。</p>
        <p>记录存在个人 PostgreSQL，资料原件与素材存在个人存储目录。此页不显示密钥或文件路径。</p>
        <p>在项目根目录使用 <code>scripts/configure-personal-providers.ps1</code> 配置个人账号；
          重启后检查状态。未配置的服务保持关闭，也不会借用其他项目的凭证。</p>
      </>}
    </section>
  </main>;
}
