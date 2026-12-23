import { createFileRoute } from "@tanstack/react-router";
import { PrepareEraserStick } from "@/components/nd/eraser-prepare-stick";

export const Route = createFileRoute("/_authenticated/app/eraser/prepare-stick")({
  staticData: { sitemap: false },
  head: () => ({ meta: [{ title: "Prepare stick · NexWipe Eraser" }] }),
  component: PrepareEraserStick,
});
