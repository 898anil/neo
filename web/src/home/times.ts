export type When = { label: string; at: number };

// The times Later offers, from now, in your own time zone. Epoch seconds.
export function laterTimes(now: Date): When[] {
  const day = (add: number, hour: number) => { const d = new Date(now); d.setDate(d.getDate() + add); d.setHours(hour, 0, 0, 0); return d.getTime() / 1000; };
  const toMonday = ((8 - now.getDay()) % 7) || 7;
  return [
    { label: "In 1 hour", at: Math.round(now.getTime() / 1000) + 3600 },
    ...(now.getHours() < 16 ? [{ label: "This evening", at: day(0, 18) }] : []),
    { label: "Tomorrow morning", at: day(1, 9) },
    ...(toMonday > 1 ? [{ label: "Next Monday", at: day(toMonday, 9) }] : []),
  ];
}

// "18:00" today, "Tue 09:00" on another day.
export function whenText(at: number, now: number): string {
  const d = new Date(at * 1000), time = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  return d.toDateString() === new Date(now * 1000).toDateString() ? time : `${d.toLocaleDateString([], { weekday: "short" })} ${time}`;
}
