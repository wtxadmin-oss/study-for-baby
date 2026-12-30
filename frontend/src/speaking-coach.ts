/** Provider-free, bounded practice assistance. No learner text is persisted,
 * sent to a model, or used to determine correctness or workflow progression. */
export type CoachAction='repeat'|'slow'|'help'|'wait'|'ready'|'skip'|'greeting'|'other';
export type CoachPace='normal'|'slow';
export type SourceCoachMode='reading'|'workbook';
export type CoachReply={text:string;pace:CoachPace;speak:boolean;action:CoachAction};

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
export function coachIntent(value:string):CoachAction{
  if(value.length>300)return 'other';
  const text=value.normalize('NFKC').toLowerCase().replace(/[’‘]/g,"'")
    .trim().replace(/[.!?。！？]+$/g,'').replace(/[,，]/g,' ').replace(/\s+/g,' ');
  for(const key of Object.keys(commands) as Array<Exclude<CoachAction,'other'>>)
    if(commands[key].has(text))return key;
  return 'other';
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
