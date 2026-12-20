const collate=new Intl.Collator('zh-u-co-pinyin',{numeric:true,sensitivity:'base'});
const validId=/^[A-Za-z0-9_-]{1,160}$/;
const viewKey='ks-local-library-layout-v1';
const states={reading:'在读',complete:'已读完',on_hold:'搁置',abandoned:'弃读',unread:'未读',unknown:'未读'};
let mode='themes',topic='all',query='',order='title',limit=60,data=null,pending=null,view=null,top=null,region=null,refs=null;
try{if(localStorage.getItem(viewKey)==='covers')mode='covers'}catch{}
function el(tag,cls,text){const x=document.createElement(tag);if(cls)x.className=cls;if(text!=null)x.textContent=text;return x}
function button(text,fn){const b=el('button',null,text);b.type='button';b.onclick=fn;return b}
function str(x){return typeof x==='string'?x:''}
const norm=s=>str(s).normalize('NFKC').toLocaleLowerCase();
const allowed=()=>/^#\/books\/?(?:\?.*)?$/.test(location.hash);
function setMode(value){
  mode=value;
  try{localStorage.setItem(viewKey,value)}catch{}
  update();
  top?.querySelector(value==='themes'?'button:first-of-type':'button:last-of-type')?.focus();
}
function makeToolbar(){
 top=el('div','ks-theme-bar');
 const group=el('div','ks-theme-toggle');group.setAttribute('aria-label','书库视图');group.setAttribute('role','group');
 group.append(button('主题目录',()=>setMode('themes')),button('原封面视图',()=>setMode('covers')));
 top.append(group);return top;
}
function makeWorkspace(){
 view=el('section','ks-theme-workspace');view.setAttribute('aria-label','主题目录');
 const aside=el('aside','ks-theme-aside');
 const title=el('h2',null,'主题书架');aside.append(title);
 const nav=el('div','ks-theme-nav');nav.setAttribute('aria-label','按主题筛选');aside.append(nav);
 const main=el('section','ks-theme-results');
 const head=el('div','ks-theme-head'), name=el('h2',null,'全部藏书'), caption=el('p','ks-theme-caption');
 caption.setAttribute('role','status');head.append(name,caption);
 const controls=el('div','ks-theme-controls'), field=el('label','ks-theme-field','筛选'), search=el('input');
 search.type='search';search.placeholder='书名、作者、系列';search.value=query;
 search.addEventListener('input',()=>{query=search.value;limit=60;draw()});
 const sl=el('label','ks-theme-field','排序'), select=el('select');
 for(const [value,label] of [['title','书名'],['author','作者'],['series','系列／卷次'],['added','最近入库'],['started','首次记录阅读（从新到旧）'],['recent','最近阅读'],['finished','最近标记读完'],['progress','阅读进度'],['duration','累计阅读时长'],['notes','批注数']]){
   const opt=el('option',null,label);opt.value=value;select.append(opt);
 }
 select.value=order;select.onchange=()=>{order=select.value;limit=60;draw()};
 field.append(search);sl.append(select);controls.append(field,sl);
 const list=el('div','ks-theme-table-wrap'), more=el('div','ks-theme-more');
 main.append(head,controls,list,more);view.append(aside,main);
 refs={nav,name,caption,list,more};return view;
}
function detach(){
 region?.classList.remove('ks-theme-active');
 top?.remove();view?.remove();view=top=region=refs=null;
}
function update(){
 if(!allowed()){detach();return}
 const live=document.querySelector('#root main');
 if(!live)return;
 if(live!==region||top?.parentNode!==live||view?.parentNode!==live){
   detach();region=live;live.prepend(makeToolbar(),makeWorkspace());
 }
 const on=mode==='themes';region.classList.toggle('ks-theme-active',on);view.hidden=!on;
 [...top.querySelectorAll('button')].forEach((b,i)=>b.setAttribute('aria-pressed',String(i===(on?0:1))));
 if(on){if(data)draw();else load()}
}
async function load(){
 if(pending)return;
 refs.caption.textContent='正在读取主题与书目…';
 pending=Promise.all(['/api/items?scope=books','/api/local-theme-catalog'].map(async p=>{
  const r=await fetch(p,{cache:'no-store',credentials:'same-origin'});if(!r.ok)throw Error(r.status);return r.json();
 })).then(([catalog,index])=>{
  const rows=(catalog.data?.items??[]).filter(x=>validId.test(x.id??'')).map(x=>{
    const meta=index.books?.[x.id]||{};
    const authors=str(meta.authors)||(Array.isArray(x.authors)?x.authors:[]).map(a=>str(typeof a==='string'?a:a?.name)).filter(Boolean).join('、');
    const title=str(meta.title)||str(x.title)||'未命名', series=str(meta.series), indexInSeries=str(meta.index);
    return {id:x.id,title,authors,series,seriesNo:indexInSeries,fmt:str(meta.format),cover:str(x.cover_url),
      status:states[x.status]||'—',topics:Array.isArray(meta.topics)?meta.topics:[],
      progress:typeof meta.progress==='number'?meta.progress:null, added:str(meta.added), addedSource:str(meta.addedSource), started:str(meta.started), startedSource:str(meta.startedSource), finished:str(meta.finished), recent:str(meta.recentRead), recentSource:str(meta.recentSource), recentFromNote:meta.recentFromNote===true,
      duration:typeof meta.readingSeconds==='number'?meta.readingSeconds:null, readingSources:str(meta.readingSources),
      mobileNotes:Number(meta.mobileNotes)||0, kindleNotes:Number(meta.kindleNotes)||0, desktopNotes:Number(meta.desktopNotes)||0,
      totalNotes:(Number(meta.mobileNotes)||0)+(Number(meta.kindleNotes)||0)+(Number(meta.desktopNotes)||0),
      match:norm([title,str(x.title),authors,series].join(' '))};
  });
  const counts=new Map([['all',rows.length],['uncat',0]]);
  const options=[{id:'all',label:'全部藏书'},...index.themes.flatMap(t=>[t,...t.children.map(c=>({...c,child:true}))]),{id:'uncat',label:'未归类'}];
  for(const row of rows)for(const key of row.topics.length?row.topics:['uncat'])counts.set(key,1+(counts.get(key)||0));
  data={rows,options,counts};if(allowed()&&mode==='themes'&&refs)draw();
 }).catch(()=>{
  if(!refs)return;
  refs.caption.textContent='主题目录暂时读不到，原封面视图仍可用。';
  refs.more.replaceChildren(button('重试',()=>load()));
 }).finally(()=>pending=null);
}
function compare(a,b){
 let d=0;
 if(order==='author')d=Number(!a.authors)-Number(!b.authors)||collate.compare(a.authors,b.authors);
 if(order==='series'){
  const an=Number(a.seriesNo),bn=Number(b.seriesNo);
  d=Number(!a.series)-Number(!b.series)||collate.compare(a.series,b.series)||
    Number(!a.seriesNo)-Number(!b.seriesNo)||(Number.isFinite(an)&&Number.isFinite(bn)?an-bn:collate.compare(a.seriesNo,b.seriesNo));
 }
 if(['added','started','recent','finished'].includes(order))d=(b[order]||'').localeCompare(a[order]||'');
 if(order==='duration')d=(b.duration??-1)-(a.duration??-1);
 if(order==='progress')d=(b.progress??-1)-(a.progress??-1);
 if(order==='notes')d=b.totalNotes-a.totalNotes;
 return d||collate.compare(a.title,b.title)||a.id.localeCompare(b.id);
}
const formatClock=new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
function dateCell(s,tip){
  const td=el('td','ks-theme-date');
  if(!s){td.append(el('span','ks-theme-muted','未记录'));return td}
  const t=el('time',null,s.length===10?s:formatClock.format(new Date(s)));
  t.dateTime=s;t.title=tip;td.append(t);return td;
}
function durationCell(row){
 const td=el('td','ks-theme-date');
 if(row.duration==null){td.append(el('span','ks-theme-muted','未记录'));return td}
 const m=Math.floor(row.duration/60),h=Math.floor(m/60);
 td.textContent=h?`${h} 小时 ${m%60} 分`:m?`${m} 分钟`:'不到 1 分钟';
 td.title=`KOReader 阅读统计：${row.readingSources}；合并重叠时段，不是阅读进度`;
 return td;
}
function recentCell(row){
 const td=dateCell(row.recent,row.recentFromNote?row.recentSource+'：这是已知阅读活动，不一定是最后一次阅读':row.recentSource);
 if(row.recent&&row.recentFromNote)td.append(el('span','ks-theme-muted',' · 批注'));
 else if(row.recent&&row.recentSource.startsWith('KOReader 打开记录：'))td.append(el('span','ks-theme-muted',' · 打开'));
 return td;
}
function progressCell(row){
 const td=el('td','ks-theme-progress');
 const pct=row.progress===null?(row.status==='未读'?'0%':'—'):`${Math.round(row.progress*1000)/10}%`;
 const val=el('strong',null,pct);td.append(val,el('span','ks-theme-muted',row.status));
 if(row.progress!==null)td.title='两台设备中已同步的最远位置；读完标记与位置分别记录';
 return td;
}
function draw(){
 if(!refs||!data)return;
 const visible=data.options.filter(x=>x.id==='all'||data.counts.get(x.id)>0);
 if(!visible.some(x=>x.id===topic))topic='all';
 let navFocus=refs.nav.contains(document.activeElement);
 refs.nav.replaceChildren(...visible.map(x=>{
   const b=button(x.label,()=>{topic=x.id;limit=60;draw()});
   b.dataset.topic=x.id;if(x.child)b.className='ks-theme-child';
   b.setAttribute('aria-pressed',String(x.id===topic));b.append(el('span',null,String(data.counts.get(x.id)||0)));return b;
 }));
 if(navFocus)[...refs.nav.querySelectorAll('button')].find(x=>x.dataset.topic===topic)?.focus();
 refs.name.textContent=visible.find(x=>x.id===topic).label;
 const words=norm(query).trim().split(/\s+/).filter(Boolean);
 const rows=data.rows.filter(x=>(topic==='all'||(topic==='uncat'?!x.topics.length:x.topics.includes(topic)))&&words.every(w=>x.match.includes(w))).sort(compare);
 const shown=rows.slice(0,limit);
 refs.caption.textContent=rows.length+' 本'+(shown.length<rows.length?' · 已显示 '+shown.length+' 本':'');
 refs.more.replaceChildren();
 if(!rows.length){refs.list.replaceChildren(el('p','ks-theme-empty','没有符合条件的书。'));return}
 const table=el('table','ks-theme-table'), head=el('thead'), hr=el('tr');
 for(const label of ['书名','作者','系列','进度','最近阅读','入库时间','首次记录阅读','读完标记','累计阅读时长','批注']){
   const th=el('th',null,label);th.scope='col';
   if(label==='最近阅读'){th.setAttribute('aria-sort',order==='recent'?'descending':'none');th.replaceChildren(button(label+(order==='recent'?' ↓':''),()=>{order='recent';view.querySelector('select').value=order;limit=60;draw();refs.list.querySelector('th[aria-sort] button')?.focus()}))}
   hr.append(th);
 }
 head.append(hr);table.append(head);
 const body=el('tbody');
 function appendRow(row){
   const tr=el('tr'), td=el('td'), li=el('a','ks-theme-book');li.href='#/books/'+row.id;
   const safe=row.cover.match(/^(?:\.\/|\/)?assets\/covers\/[a-z0-9._-]+$/i);
   if(safe){const img=el('img');img.src='/'+row.cover.replace(/^\.?\//,'');img.alt='';img.loading='lazy';img.width=26;img.height=36;li.append(img)}
   li.append(el('span',null,row.title));td.append(li);tr.append(td);
   tr.append(el('td',null,row.authors||'—'),el('td',null,row.series?(row.series+(row.seriesNo?' · '+row.seriesNo:'')):'—'),progressCell(row),recentCell(row),dateCell(row.added,row.addedSource),dateCell(row.started,row.startedSource?`最早已收到的阅读记录：${row.startedSource}，不一定是首次打开。`:'没有可靠阅读记录'),dateCell(row.finished,'KOReader 读完状态的记录日期，只精确到日，不是实际读到最后一页的时刻'),durationCell(row));
   const notes=el('td','ks-theme-note-count',String(row.totalNotes));notes.title=`手机／原书记录 ${row.mobileNotes} · Kindle ${row.kindleNotes} · 电脑网页 ${row.desktopNotes}（含高亮，不含纯书签）`;
   notes.setAttribute('aria-label',notes.title);tr.append(notes);body.append(tr);
 }
 let displayed=shown.length;
 for(const row of shown)appendRow(row);
 table.append(body);refs.list.replaceChildren(table);
 if(displayed<rows.length){
   const more=button('显示更多书籍',()=>{
     const before=displayed;
     const oldLast=body.lastElementChild;
     const oldTop=oldLast?.getBoundingClientRect().top;
     const end=Math.min(before+60,rows.length);
     for(const row of rows.slice(before,end))appendRow(row);
     displayed=end;limit=end;
     refs.caption.textContent=rows.length+' 本'+(end<rows.length?' · 已显示 '+end+' 本':'');
     const next=body.rows[before]?.querySelector('a');
     // Never move focus to the relocated "more" button.
     if(next)next.focus({preventScroll:true});
     if(end>=rows.length)more.remove();
     if(oldLast&&Math.abs(oldLast.getBoundingClientRect().top-oldTop)>1)
       window.scrollBy({left:0,top:oldLast.getBoundingClientRect().top-oldTop,behavior:'instant'});
   });
   more.style.overflowAnchor='none';
   refs.more.append(more);
 }

}
const style=el('link');style.rel='stylesheet';style.href='/core/css/ks-theme-catalog.css';document.head.append(style);
let scheduled=false;
const schedule=()=>{if(scheduled)return;scheduled=true;requestAnimationFrame(()=>{
 scheduled=false;
 if(!allowed()&&region||allowed()&&(!region?.isConnected||top?.parentNode!==region||view?.parentNode!==region))update();
})};
new MutationObserver(schedule).observe(document.getElementById('root')||document.body,{childList:true,subtree:true});
window.addEventListener('hashchange',()=>{update();schedule()});
window.addEventListener('pageshow',()=>{data=null;update()});
update();schedule();
