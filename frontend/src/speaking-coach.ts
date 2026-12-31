/** Provider-free, bounded practice assistance. No learner text is persisted,
 * sent to a model, or used to determine correctness or workflow progression. */
export type CoachAction='repeat'|'slow'|'help'|'wait'|'ready'|'skip'|'greeting'|'other';
export type CoachPace='normal'|'slow';
export type SourceCoachMode='reading'|'workbook'|'pupil_activity';
export type CoachReply={text:string;pace:CoachPace;speak:boolean;action:CoachAction|'vocabulary'};
export type VocabularyCue={phrase:string;explanation:string};

const commands:Record<Exclude<CoachAction,'other'>,ReadonlySet<string>>={
  repeat:new Set(['again','again please','repeat','repeat please','please repeat','please repeat that','say it again','please say it again','say it again please',
    'can you repeat that','can you say it again','one more time','再说一遍','再来一次']),
  slow:new Set(['slowly','slower','slow down','slowly please','slower please','please speak slowly','speak more slowly',
    'can you speak slowly','慢一点','请慢一点']),
  help:new Set(['help','help me','help please','please help me','i need help','can you help me','i do not understand',
    "i don't understand",'帮帮我','我不懂']),
  wait:new Set(['wait','wait please','please wait','wait a minute','give me a moment','not yet','pause','等一下','等一等']),
  ready:new Set(['ready',"i'm ready",'i am ready','let us try',"let's try",'我准备好了']),
  skip:new Set(['skip','skip please','please skip','can i skip','i want to skip','跳过']),
  greeting:new Set(['hello','hi','hello momo','hi momo','你好']),
};

/** Match the whole confirmed input, not keywords in an attempted sentence.
 * Any unmatched or ambiguous content becomes a neutral encouragement. */
function normalizedRequest(value:string):string{
  return value.length>300?'':value.normalize('NFKC').toLowerCase().replace(/[’‘]/g,"'")
    .trim().replace(/[.!?。！？]+$/g,'').replace(/[,，]/g,' ').replace(/\s+/g,' ');
}

export function coachIntent(value:string):CoachAction{
  const text=normalizedRequest(value);
  for(const key of Object.keys(commands) as Array<Exclude<CoachAction,'other'>>)
    if(commands[key].has(text))return key;
  return 'other';
}
/** Only the explicitly chosen, one-turn native English request control
 * may use these reversible actions without another text-confirmation tap.
 * An addressed command embedded in the approved page is ambiguous too.
 * The native ASR returns draft text, not a confidence or speaker identity. */
