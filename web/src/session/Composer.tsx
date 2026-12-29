import { useRef, useState } from "react";

const QUICK = ["Yes, go ahead", "Show me the options first", "Not now, leave it"];

// quick: the agent waits on you, so common answers are a click away. A click only writes it: you still press Send.
export function Composer({ onSend, placeholder, disabled, quick }: { onSend: (text: string) => void; placeholder: string; disabled?: boolean; quick?: boolean }) {
  const [text, setText] = useState("");
  const box = useRef<HTMLTextAreaElement>(null);
  const send = () => {
    const t = text.trim();
    if (!t || disabled) return;
    onSend(t);
    setText("");
  };
  return (
    <>
    {quick && !disabled && !text && (
      <div className="quick" role="group" aria-label="Quick answers">
        {QUICK.map((q) => <button key={q} type="button" onClick={() => { setText(q); box.current?.focus(); }}>{q}</button>)}
      </div>
    )}
    <div className="composer">
      <textarea
        ref={box}
        aria-label="Message"
        disabled={disabled}
        rows={Math.min(8, Math.max(1, text.split("\n").length))}
        value={text}
        placeholder={placeholder}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            send();
          }
        }}
      />
      <button type="button" className="btn pri" onClick={send} disabled={disabled || !text.trim()}>Send <kbd>↵</kbd></button>
    </div>
    </>
  );
}
