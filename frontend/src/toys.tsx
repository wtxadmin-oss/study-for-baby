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
