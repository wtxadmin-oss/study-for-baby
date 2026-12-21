export type Classroom = {
  session_id: string;
  course: {course_id: string; version: number; step_id: 'S04'; prompt: string; timeout_seconds: number};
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
async function request(path: string, init?: RequestInit): Promise<Classroom> {
  const response = await fetch('/api/classrooms' + path, init);
  if (!response.ok) throw new Error(String(response.status));
  return response.json();
}
export const start = () => request('', {method: 'POST'});
export const restore = (id: string) => request('/' + id);
export const submit = (id: string, event: Attempt) => request('/' + id + '/events', {
  method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(event)
});
