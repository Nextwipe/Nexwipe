import { createFileRoute } from "@tanstack/react-router";
import { ERASER_IMAGE_DIR } from "@/lib/stick-image";

// Upload door for the company eraser image (GitHub Actions, STICK_UPLOAD_TOKEN): folder eraser-image/ only.
// See src/server/stick-image/handler.server.ts.
async function handle(request: Request, splat: string | undefined) {
  const { handleStickImageRequest, supabaseStickStorage } =
    await import("@/server/stick-image/handler.server");
  return handleStickImageRequest(
    request,
    splat ?? "",
    await supabaseStickStorage(ERASER_IMAGE_DIR),
    process.env["STICK_UPLOAD_TOKEN"],
    ERASER_IMAGE_DIR,
  );
}

export const Route = createFileRoute("/api/public/eraser-image/$")({
  staticData: { sitemap: false },
  server: {
    handlers: {
      PUT: ({ request, params }) => handle(request, params._splat),
      POST: ({ request, params }) => handle(request, params._splat),
    },
  },
});
