"""KoShelf v2026.10.1 reader-only keyboard adapter; no data or metadata writes."""
ASSET = "/core/js/ReaderRoute-BpUelC2D.js"

_OLD_KEYS = b"function vn(e,t){(0,H.useEffect)(()=>{let n=n=>{n.defaultPrevented||_n(n.target)||(n.key===\x60ArrowLeft\x60?(n.preventDefault(),e()):n.key===\x60ArrowRight\x60&&(n.preventDefault(),t()))};return window.addEventListener(\x60keydown\x60,n),()=>window.removeEventListener(\x60keydown\x60,n)},[e,t])}"
_OLD_LOAD = b"l=(()=>{Bt(w,te.current,F.current,ne.current)}),w.addEventListener(\x60load\x60,l)"
_NEW_KEYS = b"""function ksReaderDirection(ev){
 if(ev.defaultPrevented||ev.isComposing||ev.altKey||ev.ctrlKey||ev.metaKey||ev.getModifierState?.('AltGraph'))return 0;
 const target=ev.target;
 if(_n(target)||target?.closest?.('input,textarea,select,[contenteditable]:not([contenteditable="false"]),[role="textbox"],[role="slider"],audio,video'))return 0;
 const k=ev.key;
 if(k===' '){if(target?.closest?.('button,a[href],summary,[role="button"],[role="menuitem"]'))return 0;return ev.shiftKey?-1:1}
 if(ev.shiftKey)return 0;
 return k==='ArrowLeft'||k==='PageUp'?-1:k==='ArrowRight'||k==='PageDown'?1:0
}
function ksReaderForward(ev){
 const step=ksReaderDirection(ev);if(!step)return;
 const turn=new CustomEvent('ks-reader-turn',{detail:step,cancelable:true});
 if(!window.dispatchEvent(turn))ev.preventDefault()
}
function vn(e,t){(0,H.useEffect)(()=>{
 const turn=step=>step<0?e():t();
 const fromKey=ev=>{const step=ksReaderDirection(ev);if(step){ev.preventDefault();turn(step)}};
 const fromBook=ev=>{if(ev.detail===-1||ev.detail===1){ev.preventDefault();turn(ev.detail)}};
 window.addEventListener('keydown',fromKey);window.addEventListener('ks-reader-turn',fromBook);
 return()=>{window.removeEventListener('keydown',fromKey);window.removeEventListener('ks-reader-turn',fromBook)}
 },[e,t])}"""
_NEW_LOAD = b"l=(e=>{e.detail?.doc?.addEventListener('keydown',ksReaderForward);Bt(w,te.current,F.current,ne.current)}),w.addEventListener(\x60load\x60,l)"

def patch_asset(body):
    if body.count(_OLD_KEYS)!=1 or body.count(_OLD_LOAD)!=1:
        return None
    return body.replace(_OLD_KEYS,_NEW_KEYS,1).replace(_OLD_LOAD,_NEW_LOAD,1)

