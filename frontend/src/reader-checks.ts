export type ReadingCheck={page:number;question:string;correct:string;alternate:string;evidence:string};
export type ReadingCheckDraft=ReadingCheck&{key:string};
export const MAX_READING_CHECKS=8;
export const newReadingCheck=(page:number):ReadingCheckDraft=>({key:crypto.randomUUID(),page,question:'',correct:'',alternate:'',evidence:''});

export function readingCheckPayload(checks:ReadingCheckDraft[]){
  const items=checks.map(({key,...check})=>check);
  return items.length===1?{understanding:items[0]}:{understanding_checks:items};
}

export function readingChecksInOrder(checks:ReadingCheckDraft[],first:number,last:number){
  return checks.length>0&&checks.length<=MAX_READING_CHECKS&&checks.every((check,index)=>
    Number.isInteger(check.page)&&check.page>=first&&check.page<=last&&(index===0||checks[index-1].page<=check.page));
}
