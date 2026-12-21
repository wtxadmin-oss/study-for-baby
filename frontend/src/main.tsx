import {useEffect, useRef, useState} from 'react';
import {createRoot} from 'react-dom/client';
import type {ObjectDetector} from '@mediapipe/tasks-vision';
import {restore, start, submit, type Classroom, type Attempt} from './api';
import {Studio} from './studio';
import {DemoBall, PlaygroundBall, ToyTruck} from './toys';
import './style.css';

const demoPrompt = 'This is a ball.';
const transferPrompt = 'Which one is a ball?';

const sessionKey = 'study-for-baby-s04';
const modelURL = import.meta.env.VITE_DETECTOR_MODEL_URL ??
  'https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite0/float32/1/efficientdet_lite0.tflite';
const wasmURL = import.meta.env.VITE_VISION_WASM_URL ??
  'https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.22-rc.20250304/wasm';
const captions: Record<string,string> = {
  physical_correct:'Yes! A ball! 本次是实物识别。',
  picture_correct:'Yes! A ball! 本次是图片指认。',
  picture_other:'This is the ball. 我们下次再试。',
  other_object:'That looks like something else. 试试看图片。',
  vision_uncertain:'镜头没看清，我们改用图片。',
  camera_unavailable:'摄像头未启用，我们用图片继续。',
  timeout:'本次未识别到球，我们用图片继续。',
  transfer_correct:'Yes! A ball! 你找到了另一种球。',
  transfer_other:'This is a ball. 红色圆圆的是球。',
};

function Takeaways({room}: {room: Classroom}) {
  const outcome = (stage: 'vision' | 'picture' | 'transfer') =>
    room.evidence?.find(entry => entry.stage === stage)?.result;
  const vision = outcome('vision');
  const picture = outcome('picture');
  const transfer = outcome('transfer');
  const physicalText: Record<string, string> = {
    physical_correct: '镜头识别到了球。',
    camera_unavailable: '没有使用可用的摄像头，未验证实物。',
    vision_uncertain: '镜头没看清，未验证实物。',
    timeout: '时间内未识别到球，不能判断有没有拿对。',
    other_object: '镜头识别到了其他物体，没有验证到球。',
  };
  return <section className="studio-current" aria-label="课堂回顾">
    <strong>课堂回顾</strong>
    <dl className="takeaways">
      <dt>实物找球</dt><dd>{(vision && physicalText[vision]) || '未验证实物。'}</dd>
      <dt>图片补做</dt><dd>{picture === 'picture_correct' ? '选对了图片里的足球。' :
        picture === 'picture_other' ? '选了另一张图片。' : vision === 'physical_correct'
        ? '不需要补做。' : '没有记录。'}</dd>
      <dt>换图再认</dt><dd>{transfer === 'transfer_correct' ? '认出了另一种球。' :
        transfer === 'transfer_other' ? '选了另一件玩具。' : '没有记录。'}</dd>
    </dl>
  </section>;
}

