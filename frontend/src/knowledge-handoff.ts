import type {Draft} from './api';

const storageKey = 'study-for-baby-knowledge-handoff';
const maxAge = 30 * 60 * 1000;
type Handoff = {courseId: string; draft: Draft; preparationId?: string};

export function stageKnowledgeHandoff(handoff: Handoff) {
  // Keep only the editable course draft and its reference, never search snippets or credentials.
  sessionStorage.setItem(storageKey,JSON.stringify({...handoff,createdAt:Date.now()}));
}
export function takeKnowledgeHandoff(): Handoff|null {
  const raw = sessionStorage.getItem(storageKey);
  if (!raw) return null;
  sessionStorage.removeItem(storageKey);
  try {
    const value: unknown = JSON.parse(raw);
    if (value === null || typeof value !== 'object') return null;
    const row = value as Partial<Handoff> & {createdAt?:number};
    if (typeof row.createdAt !== 'number' || row.createdAt < Date.now()-maxAge ||
        typeof row.courseId !== 'string' || !/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(row.courseId) ||
        row.courseId.length>40 || row.draft?.flow!=='picture' || typeof row.draft.title!=='string' ||
        !row.draft.activities?.picture) return null;
    return {courseId:row.courseId,draft:row.draft,preparationId:
      typeof row.preparationId === 'string' ? row.preparationId.slice(0,80) : undefined};
  } catch { return null; }
}
