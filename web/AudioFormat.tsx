import type { Media } from "./api";

const formats = {
  original: "跟随原始格式",
  flac: "FLAC 无损",
  wav: "WAV 无损 · 24 bit",
  mp3: "MP3 · 320 kbps",
  aac: "AAC · 256 kbps（M4A）",
};

export function AudioFormat({ files, value, change, batch = false, disabled = false }: {
  files: Media[];
  value: string;
  change: (format: string) => void;
  batch?: boolean;
  disabled?: boolean;
}) {
  if (files.some(f => !f.exports)) return <small>当前服务仅支持 WAV，请使用新版服务。</small>;
  const profiles = files.map(f => f.exports![value]);
  const total = (key: "low" | "high") => {
    const bytes = profiles.reduce((sum, p) => sum + p[key], 0);
    return bytes < 100000 ? (bytes / 1000).toFixed(1) + " KB" : (bytes / 1000000).toFixed(1) + " MB";
  };
  const low = total("low"), high = total("high");
  const details = [...new Set(profiles.map(p => p.detail))];
  return <>
    <div className="bar">
      <label>音频格式
        <select value={value} disabled={disabled} onChange={e => change(e.target.value)}>
          {Object.entries(formats).map(([id, title]) => <option key={id} value={id}>{title}</option>)}
        </select>
      </label>
      {files.length > 0 && <b style={{color: "var(--mint)"}} aria-live="polite">
        {batch ? "预计合计" : "预计大小"} {low === high ? low : low + " – " + high}
      </b>}
    </div>
    {value === "original" && <small>
      {details.length > 0 && details.join("、") + "。"}
      尽量匹配原始音频的格式和码率。有损音频需重新编码，可能有轻微音质损失。
    </small>}
  </>;
}
