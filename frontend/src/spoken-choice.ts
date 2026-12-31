type VisibleChoice = {id:string;label:string};

function normalized(text:string):string {
  return text.normalize('NFKC').trim().toLowerCase().replace(/\s+/g,' ').replace(/[.!?]+$/,'').trim();
}

// A transcript is a draft, not evidence. Never infer a choice from a partial
// word, its meaning, or the answer key. A full visible label must be unique.
export function spokenChoice<T extends VisibleChoice>(text:string,options:readonly T[]):T|null {
  const value=normalized(text);
  if(!value)return null;
  const withPrefix=value.replace(/^i choose\s+/,'');
  const matches=options.filter(option=>{
    const label=normalized(option.label);
    return !!label&&(label===value||label===withPrefix);
  });
  return matches.length===1?matches[0]:null;
}
