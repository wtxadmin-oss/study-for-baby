import {useEffect,useState} from 'react';

export function TeacherAvatar({action,waiting=false}:{action?:string|null;waiting?:boolean}){
 const [spoken,setSpoken]=useState(false);
 useEffect(()=>{const timer=window.setInterval(()=>setSpoken(Boolean(window.speechSynthesis?.speaking)),250);return()=>clearInterval(timer)},[]);
 const mode=spoken?'speak':waiting?'listen':action==='wave'||action==='show'||action==='celebrate'||action==='listen'?action:'show';
 const title=mode==='speak'?'老师正在说话':mode==='listen'?'老师在等待你的回答':mode==='wave'?'老师向你打招呼':mode==='celebrate'?'老师鼓励你继续':'老师正在展示';
 return <figure className={'teacher-avatar teacher-'+mode} aria-label={title}>
  <svg viewBox="0 0 160 104" role="img" aria-label="卡通英语老师">
   <ellipse cx="80" cy="92" rx="59" ry="9" fill="#c3dce1"/>
   <path d="M43 91 Q42 65 80 64 Q118 65 118 91Z" fill="#408b91"/>
   <path d="M53 97 Q34 80 29 63" stroke="#946c51" strokeWidth="8" fill="none" strokeLinecap="round" className="teacher-arm"/>
   <path d="M51 43 Q51 14 82 13 Q112 16 112 47 L105 70 L55 70Z" fill="#604131"/>
   <ellipse cx="82" cy="45" rx="25" ry="28" fill="#f2cfac"/>
   <path d="M55 38 Q55 13 79 15 Q105 11 109 38 Q89 37 79 27Z" fill="#604131"/>
   <circle cx="73" cy="43" r="3" fill="#382d26"/><circle cx="90" cy="43" r="3" fill="#382d26"/>
   <path d="M75 56 Q82 62 89 56" stroke="#a35350" strokeWidth="2.5" fill="none" strokeLinecap="round" className="teacher-mouth"/>
   <circle cx="64" cy="51" r="3" fill="#e5a69b"/><circle cx="100" cy="51" r="3" fill="#e5a69b"/>
  </svg>
  <figcaption>{title}</figcaption>
 </figure>
}
