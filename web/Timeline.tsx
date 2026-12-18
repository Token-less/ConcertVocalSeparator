import {
  useMemo,
  useRef,
  useState,
  useEffect,
  RefObject,
  PointerEvent,
} from "react";
import { Row, Span, Patch } from "./session";
const time = (tick: number) => (tick / 10).toFixed(1);
function merge(parts: Span[]) {
  const result: Span[] = [];
  for (const part of parts) {
    const prev = result.at(-1);
    if (
      prev &&
      prev.end === part.start &&
      prev.keep === part.keep &&
      !!prev.music === !!part.music &&
      prev.unmarked === part.unmarked &&
      prev.choice?.target === part.choice?.target
    )
      result[result.length - 1] = { ...prev, end: part.end };
    else result.push(part);
  }
  return result;
}
function paint(list: Span[], a: number, b: number, music: boolean) {
  const start = Math.min(a, b),
    end = Math.max(a, b);
  if (start === end) return list;
  return merge(
    list.flatMap((s) => {
      if (s.end <= start || s.start >= end || (!s.keep && !!s.music === music))
        return [s];
      return [
        { ...s, end: start },
        { start: Math.max(s.start, start), end: Math.min(s.end, end), keep: false, music },
        { ...s, start: end },
      ].filter((v) => v.end > v.start);
    }),
  );
}
let active: HTMLElement | null = null;
type Props = {
  row: Row;
  patch: Patch;
  player: RefObject<HTMLAudioElement | null>;
  musicTool: boolean;
  melMode: boolean;
  mixing: boolean;
  extra: (span: Span, i: number) => React.ReactNode;
};
export function Timeline({ row, patch, player, musicTool, melMode, extra, mixing }: Props) {
  const purple = melMode ? "分离人声与伴奏" : "分离歌唱人声";
  const label = (s: Span) => s.keep ? "保留原声" : s.music ? "仅保留伴奏" : purple;
  const color = (s: Span) => s.keep ? "unmarked" : s.music ? "music-only" : "process";
  const [editing, setEditing] = useState(false);
  const [onlyProcessed, setOnlyProcessed] = useState(true);
  const processing = !!row.progress;
  const locked = processing || (!!row.result && !editing);
  const reviewing = locked && !processing && !!row.result;
  const filtered = reviewing && onlyProcessed;
  useEffect(() => {
    setOnlyProcessed(true);
  }, [row.result]);
  useEffect(() => {
    if (processing) setEditing(false);
  }, [processing, row.result]);
  useEffect(() => {
    if (locked) {
      setEntry(undefined);
      setDrag(null);
      setMessage("");
      limit.current = undefined;
    }
  }, [locked]);
  const spans = row.spans,
    total = spans[spans.length - 1].end;
  const [drag, setDrag] = useState<{
    a: number;
    b: number;
    edge: number;
  } | null>(null);
  const [entry, setEntry] = useState<number>();
  const [message, setMessage] = useState("");
  const [zoom, setZoom] = useState(1);
  const scale = (n: number) => setZoom(Math.min(64, Math.max(1, n)));
  const [running, setRunning] = useState(false);
  function toggle() {
    const a = player.current;
    if (a?.paused) a.play().catch(() => setMessage("无法播放当前音轨"));
    else a?.pause();
  }
  const limit = useRef<number | undefined>(undefined);
  const waveform = useMemo(
    () => row.peaks.map((v, i) => "M" + i + " " + -v + "V" + v).join(""),
    [row.peaks],
  );
  function audition(s: Span) {
    seek(s.start);
    limit.current = s.end / 10;
    player.current?.play().catch(() => setMessage("无法试听该段"));
  }
  const [hover, setHover] = useState<number>();
  const [cursor, setCursor] = useState(0);
  useEffect(() => {
    const el = player.current;
    if (!el) return;
    let frame = 0;
    const clips = spans.filter((s) => !s.keep);
    function update(event?: Event) {
      cancelAnimationFrame(frame);
      if (limit.current != null && el!.currentTime >= limit.current) {
        const end = limit.current;
        limit.current = undefined;
        el!.pause();
        el!.currentTime = Math.min(end, el!.duration);
      }
      if (
        filtered &&
        clips.length &&
        !el!.paused &&
        el!.readyState &&
        limit.current == null
      ) {
        const audio = el!;
        const pos = audio.currentTime;
        const next = clips.find(
          (s) => pos < (s.end === total ? audio.duration : s.end / 10),
        );
        if (next) {
          if (pos < next.start / 10) audio.currentTime = next.start / 10;
        } else if (event?.type === "play") {
          audio.currentTime = clips[0].start / 10;
        } else {
          audio.pause();
          audio.currentTime = Math.min(
            audio.duration,
            clips[clips.length - 1].end / 10,
          );
        }
      }
      setCursor(current());
      setRunning(!el!.paused);
      if (!el!.paused) frame = requestAnimationFrame(() => update());
    }
    const events = [
      "play",
      "playing",
      "pause",
      "seeking",
      "seeked",
      "timeupdate",
    ];
    update();
    events.forEach((n) => el.addEventListener(n, update));
    return () => {
      events.forEach((n) => el.removeEventListener(n, update));
      cancelAnimationFrame(frame);
    };
  }, [filtered, spans]);
  const pct = (x: number) => (x / total) * 100 + "%";
  const [history, record] = useState<Span[][]>([]);
  function undo() {
    if (locked) return;
    setMessage("");
    if (entry != null) {
      setEntry(undefined);
      return;
    }
    const last = history.at(-1);
    if (last) {
      select(undefined);
      patch({ spans: last });
      record(history.slice(0, -1));
    }
  }
  function apply(next: Span[]) {
    if (locked) return;
    const parts = merge(next);
    if (JSON.stringify(parts) !== JSON.stringify(spans)) {
      record([...history, spans]);
      patch({ spans: parts });
    }
    setMessage("");
  }
  function boundary(i: number, tick: number) {
    if (i < 1 || i >= spans.length) return;
    const point = Math.max(
      spans[i - 1].start + 1,
      Math.min(spans[i].end - 1, tick),
    );
    apply(
      spans.map((s, k) =>
        k === i
          ? { ...s, start: point }
          : k === i - 1
            ? { ...s, end: point }
            : s,
      ),
    );
  }
  function at(e: PointerEvent<HTMLDivElement>) {
    const rect = e.currentTarget.getBoundingClientRect();
    return Math.min(
      total,
      Math.max(0, Math.round(((e.clientX - rect.left) * total) / rect.width)),
    );
  }
  function current() {
    return Math.min(total, Math.round((player.current?.currentTime || 0) * 10));
  }
  function seek(t: number) {
    limit.current = undefined;
    if (player.current) player.current.currentTime = t / 10;
    setCursor(t);
  }
  function mark() {
    if (locked) return;
    const point = current();
    if (entry == null) {
      setEntry(point);
      setMessage("");
      return;
    }
    if (entry === point) {
      setMessage("请移到另一个位置再标记");
      return;
    }
    apply(paint(spans, entry, point, musicTool));
    setEntry(undefined);
  }
  useEffect(() => {
    const el = player.current,
      card = el?.closest("article");
    if (!card) return;
    const activate = () => {
      active = card;
    };
    if (!active?.isConnected) activate();
    const key = (e: KeyboardEvent) => {
      if (
        active !== card ||
        e.repeat ||
        e.defaultPrevented ||
        e.ctrlKey ||
        e.altKey ||
        e.metaKey ||
        e.isComposing
      )
        return;
      if (
        (e.target as HTMLElement)?.closest(
          "input,select,textarea,[contenteditable=true]",
        )
      )
        return;
      if (e.code === "Space") {
        e.preventDefault();
        toggle();
      }
      if (e.code === "KeyM") {
        e.preventDefault();
        mark();
      }
    };
    function exclusive() {
      document.querySelectorAll("audio").forEach((other) => {
        if (other !== el) other.pause();
      });
    }
    el?.addEventListener("play", exclusive);
    card.addEventListener("pointerdown", activate, true);
    card.addEventListener("focusin", activate);
    el?.addEventListener("play", activate);
    window.addEventListener("keydown", key);
    return () => {
      el?.removeEventListener("play", exclusive);
      card.removeEventListener("pointerdown", activate, true);
      card.removeEventListener("focusin", activate);
      el?.removeEventListener("play", activate);
      window.removeEventListener("keydown", key);
    };
  }, [entry, spans, musicTool, locked]);
  const [expanded, expand] = useState(true);
  const [selected, select] = useState<number>();
  const focus = selected == null ? undefined : spans[selected];
  const marked = spans.some((s) => !s.unmarked);
  const rail = useRef<HTMLDivElement>(null);
  const [railWidth, setRailWidth] = useState(0);
  useEffect(() => {
    const el = rail.current;
    if (!el) return;
    const observer = new ResizeObserver(([entry]) =>
      setRailWidth(entry.contentRect.width),
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [marked, expanded]);
  const layout = useMemo(() => {
    const ends: number[] = [];
    const items = spans.map((s) => {
      if (s.unmarked || locked || !railWidth) return null;
      const center = ((s.start + s.end) * railWidth) / (2 * total);
      const left = Math.max(0, Math.min(railWidth - 28, center - 14));
      let lane = ends.findIndex((end) => end <= left);
      if (lane < 0) lane = ends.length;
      ends[lane] = left + 30;
      return { left, bottom: lane * 30 };
    });
    return { items, height: Math.max(1, ends.length) * 30 };
  }, [spans, railWidth, total, locked]);
  function clearMarks() {
    apply([{ start: 0, end: total, keep: true, unmarked: true }]);
    setEntry(undefined);
    select(undefined);
  }

  function remove(i: number) {
    if (spans.length === 1) {
      clearMarks();
      return;
    }
    apply(spans.map((s, k) => k === i
      ? { start: s.start, end: s.end, keep: true, unmarked: true }
      : s));
    select(undefined);
  }
  function caption(s: Span) {
    return (
      label(s) + " " +
      time(s.start) +
      "–" +
      time(s.end) +
      " 秒"
    );
  }
  function field(i: number, t: number) {
    return (
      <input
        key={i + "-" + t}
        aria-label={i + " 时间（秒）"}
        type="number"
        step=".1"
        defaultValue={time(t)}
        disabled={!i || i === spans.length}
        onKeyDown={(e) => {
          if (e.key === "Enter") e.currentTarget.blur();
        }}
        onBlur={(e) => {
          const x = e.target.valueAsNumber;
          e.target.value = time(t);
          if (Number.isFinite(x)) boundary(i, Math.round(x * 10));
        }}
      />
    );
  }
  return (
    <section className="timeline-panel">
      <div className="bar timeline-tools">
        <button
          className="range-toggle"
          aria-expanded={expanded}
          onClick={() => expand(!expanded)}
        >
          {expanded ? "▾" : "▸"} 处理范围 · {time(total)} 秒
        </button>
        {expanded && (
          <>
            <button className="primary" onClick={toggle}>
              {running ? "暂停" : "播放"}
            </button>
            <b>{time(cursor)} 秒</b>
            {reviewing && (
              <label>
                <input
                  type="checkbox"
                  checked={onlyProcessed}
                  onChange={(e) => {
                    limit.current = undefined;
                    setOnlyProcessed(e.target.checked);
                    e.target.blur();
                  }}
                />
                仅播放处理片段
              </label>
            )}
            {locked ? (
              !processing &&
              !mixing && (
                <button onClick={() => setEditing(true)}>重新编辑范围</button>
              )
            ) : (
              <>
                <button
                  className={musicTool ? "music-only" : "process"}
                  onClick={mark}
                >
                  {entry == null ? "添加入点" : "添加出点"}（M）
                </button>

                <button
                  disabled={!history.length && entry == null}
                  onClick={undo}
                >
                  撤销
                </button>
                <button
                  onClick={() => {
                    apply(paint(spans, 0, total, musicTool));
                    setEntry(undefined);
                    select(undefined);
                  }}
                >
                  标记整段
                </button>
                <button onClick={clearMarks}>清除标记</button>
              </>
            )}
            <div className="zoom-tools">
              {" "}
              <button onClick={() => scale(zoom / 2)}>−</button>
              <input
                aria-label="时间轴缩放"
                type="range"
                min="1"
                max="64"
                value={zoom}
                onChange={(e) => scale(+e.target.value)}
              />
              <button onClick={() => scale(zoom * 2)}>＋</button>
              <button
                title="缩放至完整时间轴，不改变处理范围"
                onClick={() => scale(1)}
              >
                时间轴全览
              </button>
              <span>{zoom}×</span>
            </div>
          </>
        )}
      </div>
      <div hidden={!expanded}>
        {entry != null && <b>入点：{time(entry)} 秒，再次标记添加出点。</b>}{" "}
        <strong>{message}</strong>
        <div
          className="viewport"
          ref={(element) => {
            if (!element) return;
            element.onwheel = (e) => {
              if (!e.altKey) return;
              e.preventDefault();
              const x = e.clientX - element.getBoundingClientRect().left;
              const ratio = (x + element.scrollLeft) / element.scrollWidth;
              scale(zoom * (e.deltaY > 0 ? 0.5 : 2));
              requestAnimationFrame(
                () => (element.scrollLeft = element.scrollWidth * ratio - x),
              );
            };
          }}
          title="Alt + 滚轮缩放"
        >
          <div style={{ width: zoom * 100 + "%" }}>
            {marked && (
              <div
                className="rail"
                ref={rail}
                style={{ height: layout.height }}
              >
                {spans.map((s, i) =>
                  s.unmarked ? null : (
                    <button
                      key={i}
                      className={
                        "band label " + color(s)
                      }
                      style={{
                        left: pct(s.start),
                        width: pct(s.end - s.start),
                      }}
                      title={caption(s)}
                      disabled={filtered && s.keep}
                      aria-label={caption(s)}
                      onClick={() => {
                        select(i);
                        audition(s);
                      }}
                    />
                  ),
                )}
                {layout.items.map(
                  (position, i) =>
                    position && (
                      <button
                        key={i}
                        style={position}
                        className={
                          "cut " + color(spans[i])
                        }
                        title={caption(spans[i])}
                        aria-label={"移除" + caption(spans[i])}
                        onClick={() => remove(i)}
                      >
                        ×
                      </button>
                    ),
                )}
              </div>
            )}
            <div
              className="wave"
              onPointerLeave={() => setHover(undefined)}

              onPointerDown={(e) => {
                if (e.button !== 0 || !e.isPrimary) return;
                const a = at(e),
                  edge = Number((e.target as HTMLElement).dataset.edge || 0);
                e.currentTarget.setPointerCapture(e.pointerId);
                if (!edge) seek(a);
                setDrag({ a, b: a, edge });
              }}
              onPointerMove={(e) => {
                setHover(at(e));
                if (drag && e.isPrimary) {
                  if (!drag.edge) seek(at(e));
                  setDrag({ ...drag, b: at(e) });
                }
              }}
              onPointerCancel={() => setDrag(null)}
              onPointerUp={(e) => {
                if (!drag || !e.isPrimary) return;
                const b = at(e);
                if (drag.edge) boundary(drag.edge, b);
                else {
                  seek(b);
                  if (b !== drag.a && player.current?.paused) toggle();
                }
                setDrag(null);
              }}
            >
              {spans.map((s, i) => (
                <div
                  key={i}
                  className={
                    color(s)
                  }
                  style={{ left: pct(s.start), width: pct(s.end - s.start) }}
                />
              ))}
              <svg
                viewBox={"0 -255 " + row.peaks.length + " 510"}
                preserveAspectRatio="none"
              >
                <defs>
                  <linearGradient
                    id={"wave-" + row.id}
                    gradientUnits="userSpaceOnUse"
                    x1={0}
                    x2={row.peaks.length}
                  >
                    {spans.flatMap((s) =>
                      [s.start, s.end].map((tick, index) => (
                        <stop
                          key={s.start + "-" + index}
                          offset={tick / total}
                          stopColor={
                            s.keep ? "var(--original-wave)" : s.music ? "#b3223a" : "currentColor"
                          }
                        />
                      )),
                    )}
                  </linearGradient>
                </defs>
                <path stroke={"url(#wave-" + row.id + ")"} d={waveform} />
              </svg>
              {spans.map(
                (s, i) =>
                  !locked &&
                  i > 0 && (
                    <i key={i} data-edge={i} style={{ left: pct(s.start) }} />
                  ),
              )}
              {!!drag?.edge && (
                <div
                  className="selection"
                  style={{
                    left: pct(Math.min(drag.a, drag.b)),
                    width: pct(Math.abs(drag.a - drag.b)),
                  }}
                />
              )}
              {entry != null && (
                <span
                  className="pending"
                  style={{
                    left: pct(entry),
                    borderLeft: "3px dashed #122747",
                    zIndex: 1,
                    pointerEvents: "none",
                    transform: entry === total ? "translateX(-3px)" : "",
                  }}
                />
              )}
              <em
                style={{
                  left:
                    "min(" +
                    pct(drag ? drag.b : cursor) +
                    ", calc(100% - 2px))",
                }}
              />
              {hover != null && (
                <small
                  style={{
                    left: "clamp(0px," + pct(hover) + ",calc(100% - 80px))",
                    pointerEvents: "none",
                    background: "#192447df",
                    color: "white",
                    height: "auto",
                    borderRadius: 5,
                    padding: "2px 6px",
                  }}
                >
                  {time(hover)} 秒
                </small>
              )}
            </div>
            <div className="ruler">
              {Array.from({ length: Math.min(total, 4 * zoom) + 1 }, (_, i) => (
                <span key={i}>
                  {time(Math.round((i * total) / Math.min(total, 4 * zoom)))}s
                </span>
              ))}
            </div>
          </div>
        </div>
        <small>
          空格播放或暂停，点击定位，拖动试听。
          {!locked && "拖动分界线调整时间。"}点击波形上方的色条试听该段。
          {drag && time(drag.b) + " 秒"}
        </small>
        {marked && focus && !focus.unmarked && selected != null && (
          <div className="bar segment">
            <b>{label(focus)}</b>
            {locked ? (
              <span>
                {time(focus.start)} 至 {time(focus.end)} 秒
              </span>
            ) : (
              <>
                {field(selected, focus.start)} 至{" "}
                {field(selected + 1, focus.end)} 秒
              </>
            )}
            <button
              disabled={filtered && focus.keep}
              onClick={() => audition(focus)}
            >
              试听该段
            </button>
            {!locked && (
              <button onClick={() => remove(selected)}>移除区间</button>
            )}
            {!focus.keep && !focus.music && extra(focus, selected)}
            <button onClick={() => select(undefined)}>收起</button>
          </div>
        )}
      </div>
    </section>
  );
}
