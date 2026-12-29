import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { resetApiCache } from "../api/client";
import { Settings } from "./Settings";
import { UsageGauge } from "./Usage";

const reply = (body: unknown, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status }));
const settings = { default_engine: "claude", notifications: { paused: false, until: null, text: "Notifications are on." } };
const usage = { today_usd: 280.42, week_usd: 14618.12, claude_limits: { windows: { seven_day: { used: 0.67, resets_at: 1797699600 } } } };
let posted: unknown[] = [];
beforeEach(() => {
  posted = [];
  vi.spyOn(globalThis, "fetch").mockImplementation((u, init) => {
    const url = String(u);
    if (init?.method === "POST") {
      const b = JSON.parse(String(init.body));
      posted.push(b);
      if (b.notifications) return reply({ ...settings, notifications: { paused: true, until: 1, text: "Paused for 1 hour." } });
      return reply({ ...settings, ...b });
    }
    if (url.includes("/api/settings")) return reply(settings);
    if (url.includes("/api/usage")) return reply(usage);
    return reply({});
  });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); resetApiCache(); });

it("changes the default agent", async () => {
  render(<Settings owner />);
  fireEvent.click(await screen.findByRole("radio", { name: "Codex" }));
  await waitFor(() => expect(posted).toContainEqual({ default_engine: "codex" }));
  expect(await screen.findByText("Codex is now the default.")).toBeInTheDocument();
});

it("pauses Slack notifications and says until when", async () => {
  render(<Settings owner />);
  fireEvent.click(await screen.findByRole("radio", { name: "Pause 1h" }));
  await waitFor(() => expect(posted).toContainEqual({ notifications: "1h" }));
  expect(await screen.findByText("Paused for 1 hour.")).toBeInTheDocument();
});

it("teammates do not get the notifications switch", async () => {
  render(<Settings owner={false} />);
  await screen.findByRole("radio", { name: "Codex" });
  expect(screen.queryByRole("radio", { name: "Pause 1h" })).toBeNull();
});

it("shows spend and the Claude plan limit", async () => {
  render(<UsageGauge />);
  expect(await screen.findByText("$280.42")).toBeInTheDocument();
  expect(screen.getByText("$14,618")).toBeInTheDocument();
  expect(screen.getByText("67%")).toBeInTheDocument();
  expect(screen.getByRole("meter", { name: "7-day limit" })).toHaveAttribute("aria-valuenow", "67");
});
