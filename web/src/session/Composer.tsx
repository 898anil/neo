import { useState } from "react";

export function Composer({ onSend, placeholder, disabled }: { onSend: (text: string) => void; placeholder: string; disabled?: boolean }) {
  const [text, setText] = useState("");
  const send = () => {
    const t = text.trim();
    if (!t || disabled) return;
    onSend(t);
    setText("");
  };
  return (
    <div className="composer">
      <textarea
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
  );
}
