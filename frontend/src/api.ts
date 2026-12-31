export type CourseFlow = 'single' | 'full' | 'picture';
export type Phase = 'listening' | 'listening_choice' | 'demo' | 'vision' | 'picture' | 'transfer' | 'done' | `w-${string}`;
export type Evidence = {stage: Exclude<Phase, 'done'>; result: string};
export type CourseSummary = {course_id: string; title: string; version: number};
export type Course = Omit<CourseSummary,'title'> & {title?: string; customized?: boolean; step_id: string; prompt: string; timeout_seconds: number; flow?: CourseFlow};
export type Option = {id: string; label: string; asset_id: string};
export type TeacherAction = "wave"|"show"|"listen"|"celebrate";
export type VisionTarget = "ball" | "book" | "cup" | "bottle" | "teddy-bear";
export type UnitObjectTarget = VisionTarget | "apple";
export type ReaderVocabulary={phrase:string;explanation:string};
export type WorkbookRegion={left:number;top:number;right:number;bottom:number};
export type Activity = {teacher_action?: TeacherAction|null;id: Phase; kind?: WorkflowKind; target?: UnitObjectTarget | null; prompt: string | null; options: Option[]; asset_id?: string | null; audio_asset_id?: string | null; reader_id?:string|null;reader_page?:number|null;teacher_note?:string|null;reader_sha?:string|null;reader_text?:string|null;reader_vocabulary?:ReaderVocabulary[];workbook_hint?:string|null;workbook_region?:WorkbookRegion;pupil_audio?:{track_label:string;available:boolean;played:boolean;skipped:boolean};pupil_activity_audio?:{track_label:string;available:boolean;played:boolean};workbook_audio?:{track_label:string;available:boolean;played:boolean};printed_page?:number|null;unit_companion?:boolean;unit_scenes?:import("./paired-draft").UnitScene[];unit_caption_count?:number;unit_voice_count?:number;unit_voice_segment?:{index:number;total:number};unit_object?:{page:number;word:string};media_kind?:"image"|"audio"|"video"|null;media_sha?:string|null};
export type SourceReview = {question_id:string;page:number;reader_sha:string;reader_text:string;text_origin?:"guardian_reviewed_scan"};
export type CaptionReview={index:number;start_ms:number;end_ms:number;text:string;frame_sha?:string};
export type Classroom = {reading_check_progress?:{total:number;index:number|null;correct:number;incorrect:number;unverified:number};narration_local_only?:boolean;workbook_course?:boolean;pupil_activity_progress?:{total:number;index:number|null;attempted:number;unverified:number;audio_played?:number};workbook_progress?:{total:number;index:number|null;attempted:number;unverified:number};review_guidance?:{focus_count:number;current_focus:boolean;scored_stages:number};review_coaching?:{stage:string;kind:"reader"|"timed"|"unavailable"};caption_course?:boolean;timed_source_kind?:"caption"|"transcript"|"scene"|"image";transcript_window?:{start_ms:number;end_ms:number};transcript_windows?:{start_ms:number;end_ms:number}[];caption_teaching?:CaptionReview[];caption_source_missing?:boolean;caption_review?:CaptionReview;session_id: string; course: Course; phase: Phase; result: string | null; feedback?: string | null; evidence?: Evidence[]; activity?: Activity | null; source_review?:SourceReview};
export type Attempt = {event_id: string; activity_id?: Phase; step_id?: string; kind: 'audio_played' | 'audio_fallback' | 'listening' | 'continue' | 'transfer' | 'vision' | 'picture' | 'camera_unavailable' | 'timeout' | 'practice_done' | 'practice_skip' | 'media_skip' | 'workbook_attempt' | 'workbook_skip' | 'workbook_audio_played' | 'pupil_audio_played' | 'pupil_audio_skip' | 'comprehension_skip' | 'pupil_activity_attempt' | 'pupil_activity_skip' | 'pupil_activity_audio_played'; choice?: string; confidence?: number; source?: 'local'|'cloud'};
export type DraftActivity = Omit<Activity,'id'> & {correct_option_id?: string | null};
export type PictureStage = 'listening'|'demo'|'picture'|'transfer';
export type WorkflowKind = 'demo'|'picture'|'letter'|'speaking'|'vision'|'listening'|'reading'|'comprehension'|'exercise'|'media'|'workbook'|'pupil_activity';
export type WorkflowStep = DraftActivity & {id: `w-${string}`; kind: WorkflowKind; target?: UnitObjectTarget|null; competency_id?: string|null;
  review_source_step?:string|null; on_correct?: Phase|null; on_other?: Phase|null; on_skip?: Phase|null;
  feedback_correct?: string|null; feedback_other?: string|null; feedback_skip?: string|null; feedback_completed?: string|null;
};
export type Draft = {workflow?: WorkflowStep[] | null; order?: PictureStage[] | null; title: string; flow: CourseFlow; timeout_seconds: number; activities: Partial<Record<Exclude<Phase,'done'>, DraftActivity>>};
export type Template = CourseSummary & {draft: Draft; paused?: boolean};
export type RouteEdge={stage:Phase;result:string;target:Phase};
export type RouteAudit={start:Phase;planned:Phase[];edges:RouteEdge[];unreachable:Phase[];
  issues:{phase:string;reason:string}[];unscored_path:RouteEdge[]|null};
