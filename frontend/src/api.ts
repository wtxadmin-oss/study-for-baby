export type Course = {course_id: string; version: number; step_id: 'S04'; prompt: string; timeout_seconds: number};
export type Classroom = {
  session_id: string;
  course: Course;
  phase: 'vision' | 'picture' | 'done';
  result: string | null;
};
export type Attempt = {
  event_id: string;
  step_id: 'S04';
  kind: 'vision' | 'picture' | 'camera_unavailable' | 'timeout';
  choice?: 'ball' | 'other';
  confidence?: number;
};
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {cache:'no-store', ...init});
  if (!response.ok) throw new Error(String(response.status));
  return response.json();
}
export const start = () => request<Classroom>('/api/classrooms', {method: 'POST'});
export const restore = (id: string) => request<Classroom>('/api/classrooms/' + id);
export const submit = (id: string, event: Attempt) => request<Classroom>('/api/classrooms/' + id + '/events', {
  method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(event)
});

export const loadCourse = (key: string) => request<Course>('/api/studio/course', {
  headers: {'X-Editor-Key': key},
});
export const publishCourse = (key: string, prompt: string, expectedVersion: number) =>
  request<Course>('/api/studio/course/publish', {
    method: 'POST',
    headers: {'X-Editor-Key': key, 'Content-Type': 'application/json'},
    body: JSON.stringify({prompt, expected_version: expectedVersion}),
  });
