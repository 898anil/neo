import { useState } from "react";
import { api } from "../api/client";
import type { SettingsData } from "../api/types";
import { usePoll } from "../api/usePoll";
import { Seg } from "../app/Seg";
import { UsageGauge } from "./Usage";
import "./settings.css";

type Pause = "on" | "1h" | "8h" | "forever";
const pauseOf = (s?: SettingsData): Pause | "" =>
  !s?.notifications?.paused ? "on" : s.notifications.until === "forever" ? "forever" : ""; // a timed pause shows as text

export function Settings({ owner }: { owner: boolean }) {
  const poll = usePoll<SettingsData>("/api/settings", 60000);
  const [saved, setSaved] = useState<SettingsData>();
  const [note, setNote] = useState<{ key: string; text: string; bad?: boolean }>();
  const s = saved || poll.data;
  const save = async (key: string, json: object, said: (r: SettingsData) => string) => {
    setNote(undefined);
    try {
      const r = await api<SettingsData>("/api/settings", { method: "POST", json });
      setSaved({ ...s, ...r });
      setNote({ key, text: said(r) });
    } catch (e) {
      setNote({ key, text: e instanceof Error ? e.message : String(e), bad: true });
    }
  };
  const said = (key: string) => note?.key === key && <p className={note.bad ? "nt-error" : "ok"} role={note.bad ? "alert" : "status"}>{note.text}</p>;
  if (!s) return <p className="loading">Loading settings…</p>;
  return (
    <div className="settings">
      <h1>Settings</h1>
      <section>
        <h2>Default agent</h2>
        <Seg label="Default agent" value={s.default_engine} options={[["claude", "Claude"], ["codex", "Codex"]]}
          onChange={(v) => save("engine", { default_engine: v }, (r) => `${r.default_engine === "codex" ? "Codex" : "Claude"} is now the default.`)} />
        <p className="hint">Used whenever you don't pick one: @neo in Slack, New task, pull request reviews and fixes, and work on findings. Watches always use Claude.</p>
        {said("engine")}
      </section>
      {owner && (
        <section>
          <h2>Slack notifications</h2>
          <Seg<Pause | "">
            label="Slack notifications" value={pauseOf(s)}
            options={[["on", "On"], ["1h", "Pause 1h"], ["8h", "Pause 8h"], ["forever", "Pause"]]}
            onChange={(v) => save("pause", { notifications: v }, (r) => r.notifications?.text || "Saved.")} />
          <p className="hint">{note?.key !== "pause" && s.notifications?.text} While paused Neo posts nothing to Slack on its own; it still answers when you mention it.</p>
          {said("pause")}
        </section>
      )}
      <section>
        <h2>Usage</h2>
        <UsageGauge />
      </section>
    </div>
  );
}
