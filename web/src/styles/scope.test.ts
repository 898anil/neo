// @ts-expect-error the page has no use for Node types; only this test reads files
import { readdirSync, readFileSync } from "node:fs";

// Every page's styles are loaded together, so ".side" written for two pages is one rule: the item page once lost
// most of its width to the run page's. A name used by two pages has to be written under its page (".session .side").
const files = Object.fromEntries((readdirSync("src", { recursive: true }) as string[]).filter((f) => f.endsWith(".css")).map((f) => [f, readFileSync(`src/${f}`, "utf8")]));

it("no two pages style the same bare class name", () => {
  const owners = new Map<string, Set<string>>();
  for (const [file, css] of Object.entries(files)) {
    if (file.startsWith("styles/")) continue; // the shared frame is meant to be shared
    for (const [, selectors] of css.replace(/\/\*[\s\S]*?\*\//g, "").matchAll(/([^{}]+)\{/g)) {
      if (selectors.trim().startsWith("@")) continue;
      for (const s of selectors.split(",")) {
        const name = /^\.([\w-]+)$/.exec(s.trim())?.[1];
        if (name) owners.set(name, (owners.get(name) || new Set()).add(file));
      }
    }
  }
  expect(owners.size).toBeGreaterThan(50);
  expect([...owners].filter(([, f]) => f.size > 1).map(([n, f]) => `.${n}: ${[...f].join(", ")}`)).toEqual([]);
});
