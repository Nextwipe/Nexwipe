import { createFileRoute } from "@tanstack/react-router";
import { EraserGuide } from "@/components/nd/eraser-guide";

export const Route = createFileRoute("/_authenticated/app/eraser/guide")({
  staticData: { sitemap: false },
  head: () => ({ meta: [{ title: "Training guide · NexWipe Eraser" }] }),
  component: EraserGuide,
});
