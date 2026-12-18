import { useMemo, useRef, useState } from "react";
import { api } from "./api";
import { Reference, samples } from "./match";
import { Choice, Row } from "./session";

export type Selection = { sample: Reference; choice: Choice };

export function VoicePicker({ rows, value, change }: {
  rows: Row[];
  value?: Selection;
  change: (next?: Selection) => void;
}) {
  const clips = useMemo(() => samples(rows), [rows]);
  const [index, setIndex] = useState(0);
  const playing = useRef<HTMLAudioElement | null>(null);
  const clip = clips[index % clips.length];
  if (!clip) return null;
  if (value) return <div className="bar">
    <b>已选择保留人声</b>
    <span>{value.sample.row.name}</span>
    <button onClick={() => change()}>重新选择保留人声</button>
  </div>;
  const { row, start, end } = clip;
  const from = row.sampleClips ? 0 : start / 10;
  const to = from + (end - start) / 10;
  return <section>
    <div className="row">
      <h3>试听并选择要保留的人声</h3>
      {clips.length > 1 && <button onClick={() => {
        playing.current?.pause();
        setIndex((index + 1) % clips.length);
      }}>换一段试听</button>}
    </div>
    <p>{row.name} · {(start/10).toFixed(1)} – {(end/10).toFixed(1)} 秒</p>
    {(["A", "B"] as const).map((target) => (
      <div className="bar audition" key={row.id + start + target}>

        <audio controls preload="metadata" aria-label="试听分离人声"
          src={row.sampleClips
            ? api + "/sample/" + row.id + "/" + row.result!.run + "/" + target + "?start=" + start + "&ticks=" + (end-start)
            : api + "/" + row.id + "/" + row.result!.run + "/" + target + "#t=" + start/10 + "," + end/10}
          onLoadedMetadata={e => { e.currentTarget.currentTime = from; }}
          onPlay={e => {
            const el = e.currentTarget;
            if (playing.current !== el) playing.current?.pause();
            playing.current = el;
            if (el.currentTime < from || el.currentTime >= to - 0.04) el.currentTime = from;
          }}
          onSeeking={e => {
            const el = e.currentTarget;
            if (el.currentTime < from - 0.01 || el.currentTime > to + 0.01) el.currentTime = from;
          }}
          onTimeUpdate={e => {
            const el = e.currentTarget;
            if (!el.paused && el.currentTime >= to) el.pause();
          }} />
        <button className="primary" onClick={() => {
          playing.current?.pause();
          change({ sample: clip, choice: { target } });
        }}>保留此人声</button>
      </div>
    ))}
    <small>选择想要保留的声音，例如歌手。两路听不清时可换段试听。</small>
  </section>;
}
