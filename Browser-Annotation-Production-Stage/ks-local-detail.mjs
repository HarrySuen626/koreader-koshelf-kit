let outer=null,panel=null;
function node(tag,text){const e=document.createElement(tag);if(text!==undefined)e.textContent=text;return e}
async function route(){
 outer?.abort();panel?.remove();panel=null;outer=new AbortController();
 const {signal}=outer;
 const host=window.location.hash.split('?')[0].match(/^#\/books\/([A-Za-z0-9_-]{1,160})\/?$/);
 if(!host)return;
 const id=host[1];
 try{
   const r=await fetch('/api/local-annotations/items/'+encodeURIComponent(id),{signal,cache:'no-store',credentials:'same-origin'});
   if(!r.ok)return;const {notes}=await r.json();
   if(!notes?.length||signal.aborted)return;
   if(!document.getElementById('ks-local-note-style')){
     const css=node('link');css.id='ks-local-note-style';css.rel='stylesheet';css.href='/core/css/ks-local-notes.css';document.head.append(css)
   }
   panel=node('details');panel.className='ks-local-notes';
   panel.append(node('summary','电脑网页批注（'+notes.length+'）'));
   const list=node('ol');
   for(const row of notes){
     const li=node('li');
     const read=node('a','在正文定位');read.href='#/books/'+id+'/read?desktopNote='+encodeURIComponent(row.id);
     const dot=node('span');dot.className='ks-note-list-dot';dot.setAttribute('aria-hidden','true');
     dot.style.backgroundColor=/^#[0-9a-f]{6}$/i.test(row.color??'')?row.color:'#fde047';
     li.append(dot,node('strong',row.note?'电脑网页':'电脑网页高亮'),node('blockquote',row.quote));
     if(row.note)li.append(node('p',row.note));
     li.append(read);
     list.append(li)
   }
   panel.append(list);document.body.append(panel)
 }catch{}
}
window.addEventListener('hashchange',route);
window.addEventListener('pageshow',route);
route();