export type Preview = {preview_token: string; room: Classroom; route_audit?:RouteAudit};

export class ApiError extends Error {
  constructor(readonly status: number) { super(String(status)); }
}
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {cache:'no-store', ...init});
  if (!response.ok) throw new ApiError(response.status);
  if (response.status === 204) return undefined as T;
  return response.json();
}
const post = (body: unknown, key?: string): RequestInit => ({
  method:'POST', headers:{'Content-Type':'application/json', ...(key ? {'X-Editor-Key':key} : {})}, body:JSON.stringify(body)
});
export const listCourses = () => request<CourseSummary[]>('/api/courses');
export const start = (course_id: string, invitation?: string, opening_proof?:string) =>
  request<Classroom>('/api/classrooms', post({course_id, ...(invitation ? {invitation, ...(opening_proof?{opening_proof}:{})} : {})}));
export const restore = (id: string) => request<Classroom>('/api/classrooms/' + encodeURIComponent(id));
export const submit = (id: string, event: Attempt) => request<Classroom>('/api/classrooms/' + encodeURIComponent(id) + '/events', post(event));
export const loadTemplates = (key: string) => request<Template[]>('/api/studio/templates', key ? {headers:{'X-Editor-Key':key}} : undefined);
export const previewCourse = (key: string, course_id: string, expected_version: number, draft: Draft, preparation_id?: string) =>
  request<Preview>('/api/studio/preview', post({course_id,expected_version,draft,...(preparation_id ? {preparation_id}: {})},key));
export const rehearseCourse = (key: string, preview_token: string, history: Attempt[]) =>
  request<Classroom>('/api/studio/rehearse', post({preview_token,history},key));
export const publishCourse = (key: string, preview_token: string) =>
  request<Course>('/api/studio/publish', post({preview_token},key));

export type StudioSession = {pilot: boolean; authenticated: boolean; named_staff?:boolean; actor?:{id:string;alias:string;role:"editor"}};
export type Invitation = {token: string; expires_at: string; version:number};
export type ClassroomReport = {
  id: string; course_id: string; course_version: number; stage: Phase;
  created_at: string; updated_at: string; evidence: Evidence[];
};
export async function getStudioSession(): Promise<StudioSession> {
  try { return await request<StudioSession>('/api/studio/session'); }
  catch (err) {
    // Older local development backends have no cloud-pilot endpoint.
    if (err instanceof ApiError && err.status === 404) return {pilot:false,authenticated:false};
    throw err;
  }
}
export const signInStudio = (key: string) => request<unknown>('/api/studio/login', post({key}));
export const signOutStudio = () => request<unknown>('/api/studio/login', {method:'DELETE'});
export const issueInvitation = (course_id: string,expected_version:number) =>
  request<Invitation>('/api/studio/invitations', post({course_id,expected_version}));
export const loadReports = () => request<{sessions: ClassroomReport[]}>('/api/studio/reports');

export type SavedDraft = {draft: Draft; base_version: number; revision: number};
export type Release = {version: number; published_at: string};
const draftPath = (course: string) => '/api/studio/drafts/' + encodeURIComponent(course);
const releasesPath = (course: string) => '/api/studio/releases/' + encodeURIComponent(course);
export const loadDraft = (course: string) => request<SavedDraft|null>(draftPath(course));
export const saveDraft = (course: string, draft: SavedDraft) =>
  request<SavedDraft>(draftPath(course), {...post(draft),method:'PUT'});
export const listReleases = (course: string) => request<{versions: Release[]}>(releasesPath(course));
export const pauseCourse = (course: string, expected_version: number, paused: boolean) =>
  request<unknown>(releasesPath(course)+'/pause',post({expected_version,paused}));
export const republishCourse = (course: string, expected_version: number, source_version: number) =>
  request<unknown>(releasesPath(course)+'/republish',post({expected_version,source_version}));
export const getAiDraftCapability = () => request<{enabled: boolean}>('/api/studio/ai-drafts');
export const generateAiDraft = (course_id: string, objective: string) =>
  request<{draft: Draft}>('/api/studio/ai-drafts',post({course_id,objective}));
