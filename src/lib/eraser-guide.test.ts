import { readFileSync } from "node:fs";
import { expect, it } from "vitest";
import * as guide from "./eraser-guide";

// The laptop screen's own words are the shared list: a new or reworded state fails here until the guide follows.
const company = readFileSync("eraser/engine/nw_eraser/company.py", "utf8");
const words: Record<string, string> = Object.fromEntries(
  [...company.matchAll(/^ {4}"(\w+)": \("\w+", "([^"]+)", "/gm)].map((m) => [m[1]!, m[2]!]),
);

it("explains every state of the laptop screen, in the screen's own words", () => {
  expect(Object.keys(words).length).toBe(13);
  const rows = Object.fromEntries(guide.SCREEN_STATES.map((s) => [s.state, s]));
  expect(Object.keys(rows).sort()).toEqual([...Object.keys(words), "ready", "ends_soon"].sort());
  for (const [state, title] of Object.entries(words))
    expect(rows[state]!.title).toBe(title.replace("{code}", guide.EXAMPLE_CODE));
  for (const state of ["ready", "ends_soon"]) {
    const start = rows[state]!.title.replace(/ \d.*$/, "");
    expect(company).toContain(`"title": f"${start}`);
  }
  for (const s of guide.SCREEN_STATES) expect(s.todo.length).toBeGreaterThan(10);
});

it("uses the engine's own words for a drive that cannot be erased", () => {
  const jobs = readFileSync("eraser/engine/nw_erase/jobs.py", "utf8");
  const app = readFileSync("eraser/screen/app.js", "utf8");
  for (const m of guide.DRIVE_MESSAGES) expect(jobs + app).toContain(m.says);
});

it("quotes only buttons that exist on the laptop screen", () => {
  const screen =
    readFileSync("eraser/screen/app.js", "utf8") + readFileSync("eraser/screen/index.html", "utf8");
  for (const b of Object.values(guide.BUTTONS)) expect(screen).toContain(b);
});

it("has five safety rules and ten questions with answers", () => {
  expect(guide.SAFETY_RULES).toHaveLength(5);
  expect(guide.QUIZ).toHaveLength(10);
  for (const q of guide.QUIZ) {
    expect(q.q).toMatch(/\?$/);
    expect(q.a.length).toBeGreaterThan(5);
  }
  expect(guide.SESSION.reduce((n, s) => n + s.minutes, 0)).toBe(30);
});

it("claims nothing we do not have", () => {
  const text = JSON.stringify(guide);
  expect(text).not.toMatch(/verified|certified|blancco/i);
  expect(guide.NOT_YET).toMatch(/not released/);
  expect(guide.NOT_YET).toMatch(/reports are not in the app/i);
});

it("warns about what is lost: reports on a rewritten stick, the approval after a new setup file", () => {
  expect(JSON.stringify(guide.MAKE_STICK)).toMatch(/copy its reports folder/i);
  expect(JSON.stringify(guide.LOST_STICK)).toMatch(/copy its reports folder/i);
  expect(guide.NEW_SETUP_FILE).toMatch(/approve it again/i);
  expect(JSON.stringify(guide)).not.toContain("“Finished”");
});
