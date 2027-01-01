import { memo, useRef, useState } from "react";
import { mediaUrl, pageTitle, useMedia, useMentioned, type MediaItem } from "./media";
import { useTurn } from "./turns";
import "./media.css";

function Preview({ item, src, onError }: { item: MediaItem; src: string; onError: () => void }) {
  const img = useRef<HTMLImageElement>(null);
  const film = useRef<HTMLVideoElement>(null);
  const { go, done } = useTurn(item.type === "video" ? film : img);
  const failed = () => { if (go) { done(); onError(); } };
  return item.type === "video"
    ? <video ref={film} src={go ? `${src}#t=0.1` : undefined} preload="metadata" muted playsInline onLoadedData={done} onError={failed} />
    : <img ref={img} src={go ? src : undefined} alt={item.name} decoding="async" onLoad={done} onError={failed} />;
}

function Tile({ item, runId, open }: { item: MediaItem; runId: string; open: (key: string) => void }) {
  const [broken, setBroken] = useState(false);
  const src = mediaUrl(runId, item.key);
  if (item.type === "page") return (
    <button type="button" className="tile page" title={item.name} aria-label={`Open ${item.name}`} onClick={() => open(item.key)}>
      <b>{pageTitle(item.name)}</b><span>Open the page</span>
    </button>
  );
  return (
    <button type="button" className={`tile ${item.type}`} title={item.name} aria-label={`Open ${item.name}`} onClick={() => open(item.key)}>
      {broken ? <span className="tile-none">{item.type === "video" ? "Video" : "No preview"}</span>
        : <Preview item={item} src={src} onError={() => setBroken(true)} />}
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

/** The pictures, videos and pages a message names, under it. */
export function MessageMedia({ text, small }: { text: string; small?: boolean }) {
  return <Row items={useMentioned(text)} small={small} most={small ? 5 : 6} />;
}

/** Everything the run has to show, newest first, for the side panel. */
export function Gallery() {
  const { items } = useMedia();
  if (!items.length) return null;
  return (
    <section className="gallery" aria-label="Pages, images and videos">
      <h2>Pages, images and videos <span className="num">{items.length}</span></h2>
      <Row items={[...items].reverse()} small most={11} />
    </section>
  );
}
