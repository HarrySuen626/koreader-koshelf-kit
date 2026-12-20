const base='/api/local-annotations';
const source='电脑网页';
const DEFAULT_COLOR='#fde047';
const colorPattern=/^#[0-9a-f]{6}$/i;
const normalizeColor=v=>typeof v==='string'&&colorPattern.test(v)?v.toLowerCase():DEFAULT_COLOR;
const swatches=[['黄','#fde047'],['绿','#86efac'],['蓝','#93c5fd'],['粉','#f9a8d4'],['紫','#c4b5fd']];
const node=(tag,text)=>{const e=document.createElement(tag);if(text!==undefined)e.textContent=text;return e};
async function request(path,opts){
 const r=await fetch(base+path,{credentials:'same-origin',cache:'no-store',...opts});
 if(!r.ok)throw Error('批注请求失败 ('+r.status+')');
 return r.json()
}
export function attachLocalNotes(view,id,book){
 if(!book||book.size>64*1024*1024||!crypto.subtle)return()=>{};
 if(!document.getElementById('ks-local-note-style')){
   const css=node('link');css.id='ks-local-note-style';css.rel='stylesheet';css.href='/core/css/ks-local-notes.css';document.head.append(css)
 }
 let selected=null,draft=null,closed=false,drawing=false,rows=[],meta=null,jumped=false,saving=false,frameTick=0,feedbackTimer=0;
 let selectedColor=DEFAULT_COLOR;
 try{selectedColor=normalizeColor(localStorage.getItem('ks:desktop-highlight-color'))}catch{}
 const requested=new URLSearchParams(window.location.hash.split('?')[1]||'').get('desktopNote');
 function jumpToLocalNote(){
   if(!requested||jumped||closed||!meta||!view.lastLocation)return;
   const found=rows.find(n=>n.id===requested);
   if(found){jumped=true;setTimeout(()=>{if(!closed)view.goTo(found.cfi)},0)}
 }
 const docEvents=new Map(), controllers=new AbortController(), signal=controllers.signal;
 const panel=node('aside');panel.className='ks-local-notes';panel.setAttribute('aria-label','电脑网页批注');
 const toggle=node('button','电脑批注');toggle.type='button';toggle.setAttribute('aria-expanded','false');
 const list=node('ol');list.hidden=true;list.setAttribute('aria-label','电脑网页批注列表');
 const feedback=node('span');feedback.setAttribute('role','status');
 panel.append(toggle,feedback,list);
 const popup=node('div');popup.className='ks-local-note-popover';popup.hidden=true;
 popup.setAttribute('role','group');popup.setAttribute('aria-label','选中文字的批注操作');
 const add=node('button','添加批注');add.className='ks-note-add';add.type='button';add.setAttribute('aria-keyshortcuts','Shift+F10');
 add.title='添加批注（选中文字后可按 Shift+F10）';
 const highlight=node('button','高亮');highlight.type='button';highlight.className='ks-note-highlight';highlight.title='直接高亮，不必写批注';
 const bar=node('div');bar.className='ks-note-context-actions';bar.append(highlight,add);
 const colors=node('div');colors.className='ks-note-colors';colors.setAttribute('role','group');colors.setAttribute('aria-label','高亮颜色');
 const presetButtons=swatches.map(([name,color])=>{
   const b=node('button');b.type='button';b.className='ks-note-swatch';b.setAttribute('aria-label',name+'色高亮');b.title=name+'色 '+color.toUpperCase();
   b.style.backgroundColor=color;
   b.addEventListener('pointerdown',e=>e.preventDefault(),{signal});
   b.addEventListener('click',()=>choose(color),{signal});colors.append(b);return [b,color]
 });
 const custom=node('input');custom.type='color';custom.className='ks-note-custom';custom.setAttribute('aria-label','自定义高亮颜色');custom.title='自定义颜色';
 custom.addEventListener('input',()=>choose(custom.value),{signal});
 custom.addEventListener('change',()=>choose(custom.value),{signal});colors.append(custom);
 function choose(v){
   selectedColor=normalizeColor(v);custom.value=selectedColor;
   for(const [b,c] of presetButtons)b.setAttribute('aria-pressed',String(c===selectedColor));
   highlight.style.setProperty('--ks-note-active-color',selectedColor);
   if(draft)draft.color=selectedColor;
   try{localStorage.setItem('ks:desktop-highlight-color',selectedColor)}catch{}
 }
 choose(selectedColor);
 const composer=node('div');composer.className='ks-note-composer';composer.hidden=true;
 const quote=node('blockquote');const label=node('label','批注');const field=node('textarea');field.rows=3;field.maxLength=3000;label.append(field);
 const save=node('button','保存');save.className='ks-note-save';save.type='button';
 const cancel=node('button','取消');cancel.type='button';
 const status=node('span');status.setAttribute('role','status');
 const buttons=node('div');buttons.className='ks-note-composer-actions';buttons.append(cancel,save);
 composer.append(quote,label,buttons);popup.append(bar,colors,composer,status);
 popup.addEventListener('keydown',e=>{if(e.target===field&&e.key!=='Escape')e.stopPropagation()},{signal});
 document.body.append(panel,popup);
 function clamp(n,min,max){return Math.min(Math.max(n,min),Math.max(min,max))}
 function position(){
   if(popup.hidden||closed)return;
   const active=draft||selected, doc=active?.doc;
   try{
     const fw=doc?.defaultView, iframe=fw?.frameElement;
     if(!iframe?.isConnected)throw Error('Lost selection frame');
     const f=iframe.getBoundingClientRect(), sx=f.width/(iframe.offsetWidth||f.width),sy=f.height/(iframe.offsetHeight||f.height);
     const vv=window.visualViewport,l=vv?.offsetLeft||0,t=vv?.offsetTop||0;
     const right=l+(vv?.width||document.documentElement.clientWidth),bottom=t+(vv?.height||document.documentElement.clientHeight);
     if(!f.width||!f.height||!sx||!sy)throw Error('Hidden selection frame');
     const bounds=Array.from(active.range.getClientRects()).filter(r=>r.width>0&&r.height>0&&r.right>=0&&r.bottom>=0&&r.left<=fw.innerWidth&&r.top<=fw.innerHeight).map(r=>({
       left:f.left+(iframe.clientLeft+r.left)*sx,right:f.left+(iframe.clientLeft+r.right)*sx,
       top:f.top+(iframe.clientTop+r.top)*sy,bottom:f.top+(iframe.clientTop+r.bottom)*sy
     })).filter(r=>r.right>=l&&r.left<=right&&r.bottom>=t&&r.top<=bottom);
     if(!bounds.length)throw Error('Selection is offscreen');
     const a=bounds.at(-1),w=popup.offsetWidth,h=popup.offsetHeight,margin=10,gap=10;
     const above=a.top-h-gap,below=a.bottom+gap,preferAbove=above>=t+margin||below+h>bottom-margin;
     popup.style.left=clamp((a.left+a.right-w)/2,l+margin,right-w-margin)+'px';
     popup.style.top=clamp(preferAbove?above:below,t+margin,bottom-h-margin)+'px';
     popup.style.visibility='visible';
   }catch{if(!draft)dismissSelection()}
 }
 function queuePosition(){if(frameTick)return;frameTick=requestAnimationFrame(()=>{frameTick=0;position()})}
 function dismissSelection(){if(draft)return;selected=null;popup.hidden=true;popup.style.visibility='hidden'}
 function showSelection(){if(!meta||!selected||draft||closed)return;popup.hidden=false;popup.style.visibility='hidden';bar.hidden=false;composer.hidden=true;position()}
 function finishDraft(focus=false){
   const doc=draft?.doc;draft=null;composer.hidden=true;bar.hidden=false;status.textContent='';
   doc?.getSelection()?.removeAllRanges();dismissSelection();
   if(focus)doc?.defaultView?.focus()
 }
 function onEscape(e){
   if(e.key!=='Escape'||popup.hidden)return;
   e.preventDefault();e.stopPropagation();
   if(draft){
     if(saving)return;
     if(field.value.trim()){status.textContent='批注尚未保存，点「取消」可丢弃。';return}
     finishDraft(true)
   }else dismissSelection()
 }
 document.addEventListener('keydown',onEscape,{signal,capture:true});
 document.addEventListener('pointerdown',e=>{if(!popup.contains(e.target))dismissSelection()},{signal,capture:true});
 window.addEventListener('resize',queuePosition,{signal});
 window.visualViewport?.addEventListener('resize',queuePosition,{signal});
 window.visualViewport?.addEventListener('scroll',queuePosition,{signal});
 const sizeWatcher=new ResizeObserver(queuePosition);sizeWatcher.observe(popup);
 function showList(){
   list.replaceChildren();
   if(!rows.length)list.append(node('li','暂无电脑批注。'));
   for(const row of rows){
     const item=node('li');item.dataset.annotationId=row.id;
     const jump=node('button','定位原文');jump.type='button';
     jump.addEventListener('click',()=>view.goTo(row.cfi),{signal});
     const mark=node('span');mark.className='ks-note-list-dot';mark.style.backgroundColor=normalizeColor(row.color);mark.setAttribute('aria-hidden','true');
     item.append(mark,node('strong',row.note?source:source+'高亮'),node('blockquote',row.quote));
     if(row.note)item.append(node('p',row.note));
     item.append(jump);
     list.append(item)
   }
 }
 const highlightPrefix='ks-desktop-notes';
 function redraw(){
   if(drawing||closed)return;drawing=true;
   try{
     for(const [doc,info] of docEvents){
       const w=doc.defaultView, registry=w?.CSS?.highlights;
       if(!registry||!w.Highlight||!info.style.sheet)continue;
       const groups=new Map(),seen=new Set();
       for(let i=rows.length-1;i>=0;i--){
         const row=rows[i];if(seen.has(row.cfi))continue;seen.add(row.cfi);
         try{
           const location=view.resolveCFI(row.cfi);
           if(location.index!==info.index||typeof location.anchor!=='function')continue;
           const range=location.anchor(doc);
           if(!range?.startContainer||!range?.endContainer||range.collapsed)continue;
           const color=normalizeColor(row.color), list=groups.get(color)||[];
           list.push(range);groups.set(color,list)
         }catch{}
       }
       const sheet=info.style.sheet;
       for(const key of info.keys)registry.delete(key);
       info.keys.clear();while(sheet.cssRules.length)sheet.deleteRule(0);
       for(const [color,ranges] of groups){
         // The name is built only from a normalized six-digit hex value; the color
         // itself is assigned as a CSSOM property, never concatenated into markup.
         const key=highlightPrefix+'-'+color.slice(1);
         const index=sheet.insertRule('::highlight('+key+'){background-color:transparent}',sheet.cssRules.length);
         sheet.cssRules[index].style.backgroundColor=color+'99';
         registry.set(key,new w.Highlight(...ranges));info.keys.add(key)
       }
     }
   }finally{drawing=false}
 }
 function loaded(ev){
   const {doc,index}=ev.detail??{};
   if(!doc||!Number.isInteger(index)||closed)return;
   for(const [prev,info] of docEvents){if(!prev.defaultView||!prev.defaultView.frameElement?.isConnected){info.mark.abort();docEvents.delete(prev)}}
   if(docEvents.has(doc))return;
   const mark=new AbortController();const style=doc.createElement('style');doc.head?.append(style);docEvents.set(doc,{mark,index,style,keys:new Set()});queueMicrotask(redraw);
   let selecting=false;
   function select(){
     if(closed||draft||selecting)return;
     try{
       const sel=doc.getSelection();
       if(!sel||sel.rangeCount!==1||sel.isCollapsed){if(!popup.contains(document.activeElement))dismissSelection();return}
       const range=sel.getRangeAt(0),text=range.toString().trim();
       if(!text||text.length>1000||!doc.body.contains(range.commonAncestorContainer)){dismissSelection();return}
       const cfi=view.getCFI(index,range);
       selected={quote:text,cfi,range:range.cloneRange(),doc};showSelection()
     }catch{dismissSelection()}
   }
   const s={signal:mark.signal};
   doc.addEventListener('pointerdown',()=>{selecting=true;dismissSelection()},s);
   doc.addEventListener('pointerup',()=>{selecting=false;select()},s);
   doc.addEventListener('pointercancel',()=>{selecting=false;dismissSelection()},s);
   doc.addEventListener('selectionchange',select,s);
   doc.addEventListener('keyup',e=>{if(e.key!=='Escape')select()},s);
   doc.addEventListener('keydown',e=>{
     onEscape(e);
     if(e.defaultPrevented||e.key!=='F10'||!e.shiftKey)return;
     select();
     if(!popup.hidden){e.preventDefault();e.stopPropagation();add.focus({preventScroll:true})}
   },{signal:mark.signal,capture:true});
   doc.addEventListener('scroll',queuePosition,{signal:mark.signal,capture:true,passive:true});
 }
 view.addEventListener('load',loaded,{signal});
 view.addEventListener('create-overlay',()=>queueMicrotask(redraw),{signal});
 view.addEventListener('relocate',()=>{dismissSelection();jumpToLocalNote()},{signal});
 toggle.addEventListener('click',()=>{list.hidden=!list.hidden;toggle.setAttribute('aria-expanded',String(!list.hidden));showList()},{signal});
 for(const button of [add,highlight])button.addEventListener('pointerdown',e=>e.preventDefault(),{signal});
 add.addEventListener('click',()=>{
   if(!selected||!meta)return;
   draft={...selected,request_id:crypto.randomUUID(),color:selectedColor};quote.textContent=draft.quote;
   field.value='';bar.hidden=true;composer.hidden=false;field.focus({preventScroll:true});status.textContent='';queuePosition()
 },{signal});
 cancel.addEventListener('click',()=>finishDraft(true),{signal});
 save.addEventListener('click',()=>{
   const note=field.value.trim();
   if(!note){status.textContent='请先输入批注。';field.focus();return}
   persist(note)
 },{signal});
 highlight.addEventListener('click',()=>{
   if(!selected||!meta||saving)return;
   draft={...selected,request_id:crypto.randomUUID(),color:selectedColor};persist('')
 },{signal});
 async function persist(note){
   if(!draft||!meta||closed||saving)return;
   const active=draft;
   saving=true;save.disabled=true;cancel.disabled=true;highlight.disabled=true;add.disabled=true;custom.disabled=true;
   for(const [btn] of presetButtons)btn.disabled=true;
   try{
     const row=await request('/items/'+encodeURIComponent(id),{method:'POST',signal,
       headers:{'Content-Type':'application/json','X-KS-Annotation-Token':meta.token},
       body:JSON.stringify({request_id:active.request_id,cfi:active.cfi,quote:active.quote,note,color:active.color,digest:meta.digest})});
     if(!rows.some(x=>x.id===row.id))rows.push(row);
     finishDraft(true);showList();redraw();feedback.textContent=note?'已保存':'已高亮';clearTimeout(feedbackTimer);
     feedbackTimer=setTimeout(()=>{feedback.textContent=''},3000)
   }catch(e){if(!closed){status.textContent=e.message;if(!note)draft=null}}
   finally{saving=false;save.disabled=false;cancel.disabled=false;highlight.disabled=false;add.disabled=false;custom.disabled=false;for(const [btn] of presetButtons)btn.disabled=false}
 }
 Promise.all([request('/items/'+encodeURIComponent(id),{signal}),book.arrayBuffer().then(b=>crypto.subtle.digest('SHA-256',b)).then(b=>Array.from(new Uint8Array(b),v=>v.toString(16).padStart(2,'0')).join(''))]).then(([result,opened])=>{
   if(closed)return;
   if(result.digest!==opened)throw Error('电子书内容已更新，请重新打开。');
   meta=result;rows=result.notes;showSelection();showList();redraw();jumpToLocalNote()
 }).catch(()=>{if(!closed)feedback.textContent='本机批注暂不可用。'});
 return ()=>{
   closed=true;controllers.abort();sizeWatcher.disconnect();if(frameTick)cancelAnimationFrame(frameTick);clearTimeout(feedbackTimer);for(const [doc,info] of docEvents){info.mark.abort();info.style.remove();for(const key of info.keys)doc.defaultView?.CSS?.highlights?.delete(key)}
   docEvents.clear();panel.remove();popup.remove()
 }
}

