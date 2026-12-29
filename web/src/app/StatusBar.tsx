import type { ReactNode } from "react";

export function StatusBar({ connected, hints }: { connected: boolean; hints?: ReactNode }) {
  return (
    <footer className="statusbar m" role="status">
      {connected ? <span className="ok">Connected</span> : <span className="err">Not connected. Showing the last data.</span>}
      <span className="hints">{hints}</span>
    </footer>
  );
}
