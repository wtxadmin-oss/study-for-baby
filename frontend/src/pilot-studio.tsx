import {useEffect, useState} from 'react';
import {
  ApiError, getAiDraftCapability, generateAiDraft, issueInvitation, listReleases, loadDraft, loadReports, pauseCourse, republishCourse, saveDraft,
  type ClassroomReport, type Draft, type Release, type Template,
} from './api';

const results: Record<string,string> = {
  audio_played:'音频播放结束', audio_unavailable:'听音跳过／无可用音频',
  listening_correct:'听音选图答对', listening_other:'听音选了另一张图',
  demo_viewed:'已完成示范', physical_correct:'镜头识别到目标（观察）',
  vision_uncertain:'镜头未看清', other_object:'镜头识别到其他物体',
  camera_unavailable:'摄像头未启用', timeout:'镜头未在规定时间识别到球',
  picture_correct:'图片选择答对', picture_other:'图片选择答错',
  transfer_correct:'换图辨认答对', transfer_other:'换图辨认答错',
};
function dateLabel(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? '时间未知' : date.toLocaleString();
}
function describe(error: unknown) {
  if (!(error instanceof ApiError)) return '操作未确认，请检查网络后重试。';
  if ([401,403].includes(error.status)) return '教研会话不可用，请退出后重新登录。';
  if (error.status === 409) return '草稿或正式版本已变化。请先重新读取再操作。';
  if (error.status === 502) return '模型没有返回可用的编课内容。当前草稿未改动。';
  if (error.status === 422) return '内容未通过校验，请检查草稿和当前版本。';
  return '操作未完成，请检查课程状态后重试。';
}

