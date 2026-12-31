import {useEffect,useState,type FormEvent,type ReactNode} from 'react';
import {getStudioSession,signInStudio,signOutStudio} from './api';

const groups=[
 {label:'教研空间',items:[['admin','概览','grid'],['knowledge','知识中心','book'],['materials','素材库','image'],['studio','课程编辑器','edit'],['reviews','审核与发布','check']]},
 {label:'学习与管理',items:[['analytics','教学分析','chart'],['family-admin','家庭管理','users']]}
];
const descriptions:Record<string,string>={admin:'从知识准备到课堂发布，让每一步清楚可见。',knowledge:'导入资料、核对知识，再生成课程草稿。',materials:'集中管理经过审核的图片和音频。',studio:'配置课堂步骤，在实际预览中演练。',reviews:'检查审核状态，管理测试和灰度邀请。',analytics:'根据真实学习证据分析教学效果。','family-admin':'创建独立家长凭证，管理家庭入口。'};
const paths:Record<string,string>={grid:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',book:'M3 5h7l2 2 2-2h7v15h-7l-2 2-2-2H3z M12 7v15',image:'M3 4h18v16H3z M3 17l5-5 4 4 3-3 6 6 M8 8h.1',edit:'M4 4h12v4 M4 4v16h16v-8 M10 16l2-5 7-7 3 3-7 7z',check:'M6 3h12v18H6z M9 11l2 2 4-5 M9 17h6',chart:'M4 3v17h17 M8 15v-5 M13 15V5 M18 15v-8',users:'M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8 M2 21v-3a7 7 0 0 1 14 0v3 M17 3a4 4 0 0 1 0 8 M17 14a5 5 0 0 1 5 5v2',external:'M13 5h6v6 M19 5l-9 9 M10 5H5v14h14v-5'};
export function NavIcon({name}:{name:string}){
 return <svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round"><path d={paths[name]??paths.grid}/></svg>
}
function Brand(){return <div className="brand"><span className="brand-mark" aria-hidden="true">S</span><span><strong>Study for Baby</strong><small>英语教学工作室</small></span></div>}
export function TeacherShell({mode,children}:{mode:string;children:ReactNode}){
 const [session,setSession]=useState<boolean|null>(null),[key,setKey]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState(''),[menu,setMenu]=useState(false),[named,setNamed]=useState(false),[alias,setAlias]=useState('');
 useEffect(()=>{let alive=true;getStudioSession().then(s=>{if(alive){setSession(s.authenticated);setNamed(s.named_staff===true);setAlias(s.actor?.alias??'')}}).catch(()=>{if(alive){setSession(false);setError('无法连接教研服务，请检查是否已启动。')}});return()=>{alive=false}},[]);
 async function login(event:FormEvent){event.preventDefault();setBusy(true);setError('');try{await signInStudio(key.trim());const s=await getStudioSession();if(!s.authenticated)throw new Error('Session unavailable');setKey('');setNamed(s.named_staff===true);setAlias(s.actor?.alias??'');setSession(true)}catch{setError('登录未成功。请核对教研密钥。')}finally{setBusy(false)}}
 async function logout(){try{await signOutStudio();setSession(false);setMenu(false);setAlias('')}catch{setError('退出未确认，请重试')}}
 const title=groups.flatMap(g=>g.items).find(i=>i[0]===mode)?.[1]??'教研空间';
 if(session!==true)return <div className="teacher-login">
   <section className="login-brand"><Brand/><span className="login-eyebrow">TEACHING STUDIO</span>
     <h1>把每一节课，<br/>做得更有意思。</h1><p>从教学目标到真实课堂，用同一个工作空间完成备课、演练与发布。</p>
     <div className="login-illustration" aria-hidden="true"><div><NavIcon name="book"/><span>知识准备</span></div><span>+</span><div><NavIcon name="edit"/><span>课程设计</span></div><span>+</span><div><NavIcon name="check"/><span>审核发布</span></div></div>
   </section><section className="login-main"><div className="login-card">
    <p className="eyebrow">PERSONAL WORKSPACE</p><h2>欢迎回来</h2><p className="muted">{named?'使用管理员分配的独立教研凭证；审核发布需要独立审核账号。':'使用教研密钥进入你的个人教学工作室。'}</p>
    {session===null?<p role="status">正在连接…</p>:<form onSubmit={login}>
     <label>{named?'教研员凭证':'教研密钥'}<input type="password" value={key} autoComplete="current-password" onChange={e=>setKey(e.target.value)} required placeholder="输入你的私有密钥"/></label>
     <button type="submit" disabled={busy||!key.trim()}>{busy?'正在登录…':'进入教研工作台'}</button>
    </form>}
    {error&&<p role="alert" className="notice error">{error}</p>}
    <div className="login-links"><a href="?mode=family">家长登录</a><a href="?mode=review">审核员入口</a><a href="?">参观课堂</a></div>
   </div></section>
 </div>;
 return <div className="teacher-shell">
 <aside className={'teacher-sidebar '+(menu?'sidebar-open':'')}><Brand/><div className="workspace-chip"><span className="online-dot"/>{named?alias+' · 教研员':'个人工作区'}</div>
 <nav aria-label="教研导航" className="side-nav">{groups.map(group=><div key={group.label}><p>{group.label}</p>{group.items.map(([id,label,icon])=>
 <a key={id} href={'?mode='+id} aria-current={mode===id?'page':undefined}><NavIcon name={icon}/><span>{label}</span></a>)}</div>)}</nav>
 <div className="side-footer"><a href="?mode=review"><NavIcon name="check"/>独立审核员入口 <NavIcon name="external"/></a><a href="?mode=family"><NavIcon name="users"/>家长端 <NavIcon name="external"/></a><a href="?"><NavIcon name="external"/>儿童课堂</a><button className="ghost" onClick={()=>void logout()}>退出登录</button></div>
 </aside>
 {menu&&<button className="sidebar-backdrop" aria-label="关闭导航" onClick={()=>setMenu(false)}/>}
 <div className="teacher-workspace"><header className="workspace-topbar"><button className="menu-toggle ghost" aria-label="打开导航" aria-expanded={menu} onClick={()=>setMenu(!menu)}>☰</button><div className="breadcrumb"><span>教研空间</span><span className="crumb-slash">/</span><strong>{title}</strong></div><span className="local-pill"><span className="online-dot"/> 本机 · 个人部署</span></header>
 <div className={'workspace-content workspace-'+mode}>{mode!=='studio'&&<div className="workspace-heading"><div><p className="eyebrow">TEACHING STUDIO</p><h1>{title}</h1><p className="muted">{descriptions[mode]}</p></div></div>}{error&&<p role="alert">{error}</p>}{children}</div></div>
 </div>;
}
