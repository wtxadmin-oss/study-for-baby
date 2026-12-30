import './family-library.css';
import {useEffect,useRef,useState,type FormEvent} from 'react';
import {familyRequest,familyUpload} from './family-api';
import {LocalMediaAnalysis} from './family-media-analysis';
import {FamilyCourseAuthoring,type FamilyCourseProps,type UnitObjective} from './family-authoring';

type PublisherResource={role:'pupil_book'|'activity_book';label:string;unit:number;isbn:string;publisher_index_url:string;component_url:string;demo_url:string;access:'login_required';checked_on:string};
type Textbook={title:string;edition:string;level:string;source_url:string;summary:string;study_topics?:string[];source_kind:'publisher'|'web';publisher_resources?:PublisherResource[]};
type SavedTextbook=Textbook&{id:string;created_at:string;unit_objectives?:UnitObjective[]};
type UnitTextbook=Textbook&{requested_unit?:number;unit_reference_status?:'publisher_login_required'|'syllabus_only'|'unverified'};
type Candidate=UnitTextbook&{receipt:string};
type RequestedUnit={series:string|null;edition:string|null;level:string|null;unit:number|null};
type LocalCourse={course_id:string;version:number;title:string;status:'available'|'available_partial'|'source_unavailable'|'source_mismatch'};
type UnitRoom=Omit<LocalCourse,"status">&{status:LocalCourse["status"]|"resume_audio_missing"}&{session_id:string;phase:string;started_at:string};
type UnitDraft={id:string;status:'queued'|'running'|'succeeded'|'failed';attempt:number;title:string;source_status:LocalCourse['status']};
type LocalUnit={manifest_id:string;series:string;edition:string;level:string;unit:number;unit_title:string;coverage:string;
  availability:{pupil_book:string;activity_book:string};paired_available:boolean;courses:LocalCourse[];drafts:UnitDraft[]};

