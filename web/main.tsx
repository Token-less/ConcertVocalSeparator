import { Phone } from "./Phone";
import { VoicePicker, Selection } from "./VoicePicker";
import { AudioFormat } from "./AudioFormat";
import { Batch } from "./Batch";
import { match, Decision } from "./match";
import { Timeline } from "./Timeline";
import { useState, useRef, useEffect } from "react";
import { createRoot } from "react-dom/client";
import { AudioLines, Upload, Download, X, Play, Film } from "lucide-react";
import { api, upload, request, choose as pickFiles, LocalFile } from "./api";
import {
  Row,
  Choice,
  Patch,
  full,
  initial,
  paired,
  needsProcessing,
  changedRange,
  plan,
  url,
  processBatch,
  tracks,
} from "./session";
import "./style.css";
import { Runtime } from "./Runtime";
import { Storage } from "./Storage";

export function Mixer({
  value,
  set,
  two,
}: {
  value: Choice;
  set: (c: Choice) => void;
  two: boolean;
}) {
  return (
    <div className="bar">
      {two && (
        <select
          aria-label="保留人声"
          value={value.target}
          onChange={(e) =>
            set({

              target: e.target.value as Choice["target"],
            })
          }
        >
          <option value="A">保留上方试听人声</option>
          <option value="B">保留下方试听人声</option>
        </select>
      )}
    </div>
  );
}
type Props = {
  showVideo: boolean;
  row: Row;
  patch: Patch;

  remove: () => void;
  replace: (file: LocalFile) => void;
  busy: boolean;
  model: "unmixx" | "mel";
  musicTool: boolean;
  choices: Decision[];
  waiting: boolean;
};
function Card({
  showVideo,
  row: r,
  patch,
  remove,
  replace,
  busy,
  model,
  musicTool,
  waiting,
  choices,
}: Props) {
  const player = useRef<HTMLAudioElement>(null);
  const picture = useRef<HTMLVideoElement>(null);
  useEffect(() => {
    const a = player.current,
      v = picture.current;
    if (!a || !v) return;
    function sync() {
      if (!a || !v || !v.readyState || !Number.isFinite(a.currentTime)) return;
      if (
        Math.abs(v.currentTime - a.currentTime) >
        (a.paused || a.seeking ? 0.035 : 0.18)
      )
        v.currentTime = a.currentTime;
      v.playbackRate = a.playbackRate;
      if (a.paused || a.seeking) v.pause();
      else if (v.paused) v.play().catch(() => {});
    }
    const events = [
      "timeupdate",
      "play",
      "playing",
      "pause",
      "seeking",
      "seeked",
      "ratechange",
      "ended",
      "emptied",
    ];
    events.forEach((n) => a.addEventListener(n, sync));
    v.addEventListener("loadeddata", sync);
    sync();
    return () => {
      events.forEach((n) => a.removeEventListener(n, sync));
      v.removeEventListener("loadeddata", sync);
      v.pause();
    };
  }, [showVideo]);
  const position = useRef(0),
    playing = useRef(false);
  const stale = changedRange(r);
  const skip = !needsProcessing(r) || stale;
  const signature = waiting ? "" : plan(r, choices);
  const ready = !waiting && !skip && !!r.token && signature === r.signature;
  const mel = r.result?.model === "mel";
  const [mixPercent, showMix] = useState<number>();
  const [mixError, failMix] = useState("");
  useEffect(() => {
    if (!signature || ready || r.progress) return;
    let active = true,
      timer = 0;
    showMix(undefined);
    failMix("");
    const id = setTimeout(async () => {
      const key = Date.now().toString(36) + Math.random().toString(36).slice(2);
      async function poll() {
        try {
          const { percent } = await request("/" + r.id + "/mixing/" + key);
          if (active && percent != null) showMix(percent);
        } catch {
          /* The edit response reports render failures. */
        }
        if (active) timer = window.setTimeout(poll, 300);
      }
      timer = window.setTimeout(poll, 300);
      try {
        const { token } = await request(
          "/edit?prepare=" + key,
          JSON.parse(signature),
        );
        if (active) patch({ signature, token });
      } catch (e) {
        if (active) failMix(String(e));
      } finally {
        active = false;
        clearTimeout(timer);
      }
    }, 200);
    return () => {
      active = false;
      clearTimeout(id);
      clearTimeout(timer);
    };
  }, [signature, ready, r.progress]);
  const mixing = !!signature && !ready && !r.progress && !mixError;
  const status =
    r.progress ||
    (mixing ? (r.result?.musicOnly ? "2/2 · 生成伴奏" : mel ? "2/2 · 生成人声音轨" : "3/3 · 正在混音") : "");
  const percent = r.progress ? r.percent : mixPercent;
  const [format, setFormat] = useState("original");
  const [simple, setSimple] = useState(true);
  const compact = !!r.result && !mel && simple;
  const track = compact ? "mix" : r.track;
  const target = choices[r.spans.findIndex((s) => !s.keep && !s.music)]?.target ?? "A";
  const legacyTrack = track === "kept" ? target
    : track === "suppressed" ? (target === "A" ? "B" : "A") : track;
  const src = !waiting && !skip && r.token ? url(r, r.roleTracks ? track : legacyTrack) : api + "/" + r.id + "/source";
  const two = paired(r);
  return (
    <article>
      <div className="row">
        <h3>{r.name}</h3>
        <small>
          {!r.result && !r.progress && (
            <span style={{ color: "var(--mint)" }}>提取完成 · </span>
          )}
          {r.duration.toFixed(1)} 秒 · {r.rate} Hz
        </small>
        <button className="link" disabled={busy} onClick={async()=>{
          const [file]=await pickFiles(); if(file)replace(file);
        }}>更换</button>
        <button aria-label="移除" disabled={busy} onClick={remove}>
          <X />
        </button>
      </div>
      {showVideo && r.video && (
        <video
          ref={picture}
          muted
          playsInline
          preload="auto"
          title="点击播放或暂停当前音轨"
          onClick={() => {
            const a = player.current;
            if (a?.paused) a.play().catch(() => {});
            else a?.pause();
          }}
          src={api + "/" + r.id + "/source?video=true"}
        />
      )}
      <Timeline
        mixing={mixing}
        row={r}
        player={player}
        patch={patch}
        musicTool={musicTool}
        melMode={model === "mel"}
        extra={(s, i) =>
          !waiting && !skip &&
          r.result &&
          !compact &&
          !mel &&
          r.spans.length > 1 && (
            <details>
              <summary>
                单段保留人声
                {s.choice ? " · 已独立设置" : ""}
              </summary>
              <Mixer
                two={two}
                value={choices[i]}
                set={(choice) =>
                  patch({
                    spans: r.spans.map((item, k) =>
                      i === k ? { ...item, choice } : item,
                    ),
                  })
                }
              />
              <button
                onClick={() =>
                  patch({
                    spans: r.spans.map((item, k) =>
                      i === k ? { ...item, choice: undefined } : item,
                    ),
                  })
                }
              >
                跟随整条
              </button>
            </details>
          )
        }
      />
      <div className="bar">
        {stale && needsProcessing(r) && !r.progress && (
          <small>处理范围已改变，请点击「开始处理」生成新结果。</small>
        )}
        {status ? (
          <div role="status" style={{ width: "100%" }}>
            <div className="row">
              <b>{status}</b>
              {percent != null && <b>{percent}%</b>}
            </div>
            {!status.startsWith("排队中") && (
              <progress
                aria-label={status}
                style={{ width: "100%" }}
                value={percent}
                max={100}
              />
            )}
          </div>
        ) : ready && !r.error ? (
          <b style={{ color: "var(--mint)" }}>处理完成 · 100%</b>
        ) : null}
        {!skip && !ready && !r.progress && <strong>{mixError}</strong>}
        {needsProcessing(r) && <strong>{r.error}</strong>}
      </div>
      {!waiting && !skip && r.result && (
        <section>
          <div className="row">
            <h3>{r.result.musicOnly ? "仅保留伴奏" : mel ? "人声与伴奏" : "分离结果"}</h3>
            {!mel && (
              <label>
                <input
                  type="checkbox"
                  checked={simple}
                  onChange={(e) => setSimple(e.target.checked)}
                />
                仅显示处理后结果
              </label>
            )}
            <small>
              {mel
                ? "MelBand"
                : "UNMIXX · 双人齐唱"}
            </small>
          </div>
          {!compact && (
            <>
              <div className="bar">
                {Object.entries(tracks)
                  .filter(([key]) =>
                    r.result?.musicOnly ? ["original", "music"].includes(key) : mel
                      ? ["original", "vocals", "music"].includes(key)
                      : key !== "suppressed" || two,
                  )
                  .map(([key, text]) => (
                    <button
                      className={track === key ? "active" : ""}
                      key={key}
                      onClick={() => patch({ track: key })}
                    >
                      {text}
                    </button>
                  ))}
              </div>
            </>
          )}{" "}
        </section>
      )}
      <audio
        ref={player}
        hidden
        preload="metadata"
        src={src}
        onTimeUpdate={(e) => {
          if (e.currentTarget.readyState)
            position.current = e.currentTarget.currentTime;
        }}
        onPlay={() => (playing.current = true)}
        onPause={(e) => {
          if (e.currentTarget.readyState) playing.current = false;
        }}
        onLoadedMetadata={(e) => {
          const el = e.currentTarget;
          el.currentTime = Math.min(position.current, el.duration);
          if (playing.current) el.play().catch(() => {});
        }}
      />
      {ready && <AudioFormat files={[r]} value={format} change={setFormat} />}
      {ready && (
        <div className="bar">
          <a href={src + "?download=true&audio=" + format}>
            <Download />
            下载{tracks[track as keyof typeof tracks]}
          </a>
          {r.video && (
            <a href={src + "?download=true&video=true"}>
              <Film />
              导出当前音轨视频
            </a>
          )}
        </div>
      )}
    </article>
  );
}
function App() {
  const [guide, showGuide] = useState(false);
  const [showVideo, setVideo] = useState(true);
  useEffect(()=>{request("/video-preview").then(setVideo).catch(()=>{})},[]);

  const [imports, setImports] = useState<
    { name: string; state: "waiting" | "active" | "done" | "failed" }[]
  >([]);
  const activeIndex = imports.findIndex((item) => item.state === "active");
  const [rows, setRows] = useState<Row[]>([]),
    [busy, setBusy] = useState(false),
    [loading, setLoading] = useState(false),
    [error, setError] = useState("");
  const [mel, setMel] = useState(false);
  const stop = useRef(false);
  const [unify, setUnify] = useState(true),
    [selected, setSelected] = useState<Record<string, Selection | undefined>>({});
  const pairs = rows.filter(
    (r) => needsProcessing(r) && !changedRange(r) && paired(r),
  );
  const [voice,setVoice] = useState("cam");
  const [available,setAvailable]=useState<string[]>(["cam"]);
  const [voicePending,setVoicePending]=useState(false);
  const [voiceError,setVoiceError]=useState("");
  const [voiceMessage,setVoiceMessage]=useState("");
  const [matched,setMatched]=useState("");
  const [retry,retryVoice]=useState(0);
  const runs=JSON.stringify(Object.fromEntries(pairs.map(r=>[r.id,r.result!.run])));
  const voiceKey=voice+runs;
  const voiceReady=available.includes(voice);
  useEffect(()=>{
    request("/voices").then(r=>setAvailable(r.ready)).catch(e=>setVoiceError(String(e)));
  },[]);
  async function removeVoice(name:string){
    setLoading(true);
    setError("");
    try{
      await request("/models/"+name+"/remove",{});
      setAvailable(old=>old.filter(n=>n!==name));
      setVoice("cam");setVoiceError("");setVoiceMessage("");
    }catch(e){setError(String(e))}
    finally{setLoading(false)}
  }
  async function downloadVoice(){
    setVoicePending(true);setVoiceError("");
    try{
      let status=await request("/voices/"+voice+"/install",{});
      while(status.busy){
        setVoiceMessage(status.message);
        await new Promise(done=>setTimeout(done,700));
        status=await request("/voices");
      }
      if(status.error)throw Error(status.error);
      setAvailable(status.ready);
    }catch(e){setVoiceError(String(e))}
    finally{setVoiceMessage("");setVoicePending(false)}
  }
  useEffect(()=>{
    if(busy||!pairs.length||!voiceReady||voiceKey===matched)return;
    let live=true;
    setVoicePending(true);setVoiceError("");setVoiceMessage("正在提取音色特征…");
    request("/voices/"+voice+"/compare",JSON.parse(runs)).then(result=>{
      if(!live)return;
      setRows(old=>old.map(r=>r.result&&result[r.id]?{...r,result:{...r.result,profiles:result[r.id]}}:r));
      setMatched(voiceKey);
      setSelected({});
    }).catch(e=>{if(live)setVoiceError(String(e))}).finally(()=>{
      if(live){setVoiceMessage("");setVoicePending(false)}
    });
    return ()=>{live=false};
  },[busy,voiceKey,voiceReady,retry]);
  const [emptyNotice, showEmpty] = useState(false);
  useEffect(() => {
    if (rows.some(needsProcessing) || !rows.length) showEmpty(false);
  }, [rows]);
  const group = (row: Row) => unify ? "all" : row.id;
  function selection(row: Row) {
    if(voiceKey!==matched)return undefined;
    const value = selected[group(row)];
    return value && pairs.some(r => r.result?.run === value.sample.row.result?.run)
      ? value : undefined;
  }
  function waiting(row: Row) {
    return paired(row) && !changedRange(row) && needsProcessing(row) && !selection(row);
  }
  function decisions(row: Row) {
    const value = selection(row);
    return match(row, value?.sample, value?.choice ?? initial);
  }
  function choose(key: string, value?: Selection) {
    if (!value) setRows(list => list.map(r => group(r) !== key ? r : ({
      ...r, spans: r.spans.map(s => ({ ...s, choice: undefined })),
    })));
    setSelected(old => ({ ...old, [key]: value }));
  }
  const [musicTool, setMusicTool] = useState(false);
  const disabled = busy || loading || voicePending;
  function patch(id: string, changes: Partial<Row>) {
    setRows((list) =>
      list.map((row) => (row.id === id ? { ...row, ...changes } : row)),
    );
  }
  useEffect(()=>{
    window.processing=disabled;
    window.pywebview?.api?.processing?.(disabled);
  },[disabled]);
  useEffect(()=>{
    window.desktopDrop=files=>{if(files.length) add(files);else setError("无法读取拖入文件，请点击选择文件")};
  });
  async function add(files: LocalFile[], replace?: string) {
    if (disabled) return;
    setLoading(true);
    setError("");
    setImports(files.map((file) => ({ name: file.name, state: "waiting" })));
    for (const [index, file] of files.entries()) {
      const update = (state: "active" | "done" | "failed") =>
        setImports((list) =>
          list.map((item, i) => (i === index ? { ...item, state } : item)),
        );
      update("active");
      try {
        const m = await upload(file);
        const row = { ...m, spans: full(m), track: "original" };
        setRows((list) =>
          replace
            ? list.map((r) => (r.id === replace ? row : r))
            : [...list, row],
        );
        update("done");
      } catch (e) {
        update("failed");
        setError((old) => old + " " + file.name + " " + String(e));
      }
    }
    setImports([]);
    setLoading(false);
  }
  const requireModel = !mel && rows.some(r => r.spans.some(s => !s.keep && !s.music));
  async function run(all: Row[]) {
    const list = all.filter(needsProcessing);
    if (!list.length) {
      setError("");
      showEmpty(true);
      return;
    }
    if (!mel && list.some(r => !r.musicRegions && r.spans.some(s => s.music))) {
      setError("当前服务不支持红色选区，请启动新版服务");
      return;
    }
    setSelected({});
    stop.current = false;
    setBusy(true);
    setError("");
    try {
      await processBatch(list, mel ? "mel" : "unmixx", patch, stop);
    } finally {
      setBusy(false);
    }
  }
  return (
    <main
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.preventDefault();

      }}
    >
      <header className="row">
        <AudioLines />
        <h2>AI 演唱会歌声分离</h2>
        <span>人声与伴奏分离</span>
        <button
          style={{ marginLeft: "auto" }}
          aria-expanded={guide}
          aria-controls="guide"
          onClick={() => showGuide(!guide)}
        >
          {guide ? "收起说明" : "使用说明"}
        </button>
        <Runtime />
        <Storage processing={disabled} />
      </header>
      <article id="guide" hidden={!guide}>
        <h3>使用说明</h3>
        <ol>
          <li><b>导入素材</b>　点击或拖入一个或多个音视频文件。视频会自动提取音轨。</li>
          <li><b>选择功能</b>　演唱会跟唱可选「分离歌唱人声」，推荐使用 UNMIXX 双人齐唱，实测有效果。只需要人声或伴奏时，选「仅分离人声与伴奏」。</li>
          <li><b>标记范围</b>　默认保留原声。紫色「分离歌唱人声」用于合唱，红色「仅保留伴奏」去掉全部人声并跳过双人分离。选择标记工具后，点击波形定位，按 M 标记入点，移到结束位置再按 M标记出点。不同颜色可以覆盖，同色相连自动合并。空格播放或暂停，也可直接点标记按钮。拖动分界线调整范围，点 × 恢复该段原声。</li>
          <li><b>开始处理</b>　先选一小段跟唱试听，尽量避开独唱。点击「开始处理」后按顺序处理已标记的素材。需要修改时，点「重新编辑范围」并重新处理。</li>
          <li><b>选择保留人声</b>　试听两路人声，在歌手那一路点击「保留此人声」。音色匹配默认使用 CAM++，用于选择每段保留的音轨。每次分离后比较两路完整人声与所选音色的相似度，将与歌手相似度更高的一路与伴奏混合。</li>
          <li><b>导出</b>　试听处理后混音，勾选素材后导出音频或视频。</li>
        </ol>
      </article>
      <label className="drop" onClick={async()=>{if(!disabled){const files=await pickFiles(true);if(files.length)add(files)}}}>
        <Upload />
        {activeIndex >= 0
          ? "正在提取音轨 · 第 " +
            (activeIndex + 1) +
            " / " +
            imports.length +
            " 条"
          : loading
            ? "正在提取音轨…"
            : "拖入视频或音频，或点击选择文件"}
      </label>
      <Phone disabled={disabled} receive={m=>setRows(list=>list.some(r=>r.id===m.id)?list:
        [...list,{...m,spans:full(m),track:"original"}])}/>
      {imports.length > 0 && (
        <article aria-label="本次导入" aria-live="polite">
          {imports.map(({ name, state }, i) => (
            <div className="row" key={i}>
              <span style={{ overflowWrap: "anywhere", flex: "1 1 140px" }}>
                {i + 1}. {name}
              </span>
              {state === "active" ? (
                <b>正在提取音轨</b>
              ) : state === "done" ? (
                <small style={{ color: "var(--mint)" }}>提取完成</small>
              ) : state === "failed" ? (
                <strong>提取失败</strong>
              ) : (
                <small>等待提取音轨</small>
              )}
            </div>
          ))}
        </article>
      )}
      <article>
        <div className="bar">
          <b>处理方式</b>
          <label>
            <input type="radio" checked={!mel} onChange={() => setMel(false)} />
            分离歌唱人声
          </label>
          <label>
            <input type="radio" checked={mel} onChange={() => setMel(true)} />
            仅分离人声与伴奏
          </label>
        </div>
        {!mel && (
          <>
            <div className="bar">
                <b>音色匹配模型</b>
                <select aria-label="音色匹配模型" value={voice} disabled={disabled}
                  onChange={e=>{setVoice(e.target.value);setVoiceError("");}}>
                  {Object.entries({cam:"CAM++（推荐）",ecapa:"ECAPA-TDNN",wavlm:"WavLM"}).map(([key,title])=>
                    <option key={key} value={key}>{title}{available.includes(key)?"":"（未下载）"}</option>)}
                </select>
                {voice!=="cam"&&voiceReady&&<button disabled={disabled} onClick={()=>removeVoice(voice)}>删除</button>}
                {!voiceReady&&<button disabled={disabled} onClick={downloadVoice}>下载音色模型</button>}
                {voiceMessage&&<small role="status">{voiceMessage}</small>}
                {voiceError&&<strong>{voiceError}</strong>}
                {voiceError&&voiceReady&&<button disabled={disabled} onClick={()=>retryVoice(n=>n+1)}>重试匹配</button>}
            </div>
            <small>先由 MelBand 分离人声与伴奏，再由 UNMIXX 分离两路歌声。</small>
          </>
        )}
      </article>
      {!!rows.length && !mel && (
        <div className="bar tools">
          <b>标记工具</b>
          <label className="process">
            <input type="radio" checked={!musicTool} onChange={() => setMusicTool(false)} />
            分离歌唱人声
          </label>
          <label className="music-only">
            <input type="radio" checked={musicTool} onChange={() => setMusicTool(true)} />
            仅保留伴奏
          </label>
        </div>
      )}
      <strong>{emptyNotice ? "没有需要处理的区间" : error}</strong>
      <div className="row">
        {!!rows.length && <h3>素材 · {rows.length}</h3>}
        {rows.some((r) => r.video) && (
          <label>
            <input
              type="checkbox"
              checked={showVideo}
              onChange={(e) => {
                setVideo(e.target.checked);
                request("/video-preview?enabled="+e.target.checked,{}).catch(e=>setError(String(e)));
              }}
            />
            显示视频预览
          </label>
        )}
        {rows.length > 0 && (
          <button
            disabled={disabled || (requireModel && !voiceReady)}
            className="primary"
            onClick={() => run(rows)}
          >
            <Play />
            开始处理
          </button>
        )}
        {busy && (
          <button onClick={() => (stop.current = true)}>取消处理</button>
        )}
      </div>
      {!busy && pairs.length > 0 && matched===voiceKey && (
        <article>
          {pairs.length > 1 && <label>
            <input type="checkbox" checked={unify} onChange={e => { setUnify(e.target.checked); setSelected({}); }} />
            自动匹配相同人声
          </label>}
          {(unify ? [pairs] : pairs.map(r => [r])).map(groupRows => {
            const first = groupRows[0];
            const id = group(first);
            return <VoicePicker key={id} rows={groupRows} value={selection(first)}
              change={value => choose(id, value)} />;
          })}
        </article>
      )}
      {rows.map((r) => (
        <Card
          showVideo={showVideo}
          musicTool={!mel && musicTool}
          key={r.id}
          row={r}
          waiting={waiting(r)}
          choices={decisions(r)}
          patch={(c) => patch(r.id, c)}
          busy={disabled}
          model={mel ? "mel" : "unmixx"}
          remove={() => setRows((list) => list.filter((x) => x.id !== r.id))}
          replace={(file) => add([file], r.id)}
        />
      ))}
      <Batch
        rows={rows.filter(
          (r) =>
            needsProcessing(r) &&
            !changedRange(r) &&
            !waiting(r) && r.token &&
            !r.progress &&
            r.signature === plan(r, decisions(r)),
        )}
      />
    </main>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
