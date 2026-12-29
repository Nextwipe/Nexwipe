import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

const rpc = vi.fn();
const refetch = vi.fn();
let role = "owner";
let access: { data?: boolean } = { data: true };
let image: { data?: unknown; error?: Error } = { data: null };
const getLinks = vi.fn();
let stations: Record<string, unknown>[] = [];
vi.mock("@tanstack/react-start", () => ({ useServerFn: () => getLinks }));
vi.mock("@/lib/stick-image.functions", () => ({ getEraserImageLinks: {}, getStickImageLinks: {} }));
vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock("@/integrations/supabase/client", () => ({ supabase: { rpc } }));
vi.mock("@tanstack/react-query", () => ({
  useQueryClient: () => ({ invalidateQueries: refetch }),
}));
vi.mock("@/lib/org-context", () => ({
  useOrg: () => ({ orgId: "org-1", role, current: { org: { name: "Test Co" } } }),
}));
vi.mock("@/lib/queries", () => ({
  useEraserAccess: () => access,
  useEraserStickKeys: () => ({ data: [] }),
  useEraserStations: () => ({ data: stations }),
  useEraserImage: () => image,
  useEraserSigningReady: () => ({ data: true }),
  useMembers: () => ({ data: [] }),
  memberName: () => "Someone",
  formatDateTime: (s: string) => s,
}));
const { PrepareEraserStick } = await import("./eraser-prepare-stick");
const { EraserSticks } = await import("./eraser-sticks");

const station = (id: string, status: string, serial: string | null = "USB-" + id) => ({
  id,
  status,
  stick_uid: id.repeat(32).slice(0, 32),
  usb_serial: serial,
  version: "0.6.0",
  stick_key_id: "k1",
  registered_at: new Date().toISOString(),
  last_seen_at: new Date().toISOString(),
  permit_expires_at: null,
  approved_by: null,
  erasing_laptop: null,
  erasing_since: null,
  erase_ended_at: null,
  eraser_stick_keys: { label: "Warehouse", cancelled_at: null },
});

let saved: Blob[] = [];
beforeEach(() => {
  role = "owner";
  access = { data: true };
  stations = [];
  image = { data: null };
  saved = [];
  rpc.mockReset().mockResolvedValue({
    data: { id: "k1", key: "nwesk_" + "0".repeat(64) },
    error: null,
  });
  refetch.mockReset();
  URL.createObjectURL = (b: Blob | MediaSource) => (saved.push(b as Blob), "blob:x");
  URL.revokeObjectURL = () => {};
  HTMLAnchorElement.prototype.click = () => {};
});
afterEach(cleanup);

// jsdom's Blob has no text()
const readText = (b: Blob) =>
  new Promise<string>((done) => {
    const r = new FileReader();
    r.onload = () => done(String(r.result));
    r.readAsText(b);
  });
const type = (label: RegExp, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });

it("puts the Wi-Fi password in the file and never sends it to the server", async () => {
  render(<PrepareEraserStick />);
  type(/setup file name/i, "Warehouse 1");
  type(/wi-fi name/i, "Bench");
  type(/wi-fi password/i, "secret-pass");
  fireEvent.click(screen.getByRole("button", { name: /create setup file/i }));
  fireEvent.click(await screen.findByRole("button", { name: /download setup file/i }));
  expect(rpc.mock.calls).toEqual([
    ["create_eraser_stick_key", { _org: "org-1", _label: "Warehouse 1" }],
  ]);
  expect(JSON.parse(await readText(saved[0]!)).wifi).toEqual({
    ssid: "Bench",
    password: "secret-pass",
  });
});

it("explains a wrong Wi-Fi password before anything is created", () => {
  render(<PrepareEraserStick />);
  type(/setup file name/i, "Warehouse 1");
  type(/wi-fi name/i, "Bench");
  type(/wi-fi password/i, "short");
  fireEvent.click(screen.getByRole("button", { name: /create setup file/i }));
  expect(screen.getByText(/8 to 63 characters/i)).toBeTruthy();
  expect(rpc).not.toHaveBeenCalled();
});

