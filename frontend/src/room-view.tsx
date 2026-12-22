import type {Classroom} from './api';
import {Asset} from './toys';

export const roomPrompt = (room: Classroom) => room.phase === 'done' && room.course.flow === 'single' ?
  room.course.prompt : room.activity ? room.activity.prompt :
  room.phase === 'demo' ? 'This is a ball.' : room.phase === 'transfer' ? 'Which one is a ball?' : room.course.prompt;

export function StageVisual({room}: {room: Classroom}) {
  const asset = room.activity ? room.activity.asset_id : room.phase === 'demo' ? 'soccer-ball' : null;
  return asset ? <div className="stage-asset"><Asset id={asset}/></div> : null;
}

export function Choices({room, disabled, choose}: {room: Classroom; disabled?: boolean; choose: (id:string)=>void}) {
  const options = room.activity ? room.activity.options : room.phase === 'picture' ?
    [{id:'ball',label:'球',asset_id:'soccer-ball'}, {id:'other',label:'汽车',asset_id:'car'}] :
    [{id:'other',label:'蓝色玩具卡车',asset_id:'toy-truck'}, {id:'ball',label:'红色游戏球',asset_id:'playground-ball'}];
  return <div className="actions">{options.map(option =>
    <button key={option.id} className="choice toy-choice" aria-label={`选择${option.label}`}
      disabled={disabled} onClick={()=>choose(option.id)}><Asset id={option.asset_id}/></button>)}</div>;
}
