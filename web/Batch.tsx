import { AudioFormat } from "./AudioFormat";
import { useState } from "react";
import { Row, url } from "./session";
export function Batch({ rows }: { rows: Row[] }) {
  const [ids, select] = useState<string[]>([]),
    [busy, setBusy] = useState(""),
    [error, setError] = useState("");
  const chosen = rows.filter((r) => ids.includes(r.id));
  const all = chosen.length === rows.length;
  const [format, setFormat] = useState("original");
  const [stem, setStem] = useState("vocals");
  async function download(video: boolean) {
    const files = chosen.filter((r) => !video || r.video);
    const failed: string[] = [];
    setError("");
    for (const [index, row] of files.entries()) {
      setBusy(`正在准备下载 ${index + 1}/${files.length}…`);
      const track = row.result?.musicOnly ? "music" : row.result?.model === "mel" ? stem : "mix";
      const href = url(row, track) + "?download=true&video=" + video + (video ? "" : "&audio=" + format);
      try {
        // Prepare one cached file at a time without buffering it in JavaScript.
        const ready = await fetch(href, { headers: { Range: "bytes=0-0" } });
        await ready.body?.cancel();
        if (!ready.ok) throw Error();
        const link = document.createElement("a");
        link.href = href;
        link.download = "";
        link.click();
      } catch {
        failed.push(row.name);
      }
    }
    setBusy("");
    if (failed.length) setError("下载准备失败，请重试：" + failed.join("、"));
  }
  if (!rows.length) return null;
  return (
    <article>
      <div className="row">
        <h3>批量导出</h3>
        <label>
          <input
            type="checkbox"
            checked={all}
            onChange={() => select(all ? [] : rows.map((r) => r.id))}
          />
          全选（{chosen.length}/{rows.length}）
        </label>
      </div>
      {rows.map((r) => (
        <label key={r.id} style={{ overflowWrap: "anywhere" }}>
          <input
            type="checkbox"
            checked={ids.includes(r.id)}
            onChange={(e) =>
              select(
                e.target.checked
                  ? [...ids, r.id]
                  : ids.filter((id) => id !== r.id),
              )
            }
          />
          {r.name} · {r.result?.musicOnly ? "仅保留伴奏" : r.result?.model === "mel" ? "MelBand" : "处理后混音"}
        </label>
      ))}
      {rows.some((r) => r.result?.model === "mel" && !r.result.musicOnly) && (
        <label>
          仅分离项目导出
          <select value={stem} onChange={(e) => setStem(e.target.value)}>
            <option value="vocals">人声</option>
            <option value="music">伴奏</option>
          </select>
        </label>
      )}
      <AudioFormat files={chosen} value={format} change={setFormat} batch disabled={!!busy} />
      <div className="bar">
        <button
          disabled={!!busy || !chosen.length}
          onClick={() => download(false)}
        >
          导出所选音频
        </button>
        <button
          disabled={!!busy || !chosen.some((r) => r.video)}
          onClick={() => download(true)}
        >
          导出所选视频
        </button>
        {busy}
        <strong>{error}</strong>
      </div>
    </article>
  );
}
