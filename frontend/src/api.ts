export type CourseFlow = 'single' | 'full' | 'picture';
export type Phase = 'listening' | 'listening_choice' | 'demo' | 'vision' | 'picture' | 'transfer' | 'done';
export type Evidence = {stage: Exclude<Phase, 'done'>; result: string};
export type CourseSummary = {course_id: string; title: string; version: number};
export type Course = Omit<CourseSummary,'title'> & {title?: string; customized?: boolean; step_id: string; prompt: string; timeout_seconds: number; flow?: CourseFlow};
export type Option = {id: string; label: string; asset_id: string};
export type Activity = {id: Phase; prompt: string | null; options: Option[]; asset_id?: string | null; audio_asset_id?: string | null};
export type Classroom = {session_id: string; course: Course; phase: Phase; result: string | null; evidence?: Evidence[]; activity?: Activity | null};
export type Attempt = {event_id: string; activity_id?: Phase; step_id?: string; kind: 'audio_played' | 'audio_fallback' | 'listening' | 'continue' | 'transfer' | 'vision' | 'picture' | 'camera_unavailable' | 'timeout'; choice?: string; confidence?: number};
export type DraftActivity = Omit<Activity,'id'> & {correct_option_id?: string | null};
export type Draft = {title: string; flow: CourseFlow; timeout_seconds: number; activities: Partial<Record<Exclude<Phase,'done'>, DraftActivity>>};
export type Template = CourseSummary & {draft: Draft};
export type Preview = {preview_token: string; room: Classroom};

export class ApiError extends Error {
  constructor(readonly status: number) { super(String(status)); }
}
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {cache:'no-store', ...init});
  if (!response.ok) throw new ApiError(response.status);
  return response.json();
}
const post = (body: unknown, key?: string): RequestInit => ({
  method:'POST', headers:{'Content-Type':'application/json', ...(key ? {'X-Editor-Key':key} : {})}, body:JSON.stringify(body)
});
export const listCourses = () => request<CourseSummary[]>('/api/courses');
export const start = (course_id: string) => request<Classroom>('/api/classrooms', post({course_id}));
export const restore = (id: string) => request<Classroom>('/api/classrooms/' + encodeURIComponent(id));
export const submit = (id: string, event: Attempt) => request<Classroom>('/api/classrooms/' + encodeURIComponent(id) + '/events', post(event));
export const loadTemplates = (key: string) => request<Template[]>('/api/studio/templates', {headers:{'X-Editor-Key':key}});
export const previewCourse = (key: string, course_id: string, expected_version: number, draft: Draft) =>
  request<Preview>('/api/studio/preview', post({course_id,expected_version,draft},key));
export const rehearseCourse = (key: string, preview_token: string, history: Attempt[]) =>
  request<Classroom>('/api/studio/rehearse', post({preview_token,history},key));
export const publishCourse = (key: string, preview_token: string) =>
  request<Course>('/api/studio/publish', post({preview_token},key));