it("says so when the company is not switched on", () => {
  access = { data: false };
  render(<PrepareEraserStick />);
  expect(screen.getByText("NexWipe Eraser is not switched on for your company.")).toBeTruthy();
  expect(screen.queryByRole("button", { name: /create setup file/i })).toBeNull();
});

it("approves the ticked sticks; one without a serial cannot be ticked", async () => {
  stations = [station("a", "waiting"), station("b", "waiting", null), station("c", "approved")];
  rpc.mockResolvedValue({ data: 1, error: null });
  render(<EraserSticks />);
  expect(screen.getByText(/use another usb stick/i)).toBeTruthy();
  expect(screen.getByRole("button", { name: /^approve/i })).toHaveProperty("disabled", true);
  fireEvent.click(screen.getByRole("checkbox", { name: /AAAAAA/ }));
  fireEvent.click(screen.getByRole("button", { name: /^approve 1/i }));
  fireEvent.click(screen.getByRole("button", { name: /yes, approve/i }));
  await waitFor(() => expect(rpc).toHaveBeenCalledWith("approve_eraser_stations", { _ids: ["a"] }));
});

it("shows why an approval was refused and reloads the list", async () => {
  stations = [station("a", "waiting")];
  rpc.mockResolvedValue({ data: null, error: { message: "Nothing was approved; reload." } });
  render(<EraserSticks />);
  fireEvent.click(screen.getByRole("checkbox", { name: /AAAAAA/ }));
  fireEvent.click(screen.getByRole("button", { name: /^approve 1/i }));
  fireEvent.click(screen.getByRole("button", { name: /yes, approve/i }));
  expect((await screen.findByRole("alert")).textContent).toContain("Nothing was approved");
  expect(refetch).toHaveBeenCalled();
});

it("gives technicians the list without any buttons to act", () => {
  role = "technician";
  stations = [station("a", "waiting")];
  render(<EraserSticks />);
  expect(screen.getByText("AAAAAA")).toBeTruthy();
  expect(screen.queryByRole("checkbox")).toBeNull();
  expect(screen.queryByRole("button", { name: /approve|block/i })).toBeNull();
});

it("says the image is not released until one is promoted, then offers the download", () => {
  render(<PrepareEraserStick />);
  expect(screen.getByText(/not released yet/i)).toBeTruthy();
  expect(screen.queryByRole("button", { name: /download eraser image/i })).toBeNull();
  cleanup();
  image = { data: { version: "0.1.0-company-abc1234" } };
  render(<PrepareEraserStick />);
  expect(screen.queryByText(/not released yet/i)).toBeNull();
  expect(screen.getByRole("button", { name: /download eraser image/i })).toBeTruthy();
  expect(screen.getByText(/0\.1\.0-company-abc1234/)).toBeTruthy();
  cleanup();
  image = { error: new Error("no connection") };
  render(<PrepareEraserStick />);
  expect(screen.queryByText(/not released yet/i)).toBeNull();
  expect(screen.getByText(/no connection/)).toBeTruthy();
});

it("stops saying Erasing when the stick goes silent, also when no new data arrives", () => {
  vi.useFakeTimers();
  try {
    const at = new Date().toISOString();
    stations = [
      {
        ...station("a", "approved"),
        last_seen_at: at,
        erasing_since: at,
        erasing_laptop: { manufacturer: "Dell", model: "Example" },
      },
    ];
    render(<EraserSticks />);
    expect(screen.getByText(/^Erasing — Dell Example/)).toBeTruthy();
    act(() => vi.advanceTimersByTime(4 * 60_000));
    expect(screen.queryByText(/^Erasing —/)).toBeNull();
    expect(screen.getByText(/^Was erasing, last seen/)).toBeTruthy();
  } finally {
    vi.useRealTimers();
  }
});
