import {useId} from 'react';

export function DemoBall() {
  const edge = useId();
  return <svg className="demo-ball" viewBox="0 0 96 96" role="img" aria-label="黑白足球">
    <defs><clipPath id={edge}><circle cx="48" cy="48" r="38"/></clipPath></defs>
    <circle cx="48" cy="48" r="38" fill="#fff" stroke="#2a2341" strokeWidth="3"/>
    <g clipPath={`url(#${edge})`} fill="#363048" stroke="#363048" strokeWidth="2" strokeLinejoin="round">
      <path d="m48 29 17 12-7 20H38l-7-20Z"/>
      <path d="m36 10 12 8 12-8M13 22l8 16-8 12M83 22l-8 16 8 12M19 75l18-2 8 16M77 75l-18-2-8 16"/>
      <path d="M48 18v11M21 38l10 3m44-3-10 3M37 73l1-12m21 12-1-12" fill="none"/>
    </g>
  </svg>;
}

export function PlaygroundBall() {
  return <svg viewBox="0 0 96 96" aria-hidden="true" focusable="false">
    <circle cx="48" cy="48" r="37" fill="#da3346" stroke="#8f1633" strokeWidth="3"/>
    <path d="M26 18C18 48 45 74 77 72M49 11C32 35 55 63 85 56M12 44C29 62 59 60 74 25"
      stroke="#ff8790" strokeWidth="3" fill="none"/>
    <ellipse cx="30" cy="34" rx="6" ry="10" fill="#ffe9e9" opacity=".6" transform="rotate(25 30 34)"/>
  </svg>;
}

export function ToyTruck() {
  return <svg viewBox="0 0 96 96" aria-hidden="true" focusable="false">
    <path d="M10 34h42v31H10zM52 45h20l13 13v7H52z" fill="#137498" stroke="#114e76" strokeWidth="3" strokeLinejoin="round"/>
    <path d="M60 49h10l8 9H60z" fill="#e1f6fd"/>
    <circle cx="28" cy="68" r="9" fill="#383047"/><circle cx="69" cy="68" r="9" fill="#383047"/>
    <circle cx="28" cy="68" r="3" fill="#e1f6fd"/><circle cx="69" cy="68" r="3" fill="#e1f6fd"/>
  </svg>;
}

export const assetLabels: Record<string,string> = {
  'soccer-ball':'黑白足球', 'playground-ball':'红色游戏球', 'toy-truck':'蓝色玩具卡车',
  car:'玩具汽车', 'red-circle':'红色圆形', 'blue-circle':'蓝色圆形',
  'red-square':'红色方形', 'blue-square':'蓝色方形', 'red-swatch':'红色色块',
};

export function Asset({id}: {id: string}) {
  if (/^letter-[satpinmd]$/.test(id)) return <svg viewBox="0 0 96 96" role="img" aria-label={'字母 '+id.slice(-1)}>
    <rect x="10" y="10" width="76" height="76" rx="18" fill="#fff2c7" stroke="#d6ad57" strokeWidth="2"/>
    <text x="48" y="66" textAnchor="middle" fontFamily="Arial, sans-serif" fontSize="66" fontWeight="bold" fill="#1a514b">{id.slice(-1)}</text>
  </svg>;
  if (id==='school-book'||id==='open-book') return <svg viewBox="0 0 96 96" role="img" aria-label="书">
    {id==='school-book'?<><rect x="22" y="12" width="55" height="72" rx="5" fill="#3764ce" stroke="#203a7f" strokeWidth="3"/><path d="M30 14v68" stroke="#92b7ff" strokeWidth="4"/><rect x="39" y="28" width="27" height="19" rx="3" fill="#fff3c7"/></>:
      <><path d="M48 25Q27 11 9 25v50q20-9 39 3 19-12 39-3V25Q68 11 48 25Z" fill="#fff5cc" stroke="#986539" strokeWidth="3"/><path d="M48 25v53M18 37l20 5M18 49l20 5M58 42l20-5M58 54l20-5" stroke="#b78d58" strokeWidth="3"/></>}
    </svg>;
  if (id==='pencil'||id==='yellow-pencil') return <svg viewBox="0 0 96 96" role="img" aria-label="铅笔">
    <g transform={id==='pencil'?'rotate(30 48 48)':'rotate(-30 48 48)'}><rect x="39" y="12" width="18" height="60" rx="3" fill={id==='pencil'?'#38a99a':'#efbd43'} stroke="#825d27" strokeWidth="2"/><path d="M39 72h18l-9 16Z" fill="#e5bf87" stroke="#825d27" strokeWidth="2"/><path d="M44 81h8l-4 7Z" fill="#27303a"/><rect x="39" y="9" width="18" height="9" rx="3" fill="#df879c"/></g>
    </svg>;
  if (id === 'soccer-ball') return <DemoBall/>;
  if (id === 'playground-ball') return <PlaygroundBall/>;
  if (id === 'toy-truck') return <ToyTruck/>;
  if (id === 'car') return <span aria-hidden="true">🚗</span>;
  if (!Object.prototype.hasOwnProperty.call(assetLabels,id)) return null;
  const fill = id.startsWith('red-') ? '#d7253c' : '#2169d1';
  return <svg viewBox="0 0 96 96" role="img" aria-label={assetLabels[id]}>
    {id.endsWith('-circle') ? <circle cx="48" cy="48" r="36" fill={fill}/> :
      <rect x="13" y="13" width="70" height="70" rx={id === 'red-swatch' ? '10' : '2'} fill={fill}/>}
  </svg>;
}
