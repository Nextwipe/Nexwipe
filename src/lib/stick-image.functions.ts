import { createServerFn } from "@tanstack/react-start";
import { z } from "zod";
import { requireSupabaseAuth } from "@/integrations/supabase/auth-middleware";
import { ERASER_IMAGE_DIR, STICK_IMAGE_DIR, type StickImageLinks } from "@/lib/stick-image";

const Input = z.object({ orgId: z.string().uuid() });

/** Short-lived download links for the promoted read-only stick image. The image holds no secrets. */
export const getStickImageLinks = createServerFn({ method: "POST" })
  .middleware([requireSupabaseAuth])
  .inputValidator((input: unknown) => Input.parse(input))
  .handler(async ({ data, context }): Promise<StickImageLinks> => {
    const { imageLinks } = await import("@/server/stick-image/links.server");
    return imageLinks(context.supabase, undefined, data.orgId, STICK_IMAGE_DIR);
  });

/** The same for the company eraser image; only for a company that NexWipe Eraser is switched on for. */
export const getEraserImageLinks = createServerFn({ method: "POST" })
  .middleware([requireSupabaseAuth])
  .inputValidator((input: unknown) => Input.parse(input))
  .handler(async ({ data, context }): Promise<StickImageLinks> => {
    const { imageLinks } = await import("@/server/stick-image/links.server");
    return imageLinks(context.supabase, undefined, data.orgId, ERASER_IMAGE_DIR);
  });
