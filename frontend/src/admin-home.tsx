import {useEffect,useState} from 'react';
import {NavIcon} from './teacher-shell';

type Status={counts:Record<string,number>;providers:Record<string,boolean>;policy:{pilot:boolean;review_required:boolean;reviewer_configured:boolean}};
const metricConfig=[['courses','在用课程','grid'],['approved_entries','已审核知识','book'],['materials','已审核素材','image'],['classrooms','学习课堂','users']];
const workflow=[['knowledge','01','准备知识','导入教材、审核词汇与素材。','book'],['studio','02','设计课程','配置步骤、老师台词、互动。','edit'],['reviews','03','审核发布','完整演练，审核后开放新课堂。','check'],['analytics','04','回顾成效','按真实学习证据查看进度。','chart']];
const providers:Record<string,string>={draft:'AI 编课',web:'联网检索',speech:'外部语音服务',local_speech:'本机离线语音',private_speech:'私有试点离线语音',vision:'云端视觉'};
export function AdminHome(){
 const [data,setData]=useState<Status|null>(null),[error,setError]=useState('');
 async function load(){setError('');try{const r=await fetch('/api/studio/admin/status',{cache:'no-store'});if(!r.ok)throw new Error('加载失败');setData(await r.json())}catch{setError('无法读取本机概览，请重试。')}}
 useEffect(()=>{void load()},[]);
 const c=data?.counts??{};
 return <div className="admin-dashboard">
  <section className="dashboard-intro"><div><span className="label-chip">个人教研工作区</span><h2>从一节好课开始。</h2><p>先准备知识与素材，再设计活动、模拟课堂、审核发布。数据保存在当前独立个人部署中。</p><div className="actions"><a className="button primary" href="?mode=studio">打开课程编辑器 <span aria-hidden="true">→</span></a><a className="button subtle" href="?mode=knowledge">准备教研知识</a></div></div><div className="intro-art" aria-hidden="true"><div className="intro-art-tile"><NavIcon name="book"/></div><div className="intro-art-tile"><NavIcon name="edit"/></div><div className="intro-art-tile"><NavIcon name="check"/></div></div></section>
  {error&&<div className="notice error" role="alert">{error} <button className="ghost" onClick={()=>void load()}>重试</button></div>}
  <section className="metric-grid" aria-label="教学概览">{metricConfig.map(([id,label,icon])=><article className="metric-card" key={id}><div><span className="metric-icon"><NavIcon name={icon}/></span><span>{label}</span></div><strong>{data?c[id]??0:'—'}</strong><small>{id==='classrooms'?'累计真实课堂':id==='courses'?'当前正式版本':'已审核可使用'}</small></article>)}</section>
  <div className="dashboard-columns"><section className="surface"><div className="section-heading"><div><h2>教研流程</h2><p>四个步骤，从准备到验证</p></div></div><div className="workflow-list">{workflow.map(([id,n,title,desc,icon])=><a href={'?mode='+id} key={id}><span className="flow-number">{n}</span><span className="flow-copy"><strong>{title}</strong><small>{desc}</small></span><NavIcon name={icon}/><span aria-hidden="true">›</span></a>)}</div></section>
  <section className="surface"><div className="section-heading"><div><h2>待办与状态</h2><p>真实数据，不使用演示计数</p></div><button className="ghost" onClick={()=>void load()} title="刷新概览">刷新</button></div><a className="todo" href="?mode=reviews"><span>等待审核的课程</span><strong>{data?c.pending_reviews??0:'—'}</strong></a><a className="todo" href="?mode=studio"><span>已保存草稿</span><strong>{data?c.drafts??0:'—'}</strong></a><a className="todo" href="?mode=family-admin"><span>已创建家庭</span><strong>{data?c.families??0:'—'}</strong></a><hr/><h3>个人服务</h3><div className="providers">{Object.entries(providers).map(([id,label])=><div key={id}><span>{label}</span><span className={'tag '+(data?.providers[id]?'tag-green':'')}>{data?data.providers[id]?'已配置':'未配置':'—'}</span></div>)}</div><p className="muted small">未配置的功能会保持关闭；已配置不代表真实调用已验收，也不代表家长已授权录音。</p><details><summary>配置说明</summary><p>在项目根目录运行个人配置脚本 <code>scripts/configure-personal-providers.ps1</code>。密钥存放于本机，不进入 Git。</p></details></section></div>
 </div>;
}