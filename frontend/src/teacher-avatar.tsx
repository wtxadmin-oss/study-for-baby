import {useEffect,useState,useId} from 'react';

export function TeacherAvatar({action,waiting=false,audioPlaying=false}:{action?:string|null;waiting?:boolean;audioPlaying?:boolean}){
 const id=useId();
 const [spoken,setSpoken]=useState(false);
 useEffect(()=>{const timer=window.setInterval(()=>setSpoken(Boolean(window.speechSynthesis?.speaking)),250);return()=>clearInterval(timer)},[]);
 const mode=spoken||audioPlaying?'speak':waiting?'listen':action==='wave'||action==='show'||action==='celebrate'||action==='listen'?action:'show';
 const title=mode==='speak'?'老师正在说话':mode==='listen'?'老师在等你回答':mode==='wave'?'老师在打招呼':mode==='celebrate'?'老师在为你鼓掌':'老师正在展示';
 return <figure className={'teacher-avatar teacher-owl teacher-'+mode} aria-label={title}>
  <svg viewBox="0 0 220 200" role="img" aria-label="米粒老师，一只戴珊瑚色眼镜的小猫头鹰">
   <defs><linearGradient id={id} x2="1" y2="1"><stop stopColor="#61c9b0"/><stop offset="1" stopColor="#248e80"/></linearGradient></defs>
   <ellipse cx="110" cy="180" rx="65" ry="9" fill="#315e4d" opacity=".17"/>
   <g className="owl-hover">
    <path d="M69 165q-7 6-3 12h26q4-6-3-12m41 0q-7 6-3 12h26q4-6-3-12" fill="#e99e54"/>
    <path d="M52 75Q43 52 52 33q20 5 33 15 25-7 49 0 16-12 34-15 8 20 0 43 14 16 13 41 0 52-71 52t-71-52Q38 94 52 75Z" fill={`url(#${id})`}/>
    <path className="owl-wing" d="M53 110q-14-15-31-11 1 28 27 45 14 0 13-12" fill="#329b88"/>
    <path className="owl-wing owl-wing-right" d="M166 108q15-15 33-11-1 28-27 47-13 1-13-12" fill="#329b88"/>
    <path d="M68 134q42-29 84 0-3 27-42 27t-42-27" fill="#f7dfaf"/>
    <path d="M81 135q29-16 58 0l-7 9-22-4-22 4Z" fill="#e87667"/>
    <circle cx="83" cy="91" r="26" fill="#fff6dd"/><circle cx="137" cy="91" r="26" fill="#fff6dd"/>
    <g className="owl-eyes" fill="#233a33"><circle cx="87" cy="91" r="7"/><circle cx="133" cy="91" r="7"/><circle cx="89" cy="88" r="2.3" fill="#fff"/><circle cx="135" cy="88" r="2.3" fill="#fff"/></g>
    <g stroke="#cc6256" fill="none" strokeWidth="3.8"><circle cx="83" cy="91" r="23"/><circle cx="137" cy="91" r="23"/><path d="M106 90q4-5 8 0"/></g>
    <ellipse cx="64" cy="112" rx="7" ry="3.5" fill="#eea997"/><ellipse cx="155" cy="112" rx="7" ry="3.5" fill="#eea997"/>
    <path className="owl-beak" d="M101 109q9-10 18 0-2 7-9 8-7-1-9-8" fill="#f4aa55"/>
   </g>
   <g className="owl-stars" fill="#f2b84f"><path d="M21 49l4 8 8 4-8 4-4 8-4-8-8-4 8-4z"/><path d="M195 26l3 6 6 3-6 3-3 6-3-6-6-3 6-3z"/></g>
  </svg>
  <figcaption><b>Momo 老师</b><span>{title}</span></figcaption>
 </figure>
}
