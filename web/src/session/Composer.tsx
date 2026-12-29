import { useRef, useState } from "react";
import { AttachButton, AttachedFiles, DropAnywhere, pasteFiles } from "../attach/Attach";
import { useAttachments, withFiles, type Target } from "../attach/uploads";

const QUICK = ["Yes, go ahead", "Show me the options first", "Not now, leave it"];

// quick: the agent waits on you, so common answers are a click away. A click only writes it: you still press Send.
// target: whose account added files go to (attach.ts).
export function Composer({ onSend, placeholder, disabled, quick, target = {} }: {
  onSend: (text: string) => void; placeholder: string; disabled?: boolean; quick?: boolean; target?: Target;
}) {
  const [text, setText] = useState("");
  const box = useRef<HTMLTextAreaElement>(null);
  const files = useAttachments(target);
  const ready = !disabled && !files.busy && !files.failed && (!!text.trim() || files.ready.length > 0);
  const send = () => {
    if (!ready) return;
    onSend(withFiles(text.trim(), files.ready));
    setText("");
    files.clear();
  };
  return (
    <>
    {!disabled && <DropAnywhere files={files} />}
    {quick && !disabled && !text && (
      <div className="quick" role="group" aria-label="Quick answers">
        {QUICK.map((q) => <button key={q} type="button" onClick={() => { setText(q); box.current?.focus(); }}>{q}</button>)}
      </div>
    )}
    <AttachedFiles files={files} />
    <div className="composer">
      <textarea
        ref={box}
        aria-label="Message"
        disabled={disabled}
        rows={Math.min(8, Math.max(1, text.split("\n").length))}
        value={text}
        placeholder={placeholder}
        onChange={(e) => setText(e.target.value)}
        onPaste={pasteFiles(files)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            send();
          }
        }}
      />
      <AttachButton files={files} disabled={disabled} />
      <button type="button" className="btn pri" onClick={send} disabled={!ready} title={files.failed ? "Remove or retry the file that was not attached" : undefined}>
        {files.busy ? "Uploading…" : <>Send <kbd>↵</kbd></>}
      </button>
    </div>
    </>
  );
}
