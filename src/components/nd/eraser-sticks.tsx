import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ShieldCheck, ShieldOff, Usb } from "lucide-react";
import { supabase } from "@/integrations/supabase/client";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  EmptyState,
  ErrorBlock,
  LoadingBlock,
  Mono,
  PageHeader,
  errorMessage,
} from "@/components/nd/page";
import { EraserNotice, NOT_SWITCHED_ON } from "@/components/nd/eraser-notice";
import { ToneBadge } from "@/components/nd/status-badge";
import { useOrg } from "@/lib/org-context";
import { can } from "@/lib/permissions";
import { relativeTime } from "@/lib/jobs";
import { stationLine, stickCode } from "@/lib/eraser";
import {
  formatDateTime,
  memberName,
  useEraserAccess,
  useEraserSigningReady,
  useEraserStations,
  useMembers,
} from "@/lib/queries";

type Station = NonNullable<ReturnType<typeof useEraserStations>["data"]>[number];
const MAX = 100; // the database refuses more in one go
const ORDER: Record<string, number> = { waiting: 0, approved: 1, blocked: 2 };
const sticks = (n: number) => `${n} ${n === 1 ? "stick" : "sticks"}`;

/** Why a waiting stick cannot be approved; the database enforces the same rules. */
function cannotApprove(s: Station): string | null {
  if (!s.usb_serial) return "This USB stick reports no serial number. Use another USB stick.";
  if (s.eraser_stick_keys?.cancelled_at) return "Its setup file was cancelled.";
  return null;
}

