import {useRef, useState} from "react";
import {request, LocalFile} from "./api";

const labels:Record<string,string> = {
 cpu:"CPU", cu128:"NVIDIA · CUDA 12.8", cu126:"NVIDIA · CUDA 12.6",
 rocm:"AMD · ROCm（实验）", xpu:"Intel · XPU（实验）", external:"使用已有 PyTorch 环境"
};
type Status={kind:string; python:string; graphics:string; detected:string; version:string; device:string;
 requirements:Record<string,string[]>;cancellable:boolean;cancelled:boolean;provider:string;speed:number;
 logs?:string[]; done:number; total:number; installed:string[]; message:string; error:string; source:string; busy:boolean};

export function Runtime(){
 const dialog=useRef<HTMLDialogElement>(null);
 const [info,set]=useState<Status>();
 const [kind,pick]=useState("cpu");
 const [path,edit]=useState("");
 const [source,choose]=useState("mirror");
 const [busy,wait]=useState(false);
 const [error,fail]=useState("");
 const [options,list]=useState<{path:string;version:string}[]>([]);
 const [wheels,setWheels]=useState<LocalFile[]>([]);
 const [stopping,stop]=useState(false);
 async function cancel(){
   stop(true);
   try{await request("/runtime/cancel",{})}
   catch(e){fail(String(e));stop(false)}
 }
 async function selectFiles(){
   try{
     const files=await window.pywebview.api.wheels();
     setWheels(files);fail("");
   }catch(e){fail(String(e))}
 }
 const [details,show]=useState(false);
 const normalize=(s:string)=>s.trim().replace(/^"|"$/g,"").replaceAll("/","\\").toLowerCase();
 const eta=info?.speed?Math.ceil((info.total-info.done)/info.speed):0;
 const download=kind!=="cpu" && kind!=="external" && !info?.installed.includes(kind);
 async function run(open:boolean){
   if(open){
     dialog.current?.showModal();
     if(busy)return;
   }else if(info){
     const changed=kind!==info.kind || (kind==="external"&&normalize(info.python)!==normalize(path));
     const name=(k:string,p:string)=>k==="external"?p:labels[k];
     if(changed&&!window.confirm("确认切换推理环境？\n\n"+name(info.kind,info.python)+"\n→ "+name(kind,path)))return;
     show(true);stop(false);
   }
   wait(true);fail("");
   try{
     if(!open)await request("/runtime",{kind,path,source,wheels:download?wheels.map(w=>w.token):[]});
     while(true){
       const result:Status=await request("/runtime");
       set(result);
       if(!result.busy){
         if(open){
           request("/runtime/candidates").then(list).catch(()=>list([]));
           setWheels([]);pick(result.kind);choose(result.source);
           if(result.kind==="external")edit(result.python);
         }
         if(!open&&!result.error&&!result.cancelled)window.dispatchEvent(new Event("runtime-change"));
         if(result.error)show(true);
         fail(result.error);
         break;
       }
       await new Promise(done=>setTimeout(done,1000));
     }
   }catch(e){fail((e as Error).message)}
   finally{wait(false)}
 }
 return <>
  <button onClick={()=>run(true)}>推理环境</button>
  <dialog className="storage" ref={dialog}>
    <div className="row"><strong>推理环境</strong><button style={{marginLeft:"auto"}} aria-label="关闭" onClick={()=>dialog.current?.close()}>×</button></div>
    {info&&<fieldset disabled={busy}>
     <div className="space">当前设备 · {info.device.toUpperCase()}　PyTorch {info.version}</div>
     <small>{info.graphics || "未检测到显卡"} · 建议选择 {labels[info.detected]}</small>
     <select aria-label="推理环境" value={kind} onChange={e=>{pick(e.target.value);setWheels([]);fail("")}}>
       {Object.entries(labels).map(([k,name])=><option key={k} value={k}>{name}{info.installed.includes(k)?" · 已安装":""}</option>)}
     </select>
     {kind!=="external"&&options.length>0&&<button style={{whiteSpace:"normal",overflowWrap:"anywhere"}} onClick={()=>{pick("external");edit(options[0].path)}}>
       已发现 GPU 环境 · 选择 PyTorch {options[0].version}（待验证）<br/>{options[0].path}</button>}
     {kind==="external"&&<>
       {options.map((o,i)=><button key={o.path} style={{whiteSpace:"normal",overflowWrap:"anywhere"}} onClick={()=>edit(o.path)}>
         {i===0?"推荐 · ":""}PyTorch {o.version}（待验证）<br/>{o.path}</button>)}
       <label htmlFor="interpreter">可信的 Python 解释器完整路径</label>
       <input id="interpreter" value={path} placeholder="选择环境中的 python.exe，粘贴路径" onChange={e=>edit(e.target.value)}/>
       <small>仅检测和运行，不向此环境安装依赖。</small>
     </>}
     {download&&<div className="row">{[["mirror","镜像源（推荐）"],["official","官方源"]].map(([s,text])=>
       <label key={s}><input type="radio" name="source" checked={s===source} onChange={()=>choose(s)}/> {text}</label>)}</div>}
     {download&&<>
       <div className="row">
         <button onClick={selectFiles}>导入本地 .whl</button>
         {wheels.length>0&&<button onClick={()=>setWheels([])}>清空选择</button>}
       </div>
       <small style={{overflowWrap:"anywhere"}}>{wheels.map(w=>w.name).join("、")}</small>
       <details><summary>查看所需安装包</summary>
        {info.requirements?.[kind]?.map(n=><div style={{overflowWrap:"anywhere"}} key={n}>{n}</div>)}
        <small>仅选择可信文件。未提供的安装包和其他依赖仍需联网。</small>
       </details>
       <small>{source==="mirror"?(kind==="rocm"?"使用 ROCm 镜像":"下载前自动测速"):"使用官方源"}，下载期间不自动换源。</small>
     </>}
     <button disabled={kind==="external"&&!path.trim()} style={{background:"var(--purple)",color:"white"}} onClick={()=>run(false)}>
      {download?(wheels.length?"安装并启用":"下载安装并启用"):"验证并启用"}
     </button>
    </fieldset>}
    {info&&(info.busy||info.logs?.length||error||details)?<section style={{padding:12,background:"#f4f6ff",borderRadius:12,overflowWrap:"anywhere"}}>
     <div className="row"><strong>环境安装与验证</strong><button onClick={()=>show(!details)}>{details?"收起详情":"查看详情"}</button></div>
     <p role="status">{stopping&&info.busy?"正在取消…":info.message}</p>
     {info.busy&&info.provider&&<small>下载源 · {info.provider}</small>}
     {info.busy&&info.speed>0&&info.total>info.done&&<div>
       {info.speed<1e6?(info.speed/1e3).toFixed(1)+" KB/s":(info.speed/1e6).toFixed(2)+" MB/s"} · 当前文件预计剩余 {Math.floor(eta/60)} 分 {eta%60} 秒
     </div>}
     {info.busy&&info.cancellable&&<button disabled={stopping} onClick={cancel}>取消任务</button>}
     {info.busy&&info.speed===0&&info.total>info.done&&<small>等待传输数据，正在估算剩余时间…</small>}
     {info.busy&&info.done>0&&<>{(info.done/1e6).toFixed(1)} MB {info.total>0&&<> / {(info.total/1e6).toFixed(1)} MB · {Math.floor(info.done*100/info.total)}%</>}
       <progress style={{width:"100%"}} value={info.total?info.done:undefined} max={info.total||1}/></>}
     {error&&<p role="alert" style={{color:"#ad361c"}}>{error}</p>}
     {details&&!!info.logs?.length&&<pre ref={el=>{if(el&&busy)el.scrollTop=el.scrollHeight}} style={{maxHeight:165,overflow:"auto",whiteSpace:"pre-wrap",fontSize:12}}>{info.logs.join("\n")}</pre>}
    </section>:error?<p role="alert" style={{overflowWrap:"anywhere",color:"#ad361c"}}>{error}</p>:<p>{info?.message||(busy?"正在检测…":"")}</p>}
  </dialog>
 </>
}
