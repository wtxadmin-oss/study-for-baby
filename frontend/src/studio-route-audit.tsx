import type {RouteAudit,RouteEdge,Phase} from './api';

const outcomes:Record<string,string>={
  demo_viewed:'完成示范',reading_viewed:'完成共读',picture_correct:'答对',picture_other:'答错',
  transfer_correct:'答对',transfer_other:'答错',letter_correct:'答对',letter_other:'答错',
  comprehension_correct:'理解题答对',comprehension_other:'理解题答错',exercise_correct:'练习答对',exercise_other:'练习答错',
  physical_correct:'镜头识别到目标（观察）',other_object:'识别到其他物体',vision_uncertain:'置信度不足',
  camera_unavailable:'摄像头不可用',timeout:'识别超时',
  speaking_practiced_unverified:'跟读完成（未评分）',speaking_skipped:'跳过跟读',
  audio_completed:'听力播放结束',audio_unavailable:'听力无法播放或跳过',
  listening_correct:'听力答对',listening_other:'听力答错',
};
const issues:Record<string,string>={
  ambiguous_or_invalid_phase:'阶段标识冲突或过长',unknown_phase:'跳转到不存在的阶段',
  unsupported_source:'需在原素材专用课堂检查',transition_rejected:'状态机拒绝模拟输入',
};
export const routeEdgeKey=(edge:RouteEdge)=>JSON.stringify([edge.stage,edge.result,edge.target]);
export function StudioRouteAudit({audit,covered,labels}:{audit:RouteAudit;covered:string[];labels:Record<string,string>}) {
  const name=(id:Phase):string=>labels[id]??(id==='done'?'结束课堂':id==='listening_choice'?'听音 · 选择答案':
    id.endsWith('-choice')?((labels[id.slice(0,-7)]??id)+' · 选择答案'):id);
  const checked=audit.edges.filter(edge=>covered.includes(routeEdgeKey(edge))).length;
  const groups=new Map<Phase,RouteEdge[]>();
  for(const edge of audit.edges) groups.set(edge.stage,[...(groups.get(edge.stage)??[]),edge]);
  return <section className="studio-route-audit" aria-label="分支路线检查">
    <div className="studio-section-title"><h3>路线检查</h3><span>{audit.issues.length?'需核对结构':'结构模拟'}</span></div>
    <p>状态机检查所有可达的结果分支。手动演练覆盖 {checked} / {audit.edges.length} 条；重新演练保留本次预览的覆盖，修改草稿会清除。</p>
    <progress max={Math.max(1,audit.edges.length)} value={checked} aria-label="手动演练覆盖"/>
    {audit.issues.length>0&&<div className="studio-route-warning">无法完成部分结构检查：
      <ul>{audit.issues.map((issue,index)=><li key={index}>{name(issue.phase as Phase)}：{issues[issue.reason]??issue.reason}</li>)}</ul></div>}
    {!!audit.unreachable.length&&<div className="studio-route-warning">从起点无法到达：{audit.unreachable.map(name).join('、')}。请检查分支是否跳过了教学活动。</div>}
    {audit.unscored_path!==null&&<div className="studio-route-warning">存在不经过计分活动就结束的路线：
      <ol>{audit.unscored_path.map(edge=><li key={routeEdgeKey(edge)}>{name(edge.stage)} · {outcomes[edge.result]??edge.result} → {name(edge.target)}</li>)}</ol></div>}
    <details className="studio-details"><summary>查看各活动分支及覆盖</summary>
      {[...groups].map(([stage,edges])=><div className="studio-route-group" key={stage}><strong>{name(stage)}</strong>
        <ul>{edges.map(edge=><li key={routeEdgeKey(edge)}><span>{outcomes[edge.result]??edge.result} → {name(edge.target)}</span>
          <small data-covered={covered.includes(routeEdgeKey(edge))}>{covered.includes(routeEdgeKey(edge))?'已演练':'未演练'}</small></li>)}</ul></div>)}
    </details>
    <small>仅检查固定草稿和模拟事件，不代表实际设备、教材可用性、教学效果或独立审核。</small>
  </section>;
}