export function EraserSticks() {
  const { orgId, role } = useOrg();
  const qc = useQueryClient();
  const access = useEraserAccess();
  const stations = useEraserStations();
  const signing = useEraserSigningReady();
  const members = useMembers();
  const manage = can(role, "eraser.manage");
  const [ticked, setTicked] = useState<ReadonlySet<string>>(new Set());
  const [ask, setAsk] = useState<{ action: "approve" | "block"; rows: Station[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  // Unchanged data does not redraw the page, so a silent stick needs the clock to do it.
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), 15_000);
    return () => clearInterval(t);
  }, []);

  const rows = [...(stations.data ?? [])].sort(
    (a, b) => (ORDER[a.status] ?? 3) - (ORDER[b.status] ?? 3),
  );
  const selected = rows.filter((s) => ticked.has(s.id) && s.status !== "blocked");
  const toApprove = selected.filter((s) => s.status === "waiting" && !cannotApprove(s));

  async function onConfirm() {
    if (!ask) return;
    setBusy(true);
    setRefused(null);
    const fn = ask.action === "approve" ? "approve_eraser_stations" : "block_eraser_stations";
    const { data, error } = await supabase.rpc(fn, { _ids: ask.rows.map((s) => s.id) });
    setBusy(false);
    setAsk(null);
    setTicked(new Set());
    if (error) setRefused(errorMessage(error));
    else toast.success(`${ask.action === "approve" ? "Approved" : "Blocked"}: ${sticks(data)}.`);
    qc.invalidateQueries({ queryKey: ["eraser-stations", orgId] });
  }

  const toggle = (id: string, on: boolean) => {
    const next = new Set(ticked);
    if (on) next.add(id);
    else next.delete(id);
    setTicked(next);
  };

  if (access.isLoading || stations.isLoading) return <LoadingBlock />;
  const failed = access.error ?? stations.error;
  if (failed) return <ErrorBlock error={failed} />;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Sticks"
        description="Your company's eraser sticks. A stick can erase only after an owner or administrator approves it."
        actions={
          manage && (
            <>
              <Button
                disabled={!access.data || toApprove.length === 0 || toApprove.length > MAX}
                onClick={() => setAsk({ action: "approve", rows: toApprove })}
              >
                <ShieldCheck /> Approve {toApprove.length || ""}
              </Button>
              <Button
                variant="outline"
                disabled={selected.length === 0 || selected.length > MAX}
                onClick={() => setAsk({ action: "block", rows: selected })}
              >
                <ShieldOff /> Block {selected.length || ""}
              </Button>
            </>
          )
        }
      />
      {!access.data && <EraserNotice>{NOT_SWITCHED_ON}</EraserNotice>}
      {access.data && signing.data === false && (
        <EraserNotice>
          Sticks cannot receive their permit yet: the signing key of the NexWipe server is missing
          or wrong. Approved sticks keep waiting. Ask NexWipe support.
        </EraserNotice>
      )}
      {selected.length > MAX && <EraserNotice>Choose at most {MAX} sticks at once.</EraserNotice>}
      {refused && (
        <p
          role="alert"
          className="rounded-lg border border-danger/30 bg-danger-soft p-4 text-sm text-danger"
        >
          {refused}
        </p>
      )}

      {rows.length === 0 ? (
        <EmptyState
          icon={Usb}
          title="No sticks yet"
          description="A stick appears here the first time it is online with your company's setup file."
        />
      ) : (
        <div className="relative overflow-x-auto rounded-lg border border-border bg-card">
          <table className="w-full text-sm">
            <caption className="sr-only">Eraser sticks</caption>
            <thead className="border-b border-border text-left text-xs uppercase tracking-wide text-muted-foreground">
              <tr>
                {manage && (
                  <th scope="col" className="w-10 px-3 py-2">
                    <span className="sr-only">Choose</span>
                  </th>
                )}
                <th scope="col" className="px-3 py-2 font-medium">
                  Code
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  Status
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  Setup file
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  Last online
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  Permit until
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  Approved by
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  Version
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {rows.map((s) => {
                const line = stationLine(s, now);
                const why = s.status === "waiting" ? cannotApprove(s) : null;
                const code = stickCode(s.stick_uid);
                return (
                  <tr key={s.id} className="align-top">
                    {manage && (
                      <td className="px-3 py-2.5">
                        {s.status !== "blocked" && (
                          <Checkbox
                            aria-label={`Choose stick ${code}`}
                            checked={ticked.has(s.id)}
                            onCheckedChange={(v) => toggle(s.id, v === true)}
                          />
                        )}
                      </td>
                    )}
                    <th scope="row" className="px-3 py-2 text-left font-medium text-foreground">
                      <Mono>{code}</Mono>
                    </th>
                    <td className="min-w-56 px-3 py-2">
                      <ToneBadge tone={line.tone}>{line.status}</ToneBadge>
                      {line.activity && <p className="mt-1 text-foreground">{line.activity}</p>}
                      {why && <p className="mt-1 text-xs text-warning">{why}</p>}
                    </td>
                    <td className="px-3 py-2 text-muted-foreground">
                      {s.eraser_stick_keys?.label ?? "—"}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2 text-muted-foreground">
                      {relativeTime(s.last_seen_at)}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2 text-muted-foreground">
                      {s.status === "approved" ? formatDateTime(s.permit_expires_at) : "—"}
                    </td>
                    <td className="px-3 py-2 text-muted-foreground">
                      {s.approved_by
                        ? memberName(members.data?.find((m) => m.user_id === s.approved_by))
                        : "—"}
                    </td>
                    <td className="px-3 py-2 text-muted-foreground">{s.version ?? "—"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <Dialog open={!!ask} onOpenChange={(v) => !v && setAsk(null)}>
        <DialogContent className="max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>
              {ask?.action === "approve" ? "Approve" : "Block"} {sticks(ask?.rows.length ?? 0)}?
            </DialogTitle>
            <DialogDescription>
              {ask?.action === "approve"
                ? "An approved stick can erase the internal drives of any laptop it starts. Approve only codes you see on your own laptops' screens."
                : "A blocked stick stops erasing at its next contact with NexWipe. One that stays offline can erase until its permit ends, at most 30 days. A wipe that is already running finishes. This cannot be undone: to use a blocked stick again, copy its reports off, write it again and approve it again."}
            </DialogDescription>
          </DialogHeader>
          <p className="break-words font-mono text-sm text-foreground">
            {ask?.rows.map((s) => stickCode(s.stick_uid)).join(", ")}
          </p>
          <DialogFooter>
            <Button variant="outline" onClick={() => setAsk(null)}>
              Go back
            </Button>
            <Button
              variant={ask?.action === "block" ? "destructive" : "default"}
              loading={busy}
              onClick={onConfirm}
            >
              Yes, {ask?.action}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
