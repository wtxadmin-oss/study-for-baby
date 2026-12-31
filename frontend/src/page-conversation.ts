/** Bounded, private, ungraded teaching turns on the currently rendered
 * original page. No learner response is retained, echoed or submitted to a
 * model. Literal vocabulary matching only selects an already reviewed cue. */
import type {VocabularyCue} from './speaking-coach';

export type PageConversationPlan={line:string;vocabulary:VocabularyCue|null};
export type PageConversation={plan:PageConversationPlan;turn:0|1|2|3;prompt:string;confirmed:number;skipped:number;paused:boolean};
const clean=(value:string)=>value.normalize('NFKC').trim().replace(/\s+/g,' ');
const literal=(value:string,phrase:string)=>{
  const escaped=clean(phrase).replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
  return !!escaped&&new RegExp('(^|[^a-z0-9])'+escaped+'(?=$|[^a-z0-9])','i').test(clean(value));
};
export function pageConversationPlan(source:string,passages:readonly string[],cues:readonly VocabularyCue[]):PageConversationPlan|null{
  const line=passages.find(p=>p.length<=180&&/[a-zA-Z]{2}/.test(p)&&clean(source).includes(clean(p)));
  if(!line)return null;
  const vocabulary=cues.find(c=>!!c.phrase.trim()&&!!c.explanation.trim()&&literal(line,c.phrase))??
    cues.find(c=>!!c.phrase.trim()&&!!c.explanation.trim()&&literal(source,c.phrase))??null;
  return {line,vocabulary:vocabulary?{...vocabulary}:null};
}
export const conversationLabels=['听一句，说一句','找一个词','说一句自己的话'] as const;
function turnPrompt(plan:PageConversationPlan,turn:0|1|2|3,usesReviewedWord=false):string{
  if(turn===0)return "Listen to this line. "+plan.line+" Now say the line, or a part of it, with me.";
  if(turn===1)return plan.vocabulary
    ?"Let's find "+plan.vocabulary.phrase+" on the page. "+plan.vocabulary.explanation+" Say this word, or another word you see."
    :"Look at this page. Tell me one word you see.";
  if(turn===2)return usesReviewedWord&&plan.vocabulary
    ?"Let's use "+plan.vocabulary.phrase+" in a sentence. Tell me one thing about this page."
    :"Look at the page again. Tell me one thing about it in English. You can start with a word from the page.";
  return "Thanks for practising with me. Return to the book when you're ready.";
}
export function startPageConversation(plan:PageConversationPlan):PageConversation{
  return {plan,turn:0,prompt:turnPrompt(plan,0),confirmed:0,skipped:0,paused:false};
}
export function advancePageConversation(state:PageConversation,kind:'confirm'|'skip',text=''):PageConversation{
  if(state.turn===3||state.paused||kind==='confirm'&&(!clean(text)||text.length>300))return state;
  const next=(state.turn+1) as 1|2|3;
  const usesReviewedWord=kind==='confirm'&&!!state.plan.vocabulary&&literal(text,state.plan.vocabulary.phrase);
  return {...state,turn:next,prompt:turnPrompt(state.plan,next,usesReviewedWord),
    confirmed:state.confirmed+Number(kind==='confirm'),skipped:state.skipped+Number(kind==='skip')};
}
export function pausePageConversation(state:PageConversation,paused:boolean):PageConversation{
  return state.turn===3||state.paused===paused?state:{...state,paused};
}
export function conversationHint(state:PageConversation):string{
  return state.turn===1&&state.plan.vocabulary
    ?"Here is a word from this page. "+state.plan.vocabulary.phrase+". "+state.plan.vocabulary.explanation
    :"Look back at this line. "+state.plan.line+" Take your time.";
}
