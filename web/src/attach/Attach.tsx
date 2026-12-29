import { useEffect, useRef, useState, type ClipboardEvent } from "react";
import { fileSize } from "../media/media";
import type { Attachments } from "./uploads";
import "./attach.css";

export function AttachButton({ files, disabled }: { files: Attachments; disabled?: boolean }) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <>
      <input ref={input} type="file" multiple hidden data-testid="attach-input" onChange={(e) => { files.add([...(e.target.files || [])]); e.target.value = ""; }} />
      <button type="button" className="btn attach" disabled={disabled} title="Attach files. You can also paste or drop them." onClick={() => input.current?.click()}>
        <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden><path d="M13.5 7.5 8 13a3.5 3.5 0 0 1-5-5l6-6a2.3 2.3 0 0 1 3.3 3.3l-6 6a1.1 1.1 0 0 1-1.6-1.6L10 4.4" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" /></svg>
        Attach
      </button>
    </>
  );
}

export function AttachedFiles({ files }: { files: Attachments }) {
  if (!files.items.length) return null;
  return (
    <ul className="attached" aria-label="Attached files">
      {files.items.map((i) => (
        <li key={i.id} className={i.state}>
          {i.preview ? <img src={i.preview} alt="" /> : <span className="ext" aria-hidden>{i.name.split(".").pop()?.slice(0, 4) || "file"}</span>}
          <span className="nm"><span className="ellipsis">{i.name}</span>
            <span className="size">
              {i.state === "uploading" && `Uploading ${Math.round(i.done * 100)}%`}
              {i.state === "ready" && fileSize(i.file.size)}
              {i.state === "failed" && <>Not attached: {i.error}. {i.file.size > 0 && !i.error?.startsWith("over") && <button type="button" className="link" onClick={() => files.retry(i)}>Retry</button>}</>}
            </span>
          </span>
          <button type="button" className="rm" aria-label={`Remove ${i.name}`} onClick={() => files.remove(i.id)}>×</button>
          {i.state === "uploading" && <span className="bar" style={{ width: `${i.done * 100}%` }} />}
        </li>
      ))}
    </ul>
  );
}

/** For a text box: pasted files are attached, pasted words are left to the box. */
export const pasteFiles = (files: Attachments) => (e: ClipboardEvent) => {
  const got = [...e.clipboardData.files];
  if (!got.length || e.clipboardData.getData("text/plain")) return; // a copied table or page can carry a picture of itself: you want its words
  e.preventDefault();
  files.add(got);
};

const hasFiles = (e: DragEvent) => !!e.dataTransfer && [...e.dataTransfer.types].includes("Files");

/** Files dropped anywhere on the page go to this box. modal: the box is in a dialog, which then takes them instead. */
export function DropAnywhere({ files, modal }: { files: Attachments; modal?: boolean }) {
  const [over, setOver] = useState(false);
  const add = useRef(files.add);
  add.current = files.add;
  useEffect(() => {
    const mine = () => modal || !document.querySelector("[data-modal-open]");
    let depth = 0; // enter and leave also fire for every element passed on the way
    const enter = (e: DragEvent) => { if (hasFiles(e) && mine()) { depth += 1; setOver(true); } };
    const leave = (e: DragEvent) => { if (hasFiles(e)) { depth = Math.max(0, depth - 1); if (!depth) setOver(false); } };
    const move = (e: DragEvent) => { if (hasFiles(e) && mine()) e.preventDefault(); };
    const drop = (e: DragEvent) => {
      depth = 0;
      setOver(false);
      if (!hasFiles(e) || !mine()) return;
      e.preventDefault(); // or the browser leaves the page to open the file
      add.current([...(e.dataTransfer?.files || [])]);
    };
    window.addEventListener("dragenter", enter);
    window.addEventListener("dragleave", leave);
    window.addEventListener("dragover", move);
    window.addEventListener("drop", drop);
    return () => {
      window.removeEventListener("dragenter", enter);
      window.removeEventListener("dragleave", leave);
      window.removeEventListener("dragover", move);
      window.removeEventListener("drop", drop);
    };
  }, [modal]);
  return over ? <div className="dropzone" role="status">Drop to attach</div> : null;
}
