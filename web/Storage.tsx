import {useEffect, useRef, useState} from "react";
import {request} from "./api";

type Info = {path:string; free:number; used:number; windows:boolean; fixed:boolean};
function size(n:number){
  return n >= 1024**3 ? (n/1024**3).toFixed(2)+" GB" : (n/1024**2).toFixed(1)+" MB"
}

export function Storage({processing}:{processing:boolean}){
  const [used,setUsed]=useState<number>();
  useEffect(()=>{
    let active=true, pending=false;
    async function refresh(){
      if(pending || document.hidden)return;
      pending=true;
      try{
        const data=await request("/storage");
        if(active && !data.busy)setUsed(data.used);
      }catch{if(active)setUsed(undefined)}
      finally{pending=false}
    }
    refresh();
    const timer=window.setInterval(refresh,10000);
    document.addEventListener("visibilitychange",refresh);
    return ()=>{active=false;clearInterval(timer);document.removeEventListener("visibilitychange",refresh)};
  },[processing]);
  const dialog=useRef<HTMLDialogElement>(null);
  const [info,setInfo]=useState<Info>();
  const [target,setTarget]=useState("");
  const [move,setMove]=useState(true);
  const [progress,setProgress]=useState<number>();
  const [error,setError]=useState("");
  const busy=progress!==undefined;
  async function run(action:string){
    if(action==="clean" && !confirm("删除当前数据目录下的全部临时任务、上传副本和处理结果？请先下载需要保留的文件。页面将重新加载。"))return;
    if(["move","switch"].includes(action)&& !confirm((action==="move"?"校验成功后将删除旧目录中的已迁移文件。":"原有数据保留在旧目录。")+"页面将重新加载，当前素材需重新导入。继续吗？"))return;
    setError("");
    try{
      if(action==="show") dialog.current?.showModal();
      else {
        const result=await request("/storage",{action,path:target});
        if(action==="browse"){if(result.path)setTarget(result.path);return}
        if(action==="open")return;
      }
      let result=await request("/storage");
      const changed=action!=="show"||result.busy;
      while(result.busy){
        setProgress(result.percent);
        await new Promise(resolve=>setTimeout(resolve,500));
        result=await request("/storage");
      }
      setInfo(result);setUsed(result.used);
      if(action==="show")setTarget(result.path);
      if(changed){
        if(result.error)throw new Error(result.error);
        if(result.warning)alert(result.warning);
        location.reload();
      }
    }catch(e){setError((e as Error).message)}
    finally{setProgress(undefined)}
  }
  return <>
    <button onClick={()=>run("show")}>存储设置 · 缓存 {used===undefined?"—":size(used)}</button>
    <dialog ref={dialog} className="storage" onCancel={e=>{if(busy)e.preventDefault()}}>
      <div className="row"><strong>存储设置</strong><button style={{marginLeft:"auto"}} disabled={busy} aria-label="关闭" onClick={()=>dialog.current?.close()}>×</button></div>
      {info&&<fieldset disabled={busy}>
        <div className="space">已占用 {size(info.used)}　磁盘可用 {size(info.free)}</div>
        <div>当前目录</div><div style={{overflowWrap:"anywhere"}}>{info.path}</div>
        <div className="row"><button onClick={()=>run("open")}>打开目录</button><button style={{color:"#b53728"}} onClick={()=>run("clean")}>清理临时数据</button></div>
        {info.fixed?<small>存储路径由 DATA_DIR 指定</small>:<>
          <label htmlFor="destination">新目录</label>
          <div className="row"><input id="destination" style={{flex:1,minWidth:0}} value={target} onChange={e=>setTarget(e.target.value)}/>{info.windows&&<button onClick={()=>run("browse")}>选择文件夹</button>}</div>
          <label><input type="radio" checked={move} onChange={()=>setMove(true)}/> 迁移现有数据到空文件夹</label>
          <label><input type="radio" checked={!move} onChange={()=>setMove(false)}/> 仅更改存储位置，保留旧数据</label>
          <button style={{background:"var(--purple)",color:"white"}} disabled={!target.trim()||target===info.path} onClick={()=>run(move?"move":"switch")}>保存设置</button>
        </>}
      </fieldset>}
      {busy&&<div>正在处理 {progress}% <progress value={progress} max="100"/></div>}
      {error&&<p role="alert" style={{color:"#b53728"}}>{error}</p>}
    </dialog>
  </>
}