function App() {
  const [room, setRoom] = useState<Classroom|null>(null);
  const [status, setStatus] = useState('');
  const [busy, setBusy] = useState(false);
  const [camera, setCamera] = useState(false);
  const [restoring, setRestoring] = useState(true);
  const video = useRef<HTMLVideoElement>(null);
  const stream = useRef<MediaStream|null>(null);
  const detector = useRef<ObjectDetector|null>(null);
  const timer = useRef<ReturnType<typeof setTimeout>|null>(null);
  const generation = useRef(0);
  const cameraRequested = useRef(false);
  const sending = useRef(false);
  const pending = useRef<Attempt|null>(null);
  const stopCamera = () => {
    generation.current++;
    cameraRequested.current = false;
    if (timer.current !== null) clearTimeout(timer.current);
    timer.current = null;
    stream.current?.getTracks().forEach(track => track.stop());
    stream.current = null;
    if (video.current) video.current.srcObject = null;
    const previousDetector = detector.current; detector.current = null;
    try {previousDetector?.close();} catch { /* Video and tracks are already released. */ }
  };
  useEffect(() => {
    let alive = true;
    const id = sessionStorage.getItem(sessionKey);
    if (!id) setRestoring(false);
    else restore(id).then(r => {if (alive) setRoom(r);}).catch(() => {
      if (alive) setStatus('没有恢复课堂；可以重试连接或开始新课堂。');
    }).finally(() => {if (alive) setRestoring(false);});
    const pause = () => {
      if (!stream.current && !cameraRequested.current) return;
      stopCamera();
      setCamera(false);
      setStatus('摄像头已暂停，点按钮可重新开始。');
    };
    const pauseWhenHidden = () => {if (document.hidden) pause();};
    document.addEventListener('visibilitychange', pauseWhenHidden);
    window.addEventListener('pagehide', pause);
    return () => {
      alive = false;
      document.removeEventListener('visibilitychange', pauseWhenHidden);
      window.removeEventListener('pagehide', pause);
      stopCamera();
    };
  }, []);

  async function begin() {
    stopCamera(); setCamera(false); pending.current = null; setBusy(true); setStatus('');
    try {
      const next = await start();
      sessionStorage.setItem(sessionKey,next.session_id);
      setRoom(next);
    } catch {setStatus('无法连接教学服务，请重试。');}
    finally {setBusy(false);}
  }

  async function record(kind: Attempt['kind'], choice?: Attempt['choice'], confidence?: number) {
    if (!room || sending.current) return;
    sending.current = true;
    stopCamera(); setCamera(false); setBusy(true); setStatus('');
    const attempt = pending.current ?? {event_id:crypto.randomUUID(),step_id:'S04',kind,choice,confidence};
    pending.current = attempt;
    try {
      setRoom(await submit(room.session_id, attempt));
      pending.current = null;
    } catch (err) {
      if (err instanceof Error && err.message === '409') {
        try { setRoom(await restore(room.session_id)); pending.current = null; } catch { /* keep retry */ }
      }
      setStatus(pending.current ? '记录暂未确认。恢复网络后重试，不会重复计分。' : '课堂已同步到最新步骤。');
    } finally {sending.current = false; setBusy(false);}
  }

  const full = room?.course.flow === 'full';
  const displayedPrompt = room?.phase === 'demo' ? demoPrompt
    : room?.phase === 'transfer' ? transferPrompt : room?.course.prompt;

  function speak() {
    const voice = window.speechSynthesis?.getVoices().find(v=>v.localService && v.lang.startsWith('en'));
    if (!voice || !displayedPrompt) {setStatus('本机暂未提供英语语音，仍可看屏幕上的英语提示。'); return;}
    const line = new SpeechSynthesisUtterance(displayedPrompt);
    line.voice = voice; line.rate = .82;
    window.speechSynthesis.cancel(); window.speechSynthesis.speak(line);
  }

  async function enableCamera() {
    if (!room || cameraRequested.current || pending.current) return;
    cameraRequested.current = true;
    const token = ++generation.current;
    setCamera(true); setStatus('正在请求摄像头和加载本地识别模型…');
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
      await record('camera_unavailable'); return;
    }
    try {
      const selected = await navigator.mediaDevices.getUserMedia({
        audio:false,
        video:{facingMode:{ideal:'environment'},width:{ideal:640},height:{ideal:480}},
      });
      if (token !== generation.current) {selected.getTracks().forEach(t=>t.stop()); return;}
      stream.current = selected;
      const v = video.current;
      if (!v) throw new Error('No video element');
      v.srcObject = selected;
      await v.play();
      if (token !== generation.current) return;
      const sdk = await import('@mediapipe/tasks-vision');
      if (token !== generation.current) return;
      const files = await sdk.FilesetResolver.forVisionTasks(wasmURL);
      if (token !== generation.current) return;
      const model = await sdk.ObjectDetector.createFromOptions(files, {
        baseOptions:{modelAssetPath:modelURL,delegate:'CPU'}, runningMode:'VIDEO',
        maxResults:4,scoreThreshold:.4
      });
      if (token !== generation.current) {model.close(); return;}
      detector.current = model;
      setStatus('把球举到镜头前。也可以随时切到图片。');
      const deadline = performance.now() + 1000 * room.course.timeout_seconds;
      let streak = 0, lastFrame = -1;
      const sample = () => {
        if (token !== generation.current) return;
        if (performance.now() >= deadline) {void record('timeout'); return;}
        try {
          if (v.readyState >= 2 && v.currentTime !== lastFrame) {
            lastFrame = v.currentTime;
            const scores = model.detectForVideo(v, performance.now()).detections.flatMap(x=>x.categories)
              .filter(c=>c.categoryName === 'sports ball').map(c=>c.score);
            const best = Math.max(0,...scores);
            streak = best >= .65 ? streak + 1 : 0;
            if (streak >= 3) {void record('vision','ball',best);return;}
          }
          timer.current = setTimeout(sample,180);
        } catch {void record('camera_unavailable');}
      };
      sample();
    } catch {if (token === generation.current) void record('camera_unavailable');}
  }

  return <main>
    <header><span>STUDY FOR BABY</span><a href="?mode=studio">教研工作台</a></header>
    <section className="card">
      <h1>My Toys</h1>
      {!room ? <>
        <p>听一听，找一找。准备好你的小球了吗？</p>
        <button onClick={begin} disabled={busy || restoring}>{restoring?'正在恢复…':'开始课堂'}</button>
      </> : <>
        {room.phase === 'demo' && <DemoBall />}
        {(room.phase !== 'done' || !full) && <>
          <p className="prompt" lang="en">{displayedPrompt}</p>
          <button className="secondary" onClick={speak}>播放英语</button>
        </>}
        {room.result && captions[room.result] && <p role="status">{captions[room.result]}</p>}
        {room.phase === 'demo' && !pending.current && <div className="actions">
          <button disabled={busy} onClick={()=>record('continue')}>我看好了，去找球</button>
        </div>}
        <video ref={video} className={camera?'camera':'hidden'} muted autoPlay playsInline />
        {room.phase === 'vision' && !pending.current && <div className="actions">
          <button onClick={enableCamera} disabled={busy || camera}>打开摄像头</button>
          {camera && <button className="secondary" onClick={()=>{stopCamera();setCamera(false);setStatus('摄像头已停止。');}}>停止摄像头</button>}
          <button className="secondary" disabled={busy} onClick={()=>record('camera_unavailable')}>用图片继续</button>
        </div>}
        {room.phase === 'picture' && !pending.current && <div className="actions">
          <button className="choice" aria-label="选择球" disabled={busy} onClick={()=>record('picture','ball')}>⚽</button>
          <button className="choice" aria-label="选择汽车" disabled={busy} onClick={()=>record('picture','other')}>🚗</button>
        </div>}
        {room.phase === 'transfer' && !pending.current && <div className="actions">
          <button className="choice toy-choice" aria-label="选择蓝色玩具卡车" disabled={busy}
            onClick={()=>record('transfer','other')}><ToyTruck /></button>
          <button className="choice toy-choice" aria-label="选择红色游戏球" disabled={busy}
            onClick={()=>record('transfer','ball')}><PlaygroundBall /></button>
        </div>}
        {room.phase === 'done' && full && <Takeaways room={room} />}
        {pending.current && <button disabled={busy} onClick={()=>record(pending.current!.kind)}>重试发送结果</button>}
        {room.phase === 'done' && <button className="secondary" onClick={begin} disabled={busy}>再玩一次</button>}
        <footer>课程 V{room.course.version} · 不上传摄像头画面或录音</footer>
      </>}
      {status && <p aria-live="polite" className="status">{status}</p>}
    </section>
  </main>;
}

const studioMode = new URLSearchParams(window.location.search).get('mode') === 'studio';
createRoot(document.getElementById('root')!).render(studioMode ? <Studio/> : <App/>);