type Method='web'|'bibliography'|'catalog'|'unavailable'|'open-reader'|'local';
type Discovery={candidates:Candidate[];method:Method;requested?:RequestedUnit;local_units?:LocalUnit[]};
const methodText={
  local:'先核对本家庭的原书资料与已发布课堂，不再进行联网检索。下面的出版社书目仍只是参考。',
  web:'本次来源：实时联网检索及已核实的出版社目录。请点开来源核对版本。',
  bibliography:'本次来源：Open Library 实时书目检索；已整理的出版社链接优先展示。书目不是教材全文，请核对版本后保存。',
  'open-reader':'本次来源：开放授权原始绘本，可逐页共读，不是牛津教材的替代版本。',
  catalog:'本次来源：已整理的出版社教材目录；没有使用实时联网结果。',
  unavailable:'现在无法联网，也没有匹配的已整理目录。可换个书名，稍后再试。',
};
function publicUrl(url:string) {
  try {const safe=new URL(url);return safe.protocol==='https:'&&!safe.username&&!safe.password?safe:null;}
  catch {return null;}
}
function errorMessage(error:unknown) {
  const code=error instanceof Error?error.message:'';
  return ({
    '401':'家长登录已失效，请重新登录。','403':'当前家长不能操作这项资料。',
    '404':'资料不存在，可能已移除。','409':'固定原书、课程或搜索结果已变化，请重新搜索核验。',
    '413':'文件过大。','422':'请检查输入格式，或重新查找教材。','429':'操作太频繁，请稍后再试。',
    '503':'这项服务暂时不可用，请稍后再试。',
  } as Record<string,string>)[code]??'暂未完成，检查网络后可以重试。';
}
function TextbookInfo({book}:{book:UnitTextbook}) {
  const link=publicUrl(book.source_url);
  const unit=book.requested_unit;
  const unitStatus=book.unit_reference_status;
  const edition=book.edition==='original'?'原版':book.edition==='second'?'第二版':book.edition;
  const level=/^\d+$/.test(book.level)?'Level '+book.level:book.level;
  // Cambridge One entitlement is separate from BlinkLearning demo access.
  // Apply only to the exact verified second-edition Level 1 pair.
  const cambridgeOne=book.source_kind==='publisher'&&book.edition==='second'&&book.level==='1'&&
    book.source_url==='https://shop.cambridge.org/english/product/2700248230'&&
    book.publisher_resources?.some(resource=>resource.role==='pupil_book'&&resource.isbn==='9781009810029'&&resource.unit===1)&&
    book.publisher_resources?.some(resource=>resource.role==='activity_book'&&resource.isbn==='9781009810081'&&resource.unit===1);
  // Public PDF metadata is a separate affordance, not an authorized
  // full textbook source. Only show the exact verified Unit 1 resource.
  const publicPupilSample=cambridgeOne&&(unit===undefined||unit===1);
  return <div className="sfb-book-info">
    <h3>{book.title}</h3><p>{edition} · {level}</p>
    {unit!==undefined&&<p className="sfb-alert"><strong>请求 Unit {unit}：</strong>{unitStatus==='publisher_login_required'?'出版社列有该单元入口，仍需核对家庭授权和实际原页。':unitStatus==='syllabus_only'?'仅核实该单元教学目录；未取得原书。':'尚未核实该单元，以下仅为书目级参考。'}</p>}
    {book.summary&&<p className="sfb-book-summary">{book.summary}</p>}
    {book.study_topics?.length?<details className="sfb-book-topics"><summary>建议学习内容</summary><ul>
      {book.study_topics.map((topic,index)=><li key={index}>{topic}</li>)}
    </ul></details>:null}
    {!!book.publisher_resources?.length&&<div className="sfb-book-topics">
      <strong>官方 Unit 1 教材与配套练习</strong>
      {cambridgeOne&&<section className="sfb-publisher-access" aria-label="Cambridge One 教材授权">
        <a className="sfb-publisher-entry" href="https://www.cambridgeone.org/login" target="_blank" rel="noopener noreferrer">已有授权？在 Cambridge One 查看</a>
        <p>使用已有的学习者账号，在手机浏览器打开第二版 Level 1，并分别核对 Unit 1。</p>
        <dl>
          <div><dt>学生用书 eBook</dt><dd>家庭授权与原页未核实</dd></div>
          <div><dt>Practice Extra 官方在线练习</dt><dd>家庭授权与 Unit 1 未核实</dd></div>
          <div><dt>原练习册页面（Activity Book）</dt><dd>未取得原页</dd></div>
        </dl>
        <small>在线练习不等于纸质练习册原页。练习册 Digital Pack 提供在线练习和学习资料，不能据此认定已取得电子练习册。<a href="https://cambridgeonehelp.cambridge.org/hc/en-gb/articles/41606489238034-What-is-the-difference-between-the-Student-s-Book-code-and-the-Workbook-code" target="_blank" rel="noopener noreferrer">查看官方授权说明</a></small>
      </section>}
      {publicPupilSample&&<section className="sfb-publisher-access" aria-label="公开学生用书原页样章">
        <a className="sfb-publisher-entry" href="https://assets.cambridge.org/97810098/10029/excerpt/9781009810029_excerpt.pdf#page=3"
          target="_blank" rel="noopener noreferrer" referrerPolicy="no-referrer">直接看公开样章 · Unit 1 部分原页（印刷页 6–13）</a>
        <p>出版社公开的学生用书 PDF，无需登录。PDF 第 3–10 页为 Unit 1 部分原页；如手机未跳到第 3 页，请翻到印刷页 6。</p>
        <small>仅供外部阅读核对，不是完整单元，不包含已验证可播放的原音或对应练习册。打开不生成课堂、不记录学习结果。</small>
      </section>}
      <p><strong>官方样章 · 登录后核对</strong></p>
      <ul>{book.publisher_resources.map(resource=><li key={resource.role}>
        {publicUrl(resource.demo_url)&&<a href={resource.demo_url} target="_blank" rel="noopener noreferrer">{resource.label}</a>}
        <small>ISBN {resource.isbn} · 登录后确认可访问内容</small>
      </li>)}</ul>
      {cambridgeOne&&<p className="sfb-alert">出版社公开 PDF 并非同单元配套：学生用书仅含 Unit 1 部分样章；公开练习册样章为 Unit 5，不用于 Unit 1 原版课后练习。<a href="https://www.cambridge.es/en/catalogue/primary/courses/powerup2ed/components" target="_blank" rel="noopener noreferrer">查看官方组件页</a>。</p>}
      <small>两个样章入口来自出版社同一版次，未取得原书或习题正文。上述外部链接会另开标签页；已有未完成课堂时可返回继续，打开链接不计作已学习或完成。</small>
      {publicUrl(book.publisher_resources[0].publisher_index_url)&&<p><a href={book.publisher_resources[0].publisher_index_url} target="_blank" rel="noopener noreferrer">官方完整入口与说明</a></p>}
    </div>}
    {link&&<a href={link.href} target="_blank" rel="noopener noreferrer">
      {book.source_kind==='publisher'?'出版社目录':'来源页面'} · {link.hostname}
    </a>}
  </div>;
}
const unitSelectionKey='study-for-baby-selected-textbook-unit';
function rememberUnit(bookId:string,unit:number|null){
  try{if(unit==null)sessionStorage.removeItem(unitSelectionKey);
    else sessionStorage.setItem(unitSelectionKey,JSON.stringify({bookId,unit}));}catch{/* browser storage optional */}
}
function recalledUnit(books:SavedTextbook[]){
  try{
    const value=JSON.parse(sessionStorage.getItem(unitSelectionKey)||'null');
    if(value&&typeof value.bookId==='string'&&Number.isInteger(value.unit)&&value.unit>=1&&value.unit<=99
      &&books.some(book=>book.id===value.bookId))return {bookId:value.bookId,unit:value.unit as number,nonce:crypto.randomUUID()};
    sessionStorage.removeItem(unitSelectionKey);
  }catch{/* ignore unavailable/malformed storage */}
  return null;
}
function bookForUnit(book:SavedTextbook,unit:number):UnitTextbook{
  const publisher_resources=book.publisher_resources?.filter(resource=>resource.unit===unit)??[];
  const study_topics=book.unit_objectives?.filter(item=>item.unit_number===unit).map(item=>item.topic)??[];
  return {...book,publisher_resources,study_topics,requested_unit:unit,
    unit_reference_status:publisher_resources.length?'publisher_login_required':study_topics.length?'syllabus_only':'unverified'};
}
function TextbookShelf(props:FamilyCourseProps) {
  const [books,setBooks]=useState<SavedTextbook[]>([]);
  const [available,setAvailable]=useState<boolean|null>(null);
  const [loaded,setLoaded]=useState(false);
  const [query,setQuery]=useState('');
  const [found,setFound]=useState<Discovery|null>(null);
  const [lastQuery,setLastQuery]=useState('');
  const [working,setWorking]=useState(false);
  const [feedback,setFeedback]=useState('');
  const [bookSelection,setBookSelection]=useState<{bookId:string;unit:number|null;nonce:string}|null>(null);
  const [manifestSelection,setManifestSelection]=useState<{id:string;nonce:string}|null>(null);
  const [jobSelection,setJobSelection]=useState<{id:string;nonce:string}|null>(null);
  const selectionRevision=useRef(0);
  const [roomRefresh,setRoomRefresh]=useState(0);
  const [rooms,setRooms]=useState<{key:string;byManifest:Record<string,UnitRoom[]>;failed:boolean}|null>(null);
  const roomKey=JSON.stringify([props.learnerId,found?.local_units?.map(unit=>unit.manifest_id)??[],roomRefresh]);
  const roomReady=rooms?.key===roomKey&&!rooms.failed;
  useEffect(()=>{
    if(!props.learnerId||!found?.local_units?.length)return;
    let live=true;
    const path='family/learners/'+props.learnerId+'/unit-classrooms?manifest_id=';
    void Promise.all(found.local_units.map(async unit=>[unit.manifest_id,
      (await familyRequest<{rooms:UnitRoom[]}>(path+encodeURIComponent(unit.manifest_id))).rooms] as const))
      .then(entries=>{if(live)setRooms({key:roomKey,byManifest:Object.fromEntries(entries),failed:false});})
      .catch(()=>{if(live)setRooms({key:roomKey,byManifest:{},failed:true});});
    return()=>{live=false;};
  },[roomKey]);
  async function enterUnit(unit:LocalUnit,course:Pick<LocalCourse,"course_id"|"version">,room?:UnitRoom){
    try{
      if(room)await props.onResumeUnit(unit.manifest_id,room.course_id,room.version,room.session_id);
      else await props.onStartUnit(unit.manifest_id,course.course_id,course.version);
    }catch{
      // After a lost response or another device's start, reconcile by reading
      // the actual learner's rooms. Never replay the POST automatically.
      setRoomRefresh(n=>n+1);
      setFeedback('暂时无法确认课堂操作。正在重新核对当前孩子的课堂；如已有记录，请继续原课堂，不必重新开始。');
    }
  }
  async function published(){
    await props.onPublished();
    if(found?.method==='local'&&lastQuery){
      const fresh=await familyRequest<Discovery>('family/library/discover','POST',{query:lastQuery});
      setFound(current=>current===found?fresh:current);
      setRoomRefresh(n=>n+1);
    }
  }
  useEffect(()=>{
    let active=true;const revision=selectionRevision.current;
    void familyRequest<{textbooks:SavedTextbook[];search_available:boolean}>('family/library').then(value=>{
      if(active){setBooks(value.textbooks);setAvailable(value.search_available);if(selectionRevision.current===revision)setBookSelection(recalledUnit(value.textbooks));}
    }).catch(error=>{if(active)setFeedback(errorMessage(error));}).finally(()=>{if(active)setLoaded(true);});
    return()=>{active=false;};
  },[]);
  async function act(fn:()=>Promise<void>){
    if(working)return;
    setWorking(true);setFeedback('');
    try{await fn();}catch(error){setFeedback(errorMessage(error));}
    finally{setWorking(false);}
  }
  function discover(event:FormEvent<HTMLFormElement>){
    event.preventDefault();
    if(!query.trim())return;
    const requested=query.trim();
    void act(async()=>{
      setFound(null);setLastQuery(requested);setRoomRefresh(n=>n+1);
      setFound(await familyRequest<Discovery>('family/library/discover','POST',{query:requested}));
    });
  }
  function chooseBook(book:SavedTextbook,unit:number|null){
    selectionRevision.current++;
    setManifestSelection(null);setJobSelection(null);rememberUnit(book.id,unit);setBookSelection({bookId:book.id,unit,nonce:crypto.randomUUID()});
  }
  function save(book:Candidate){
    const revision=++selectionRevision.current;
    void act(async()=>{
      const next=await familyRequest<SavedTextbook>('family/library/textbooks','POST',{receipt:book.receipt});
      setBooks(previous=>[next,...previous.filter(item=>item.id!==next.id)]);
      // Saving a catalog record should not replace a newer manual authoring choice.
      if(selectionRevision.current===revision)chooseBook(next,book.requested_unit??null);
      setFeedback('已保存到当前家长的教材架。');
    });
  }
  function prepareManifest(id:string){
    selectionRevision.current++;
    setBookSelection(null);setJobSelection(null);rememberUnit('',null);setManifestSelection({id,nonce:crypto.randomUUID()});
  }
  function manualSelection(){
    selectionRevision.current++;rememberUnit('',null);
  }
  function openReader(){
    setQuery('I like to read!');
    void act(async()=>{
      setFound(null);setLastQuery('I like to read!');
      setFound(await familyRequest<Discovery>('family/library/discover','POST',{query:'I like to read!'}));
    });
  }
  function remove(book:SavedTextbook){
    if(!window.confirm('从家庭教材架移除「'+book.title+'」？这不会删除原教材。'))return;
    void act(async()=>{
      await familyRequest('family/library/textbooks/'+encodeURIComponent(book.id),'DELETE');
      setBooks(previous=>previous.filter(item=>item.id!==book.id));
      if(bookSelection?.bookId===book.id){rememberUnit('',null);setBookSelection(null);}
      setFeedback('已从家庭教材架移除。');
    });
  }
  return <section className="sfb-panel sfb-library-hero" aria-labelledby="family-library-title">
    <div className="sfb-library-intro"><span className="sfb-kicker">家庭学习</span><h2 id="family-library-title">为孩子找教材</h2>
      <p>告诉我想学哪本书、哪个级别和单元。先找本家庭已有原书，其他书目需要确认来源。</p></div>
    <form className="sfb-discover-form" onSubmit={discover}>
      <label>想找什么教材？
        <input type="search" value={query} onChange={event=>setQuery(event.target.value)}
          maxLength={80} placeholder="如：Power Up 第二版 Level 1 Unit 2" autoComplete="off" required/>
      </label>
      <button disabled={working||!query.trim()}>{working&&!found?'查找中…':'找教材'}</button>
    </form>
    <button type="button" className="secondary" disabled={working} onClick={openReader}>试读开放授权原书</button>
    {available===false&&<small>当前未配置实时联网，会尝试查找已整理的教材目录。</small>}
    {available===true&&<small>书名或级别可能发送给联网搜索服务，请勿输入家庭隐私。</small>}
    {feedback&&<p className="sfb-alert" role="status">{feedback}</p>}
    {found&&<section className="sfb-discover-results" aria-label="教材搜索结果">
      <h3>搜索结果</h3><p role="status" className="sfb-search-method">{methodText[found.method]}</p>
      {found.requested?.unit!=null&&<section className="sfb-unit-intent" aria-label="本次教材请求">
        <strong>{found.requested.series??'所请求教材'} · {found.requested.edition==='second'?'第二版':found.requested.edition==='original'?'初版':'版次未指定'} · {found.requested.level?'Level '+found.requested.level:'级别未指定'} · Unit {found.requested.unit}</strong>
        {(!found.requested.edition||!found.requested.level)&&<p>可进一步指定版次和级别；不会自动选不同版本。</p>}
        {!!found.local_units?.length?<p>以下是本家庭的匹配来源，请选择实际使用的版本或课堂；不会自动发布或开始。</p>:
          <p>未找到已核对的本家庭匹配单元。仅有书目或官方入口不等于已取得原页和配套练习。</p>}
      </section>}
      {found.method==='local'&&available===true&&<button type="button" className="secondary" disabled={working||!lastQuery||query.trim()!==lastQuery} onClick={()=>void act(async()=>{setFound(await familyRequest<Discovery>('family/library/discover','POST',{query:lastQuery,include_web:true}));})}>另外联网查教材参考</button>}
      {!!found.local_units?.length&&<section aria-label="本家庭匹配单元" className="sfb-unit-intent">
        <h4>本家庭匹配单元（家长已核对来源）</h4>
        {!!props.learners.length&&<label>学习档案<select aria-label="搜索结果学习档案" value={props.learnerId} disabled={working} onChange={e=>{setRoomRefresh(n=>n+1);props.onLearner(e.target.value);}}>
          {props.learners.map(l=><option key={l.id} value={l.id}>{l.label}</option>)}</select></label>}
        {props.learnerId&&!roomReady&&<p role="status">{rooms?.key===roomKey&&rooms.failed?'无法核对已有课堂。请重试后再开始。':'正在核对当前孩子的已有课堂…'}
          {rooms?.key===roomKey&&rooms.failed&&<button type="button" className="secondary" onClick={()=>setRoomRefresh(n=>n+1)}>重新核对课堂</button>}</p>}
        {found.local_units.map(unit=><article key={unit.manifest_id} className="sfb-book">
          <div className="sfb-book-info"><h3>{unit.series} · {unit.edition==='second'?'第二版':unit.edition==='original'?'初版':unit.edition} · Level {unit.level} · Unit {unit.unit}</h3>
            <p>{unit.unit_title} · {unit.coverage==='guardian_reviewed_full'?'家长核对的完整原页范围':'部分范围或配套缺失'}</p>
            <p>学生用书 {unit.availability.pupil_book==='available'?'固定原页可用':'原页不可用'} · 配套练习册 {unit.availability.activity_book==='available'?'固定原页可用':unit.availability.activity_book==='not_provided'?'未提供':'原页不可用'}</p>
            {roomReady&&!!rooms?.byManifest[unit.manifest_id]?.length&&<section aria-label="当前孩子未完成的单元课堂" className="sfb-form">
              <h4>继续孩子的已有课堂</h4>
              {rooms.byManifest[unit.manifest_id].map(room=><div className="sfb-result" key={room.session_id}>
                <strong>{room.title} · V{room.version}</strong><p>开始于 {new Date(room.started_at).toLocaleString()} · 保留原进度</p>
                {room.status==='resume_audio_missing'?<><p>两个固定原件仍可用，某段原音文件缺失；仅可继续这次已有课堂。到该页时可以跳过原音（未验证）。</p><button type="button" disabled={working} onClick={()=>void act(()=>enterUnit(unit,room,room))}>继续这一版课堂（原音缺失）</button></>:['available','available_partial'].includes(room.status)?<button type="button" disabled={working} onClick={()=>void act(()=>enterUnit(unit,room,room))}>继续这一版课堂</button>:<p>固定来源不可用，请先恢复原件。</p>}
              </div>)}
            </section>}
            {!!unit.drafts?.length&&<section aria-label="本单元已有备课" className="sfb-form">
              <h4>已有备课</h4>
              {unit.drafts.map(job=><div className="sfb-result" key={job.id}>
                <strong>{job.title}</strong><p>{job.status==='succeeded'?'等待家长确认':job.status==='failed'?'生成未完成':job.status==='running'?'正在准备课程':'正在排队'}</p>
                {!['available','available_partial'].includes(job.source_status)&&<small>固定来源需重新核对。</small>}
                <button type="button" className="secondary" disabled={working} onClick={()=>setJobSelection({id:job.id,nonce:crypto.randomUUID()})}>查看这份已有备课</button>
              </div>)}
            </section>}
            {unit.courses.length>0&&<div className="sfb-form">
              {unit.courses.map(course=><div className="sfb-result" key={course.course_id}>
                <strong>{course.title} · V{course.version}</strong>
                <p>{course.status==='available'?'已发布家庭课堂 · 原页及已选原题（不代表整本练习册完成）':course.status==='available_partial'?'已发布部分课堂/原音缺失 · 对应未验证':'固定来源不可用或不匹配，请恢复原件'}</p>
                {['available','available_partial'].includes(course.status)&&(props.learners.length?
                  (roomReady&&rooms?.byManifest[unit.manifest_id]?.some(room=>room.course_id===course.course_id&&room.version===course.version)?
                    <small>已有未完成课堂，请从上方继续。</small>:
                    <button type="button" disabled={working||!props.learnerId||!roomReady} onClick={()=>void act(()=>enterUnit(unit,course))}>开始这一版课堂</button>):
                  <button type="button" onClick={props.onCreateLearner}>创建学习档案</button>)}
              </div>)}
            </div>}
          </div>
          <button type="button" className="secondary" disabled={working||!unit.paired_available} onClick={()=>prepareManifest(unit.manifest_id)}>用这份原书准备课堂</button>
        </article>)}
        <small>这里只展示近期匹配的来源及每份来源最近五个发布课堂；其他历史课堂仍在学习记录中。</small>
      </section>}
      {!found.candidates.length&&found.method!=='unavailable'&&!found.local_units?.length&&<p>没有匹配结果。试试完整的英文书名、版本或级别。</p>}
      <div className="sfb-book-list">{found.candidates.map((book,index)=>{
        const saved=books.find(item=>item.source_url===book.source_url&&item.title===book.title&&item.level===book.level);
        return <article className="sfb-book" key={book.source_url+':'+index}>
          <TextbookInfo book={book}/>
          <button className="secondary" disabled={working} onClick={()=>saved?chooseBook(saved,book.requested_unit??null):save(book)}>{saved?'选择此书目准备课程':'加入我的教材架'}</button>
        </article>;
      })}</div>
    </section>}
    <section className="sfb-shelf" aria-label="家庭教材架"><h3>我的教材架 <span>{books.length}</span></h3>
      <p>这里保存书目信息和原始来源链接；书目不等于本次所选单元，也不代表已获得教材授权。</p>
      {!loaded&&<p role="status">正在读取你的教材架…</p>}
      {loaded&&!books.length&&<p className="sfb-library-empty">没有收藏的教材。可从搜索结果里选一本加入。</p>}
      <div className="sfb-book-list">{books.map(book=>{
        const current=found?.candidates.find(c=>c.source_url===book.source_url&&c.requested_unit!==undefined);
        return <article className="sfb-book" key={book.id}>
          <TextbookInfo book={current??(bookSelection?.bookId===book.id&&bookSelection.unit!=null?bookForUnit(book,bookSelection.unit):book)}/>
          <button className="secondary sfb-library-remove" disabled={working} onClick={()=>remove(book)}>移除教材</button>
        </article>;
      })}</div>
    </section>
    <FamilyCourseAuthoring books={books} bookSelection={bookSelection} manifestSelection={manifestSelection} jobSelection={jobSelection} onManualSelection={manualSelection} {...props} onPublished={published}/>
  </section>;
}

