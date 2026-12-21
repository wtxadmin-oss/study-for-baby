import {useState, type FormEvent} from 'react';
import {loadCourse, publishCourse, type Course} from './api';

type Preview = {prompt: string; version: number};

function describeError(error: unknown): string {
  const code = error instanceof Error ? error.message : '';
  if (code === '401' || code === '403') return '教研密钥未通过验证。请重新输入。';
  if (code === '422') return '台词未通过校验，请检查长度后重试。';
  if (code === '503') return '教研服务暂未就绪，请先检查本地后端配置。';
  return '连接失败。请重新读取当前正式版，确认状态后再操作。';
}

export function Studio() {
  const [key, setKey] = useState('');
  const [course, setCourse] = useState<Course|null>(null);
  const [draft, setDraft] = useState('');
  const [preview, setPreview] = useState<Preview|null>(null);
  const [busy, setBusy] = useState(false);
  const [stale, setStale] = useState(false);
  const [status, setStatus] = useState('');
  const prompt = draft.trim();

  async function handleLoad(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!key.trim() || busy) return;
    setBusy(true);setPreview(null);setStatus('');
    try {
      const next = await loadCourse(key.trim());
      const preserveDraft = stale && Boolean(course);
      setCourse(next);
      if (!preserveDraft) setDraft(next.prompt);
      setStale(false);
      setStatus(preserveDraft ? '已读取最新正式版，保留你的台词草稿，请重新预览。' : '正式版已加载。');
    } catch (error) {
      setStatus(describeError(error));
    } finally {setBusy(false);}
  }

  async function confirmPublish() {
    if (!preview || busy || stale || !key.trim()) return;
    setBusy(true);setStatus('');
    try {
      const next = await publishCourse(key.trim(), preview.prompt, preview.version);
      setCourse(next);setDraft(next.prompt);setPreview(null);
      setStatus(`已发布 V${next.version}，只影响新开的课堂。`);
    } catch (error) {
      setPreview(null);
      // If the request reached the server but the response was lost, reload before another publish.
      setStale(true);
      setStatus(error instanceof Error && error.message === '409'
        ? '正式版本已变化，本次没有覆盖。请读取最新正式版，然后重新预览。'
        : describeError(error));
    } finally {setBusy(false);}
  }

  return <main>
    <header><span>STUDY FOR BABY · S04</span><a href="?">返回课堂</a></header>
    <section className="card studio">
      <h1>教研工作台</h1>
      <p>更新 S04 的英语提示。已经开始的课堂会继续使用原来的课程版本。</p>
      <form className="studio-form" onSubmit={handleLoad}>
        <label htmlFor="studio-key">教研密钥</label>
        <input id="studio-key" value={key} type="password" autoComplete="off" spellCheck={false}
          disabled={busy} onChange={e=>{
            setKey(e.target.value);setCourse(null);setDraft('');setPreview(null);setStale(false);setStatus('');
          }}/>
        <button type="submit" disabled={!key.trim() || busy}>
          {course ? '重新读取正式版' : '读取正式版'}
        </button>
      </form>
      <p className="status" role="status">{status}</p>
      {course && <>
        <div className="studio-current">
          <strong>当前正式版 · V{course.version}</strong>
          <p lang="en">{course.prompt}</p>
        </div>
        <div className="studio-form">
          <label htmlFor="studio-prompt">英语台词草稿</label>
          <textarea id="studio-prompt" value={draft} maxLength={160} rows={3} lang="en"
            disabled={busy} onChange={e=>{setDraft(e.target.value);setPreview(null);}}/>
          <button type="button" className="secondary"
            disabled={busy || stale || !prompt || prompt === course.prompt}
            onClick={()=>{setPreview({prompt,version:course.version});setStatus('');}}>
            预览草稿
          </button>
        </div>
        {preview && <section className="studio-current" aria-label="待发布预览">
          <strong>待发布预览</strong>
          <p className="prompt" lang="en">{preview.prompt}</p>
          <p>确认后发布为新版本。此预览不会修改任何课堂。</p>
          <div className="actions">
            <button type="button" disabled={busy} onClick={confirmPublish}>确认发布</button>
            <button type="button" disabled={busy} className="secondary" onClick={()=>setPreview(null)}>取消</button>
          </div>
        </section>}
      </>}
    </section>
  </main>;
}
