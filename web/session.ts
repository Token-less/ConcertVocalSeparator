import { api, request, Media } from "./api";
export type Choice = { target: "A" | "B" };
export type Span = {
  start: number;
  end: number;
  keep: boolean;
  music?: boolean;
  unmarked?: boolean;
  choice?: Choice;
};
type Interval = [number, number];
function selected(row: Row, second = false): Interval[] {
  return row.spans.flatMap<Interval>((s) => (s.keep || (second && s.music) ? [] : [[s.start, s.end]]));
}
export function changedRange(row: Row) {
  return (
    !!row.result &&
    (JSON.stringify(selected(row)) !== JSON.stringify(row.result.ranges) ||
      JSON.stringify(selected(row, true)) !== JSON.stringify(row.result.voiceRanges))
  );
}
export type Output = {
  ranges: Interval[];
  voiceRanges: Interval[];
  musicOnly: boolean;
  profiles?: import("./match").Profile[];
  mel: string;
  run: string;
  model: "unmixx" | "mel";
};
export type Row = Media & {
  spans: Span[];
  result?: Output;
  track: string;
  progress?: string;
  percent?: number;
  error?: string;
  token?: string;
  signature?: string;
};
export const initial: Choice = { target: "A" };
export const full = (m: Media): Span[] => [
  { start: 0, end: Math.round(m.duration * 10), keep: true, unmarked: true },
];
export const tracks = {
  original: "原声",
  vocals: "全部人声",
  music: "伴奏",
  suppressed: "另一路人声",
  kept: "保留人声",
  mix: "处理后混音",
};
export const paired = (row: Row) =>
  row.result?.model === "unmixx";
export type Patch = (changes: Partial<Row>) => void;
export const needsProcessing = (row: Row) =>
  row.spans.some((s) => !s.keep && s.end > s.start);
export function plan(row: Row, choices: import('./match').Decision[]) {
  if (!row.result || changedRange(row) || !needsProcessing(row)) return "";
  const { mel, run } = row.result;
  return JSON.stringify({
    key: row.id,
    mel,
    run,
    regions: row.spans.flatMap<{start: number; end: number; music?: boolean}>(({ start, end, keep, music }, i) =>
      keep ? [] : music && (row.result!.musicOnly || run !== mel)
        ? [{ start, end, music: true }]
        : choices[i].parts ?? [{ start, end, ...choices[i] }],
    ),
  });
}
export function url(row: Row, track: string) {
  return api + "/render/" + row.id + "/" + row.token + "/" + track;
}
type Ticket = { run?: string; cached?: string; error?: string };
type StageStatus = {
  stage: string;
  run: string;
  busy: boolean;
  done: number;
  total: number;
  profiles?: Output["profiles"];
};

export async function processBatch(
  rows: Row[],
  model: Output["model"],
  patch: (id: string, changes: Partial<Row>) => void,
  stop: { current: boolean },
) {
  const melRuns = new Map<string, string>();
  const pending = new Set(rows.map((r) => r.id));
  function finish(row: Row, changes: Partial<Row>) {
    pending.delete(row.id);
    patch(row.id, { progress: "", percent: undefined, ...changes });
  }
  async function stage(list: Row[], name: Output["model"]) {
    if (!list.length || stop.current) return;
    const first = name === "mel";
    const title = first ? "人声与伴奏分离" : "双人声分离";
    const prefix =
      (first ? "1" : "2") + "/" + (model === "mel" ? 2 : 3) + " · " + title;
    list.forEach((r, i) =>
      patch(r.id, {
        progress:
          "排队中 · " +
          title +
          " · 第 " +
          (i + 1) +
          " / " +
          list.length +
          " 条",
        percent: undefined,
        error: "",
      }),
    );
    const tickets: Record<string, Ticket> = await request(
      "/stage",
      list.map((r) => ({
        key: r.id,
        model: name,
        ranges: selected(r, !first),
        melRanges: first ? undefined : selected(r),
        start: 0,
        end: r.duration,
        useMel: !first,
      })),
    );
    let cancelled = false;
    for (const row of list) {
      const { run, cached, error } = tickets[row.id];
      if (error) {
        finish(row, { error });
        continue;
      }
      let profiles: Output["profiles"];
      if (!cached) {
        const path = "/" + row.id;
        while (true) {
          if (stop.current && !cancelled) {
            await request(path + "/cancel", {});
            cancelled = true;
          }
          const status: StageStatus = await request(path + "/status");
          if (status.run !== run) throw Error("任务已变更");
          if (!status.busy) {
            if (status.stage !== "完成") finish(row, { error: status.stage });
            profiles = status.profiles;
            break;
          }
          patch(row.id, {
            progress: prefix + " · " + status.stage,
            percent:
              status.total > 1
                ? Math.floor((status.done / status.total) * 100)
                : undefined,
          });
          await new Promise((done) => setTimeout(done, 500));
        }
      }
      if (!pending.has(row.id)) continue;
      const id = cached || run!;
      if (first) melRuns.set(row.id, id);
      const musicOnly = model !== "mel" && !selected(row, true).length;
      if (first && model !== "mel" && !musicOnly) {
        patch(row.id, {
          progress: "排队中 · 人声已提取，等待第二阶段",
          percent: undefined,
        });
      } else {
        finish(row, {
          result: {
            ranges: selected(row),
            voiceRanges: selected(row, true),
            musicOnly,
            mel: melRuns.get(row.id)!,
            run: id,
            profiles,
            model: musicOnly ? "mel" : model,
          },
          ...(name === "unmixx" ? {
            spans: row.spans.map(s => ({ ...s, choice: undefined })),
          } : {}),
          track: musicOnly ? "music" : first ? "vocals" : "mix",
          token: "",
          signature: "",
        });
      }
    }
  }
  let error = "已取消";
  try {
    await stage(rows, "mel");
    if (model !== "mel")
      await stage(
        rows.filter((r) => melRuns.has(r.id) && selected(r, true).length),
        model,
      );
  } catch (e) {
    error = String(e);
  } finally {
    for (const row of rows) if (pending.has(row.id)) finish(row, { error });
  }
}