export {TextbookShelf};

type Media={id:string;name:string;mime:string;size:number;created_at:string};
const mediaRoot='family/library/media';
const mediaExtensions=/\.(?:mp4|webm|wav|mp3|jpe?g|png|webp)$/i;
const maxMediaBytes=30*1024*1024;
const maxImageBytes=5*1024*1024;
function mediaSize(bytes:number) {
  return bytes<1024*1024?Math.max(1,Math.ceil(bytes/1024))+' KB':(bytes/(1024*1024)).toFixed(1)+' MB';
}
function mediaName(mime:string) {
  return mime.startsWith('video/')?'视频':mime.startsWith('audio/')?'音频':'图片';
}
export function FamilyMedia() {
  const fileInput=useRef<HTMLInputElement>(null);
  const [items,setItems]=useState<Media[]|null>(null);
  const [file,setFile]=useState<File|null>(null);
  const [working,setWorking]=useState(false);
  const [feedback,setFeedback]=useState('');
  const [previewId,setPreviewId]=useState('');
  const selected=items?.find(item=>item.id===previewId);
  useEffect(()=>{
    let active=true;
    void familyRequest<{items:Media[]}>(mediaRoot).then(value=>{
      if(active)setItems(value.items);
    }).catch(error=>{if(active)setFeedback(errorMessage(error));});
    return()=>{active=false;};
  },[]);
  async function act(fn:()=>Promise<void>){
    if(working)return;
    setWorking(true);setFeedback('');
    try{await fn();}catch(error){setFeedback(errorMessage(error));}
    finally{setWorking(false);}
  }
  async function refresh() {
    setItems((await familyRequest<{items:Media[]}>(mediaRoot)).items);
  }
  function upload(event:FormEvent<HTMLFormElement>){
    event.preventDefault();
    if(!file)return;
    const image=/\.(?:jpe?g|png|webp)$/i.test(file.name);
    if(!mediaExtensions.test(file.name)||!file.size||file.size>(image?maxImageBytes:maxMediaBytes)){
      setFeedback('请选择支持的格式，图片最多 5 MB，视频和音频最多 30 MB。');return;
    }
    void act(async()=>{
      await familyUpload(mediaRoot,file);
      setFile(null);
      if(fileInput.current)fileInput.current.value='';
      await refresh();setFeedback('已上传到当前家庭的私有资料。');
    });
  }
  function remove(item:Media){
    if(!window.confirm('永久删除「'+item.name+'」？'))return;
    if(previewId===item.id)setPreviewId('');
    void act(async()=>{
      try{await familyRequest(mediaRoot+'/'+encodeURIComponent(item.id),'DELETE');}
      catch(error){
        if(error instanceof Error&&error.message==='409'){
          setFeedback('文件可能仍在播放。请关闭其他预览或浏览器标签，再试一次。');return;
        }
        throw error;
      }
      setItems(previous=>previous?.filter(value=>value.id!==item.id)??[]);
      setFeedback('资料已删除。');
    });
  }
  const content=selected?'/api/'+mediaRoot+'/'+encodeURIComponent(selected.id)+'/content':'';
  return <section className="sfb-panel sfb-family-media" aria-label="家庭视频与媒体">
    <div className="sfb-section-head"><h2>家庭视频与媒体</h2><small>{items===null?'私有资料':items.length+' 个文件'}</small></div>
    <p>仅在当前家庭中保存与播放；文件不会发送给 AI，也不会进入公开课堂。</p>
    <form className="sfb-discover-form" onSubmit={upload}>
      <label>选择视频、音频或图片<input ref={fileInput} type="file" disabled={working}
        accept=".mp4,.webm,.wav,.mp3,.jpg,.jpeg,.png,.webp" onChange={event=>{
          setFile(event.target.files?.[0]??null);setFeedback('');
        }}/></label>
      <button disabled={working||!file}>上传私有媒体</button>
      <small>MP4、WebM、WAV、MP3、JPEG、PNG、WebP · 视频或音频最多 30 MB，图片最多 5 MB。</small>
    </form>
    {feedback&&<p role="status" className="sfb-alert">{feedback}</p>}
    {selected&&<section className="sfb-media-player" aria-label={'预览：'+selected.name}>
      <div className="sfb-section-head"><h3>{selected.name}</h3>
        <button className="secondary" onClick={()=>setPreviewId('')}>关闭预览</button></div>
      {selected.mime.startsWith('video/')?<video key={selected.id} src={content} controls preload="metadata" playsInline aria-label={selected.name}/>:
        selected.mime.startsWith('audio/')?<audio key={selected.id} src={content} controls preload="metadata" aria-label={selected.name}/>:
          <img key={selected.id} src={content} alt={selected.name}/>}
      {!selected.mime.startsWith('image/')&&<LocalMediaAnalysis key={selected.id} id={selected.id}/>}
    </section>}
    {items===null?<button className="secondary" disabled={working} onClick={()=>void act(refresh)}>读取媒体列表</button>:
      !items.length?<p className="sfb-library-empty">这里还没有媒体文件。</p>:
        <div className="sfb-book-list">{items.map(item=><article className="sfb-book" key={item.id}>
          <div className="sfb-book-info"><h3>{item.name}</h3><p>{mediaName(item.mime)} · {mediaSize(item.size)}</p></div>
          <div className="sfb-media-actions">
            <button className="secondary" onClick={()=>setPreviewId(item.id)}>{item.mime.startsWith('image/')?'查看图片':'播放媒体'}</button>
            <button className="secondary sfb-library-remove" disabled={working} onClick={()=>remove(item)}>删除媒体</button>
          </div>
        </article>)}</div>}
  </section>;
}
