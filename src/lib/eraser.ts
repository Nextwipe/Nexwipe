// NexWipe Eraser company sticks: setup file and the texts of the Sticks page. The rules live in the database (0030).

export const SETUP_FILE_NAME = "nexwipe-eraser-setup.json";
export type Wifi = { ssid: string; password: string };

const bytes = (s: string) => new TextEncoder().encode(s).length;

/** Wi-Fi is typed exactly as it will be used: nothing is trimmed. No name and no password = cable only. */
export function wifiProblem(w: Wifi): { field: "ssid" | "password"; message: string } | null {
  if (!w.ssid && w.password)
    return { field: "ssid", message: "Enter the Wi-Fi name, or clear the password." };
  if (bytes(w.ssid) > 32) return { field: "ssid", message: "This Wi-Fi name is too long." };
  if (w.password && (w.password.length < 8 || bytes(w.password) > 63))
    return {
      field: "password",
      message: "A Wi-Fi password has 8 to 63 characters. Leave it empty for an open network.",
    };
  return null;
}

/** Made in the browser, so the Wi-Fi password never reaches our server. Gives no right to erase. */
export function buildSetupFile(f: { key: string; orgName: string; wifi?: Wifi }): string {
  const { key, orgName, wifi } = f;
  return (
    JSON.stringify(
      {
        type: "nexwipe-eraser-setup/1",
        company: orgName,
        stick_key: key,
        ...(wifi?.ssid ? { wifi: { ssid: wifi.ssid, password: wifi.password } } : {}),
      },
      null,
      2,
    ) + "\n"
  );
}

/** The 6-character code shown on the laptop screen and in the app. */
export const stickCode = (uid: string) => uid.slice(0, 6).toUpperCase();

export interface EraserStation {
  status: string;
  last_seen_at: string;
  erasing_laptop: unknown;
  erasing_since: string | null;
  erase_ended_at: string | null;
}

const STATUS = {
  waiting: { status: "Waiting", tone: "warning" },
  approved: { status: "Approved", tone: "success" },
  blocked: { status: "Blocked", tone: "danger" },
} as const;

/** A stick reports every minute during a wipe; longer silence means we do not know. */
const SILENT_MS = 3 * 60_000;

function clock(iso: string, now: Date): string {
  const d = new Date(iso);
  const time = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  if (d.toDateString() === now.toDateString()) return time;
  return `${d.toLocaleDateString("en-GB", { day: "numeric", month: "short" })}, ${time}`;
}

function laptopName(laptop: unknown): string {
  const l = (laptop ?? {}) as { manufacturer?: string | null; model?: string | null };
  const maker = (l.manufacturer ?? "").replace(/,?\s+(inc|corp|corporation|ltd)\.?$/i, "");
  const model = l.model ?? "";
  if (model.toLowerCase().startsWith(maker.toLowerCase())) return model || "unknown laptop";
  return [maker, model].filter(Boolean).join(" ");
}

/** Never says "Erased": in part 1 the result is only in the report on the stick. */
export function stationLine(s: EraserStation, now: Date) {
  const meta = STATUS[s.status as keyof typeof STATUS] ?? { status: s.status, tone: "neutral" };
  let activity: string | null = null;
  if (s.erase_ended_at)
    // The stick only knows that no wipe runs now; after a power cut that is not the same as finished.
    activity = `Stopped erasing, reported ${clock(s.erase_ended_at, now)} — read the result in the report on the stick`;
  else if (s.erasing_since && now.getTime() - Date.parse(s.last_seen_at) > SILENT_MS)
    activity = `Was erasing, last seen ${clock(s.last_seen_at, now)}`;
  else if (s.erasing_since)
    activity = `Erasing — ${laptopName(s.erasing_laptop)}, since ${clock(s.erasing_since, now)}`;
  return { ...meta, activity };
}
