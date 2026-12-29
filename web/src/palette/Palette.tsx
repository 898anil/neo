import { Command } from "cmdk";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import type { Home, Overview, RunRow, TaskList } from "../api/types";
import { paletteEntries, taskEntries, type Entry } from "./entries";
import "./palette.css";

export const OPEN_PALETTE = "neo:palette";
export const openPalette = () => window.dispatchEvent(new Event(OPEN_PALETTE));

const GROUPS: Entry["group"][] = ["Needs you", "Sessions", "Commands"];

export function Palette({ home }: { home?: Home }) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [overview, setOverview] = useState<Overview>();
  const [asking, setAsking] = useState<string>();
  const askInFlight = useRef(false);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setOpen((o) => !o);
      }
    };
    const onOpen = () => setOpen(true);
    window.addEventListener("keydown", onKey);
    window.addEventListener(OPEN_PALETTE, onOpen);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener(OPEN_PALETTE, onOpen);
    };
  }, []);

  // Sessions are loaded ahead of time, so what you type matches them the moment the palette opens.
  useEffect(() => {
    const load = () => { if (!document.hidden) api<Overview>("/api/overview?view=lean").then(setOverview).catch(() => {}); };
    load();
    const t = window.setInterval(load, 30000);
    return () => window.clearInterval(t);
  }, []);

  useEffect(() => {
    if (!open) return;
    setQuery("");
    setAsking(undefined);
    api<Overview>("/api/overview?view=lean").then(setOverview).catch(() => {});
  }, [open]);

  // What is listed ahead of time is recent; a search also goes through every task you ever started.
  const [found, setFound] = useState<TaskList>();
  useEffect(() => {
    const q = query.trim();
    setFound(undefined);
    if (!open || q.length < 2) return;
    let stale = false;
    const t = window.setTimeout(() => {
      api<TaskList>(`/api/tasks?q=${encodeURIComponent(q)}`).then((r) => { if (!stale) setFound(r); }).catch(() => {});
    }, 200);
    return () => { stale = true; window.clearTimeout(t); };
  }, [open, query]);

  const entries = useMemo(() => {
    const listed = paletteEntries(home, overview);
    const have = new Set(listed.map((e) => e.id));
    return [...listed, ...taskEntries(found, query.trim()).filter((e) => !have.has(e.id))];
  }, [home, overview, found, query]);
  const pick = (e: Entry) => {
    setOpen(false);
    e.run();
  };
  const ask = async () => {
    const question = query.trim();
    if (!question || askInFlight.current) return;
    askInFlight.current = true;
    setAsking(question);
    try {
      const run = await api<RunRow>("/api/ask", { method: "POST", json: { question } });
      if (!run?.id) throw new Error("Neo did not start a run");
      setOpen(false);
      location.hash = `#/run/${encodeURIComponent(run.id)}`;
    } catch (e) {
      setAsking(`Could not ask: ${e instanceof Error ? e.message : String(e)}`);
    } finally {
      askInFlight.current = false;
    }
  };

  return (
    <Command.Dialog open={open} onOpenChange={setOpen} label="Go to anything or ask Neo" className="palette" overlayClassName="palette-overlay" data-modal-open={open || undefined}>
      <Command.Input value={query} onValueChange={setQuery} placeholder="Go to anything or ask Neo" />
      <Command.List>
        <Command.Empty>No match. Press Enter to ask Neo.</Command.Empty>
        {GROUPS.map((g) => {
          const items = entries.filter((e) => e.group === g);
          return items.length ? (
            <Command.Group key={g} heading={g}>
              {items.map((e) => (
                <Command.Item key={e.id} value={`${e.title} ${e.id}`} keywords={e.matches ? [e.matches] : undefined} onSelect={() => pick(e)}>
                  <span className="ellipsis">{e.title}</span>
                  {e.hint && <span className="hint ellipsis">{e.hint}</span>}
                  {e.keys && <kbd>{e.keys}</kbd>}
                </Command.Item>
              ))}
            </Command.Group>
          ) : null;
        })}
        {query.trim() && (
          <Command.Group heading="Ask" forceMount>
            <Command.Item forceMount value="zz-ask-neo" onSelect={ask}>
              <span className="ellipsis">{asking ? (asking.startsWith("Could not") ? asking : "Asking…") : `Ask Neo: ${query.trim()}`}</span>
            </Command.Item>
          </Command.Group>
        )}
      </Command.List>
    </Command.Dialog>
  );
}