export function PilotTools({template,draft,newSlug,disabled,onRestoreDraft,onCourseChanged}: {
  template: Template; draft: Draft; newSlug: string|null; disabled: boolean;
  onRestoreDraft: (draft:Draft)=>void; onCourseChanged: ()=>Promise<void>;
}) {
  const [aiEnabled,setAiEnabled] = useState(false);
  const [objective,setObjective] = useState('');
  useEffect(()=>{
    let active = true;
    void getAiDraftCapability().then(status=>{if (active) setAiEnabled(status.enabled);}).catch(()=>{});
    return ()=>{active=false;};
  },[]);
  const [busy,setBusy] = useState(false);
  const [notice,setNotice] = useState('');
  const [link,setLink] = useState<{url:string; expiresAt:string;version:number}|null>(null);
  const [reports,setReports] = useState<ClassroomReport[]|null>(null);
  const [versions,setVersions] = useState<Release[]|null>(null);
  const [sourceVersion,setSourceVersion] = useState('');
  const [draftRevision,setDraftRevision] = useState<{course:string; revision:number}|null>(null);
  const draftCourse = newSlug ?? template.course_id;
  const baseVersion = newSlug === null ? template.version : 0;
  const unavailable = busy || disabled;
  const released = template.version > 0 && newSlug === null;
  async function run(task:()=>Promise<void>) {
    if (unavailable) return;
    setBusy(true);setNotice('');
    try { await task(); } catch (error) {setNotice(describe(error));}
    finally {setBusy(false);}
  }
  return <section className="studio-current" aria-label="云端试点管理">
    <h2>云端试点管理</h2>
    <p role="status">{notice}</p>
    <h3>教研草稿</h3>
    {aiEnabled && newSlug && draft.flow === 'picture' && <div className="studio-form">
      <label>AI 编课目标<textarea value={objective} maxLength={300} disabled={unavailable}
        onChange={event=>setObjective(event.target.value)} placeholder="例如：用圆形和方形练习辨认红色"/></label>
      <small>目前仅支持红色图卡。生成时只把这里填写的教学目标发给配置的模型，不要填写学员信息。生成结果不会保存或发布。</small>
      <button type="button" className="secondary" disabled={unavailable || !objective.trim()}
        onClick={()=>run(async()=>{
          if (!window.confirm('发送教学目标到已配置的模型，并用生成结果替换当前编辑中的草稿？')) return;
          const candidate = await generateAiDraft(newSlug,objective.trim());
          onRestoreDraft(candidate.draft);
          setNotice('AI 草稿已填入编辑器；请核对台词和选项，再预览确认。');
        })}>生成 AI 草稿</button>
    </div>}
    <div className="actions">
      <button className="secondary" disabled={unavailable || !draftCourse} onClick={()=>run(async()=>{
        const saved = await saveDraft(draftCourse,{draft,base_version:baseVersion,
          revision:draftRevision?.course===draftCourse ? draftRevision.revision : 0});
        setDraftRevision({course:draftCourse,revision:saved.revision});
        setNotice('云端草稿已保存，没有发布。刷新后可重新读取。');
      })}>保存云端草稿</button>
      <button className="secondary" disabled={unavailable || !draftCourse} onClick={()=>run(async()=>{
        // Restoring explicitly replaces the unsaved browser edits.
        if (!window.confirm('读取云端草稿会替换页面中当前的改动，继续？')) return;
        const saved = await loadDraft(draftCourse);
        if (!saved) {setDraftRevision(null);setNotice('没有已保存的云端草稿。');return;}
        setDraftRevision({course:draftCourse,revision:saved.revision});
        if (saved.base_version !== baseVersion &&
            !window.confirm('草稿基于旧版 V'+saved.base_version+'。仍要载入它，并以当前正式版本为基础重新演练吗？')) {
          setNotice('保留当前页面内容。再次保存会以当前版本为基础替换旧草稿。');return;
        }
        onRestoreDraft(saved.draft);
        setNotice('已恢复云端草稿。发布前请重新预览演练。');
      })}>读取云端草稿</button>
    </div>
    {released && <>
      <h3>手机课堂邀请</h3>
      <button disabled={unavailable || template.paused} onClick={()=>run(async()=>{
        setLink(null);
        const invite = await issueInvitation(template.course_id,template.version);
        const url = new URL(location.pathname,location.origin);
        url.hash = new URLSearchParams({invite:invite.token,course:template.course_id}).toString();
        setLink({url:url.href,expiresAt:invite.expires_at,version:invite.version});
        setNotice('课堂邀请已生成。请只发给本次试用的人。');
      })}>生成手机课堂邀请</button>
      {link && !template.paused && <div className="studio-form">
        <label>手机课堂链接<input readOnly value={link.url} onFocus={e=>e.target.select()}/></label>
        <small>固定正式版 V{link.version}，有效至 {dateLabel(link.expiresAt)}。链接只可开启一次；发布新版不会改变此链接的课程，暂停会撤销未使用的链接。</small>
        <button className="secondary" onClick={()=>run(async()=>{
          try {await navigator.clipboard.writeText(link.url);setNotice('已复制手机课堂链接。');}
          catch {setNotice('自动复制不可用，请在上方链接框中手动复制。');}
        })}>复制邀请链接</button>
      </div>}
      <h3>版本与开课状态</h3>
      <p>{template.paused ? '已暂停开课；发布新版本不会恢复开课，已有课堂不受影响。' : '目前可以发起新的受邀课堂。'}</p>
      <div className="actions">
        <button className="secondary" disabled={unavailable} onClick={()=>run(async()=>{
          setVersions((await listReleases(template.course_id)).versions);setSourceVersion('');
        })}>读取发布历史</button>
        <button className="secondary" disabled={unavailable} onClick={()=>run(async()=>{
          const action = template.paused ? '恢复' : '暂停';
          if (!window.confirm('确认'+action+'新开课堂？已有课堂保留其版本。未保存的页面改动将被丢弃。')) return;
          await pauseCourse(template.course_id,template.version,!template.paused);
          setLink(null);await onCourseChanged();setNotice('开课状态已更新。');
        })}>{template.paused ? '恢复开课' : '暂停开课'}</button>
      </div>
      {versions && <div className="studio-form">
        <label>历史版本<select value={sourceVersion} onChange={e=>setSourceVersion(e.target.value)} disabled={unavailable}>
          <option value="">请选择</option>
          {versions.filter(row=>row.version !== template.version).map(row=><option key={row.version} value={row.version}>
            V{row.version} · {dateLabel(row.published_at)}
          </option>)}
        </select></label>
        <button className="secondary" disabled={unavailable || !sourceVersion} onClick={()=>run(async()=>{
          if (!window.confirm('将 V'+sourceVersion+' 的内容发布为一个新版本？已有课堂及暂停状态不变，未保存的页面改动将被丢弃。')) return;
          await republishCourse(template.course_id,template.version,Number(sourceVersion));
          await onCourseChanged();
        })}>将历史版发布为新版本</button>
      </div>}
    </>}
    <h3>学员课堂回顾</h3>
    <p>显示真实课堂的最近记录，演练不会列在这里。</p>
    <button className="secondary" disabled={unavailable} onClick={()=>run(async()=>{
      setReports((await loadReports()).sessions);
    })}>刷新课堂记录</button>
    {reports && (reports.length ? <ol className="pilot-report-list">{reports.map(r=><li key={r.id}>
      <strong>{r.course_id} · V{r.course_version}</strong> · {r.stage === 'done' ? '已完成' : '进行中'}
      <br/><time dateTime={r.updated_at}>{dateLabel(r.updated_at)}</time>
      {(r.evidence?.length ?? 0) > 0 && <ul>{r.evidence.map((entry,index)=><li key={index}>{results[entry.result] ?? entry.result}</li>)}</ul>}
    </li>)}</ol> : <p>暂无真实课堂记录。</p>)}
  </section>;
}
