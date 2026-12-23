// Company eraser sticks: /eraser/enroll and /eraser/checkin of the station API. All rules (company switch, approval,
// blocking, when a permit is due) live in the database functions of migration 0030; this only translates and signs.
import type { ZodTypeAny, z } from "zod";
import { EraserCheckinRequest, EraserEnrollRequest } from "@/lib/agent-api/eraser-schemas";
import { loadPermitKey, signPermit, type PermitClaims } from "./permit.server";

/** The station API's own helpers, passed in by handleAgentRequest. */
interface Api {
  json(status: number, body: unknown): Response;
  readBody<S extends ZodTypeAny>(request: Request, schema: S): Promise<z.infer<S>>;
  rpc<T = Record<string, unknown>>(fn: string, args: Record<string, unknown>): Promise<T>;
  signIn(request: Request): Record<string, unknown>;
  source(request: Request): string;
}

/** Returns null for an address or method it does not have. */
export async function handleEraserRequest(
  request: Request,
  action: string,
  api: Api,
): Promise<Response | null> {
  if (request.method !== "POST") return null;

  if (action === "enroll") {
    const body = await api.readBody(request, EraserEnrollRequest);
    const res = await api.rpc("eraser_enroll", {
      _key: body.stick_key,
      _stick_uid: body.stick_id,
      _usb_serial: body.usb_serial ?? null,
      _usb_size: body.usb_size_bytes,
      _version: body.version,
      _source: api.source(request),
    });
    if (res["ok"] !== true)
      return api.json(Number(res["http_status"]) || 401, {
        error: { code: res["error"], message: res["message"] },
      });
    const { ok: _ok, ...enrolled } = res;
    return api.json(201, enrolled);
  }

  if (action === "checkin") {
    const { station_id } = await api.rpc("eraser_authenticate", api.signIn(request));
    const body = await api.readBody(request, EraserCheckinRequest);
    const key = await loadPermitKey(process.env["ERASER_PERMIT_KEY"]);
    const { status, permit } = await api.rpc<{ status: string; permit: PermitClaims | null }>(
      "eraser_checkin",
      {
        _station: station_id,
        _version: body.version,
        _held_permit: body.permit_id ?? null,
        _erasing: body.erasing,
        _laptop: body.laptop ?? null,
        _can_sign: key !== null,
      },
    );
    return api.json(200, {
      status,
      server_time: new Date().toISOString(),
      signing_ready: key !== null,
      next_checkin_seconds: body.erasing ? 60 : status === "waiting" ? 30 : 300,
      ...(permit && key ? { permit: await signPermit(permit, key) } : {}),
    });
  }
  return null;
}
