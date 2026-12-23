import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

const rpc = vi.fn();
vi.mock("@/integrations/supabase/client.server", () => ({ supabaseAdmin: { rpc } }));
const { handleAgentRequest } = await import("../handler.server");

const KEY = "nwesk_" + "0".repeat(64);
const CRED = "nwest_" + "1".repeat(64);
const STATION = "22222222-2222-4222-8222-222222222222";
const HELD = "44444444-4444-4444-8444-444444444444";
const enrollBody = {
  stick_key: KEY,
  stick_id: "a1".repeat(16),
  usb_serial: "USB-1",
  usb_size_bytes: 16008609792,
  version: "0.6.0",
};
const permit = {
  permit_id: HELD,
  station_id: STATION,
  stick_id: "a1".repeat(16),
  usb_serial: "USB-1",
  usb_size_bytes: 16008609792,
  org_id: "33333333-3333-4333-8333-333333333333",
  org_name: "Test Co",
  issued_at: "2026-12-23T10:00:00+00:00",
  expires_at: "2027-01-22T10:00:00+00:00",
};
let secret = "";
let checkin: unknown;

beforeAll(async () => {
  const pair = (await crypto.subtle.generateKey("Ed25519", true, [
    "sign",
    "verify",
  ])) as CryptoKeyPair;
  const der = await crypto.subtle.exportKey("pkcs8", pair.privateKey);
  secret = `test-1:${Buffer.from(der).toString("base64")}`;
});
beforeEach(() => {
  vi.stubEnv("ERASER_PERMIT_KEY", secret);
  checkin = { status: "waiting", permit: null };
  rpc.mockReset().mockImplementation(async (fn: string) => {
    if (fn === "eraser_authenticate")
      return { data: { station_id: STATION, org_id: permit.org_id }, error: null };
    if (fn === "eraser_checkin") return { data: checkin, error: null };
    if (fn === "eraser_enroll")
      return {
        data: { ok: true, station_id: STATION, credential: CRED, status: "waiting" },
        error: null,
      };
    throw new Error(`unexpected database call ${fn}`);
  });
});

const signIn = {
  authorization: `Bearer ${CRED}`,
  "x-nd-timestamp": "2026-12-23T10:00:00Z",
  "x-nd-nonce": "n".repeat(32),
};
async function post(path: string, body: unknown, headers: Record<string, string> = {}) {
  const res = await handleAgentRequest(
    new Request(`https://x/${path}`, { method: "POST", body: JSON.stringify(body), headers }),
    path,
  );
  return { status: res.status, body: await res.json() };
}
const args = (fn: string) => rpc.mock.calls.find((c) => c[0] === fn)?.[1];

describe("eraser/enroll", () => {
  it("registers a stick and returns its credential once", async () => {
    const r = await post("eraser/enroll", enrollBody, { "cf-connecting-ip": "10.0.0.1" });
    expect(r).toEqual({
      status: 201,
      body: { station_id: STATION, credential: CRED, status: "waiting" },
    });
    expect(args("eraser_enroll")).toEqual({
      _key: KEY,
      _stick_uid: enrollBody.stick_id,
      _usb_serial: "USB-1",
      _usb_size: 16008609792,
      _version: "0.6.0",
      _source: "10.0.0.1",
    });
  });

  it.each([
    ["stick id", { stick_id: "XYZ" }],
    ["key", { stick_key: "ndstk_" + "0".repeat(64) }],
    ["size", { usb_size_bytes: 0 }],
    ["serial with a control character", { usb_serial: "A\u0000B" }],
    ["serial that is too long", { usb_serial: "S".repeat(121) }],
  ])("refuses a bad %s before the database is asked", async (_n, change) => {
    expect((await post("eraser/enroll", { ...enrollBody, ...change })).status).toBe(422);
    expect(rpc).not.toHaveBeenCalled();
  });

  it("passes on why a stick was refused, so the screen can say it", async () => {
    rpc.mockResolvedValue({
      data: { ok: false, http_status: 403, error: "blocked", message: "This stick was blocked" },
      error: null,
    });
    expect(await post("eraser/enroll", enrollBody)).toEqual({
      status: 403,
      body: { error: { code: "blocked", message: "This stick was blocked" } },
    });
  });
});

describe("eraser/checkin", () => {
  const idle = { version: "0.6.0", erasing: false };

  it("needs the stick's sign-in headers", async () => {
    expect((await post("eraser/checkin", idle)).status).toBe(401);
    expect(rpc).not.toHaveBeenCalled();
  });

  it("tells a waiting stick to ask again in 30 seconds", async () => {
    const r = await post("eraser/checkin", idle, signIn);
    expect(r.status).toBe(200);
    expect(r.body).toMatchObject({
      status: "waiting",
      signing_ready: true,
      next_checkin_seconds: 30,
    });
    expect(Math.abs(Date.parse(r.body.server_time) - Date.now())).toBeLessThan(5000);
    expect(r.body).not.toHaveProperty("permit");
  });

  it("hands an approved stick a signed permit", async () => {
    checkin = { status: "approved", permit };
    const r = await post("eraser/checkin", { ...idle, permit_id: HELD }, signIn);
    expect(r.body.permit).toMatch(/^nwp1\.test-1\.[\w-]+\.[\w-]{86}$/);
    expect(r.body.next_checkin_seconds).toBe(300);
    expect(args("eraser_checkin")).toMatchObject({
      _station: STATION,
      _held_permit: HELD,
      _can_sign: true,
    });
  });

  it.each([
    ["missing", ""],
    ["malformed", "test-1:AAAA"],
  ])("with a %s signing key: no permit, no server error", async (_n, value) => {
    vi.stubEnv("ERASER_PERMIT_KEY", value);
    vi.spyOn(console, "error").mockImplementation(() => {});
    checkin = { status: "approved", permit: null };
    const r = await post("eraser/checkin", idle, signIn);
    expect(r.status).toBe(200);
    expect(r.body.signing_ready).toBe(false);
    expect(r.body).not.toHaveProperty("permit");
    expect(args("eraser_checkin")).toMatchObject({ _can_sign: false });
  });

  it("tells a blocked stick that it is blocked", async () => {
    checkin = { status: "blocked", permit: null };
    const r = await post("eraser/checkin", idle, signIn);
    expect([r.status, r.body.status, "permit" in r.body]).toEqual([200, "blocked", false]);
  });

  it("asks every minute during a wipe and shortens laptop text to 120 characters", async () => {
    checkin = { status: "approved", permit: null };
    const laptop = { manufacturer: "D\u0000ell", model: "😀".repeat(200), serial: null };
    const r = await post("eraser/checkin", { ...idle, erasing: true, laptop }, signIn);
    expect(r.body.next_checkin_seconds).toBe(60);
    expect(args("eraser_checkin")._laptop).toEqual({
      manufacturer: "Dell",
      model: "😀".repeat(120),
      serial: null,
    });
  });

  it("treats a damaged held permit id as none, so the stick gets a new permit", async () => {
    await post("eraser/checkin", { ...idle, permit_id: "damaged" }, signIn);
    expect(args("eraser_checkin")._held_permit).toBeNull();
  });
});

it("answers 404 for an unknown eraser address", async () => {
  expect((await post("eraser/erase", {}, signIn)).status).toBe(404);
});
