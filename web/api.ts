export const api = "/api";
export type LocalFile = {token:string; name:string};
declare global {
  interface Window {
    pywebview: {api:{wheels:()=>Promise<LocalFile[]>;processing:(state:boolean)=>void;choose:(multi:boolean)=>Promise<LocalFile[]>}};
    desktopDrop:(files:LocalFile[])=>void;
    processing:boolean;
  }
}
export const choose=(multi=false)=>window.pywebview.api.choose(multi);
export type Media = {
  id: string;
  peaks: number[];
  exports?: Record<string, {low: number; high: number; detail: string}>;
  supportsRanges?: boolean;
  roleTracks?: boolean;
  sampleClips?: boolean;
  musicRegions?: boolean;
  name: string;
  video: boolean;
  duration: number;
  rate: string;
};
export async function request(path: string, body?: FormData | object) {
  const options =
    body instanceof FormData
      ? { method: "POST", body }
      : body
        ? {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
          }
        : {};
  const response = await fetch(api + path, options);
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new Error(
      typeof error?.detail === "string"
        ? error.detail
        : "请求失败，请检查参数和服务状态",
    );
  }
  return response.json();
}
export function upload(file:LocalFile):Promise<Media>{
  return request("/import/"+file.token,{});
}
