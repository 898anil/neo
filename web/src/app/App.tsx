import { useEffect, useMemo } from "react";
import type { Home as HomeData } from "../api/types";
import { usePoll } from "../api/usePoll";
import { Home } from "../home/Home";
import { Session } from "../session/Session";
import { Sessions } from "../sessions/Sessions";
import { NewTask, openNewTask } from "../task/NewTask";
import { Settings } from "../settings/Settings";
import { Work } from "../work/Work";
import { Watches } from "../watches/Watches";
import { History } from "../history/History";
import { PastSession } from "../history/PastSession";
import { Memory } from "../memory/Memory";
import { useKeys } from "./keys";
import type { Overview } from "../api/types";
import { Item } from "../item/Item";
import { openPalette, Palette } from "../palette/Palette";
import { useRoute } from "./router";
import { StatusBar } from "./StatusBar";
import { UndoProvider } from "./Undo";

const CACHE = "neo.v2.home";

function cachedHome(): HomeData | undefined {
  try {
    return JSON.parse(localStorage.getItem(CACHE) || "null") || undefined;
  } catch {
    return undefined;
  }
}

export function App() {
  const route = useRoute();
  const poll = usePoll<HomeData>("/api/home?view=glance", route.name === "home" || route.name === "item" ? 5000 : 30000);
  const overview = usePoll<Overview>("/api/overview?view=lean", 60000); // who you are and your folders, for New task
  useKeys({ n: () => openNewTask() });
  const first = useMemo(cachedHome, []);
  const home = poll.data || first;

  useEffect(() => {
    if (poll.data) localStorage.setItem(CACHE, JSON.stringify(poll.data));
  }, [poll.data]);

  let body = null;
  if (route.name === "home") {
    body = home ? <Home home={home} refresh={poll.refresh} /> : <p className="loading">Loading what needs you…</p>;
  } else if (route.name === "item") {
    body = home ? <Item key={route.key} itemKey={route.key} home={home} refresh={poll.refresh} /> : <p className="loading">Opening…</p>;
  } else if (route.name === "sessions") {
    body = <Sessions filter={route.filter} />;
  } else if (route.name === "history") {
    body = <History owner={overview.data?.viewer?.owner !== false} />;
  } else if (route.name === "past") {
    body = <PastSession key={route.path} path={route.path} />;
  } else if (route.name === "memory") {
    body = <Memory />;
  } else if (route.name === "watches") {
    body = <Watches findingId={route.finding} home={home} />;
  } else if (route.name === "prs") {
    const v = overview.data?.viewer;
    body = <Work engine={overview.data?.default_engine} mayMerge={!v || !v.role || v.role === "full"} />;
  } else if (route.name === "settings") {
    body = <Settings owner={overview.data?.viewer?.owner !== false} />;
  } else if (route.name === "agent" || route.name === "run") {
    body = <Session key={JSON.stringify(route)} route={route} />;
  }

  return (
    <UndoProvider>
      <div className={`app${poll.connected ? "" : " offline"}`}>
        <header className="titlebar">
          <b className="brand">neo</b>
          <nav className="tabs" aria-label="Pages">
            <a href="#/" aria-current={route.name === "home" || route.name === "item" ? "page" : undefined}>Home</a>
            <a href="#/sessions" aria-current={route.name === "sessions" ? "page" : undefined}>Sessions</a>
            <a href="#/watches" aria-current={route.name === "watches" ? "page" : undefined}>Watches</a>
            <a href="#/prs" aria-current={route.name === "prs" ? "page" : undefined}>PRs</a>
            <a href="#/history" aria-current={route.name === "history" || route.name === "past" ? "page" : undefined}>History</a>
            <a href="#/memory" aria-current={route.name === "memory" ? "page" : undefined}>Memory</a>
            <a href="#/settings" aria-current={route.name === "settings" ? "page" : undefined}>Settings</a>
          </nav>
          <button className="btn newtask-btn" type="button" onClick={() => openNewTask()} title="New task (N)">New task</button>
          <button className="gofield" type="button" aria-label="Go to anything or ask Neo" onClick={openPalette}>
            <span>Go to anything or ask Neo</span>
            <kbd>⌘K</kbd>
          </button>
        </header>
        <main className="main">{body}</main>
        <Palette home={home} />
        <NewTask overview={overview.data} />
        <StatusBar
          connected={poll.connected}
          hints={route.name === "sessions" ? (
            <>
              <span><kbd>J</kbd> <kbd>K</kbd> move</span>
              <span><kbd>E</kbd> latest status</span>
              <span><kbd>C</kbd> close</span>
              <span><kbd>↵</kbd> open</span>
              <span><kbd>S</kbd> Slack thread</span>
              <span><kbd>/</kbd> search</span>
            </>
          ) : route.name === "home" && (
            <>
              <span><kbd>1</kbd>–<kbd>9</kbd> do it</span>
              <span><kbd>J</kbd> <kbd>K</kbd> move</span>
              <span><kbd>L</kbd> later</span>
              <span><kbd>↵</kbd> open</span>
              <span><kbd>⌘K</kbd> go to</span>
            </>
          )}
        />
      </div>
    </UndoProvider>
  );
}
