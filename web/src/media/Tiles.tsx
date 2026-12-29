import { memo, useEffect, useRef, useState } from "react";
import { mediaUrl, useMedia, useMentioned, type MediaItem } from "./media";
import "./media.css";

// A video tile asks for its file only once it is in view: a run can have many, and each is copied whole on the server.
function Film({ src, onError }: { src: string; onError: () => void }) {
  const box = useRef<HTMLVideoElement>(null);
  const [near, setNear] = useState(typeof IntersectionObserver === "undefined");
  useEffect(() => {
    if (near || !box.current) return;
    const watch = new IntersectionObserver((seen) => { if (seen.some((s) => s.isIntersecting)) setNear(true); }, { rootMargin: "200px" });
    watch.observe(box.current);
    return () => watch.disconnect();
  }, [near]);
  return <video ref={box} src={near ? `${src}#t=0.1` : undefined} preload="metadata" muted playsInline onError={onError} />;
}

function Tile({ item, runId, open }: { item: MediaItem; runId: string; open: (key: string) => void }) {
  const [broken, setBroken] = useState(false);
  const src = mediaUrl(runId, item.key);
  return (
    <button type="button" className={`tile ${item.type}`} title={item.name} aria-label={`Open ${item.name}`} onClick={() => open(item.key)}>
      {broken ? <span className="tile-none">{item.type === "video" ? "Video" : "No preview"}</span>
        : item.type === "video" ? <Film src={src} onError={() => setBroken(true)} />
        : <img src={src} alt={item.name} loading="lazy" decoding="async" onError={() => setBroken(true)} />}
      {item.type === "video" && <span className="play" aria-hidden />}
      <span className="tile-name ellipsis">{item.name}</span>
    </button>
  );
}

const Row = memo(function Row({ items, small, most }: { items: MediaItem[]; small?: boolean; most: number }) {
  const { runId, open } = useMedia();
  if (!items.length || !runId) return null;
  const more = items.length - most;
  return (
    <div className={`tiles${small ? " small" : ""}`}>
      {items.slice(0, most).map((i) => <Tile key={i.key} item={i} runId={runId} open={open} />)}
      {more > 0 && <button type="button" className="tile tile-more" onClick={() => open(items[most].key)}>{more} more</button>}
    </div>
  );
});

/** The pictures and videos a message names, under it. */
export function MessageMedia({ text, small }: { text: string; small?: boolean }) {
  return <Row items={useMentioned(text)} small={small} most={small ? 5 : 6} />;
}

/** Everything the run has to show, newest first, for the side panel. */
export function Gallery() {
  const { items } = useMedia();
  if (!items.length) return null;
  return (
    <section className="gallery" aria-label="Images and videos">
      <h2>Images and videos <span className="num">{items.length}</span></h2>
      <Row items={[...items].reverse()} small most={11} />
    </section>
  );
}