export type VoiceRequestAction='repeat'|'slow'|'help'|'wait';
export function sourceVoiceRequestIntent(value:string,approvedPage:string):VoiceRequestAction|null{
  const text=normalizedRequest(value);
  if(!/^momo [a-z][a-z ']*$/.test(text))return null;
  const source=sourcePassages(approvedPage).map(normalizedRequest).join(' ');
  if(source.includes(text))return null;
  const action=coachIntent(text.slice(5));
  return action==='repeat'||action==='slow'||action==='help'||action==='wait'?action:null;
}

/** Only a full explicit question naming a unique approved current-page phrase
 * can select an explanation. A voiced question must address Momo and must
 * not reproduce text from the page itself. */
export function vocabularyIntent(value:string,cues:readonly VocabularyCue[],page:string,addressed=false):VocabularyCue|null{
  // Some offline transcribers split the name or insert punctuation after
  // a separately spoken address. No other word (for example "mobile")
  // substitutes for the explicit name.
  const canonicalAddress=(s:string)=>s.replace(/\bmo ?mo[.:]?\s+/g,'momo ');
  const text=canonicalAddress(normalizedRequest(value));
  const prefix=text.startsWith('momo ');
  if(addressed&&!prefix)return null;
  if(addressed&&canonicalAddress(sourcePassages(page).map(normalizedRequest).join(' ')).includes(text))return null;
  const query=prefix?text.slice(5):text;
  const phrase=/^what does (.+) mean$/.exec(query)?.[1]??/^what is the meaning of (.+)$/.exec(query)?.[1]??/^(.+)是什么意思$/.exec(query)?.[1];
  if(!phrase)return null;
  const matches=cues.filter(n=>normalizedRequest(n.phrase)===phrase);
  return matches.length===1?matches[0]:null;
}

export function vocabularyReply(cue:VocabularyCue):CoachReply{
  return {action:'vocabulary',text:cue.phrase+'. '+cue.explanation,pace:'normal',speak:true};
}

export function coachReply(action:CoachAction,approvedPrompt:string):CoachReply{
  // The response is composed exclusively of fixed coach phrases and the
  // currently released exercise's approved prompt, never learner content.
  const prompt=approvedPrompt.trim();
  const prefix=(line:string)=>prompt?line+' '+prompt:line;
  const text:Record<CoachAction,string>={
    repeat:prefix("Of course. Listen again."),
    slow:prefix("Let's say it slowly."),
    help:prefix("Take your time. Listen first, then try one part at a time."),
    wait:"Of course. I'll wait until you're ready.",
    ready:prefix("Let's try together."),
    skip:"That's okay. Use the skip button if you want to move on.",
    greeting:"Hello! Let's practise together.",
    other:"Thank you for trying. You can hear the example again or ask for help.",
  };
  return {action,text:text[action],pace:action==='slow'?'slow':'normal',speak:action!=='wait'};
}

/** Original-source co-study. Only repeat/slow may read the visible pupil page.
 * Workbook prompts and answer keys never enter this reply builder. */
export function sourceCoachReply(action:CoachAction,mode:SourceCoachMode,visiblePage:string):CoachReply{
  const source=mode==='reading'?visiblePage.trim():'';
  const target=mode==='reading'?'Look at this page.':'Look at this exercise on the page.';
  const replay=source||target;
  const text:Record<CoachAction,string>={
    repeat:"Of course. Let's look again. "+replay,
    slow:"Take it slowly. "+replay,
    help:mode==='reading'?"Look at the words and pictures. Start with one line.":"Read the instructions. Try one part of the exercise at a time.",
    wait:"Of course. I'll wait until you're ready.",
    ready:"I'm here. "+target+" Tell me when you are done.",
    skip:"That's okay. Use the classroom controls when you want to move on.",
    greeting:"Hello! Let's learn together.",
    other:"I'm here to help. You can ask me to repeat, slow down, or wait.",
  };
  return {action,text:text[action],pace:action==='slow'?'slow':'normal',speak:action!=='wait'};
}


/** This is a cursor in the currently visible, approved pupil-page text, not
 * a lesson transition. No source text is synthesized, removed or reordered.
 * Use sentence boundaries where available; wrap long sentences at words. */
export function sourcePassages(page:string):string[]{
  const text=page.trim().replace(/\s+/g,' ');
  if(!text)return [];
  const sentences=typeof Intl.Segmenter==='function'
    ?Array.from(new Intl.Segmenter('en',{granularity:'sentence'}).segment(text),part=>part.segment.trim())
    :text.split(/(?<=[.!?。！？])\s+/u);
  const passages:string[]=[];
  for(const sentence of sentences){
    let passage='';
    for(const word of sentence.split(/\s+/u).filter(Boolean)){
      if(passage&&passage.length+1+word.length>180){passages.push(passage);passage='';}
      passage=passage?passage+' '+word:word;
    }
    if(passage)passages.push(passage);
  }
  return passages;
}

export type GuidedCoachAction=CoachAction|'next_passage'|'previous_passage';
const nextPassage=new Set(['next sentence','next sentence please','please read the next sentence','read the next sentence','下一句','请读下一句']);
const previousPassage=new Set(['previous sentence','previous sentence please','please read the previous sentence','read the previous sentence','上一句','请读上一句']);

/** Only guided pupil reading uses these commands; ordinary speaking and
 * original-workbook assistance continue to use coachIntent. */
export function guidedCoachIntent(value:string):GuidedCoachAction{
  const text=normalizedRequest(value);
  if(nextPassage.has(text))return 'next_passage';
  if(previousPassage.has(text))return 'previous_passage';
  return coachIntent(value);
}


export function guidedCoachReply(action:CoachAction,passage:string):CoachReply{
  if(action==='ready')return {action,text:"Let's read this part together. "+passage,pace:'normal',speak:true};
  return sourceCoachReply(action,'reading',passage);
}
