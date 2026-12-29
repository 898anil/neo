import { useCallback, useEffect, useRef, useState } from "react";
import { makeLine } from "../media/turns";

export const MAX_MB = 100;
const takeUploadTurn = makeLine(2); // the rest wait here, not at Neo, which takes a few at a time from everyone
export type Attached = { id: number; file: File; name: string; preview?: string; state: "uploading" | "ready" | "failed"; done: number; path?: string; error?: string };
/** What the message is for, which decides whose account the file goes to: a run, or the folder of a new task. */
export type Target = { run?: string; cwd?: string; here?: boolean }; // here: a reopened conversation, which runs in Neo's own account

const query = (t: Target) => (t.here ? "here=1" : t.run ? `run=${encodeURIComponent(t.run)}` : t.cwd ? `cwd=${encodeURIComponent(t.cwd)}` : "");

// The words the agent gets; the page draws the files instead (Log.tsx withoutFileNote).
export function withFiles(text: string, files: { path: string }[]): string {
  if (!files.length) return text;
  const rows = files.map((f) => `- ${f.path.split("/").pop()}: \`${f.path}\``).join("\n");
  return `${text || (files.length > 1 ? "Look at the attached files." : "Look at the attached file.")}\n\n[Files attached to this message; they are saved here, read each one:]\n${rows}`;
}

// Browsers call every pasted picture image.png: say when it was pasted, so two can be told apart.
export function named(file: File, taken: string[] = [], now = new Date()): string {
  const name = /^image\.\w+$/.test(file.name) ? file.name.replace("image", `pasted-${now.toTimeString().slice(0, 8).replaceAll(":", "")}`) : file.name || "file";
  let free = name;
  for (let n = 2; taken.includes(free); n += 1) free = name.replace(/(\.\w+)?$/, `-${n}$1`);
  return free;
}

function upload(file: File, name: string, target: string, progress: (part: number) => void): { done: Promise<string>; stop: () => void } {
  const x = new XMLHttpRequest(); // fetch cannot say how much of the file has gone
  let over = () => {};
  const done = new Promise<string>((ok, no) => {
    x.open("POST", `/api/uploads?${[`name=${encodeURIComponent(name)}`, target].filter(Boolean).join("&")}`);
    x.setRequestHeader("Content-Type", "application/octet-stream");
    x.upload.onprogress = (e) => e.lengthComputable && progress(e.loaded / e.total);
    x.onerror = () => no(new Error("Neo is not reachable"));
    x.onload = () => {
      let body: { path?: string; error?: string } | null = null;
      try { body = JSON.parse(x.responseText); } catch { /* said below */ }
      if (x.status < 300 && body?.path) ok(body.path); else no(new Error(body?.error || "the upload failed"));
    };
    x.onloadend = () => over();
    over = takeUploadTurn(() => x.send(file));
  });
  return { done, stop: () => { x.abort(); over(); } };
}

/** The files added to one message box. */
export function useAttachments(target: Target) {
  const [items, setItems] = useState<Attached[]>([]);
  const seq = useRef(0);
  const stops = useRef(new Map<number, () => void>());
  const previews = useRef(new Set<string>());
  const to = query(target);
  const held = useRef<Attached[]>([]);
  held.current = items;
  const change = (id: number, more: Partial<Attached>) => setItems((was) => was.map((i) => (i.id === id ? { ...i, ...more } : i)));

  const start = useCallback((id: number, file: File, name: string) => {
    const { done, stop } = upload(file, name, to, (part) => change(id, { done: part }));
    stops.current.set(id, stop);
    done.then((path) => change(id, { state: "ready", path }), (e: Error) => change(id, { state: "failed", error: e.message }))
      .finally(() => { if (stops.current.get(id) === stop) stops.current.delete(id); });
  }, [to]);

  const add = useCallback((files: Iterable<File>) => {
    const names = held.current.map((i) => i.name);
    for (const file of files) {
      const id = ++seq.current;
      const name = named(file, names);
      names.push(name);
      const why = file.size > MAX_MB * 1024 * 1024 ? `over ${MAX_MB} MB` : file.size === 0 ? "empty, or a folder" : "";
      const preview = !why && file.type.startsWith("image/") ? URL.createObjectURL(file) : undefined;
      if (preview) previews.current.add(preview);
      setItems((was) => [...was, { id, file, name, preview, state: why ? "failed" : "uploading", done: 0, error: why || undefined }]);
      if (!why) start(id, file, name);
    }
  }, [start]);

  const retry = (item: Attached) => { change(item.id, { state: "uploading", done: 0, error: undefined }); start(item.id, item.file, item.name); };
  const remove = (id: number) => {
    stops.current.get(id)?.();
    stops.current.delete(id);
    setItems((was) => was.filter((i) => i.id !== id));
  };
  const clear = useCallback(() => {
    stops.current.forEach((stop) => stop());
    stops.current.clear();
    previews.current.forEach((url) => URL.revokeObjectURL(url));
    previews.current.clear();
    setItems([]);
  }, []);
  const before = useRef(to);
  useEffect(() => { // another folder may be another account, which cannot read what the first one got
    if (before.current === to) return;
    before.current = to;
    const again = held.current.filter((i) => i.state !== "failed");
    again.forEach((i) => { stops.current.get(i.id)?.(); change(i.id, { state: "uploading", done: 0, path: undefined }); start(i.id, i.file, i.name); });
  }, [to, start]);
  useEffect(() => clear, [clear]);

  const ready = items.filter((i) => i.state === "ready" && i.path) as (Attached & { path: string })[];
  return { items, add, remove, retry, clear, ready, busy: items.some((i) => i.state === "uploading"), failed: items.some((i) => i.state === "failed") };
}
export type Attachments = ReturnType<typeof useAttachments>;
