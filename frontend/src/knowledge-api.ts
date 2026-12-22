import {ApiError, type Draft} from './api';

export type SearchMode = 'local' | 'web' | 'mixed';
export type EntryKind = 'word' | 'sentence' | 'competency' | 'relationship';
export type Review = 'approved' | 'rejected';
export type Source = {
  source_type: 'local' | 'web'; source_id: string; title: string; text: string;
  page?: number | null; url?: string | null; retrieved_at?: string | null;
};
export type KnowledgeDocument = {
  id: string; name: string; sha256: string; status: string; error?: string | null;
  created_at: string; revision: number;
};
export type Candidate = {
  kind: EntryKind; term: string; meaning: string; metadata: Record<string, unknown>; source_ids: string[];
};
export type Entry = Candidate & {id: string; status: string; created_at: string};
export type SearchResult = {sources: Source[]; warning: string | null};
export type LessonBrief = {age:number; level:'starter'|'beginner'|'elementary'; duration:number;
  topic?:{word_id:string;target_image:string;foil_image:string;transfer_target?:string;transfer_foil?:string}; goals:string[]; interactions:('picture'|'listen'|'recap'|'letter'|'speaking')[]};
export type LessonPlan = {steps:{kind:string; seconds:number; feedback:string; asset_ids:string[]; knowledge_ids:string[]}[];review_suggestions:string[]};
export type PreparedDraft = SearchResult & {draft: Draft; lesson_plan?:LessonPlan|null; preparation_id?: string};

export type AuthoringJob = {id:string;status:'queued'|'running'|'succeeded'|'failed';attempt:number;error?:string|null;result?:PreparedDraft|null};

export function knowledgeApi(key: string) {
  const root = '/api/studio/knowledge';
  async function request<T>(path: string, init?: RequestInit): Promise<T> {
    const headers = new Headers(init?.headers);
    if (key) headers.set('X-Editor-Key',key);
    const response = await fetch(root + path,{...init,cache:'no-store',headers});
    if (!response.ok) throw new ApiError(response.status);
    return response.json();
  }
  const json = (body: unknown, method = 'POST'): RequestInit =>
    ({method,headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const idPath = (base:string,id:string) => base + '/' + encodeURIComponent(id);
  return {
    materials:async()=>{
      const headers=new Headers();if(key)headers.set('X-Editor-Key',key);
      const response=await fetch('/api/studio/materials',{headers,cache:'no-store'});
      if(!response.ok)throw new ApiError(response.status);
      return response.json() as Promise<{materials:{id:string;name:string;status:string;kind:string}[]}>;
    },
    status:()=>request<{web_available:boolean; ai_available:boolean; storage_configured:boolean}>('/status'),
    documents:()=>request<{documents:KnowledgeDocument[]}>('/documents'),
    upload:(file: File)=>{
      const body = new FormData();
      body.append('file',file);
      return request<KnowledgeDocument>('/documents',{method:'POST',body});
    },
    retry:(id:string)=>request<KnowledgeDocument>(idPath('/documents',id)+'/retry',{method:'POST'}),
    search:(query:string,mode:SearchMode)=>request<SearchResult>('/search',json({query,mode})),
    fetchPage:(url:string)=>request<{source:Source}>('/fetch',json({url})),
    entries:()=>request<{entries:Entry[]}>('/entries'),
    propose:(entry:Candidate)=>request<Entry>('/entries',json(entry)),
    edit:(id:string,entry:Candidate)=>request<Entry>(idPath('/entries',id),json(entry,'PUT')),
    review:(id:string,status:Review)=>request<Entry>(idPath('/entries',id)+'/review',json({status})),
    author:(objective:string,mode:SearchMode,course_id:string,lesson:LessonBrief,request_id:string)=>
      request<AuthoringJob>('/authoring-jobs',json({objective,mode,course_id,lesson,request_id})),
    authorStatus:(id:string)=>request<AuthoringJob>(idPath('/authoring-jobs',id)),
    authorRetry:(id:string)=>request<AuthoringJob>(idPath('/authoring-jobs',id)+'/retry',{method:'POST'}),
    prepare:(objective:string,mode:SearchMode,course_id:string,lesson?:LessonBrief)=>
      request<PreparedDraft>('/prepare',json({objective,mode,course_id,...(lesson ? {lesson}: {})})),
  };
}
export type KnowledgeApi = ReturnType<typeof knowledgeApi>;
