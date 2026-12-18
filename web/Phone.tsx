import {useRef,useState} from "react";
import {Smartphone} from "lucide-react";
import {request,Media} from "./api";

type LinkInfo={qr:string;uploadUrl:string};
export function Phone({disabled,receive}:{disabled:boolean;receive:(file:Media)=>void}){
  const dialog=useRef<HTMLDialogElement>(null);
  const [info,setInfo]=useState<LinkInfo>();
  const [expired,setExpired]=useState(false);
  const [copyStatus,setCopyStatus]=useState("");
  const [error,setError]=useState("");
  const [status,setStatus]=useState("");
  const [percent,setPercent]=useState(0);
  const [locked,setLocked]=useState(false);
  const timer=useRef<number>(0);
  const generation=useRef(0);
  const seen=useRef(new Set<string>());
  async function sync(keys:string[]){
    for(const key of keys){
      if(seen.current.has(key))continue;
      const file=await request("/material/"+key);
      receive(file);seen.current.add(key);
    }
  }
  async function copyLink(){
    if(!info||expired)return;
    try{
      await navigator.clipboard.writeText(info.uploadUrl);
      setCopyStatus("链接已复制");
    }catch{
      setCopyStatus("复制失败，请检查剪贴板权限后重试");
    }
  }
  async function open(){
    setLocked(true);
    const id=++generation.current;
    clearTimeout(timer.current);
    setCopyStatus("");setExpired(false);
    setInfo(undefined);setError("");setStatus("正在连接…");setPercent(0);
    if(!dialog.current?.open)dialog.current?.showModal();
    try{
      const value=await request("/phone/open",{});
      if(id!==generation.current)return;
      setInfo(value);
      async function poll(){
        try{
          const {items,status:s,expired}=await request("/phone/status");
          if(id!==generation.current)return;
          setExpired(expired);
          await sync(items);
          setPercent(s.total?Math.floor(100*s.done/s.total):0);
          setStatus(s.error|| (s.extracting?s.name+" · 正在提取音轨":s.total?
            s.name+" · "+Math.floor(100*s.done/s.total)+"% · "+(s.speed/1e6).toFixed(1)+" MB/s":
            expired?"二维码和链接已过期，请关闭后重新打开":s.finished?s.name+" · 已导入":"等待手机扫码"));
        }catch(e){setError(String(e))}
        if(id===generation.current)timer.current=window.setTimeout(poll,450);
      }
      poll();
    }catch(e){setStatus("");setError(String(e))}finally{setLocked(false)}
  }
  async function close(){
    if(locked)return;
    setLocked(true);
    ++generation.current;clearTimeout(timer.current);
    try{await sync(await request("/phone/close",{}));dialog.current?.close()}
    catch(e){setError(String(e))}finally{setLocked(false)}
  }
  return <div style={{display:"flex",justifyContent:"center",marginTop:8}}>
    <button disabled={disabled} onClick={()=>open()}><Smartphone size={16}/>手机导入</button>
    <dialog className="storage" ref={dialog} onCancel={e=>{e.preventDefault();close()}}
      style={{textAlign:"center",width:"min(390px,80vw)"}}>
      <h3>手机扫码导入</h3>
      <small>连接同一可信局域网，二维码和链接 15 分钟内有效</small>
      {info&&<>
        <img alt="手机导入二维码" width="230" height="230" style={{display:"block",margin:"12px auto",background:"white"}} src={info.qr}/>
        <button disabled={locked||expired} onClick={copyLink}>复制上传链接</button>
        {!expired&&copyStatus&&<div role="status">{copyStatus}</div>}
      </>}
      <p style={{overflowWrap:"anywhere"}}>{status}</p>
      {percent>0&&<progress value={percent} max={100}/>}
      {error&&<p role="alert">{error}</p>}
      <button disabled={locked} onClick={close}>关闭接收</button>
    </dialog>
  </div>
}
