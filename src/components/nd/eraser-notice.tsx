import { Info } from "lucide-react";

export const NOT_SWITCHED_ON = "NexWipe Eraser is not switched on for your company.";

export function EraserNotice({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex items-start gap-2 rounded-lg border border-info/30 bg-info-soft p-4 text-sm text-info">
      <Info className="mt-0.5 size-4 shrink-0" aria-hidden />
      <p>{children}</p>
    </div>
  );
}
