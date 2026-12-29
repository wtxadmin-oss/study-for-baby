import './family-library.css';
import {useEffect,useRef,useState,type FormEvent} from 'react';
import {familyRequest,familyUpload} from './family-api';
import {LocalMediaAnalysis} from './family-media-analysis';
import {FamilyCourseAuthoring,type FamilyCourseProps,type UnitObjective} from './family-authoring';

type PublisherResource={role:'pupil_book'|'activity_book';label:string;unit:number;isbn:string;publisher_index_url:string;component_url:string;demo_url:string;access:'login_required';checked_on:string};
type Textbook={title:string;edition:string;level:string;source_url:string;summary:string;study_topics?:string[];source_kind:'publisher'|'web';publisher_resources?:PublisherResource[]};
type SavedTextbook=Textbook&{id:string;created_at:string;unit_objectives?:UnitObjective[]};
type Candidate=Textbook&{receipt:string};
type Method='web'|'bibliography'|'catalog'|'unavailable'|'open-reader';
type Discovery={candidates:Candidate[];method:Method};
const methodText={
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
    '404':'资料不存在，可能已移除。','409':'搜索结果已过期，请重新搜索后保存。',
    '413':'文件过大。','422':'请检查输入格式，或重新查找教材。','429':'操作太频繁，请稍后再试。',
    '503':'这项服务暂时不可用，请稍后再试。',
  } as Record<string,string>)[code]??'暂未完成，检查网络后可以重试。';
}
function TextbookInfo({book}:{book:Textbook}) {
  const link=publicUrl(book.source_url);
  const edition=book.edition==='original'?'原版':book.edition==='second'?'第二版':book.edition;
  const level=/^\d+$/.test(book.level)?'Level '+book.level:book.level;
  // Cambridge One entitlement is separate from BlinkLearning demo access.
  // Apply only to the exact verified second-edition Level 1 pair.
  const cambridgeOne=book.source_kind==='publisher'&&book.edition==='second'&&book.level==='1'&&
    book.source_url==='https://shop.cambridge.org/english/product/2700248230'&&
    book.publisher_resources?.some(resource=>resource.role==='pupil_book'&&resource.isbn==='9781009810029'&&resource.unit===1)&&
    book.publisher_resources?.some(resource=>resource.role==='activity_book'&&resource.isbn==='9781009810081'&&resource.unit===1);
  return <div className="sfb-book-info">
    <h3>{book.title}</h3><p>{edition} · {level}</p>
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
function TextbookShelf(props:FamilyCourseProps) {
  const [books,setBooks]=useState<SavedTextbook[]>([]);
  const [available,setAvailable]=useState<boolean|null>(null);
  const [loaded,setLoaded]=useState(false);
  const [query,setQuery]=useState('');
  const [found,setFound]=useState<Discovery|null>(null);
  const [working,setWorking]=useState(false);
  const [feedback,setFeedback]=useState('');
  useEffect(()=>{
    let active=true;
    void familyRequest<{textbooks:SavedTextbook[];search_available:boolean}>('family/library').then(value=>{
      if(active){setBooks(value.textbooks);setAvailable(value.search_available);}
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
    void act(async()=>{
      setFound(null);
      setFound(await familyRequest<Discovery>('family/library/discover','POST',{query:query.trim()}));
    });
  }
  function save(book:Candidate){
    void act(async()=>{
      const next=await familyRequest<SavedTextbook>('family/library/textbooks','POST',{receipt:book.receipt});
      setBooks(previous=>[next,...previous.filter(item=>item.id!==next.id)]);
      setFeedback('已保存到当前家长的教材架。');
    });
  }
  function openReader(){
    setQuery('I like to read!');
    void act(async()=>{
      setFound(null);
      setFound(await familyRequest<Discovery>('family/library/discover','POST',{query:'I like to read!'}));
    });
  }
  function remove(book:SavedTextbook){
    if(!window.confirm('从家庭教材架移除「'+book.title+'」？这不会删除原教材。'))return;
    void act(async()=>{
      await familyRequest('family/library/textbooks/'+encodeURIComponent(book.id),'DELETE');
      setBooks(previous=>previous.filter(item=>item.id!==book.id));
      setFeedback('已从家庭教材架移除。');
    });
  }
  return <section className="sfb-panel sfb-library-hero" aria-labelledby="family-library-title">
    <div className="sfb-library-intro"><span className="sfb-kicker">家庭学习</span><h2 id="family-library-title">为孩子找教材</h2>
      <p>告诉我想学哪本书、哪个级别。确认来源后，再加入你的家庭教材架。</p></div>
    <form className="sfb-discover-form" onSubmit={discover}>
      <label>想找什么教材？
        <input type="search" value={query} onChange={event=>setQuery(event.target.value)}
          maxLength={80} placeholder="如：我想学 Power Up 1，找一下出版社教材" autoComplete="off" required/>
      </label>
      <button disabled={working||!query.trim()}>{working&&!found?'查找中…':'找教材'}</button>
    </form>
    <button type="button" className="secondary" disabled={working} onClick={openReader}>试读开放授权原书</button>
    {available===false&&<small>当前未配置实时联网，会尝试查找已整理的教材目录。</small>}
    {available===true&&<small>书名或级别可能发送给联网搜索服务，请勿输入家庭隐私。</small>}
    {feedback&&<p className="sfb-alert" role="status">{feedback}</p>}
    {found&&<section className="sfb-discover-results" aria-label="教材搜索结果">
      <h3>搜索结果</h3><p role="status" className="sfb-search-method">{methodText[found.method]}</p>
      {!found.candidates.length&&found.method!=='unavailable'&&<p>没有匹配结果。试试完整的英文书名、版本或级别。</p>}
      <div className="sfb-book-list">{found.candidates.map((book,index)=>{
        const saved=books.some(item=>item.source_url===book.source_url&&item.title===book.title&&item.level===book.level);
        return <article className="sfb-book" key={book.source_url+':'+index}>
          <TextbookInfo book={book}/>
          <button className="secondary" disabled={working||saved} onClick={()=>save(book)}>{saved?'已在教材架':'加入我的教材架'}</button>
        </article>;
      })}</div>
    </section>}
    <section className="sfb-shelf" aria-label="家庭教材架"><h3>我的教材架 <span>{books.length}</span></h3>
      <p>这里保存书目信息和原始来源链接，不复制教材正文，也不代表已获得教材授权。</p>
      {!loaded&&<p role="status">正在读取你的教材架…</p>}
      {loaded&&!books.length&&<p className="sfb-library-empty">没有收藏的教材。可从搜索结果里选一本加入。</p>}
      <div className="sfb-book-list">{books.map(book=><article className="sfb-book" key={book.id}>
        <TextbookInfo book={book}/>
        <button className="secondary sfb-library-remove" disabled={working} onClick={()=>remove(book)}>移除教材</button>
      </article>)}</div>
    </section>
    <FamilyCourseAuthoring books={books} {...props}/>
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
