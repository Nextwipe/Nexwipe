import { describe, expect, it } from "vitest";
import { buildSetupFile, stationLine, stickCode, wifiProblem, type EraserStation } from "./eraser";
import { can } from "./permissions";

const KEY = "nwesk_" + "0".repeat(64);

describe("setup file", () => {
  it("holds the key and company, and no server address", () => {
    const f = JSON.parse(buildSetupFile({ key: KEY, orgName: "Müller & Söhne" }));
    expect(f).toEqual({
      type: "nexwipe-eraser-setup/1",
      company: "Müller & Söhne",
      stick_key: KEY,
    });
  });

  it.each([
    ['Bench "5" \\ net', 'p"a\\ss w$rd`'],
    [" Leading and trailing ", " spaces kept "],
    ["--help", "-password"],
    ["Café 😀", "12345678"],
    ["Open guest", ""],
  ])("keeps Wi-Fi %j exactly as typed", (ssid, password) => {
    const wifi = { ssid, password };
    expect(wifiProblem(wifi)).toBeNull();
    expect(JSON.parse(buildSetupFile({ key: KEY, orgName: "A", wifi })).wifi).toEqual(wifi);
  });

  it("says what is wrong with a Wi-Fi name or password", () => {
    expect(wifiProblem({ ssid: "", password: "" })).toBeNull(); // no Wi-Fi: cable only
    expect(wifiProblem({ ssid: "", password: "12345678" })?.field).toBe("ssid");
    expect(wifiProblem({ ssid: "😀".repeat(8), password: "" })).toBeNull(); // 32 bytes
    expect(wifiProblem({ ssid: "😀".repeat(8) + "a", password: "" })?.field).toBe("ssid");
    expect(wifiProblem({ ssid: "A", password: "1234567" })?.field).toBe("password");
    expect(wifiProblem({ ssid: "A", password: "x".repeat(63) })).toBeNull();
    expect(wifiProblem({ ssid: "A", password: "x".repeat(64) })?.field).toBe("password");
  });
});

it("shows the first six characters of the stick id as its code", () => {
  expect(stickCode("a1b2c3" + "0".repeat(26))).toBe("A1B2C3");
});

describe("stationLine", () => {
  const at = (h: number, m: number, day = 23) => new Date(2026, 11, day, h, m);
  const base: EraserStation = {
    status: "approved",
    last_seen_at: at(11, 30).toISOString(),
    erasing_laptop: { manufacturer: "Dell Inc.", model: "Inspiron 3585", serial: "TESTSN" },
    erasing_since: null,
    erase_ended_at: null,
  };
  const erasing = { ...base, erasing_since: at(10, 42).toISOString() };

  it("has nothing to say about a stick that never erased", () => {
    expect(stationLine(base, at(11, 30))).toEqual({
      status: "Approved",
      activity: null,
      tone: "success",
    });
    expect(stationLine({ ...base, status: "waiting" }, at(11, 30)).status).toBe("Waiting");
    expect(stationLine({ ...base, status: "blocked" }, at(11, 30)).tone).toBe("danger");
  });

  it("names the laptop while it is being erased", () => {
    expect(stationLine(erasing, at(11, 32)).activity).toBe(
      "Erasing — Dell Inspiron 3585, since 10:42",
    );
  });

  it("does not guess when the stick went silent for more than 3 minutes", () => {
    expect(stationLine(erasing, at(11, 34)).activity).toBe("Was erasing, last seen 11:30");
  });

  it("never calls a stopped wipe finished: it can also be a power cut", () => {
    const done = { ...erasing, erase_ended_at: at(11, 30).toISOString() };
    expect(stationLine(done, at(11, 40)).activity).toBe(
      "Stopped erasing, reported 11:30 — read the result in the report on the stick",
    );
    expect(stationLine(done, at(9, 0, 24)).activity).toBe(
      "Stopped erasing, reported 23 Dec, 11:30 — read the result in the report on the stick",
    );
  });

  it("does not repeat the maker, and copes with missing laptop details", () => {
    const hp = { manufacturer: "HP", model: "HP EliteBook 840", serial: null };
    expect(stationLine({ ...erasing, erasing_laptop: hp }, at(11, 31)).activity).toContain(
      "— HP EliteBook 840,",
    );
    expect(stationLine({ ...erasing, erasing_laptop: null }, at(11, 31)).activity).toBe(
      "Erasing — unknown laptop, since 10:42",
    );
  });
});

it("lets staff see sticks but only owners and administrators act", () => {
  expect(can("technician", "eraser.view")).toBe(true);
  expect(can("auditor", "eraser.view")).toBe(true);
  expect(can("customer_viewer", "eraser.view")).toBe(false);
  expect(can("technician", "eraser.manage")).toBe(false);
  expect(can("admin", "eraser.manage")).toBe(true);
});
