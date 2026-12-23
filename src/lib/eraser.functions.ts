import { createServerFn } from "@tanstack/react-start";
import { requireSupabaseAuth } from "@/integrations/supabase/auth-middleware";

/** Whether the server can sign permits. Without its key sticks register and wait; the Sticks page says why. */
export const getEraserSigningReady = createServerFn({ method: "GET" })
  .middleware([requireSupabaseAuth])
  .handler(async (): Promise<boolean> => {
    const { loadPermitKey } = await import("@/server/agent-api/eraser/permit.server");
    return (await loadPermitKey(process.env["ERASER_PERMIT_KEY"])) !== null;
  });
