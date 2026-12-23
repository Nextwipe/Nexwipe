import { createFileRoute } from "@tanstack/react-router";
import { EraserSticks } from "@/components/nd/eraser-sticks";

export const Route = createFileRoute("/_authenticated/app/eraser/sticks")({
  staticData: { sitemap: false },
  head: () => ({ meta: [{ title: "Sticks · NexWipe Eraser" }] }),
  component: EraserSticks,
});
