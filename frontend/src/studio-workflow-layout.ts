import type {WorkflowStep,Phase} from './api';

export const branchFields=['on_correct','on_other','on_skip'] as const;
export type BranchField=typeof branchFields[number];
export type LayoutAction='up'|'down'|'remove';
export type BranchRepair={source:WorkflowStep['id'];field:BranchField;oldTarget:Phase;nextTarget:Phase;
  reason:'removed'|'backward'};
export type LayoutProposal={workflow:WorkflowStep[];repairs:BranchRepair[];selectedId:WorkflowStep['id'];action:LayoutAction};
export type LayoutPlan={kind:'noop'}|{kind:'blocked';reason:'source_bound'|'last_scored'|'last_activity'}|
  {kind:'ready'|'repair';proposal:LayoutProposal};

const scoredKinds=new Set<WorkflowStep['kind']>(['picture','letter','listening','comprehension','exercise']);

export function planWorkflowLayout(original:WorkflowStep[],id:WorkflowStep['id'],action:LayoutAction):LayoutPlan {
  const index=original.findIndex(step=>step.id===id);
  if(index<0)return {kind:'noop'};
  if(action==='up'&&index===0||action==='down'&&index===original.length-1)return {kind:'noop'};
  // Source-bound lessons are sequenced by their dedicated authoring flow.
  // Never silently move/remove a pinned page or the check linked to it.
  if(original.some(step=>step.reader_id||step.review_source_step||step.kind==='reading'||step.kind==='workbook'||step.kind==='media'))
    return {kind:'blocked',reason:'source_bound'};
  if(action==='remove'&&original.length===1)return {kind:'blocked',reason:'last_activity'};
  const layout=[...original];
  if(action==='remove')layout.splice(index,1);
  else {const target=index+(action==='up'?-1:1);[layout[index],layout[target]]=[layout[target],layout[index]];}
  if(!layout.some(step=>scoredKinds.has(step.kind)))return {kind:'blocked',reason:'last_scored'};
  const ids=layout.map(step=>step.id);
  const repairs:BranchRepair[]=[];
  const workflow=layout.map((step,position)=>{
    const next={...step};
    for(const field of branchFields){
      const target=step[field];
      if(!target||target==='done')continue;
      const targetPosition=ids.indexOf(target as WorkflowStep['id']);
      if(targetPosition>position)continue;
      repairs.push({source:step.id,field,oldTarget:target,nextTarget:ids[position+1]??'done',
        reason:targetPosition<0?'removed':'backward'});
      next[field]=null;
    }
    return next;
  });
  const selectedId=action==='remove'?ids[Math.min(index,ids.length-1)]:id;
  return {kind:repairs.length?'repair':'ready',proposal:{workflow,repairs,selectedId,action}};
}
