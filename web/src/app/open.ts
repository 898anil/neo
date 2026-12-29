// Where a home row opens: agents and runs in the session view, everything else in the item reader.
// Agent links carry the session id: herdr reuses pane ids, so the view can tell when a pane moved on.
export function rowHref(key: string, href: string): string {
  if (/^#\/run\//.test(href)) return href;
  if (/^#\/agent\/[^/]+\/[^/]+$/.test(href)) {
    return key.startsWith("agent:") ? `${href}/${encodeURIComponent(key.slice(6))}` : href;
  }
  return `#/item/${encodeURIComponent(key)}`;
}
