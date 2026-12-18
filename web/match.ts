import { Choice, Row, initial, paired } from "./session";
export type Profile = {
  start: number;
  end: number;
  a: number[];
  b: number[];
  levels: number[];
};
function unit(x: number[]) {
  const norm = Math.sqrt(x.reduce((sum, n) => sum + n * n, 0));
  return x.map((n) => n / (norm || 1));
}
export type Reference = { row: Row; start: number; end: number; score: number };
type Part = Choice & { start: number; end: number };
export type Decision = Choice & { parts?: Part[] };

export function samples(rows: Row[]): Reference[] {
  return rows.flatMap(row => {
    const profiles = row.result?.profiles ?? [];
    if (!profiles.length) return row.result!.voiceRanges.map(([start, end]) =>
      ({ row, start, end: Math.min(end, start + 30), score: -1 }));
    return profiles.map(({ start = 0, end = start + 30, a, b, levels }) => {
      const y = unit(b);
      const distance = 1 - unit(a).reduce((n, x, i) => n + x * y[i], 0);
      const score = Math.min(...levels) * distance * Math.min(1, (end - start) / 30);
      return { row, start, end: Math.min(end,start+30), score };
    });
  }).sort((a,b) => Number(b.end-b.start >= 30) - Number(a.end-a.start >= 30) || b.score-a.score);
}

export function match(row: Row, sample: Reference | undefined, shared: Choice): Decision[] {
  const chosen = sample?.row.result?.profiles?.find(p => p.start === sample.start);
  const ref = chosen && unit(shared.target === "A" ? chosen.a : chosen.b);
  return row.spans.map(s => {
    const manual = s.choice;
    if (!paired(row)) return initial;
    if (manual || !sample || s.keep || s.music) return manual || initial;
    if (!ref) return shared;
    const parts: Part[] = [];
    let target = shared.target;
    let cursor = s.start;
    const append = (end:number) => {
      if (end <= cursor) return;
      const prev = parts.at(-1);
      if (prev?.target === target) prev.end = end;
      else parts.push({start:cursor,end,target});
      cursor=end;
    };
    for (const p of row.result?.profiles ?? []) {
      const start = p.start;
      const end = Math.min(s.end,p.end);
      if (end<=cursor || start>=s.end) continue;
      append(start);
      const score = (v:number[], level:number) => level < 0.0001 ? -2 :
        unit(v).reduce((sum,x,k)=>sum+x*(ref[k]??0),0);
      const a=score(p.a,p.levels[0]), b=score(p.b,p.levels[1]);
      if (a!==b) target=a>b?"A":"B";
      append(end);
    }
    append(s.end);
    return {target:parts[0]?.target??shared.target,parts};
  });
}
