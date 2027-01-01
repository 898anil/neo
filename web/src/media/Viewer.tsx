import { useEffect, useRef, useState } from "react";
import { fileSize, mediaUrl, pageTitle, type MediaItem } from "./media";
import "./media.css";

/** One picture or video, large. Arrow keys go through the rest, Esc closes; a click zooms a picture where you clicked. */
export function Viewer({ items, at, runId, onMove, onClose }: {
  items: MediaItem[]; at: string; runId: string; onMove: (key: string) => void; onClose: () => void;
}) {
  const index = items.findIndex((i) => i.key === at);
  const item = items[index];
  const box = useRef<HTMLDivElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const [zoom, setZoom] = useState<{ x: number; y: number } | null>(null);
  const [broken, setBroken] = useState(false);
  useEffect(() => { setZoom(null); setBroken(false); }, [at]);
  useEffect(() => {
    const from = document.activeElement as HTMLElement | null;
    box.current?.focus();
    return () => from?.focus?.();
  }, []);
  useEffect(() => { // the picture grows around the spot you clicked
    const el = stage.current;
    if (!el || !zoom) return;
    el.scrollLeft = zoom.x * el.scrollWidth - el.clientWidth / 2;
    el.scrollTop = zoom.y * el.scrollHeight - el.clientHeight / 2;
  }, [zoom]);
  useEffect(() => {
    if (!item) onClose(); // it changed on disk while open
  }, [item, onClose]);
  if (!item) return null;
  const go = (by: number) => { const next = items[index + by]; if (next) onMove(next.key); };
  const src = mediaUrl(runId, item.key);
  return (
    <div className="viewer" role="dialog" aria-modal="true" data-modal-open aria-label={item.name} tabIndex={-1} ref={box}
      onKeyDown={(e) => {
        e.stopPropagation(); // the page's own keys rest while this is open
        const onVideo = e.target instanceof HTMLVideoElement; // there the arrows seek
        if (e.key === "Escape") onClose();
        else if (e.key === "ArrowLeft" && !onVideo) go(-1);
        else if (e.key === "ArrowRight" && !onVideo) go(1);
        else if (e.key === "Tab") {
          const stops = [...box.current!.querySelectorAll<HTMLElement>("button:not(:disabled), a[href], video, iframe")];
          const edge = e.shiftKey ? stops[0] : stops[stops.length - 1];
          if (document.activeElement === edge || document.activeElement === box.current && e.shiftKey) {
            e.preventDefault();
            (e.shiftKey ? stops[stops.length - 1] : stops[0])?.focus();
          }
          return;
        } else return;
        e.preventDefault();
      }}>
      <header>
        <b className="ellipsis">{item.type === "page" ? pageTitle(item.name) : item.name}</b>
        <span className="num">{[items.length > 1 && `${index + 1} of ${items.length}`, fileSize(item.size)].filter(Boolean).join(" · ")}</span>
        <span className="grow" />
        <a className="btn" href={src} download={item.name}>Download</a>
        <button type="button" className="btn" onClick={onClose}>Close <kbd>Esc</kbd></button>
      </header>
      <div className={`stage${zoom ? " zoomed" : ""}${item.type === "page" ? " page" : ""}`} ref={stage} onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}>
        {broken ? <p className="viewer-none">This {item.type} can't be shown here. Download it to open it.</p>
          : item.type === "page" // an origin of its own: it can't read the dashboard or call neo (cos/media.py PAGE_POLICY)
            ? <iframe key={src} src={src} title={pageTitle(item.name)} sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox" />
          : item.type === "video" ? <video key={src} src={src} controls autoPlay playsInline onError={() => setBroken(true)} />
          : (
            <img key={src} src={src} alt={item.name} onError={() => setBroken(true)} onClick={(e) => {
              const r = e.currentTarget.getBoundingClientRect();
              setZoom(zoom ? null : { x: (e.clientX - r.left) / (r.width || 1), y: (e.clientY - r.top) / (r.height || 1) });
            }} />
          )}
      </div>
      {items.length > 1 && ( // aria-disabled: a disabled button would lose the focus, and the keys with it
        <>
          <button type="button" className="step prev" aria-label="Previous" aria-disabled={index === 0} onClick={() => go(-1)}>‹</button>
          <button type="button" className="step next" aria-label="Next" aria-disabled={index === items.length - 1} onClick={() => go(1)}>›</button>
        </>
      )}
    </div>
  );
}
