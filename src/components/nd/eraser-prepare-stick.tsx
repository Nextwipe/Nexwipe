import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Download, Eye, EyeOff, KeyRound } from "lucide-react";
import { supabase } from "@/integrations/supabase/client";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { ErrorBlock, LoadingBlock, PageHeader, errorMessage } from "@/components/nd/page";
import { EraserNotice, NOT_SWITCHED_ON } from "@/components/nd/eraser-notice";
import { ImageDownload } from "@/components/nd/stick-image-download";
import { ToneBadge } from "@/components/nd/status-badge";
import { useOrg } from "@/lib/org-context";
import { can } from "@/lib/permissions";
import { SETUP_FILE_NAME, buildSetupFile, wifiProblem } from "@/lib/eraser";
import { getEraserImageLinks } from "@/lib/stick-image.functions";
import {
  formatDateTime,
  useEraserAccess,
  useEraserImage,
  useEraserStations,
  useEraserStickKeys,
} from "@/lib/queries";

function saveFile(text: string) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type: "application/json" }));
  a.download = SETUP_FILE_NAME;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 10_000);
}

export function PrepareEraserStick() {
  const { role } = useOrg();
  const access = useEraserAccess();
  const header = (
    <PageHeader
      title="Prepare stick"
      description="Make a USB stick that starts a laptop and erases its internal drives. A new stick can only erase after you approve it under Sticks."
    />
  );
  if (access.isLoading) return <LoadingBlock />;
  if (access.error) return <ErrorBlock error={access.error} />;
  return (
    <div className="space-y-6">
      {header}
      {!can(role, "eraser.manage") ? (
        <EraserNotice>Only owners and administrators can prepare sticks.</EraserNotice>
      ) : (
        <>
          {access.data ? <Steps /> : <EraserNotice>{NOT_SWITCHED_ON}</EraserNotice>}
          <SetupFiles />
        </>
      )}
    </div>
  );
}

function Steps() {
  return (
    <ol className="space-y-4">
      <Step n={1} title="Write the eraser image to the stick">
        <p>
          Use a spare USB stick of 4 GB or more. Writing the image deletes everything on that stick.
        </p>
        <EraserImage />
      </Step>
      <Step n={2} title="Make a setup file">
        <SetupFileForm />
      </Step>
      <Step n={3} title="Copy the setup file onto the stick">
        <p>
          Copy <b>{SETUP_FILE_NAME}</b> to the drive named <b>NEXWIPE</b>. The same file works for
          many sticks. Keep only one setup file on a stick. An approved stick that gets a new setup
          file must be approved again.
        </p>
      </Step>
      <Step n={4} title="Start a laptop from the stick and approve it">
        <p>
          The laptop shows a 6-character code. Open <b>Sticks</b>, compare the code and approve.
        </p>
      </Step>
    </ol>
  );
}

function EraserImage() {
  const image = useEraserImage();
  if (image.error) return <ErrorBlock error={image.error} />;
  if (image.data === undefined) return <LoadingBlock />;
  if (!image.data)
    return (
      <p className="font-medium text-foreground">
        Not released yet. The download appears here after the image has passed its test on a real
        laptop.
      </p>
    );
  return (
    <>
      <p>
        Download it and write it with <b>balenaEtcher</b>. Version {image.data.version}.
      </p>
      <ImageDownload links={getEraserImageLinks} label="Download eraser image" />
    </>
  );
}

function Step({ n, title, children }: { n: number; title: string; children: React.ReactNode }) {
  return (
    <li className="rounded-lg border border-border bg-card p-4">
      <h2 className="text-base font-semibold text-foreground">
        {n}. {title}
      </h2>
      <div className="mt-2 max-w-2xl space-y-2 text-sm text-muted-foreground">{children}</div>
    </li>
  );
}

function SetupFileForm() {
  const { orgId, current } = useOrg();
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [file, setFile] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [problem, setProblem] = useState<ReturnType<typeof wifiProblem>>(null);

  async function onCreate(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const f = new FormData(form);
    const wifi = { ssid: String(f.get("ssid") ?? ""), password: String(f.get("password") ?? "") };
    const wrong = wifiProblem(wifi);
    setProblem(wrong);
    if (wrong) {
      form.querySelector<HTMLInputElement>(`[name="${wrong.field}"]`)?.focus();
      return;
    }
    setBusy(true);
    const { data, error } = await supabase.rpc("create_eraser_stick_key", {
      _org: orgId,
      _label: String(f.get("label") ?? "").trim(),
    });
    setBusy(false);
    if (error) {
      toast.error(errorMessage(error));
      return;
    }
    setFile(
      buildSetupFile({ key: (data as { key: string }).key, orgName: current.org.name, wifi }),
    );
    setSaved(false);
    qc.invalidateQueries({ queryKey: ["eraser-stick-keys", orgId] });
  }

  if (file)
    return (
      <div className="space-y-3" role="status">
        <p>
          The setup file is ready. It is shown only this once: download it now. If you lose it,
          cancel it below and make a new one.
        </p>
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            onClick={() => {
              saveFile(file);
              setSaved(true);
            }}
          >
            <Download /> {saved ? "Download setup file again" : "Download setup file"}
          </Button>
          {saved && (
            <Button type="button" variant="outline" onClick={() => setFile(null)}>
              Make another
            </Button>
          )}
        </div>
      </div>
    );

  const error = (field: "ssid" | "password") =>
    problem?.field === field ? (
      <p id={`eraser-${field}-error`} className="text-xs text-danger">
        {problem.message}
      </p>
    ) : null;
  const invalid = (field: "ssid" | "password") => ({
    "aria-invalid": problem?.field === field,
    "aria-describedby":
      problem?.field === field ? `eraser-${field}-error eraser-wifi-help` : "eraser-wifi-help",
    onChange: () => problem?.field === field && setProblem(null),
  });
  return (
    <form onSubmit={onCreate} className="space-y-4">
      <div className="space-y-1.5">
        <Label htmlFor="eraser-label">Setup file name (required)</Label>
        <Input
          id="eraser-label"
          name="label"
          required
          maxLength={120}
          autoComplete="off"
          placeholder="For example: Warehouse 1"
        />
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-1.5">
          <Label htmlFor="eraser-ssid">Wi-Fi name (optional)</Label>
          <Input
            id="eraser-ssid"
            name="ssid"
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            {...invalid("ssid")}
          />
          {error("ssid")}
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="eraser-password">Wi-Fi password</Label>
          <div className="flex gap-1">
            <Input
              id="eraser-password"
              name="password"
              type={showPassword ? "text" : "password"}
              autoComplete="new-password"
              autoCapitalize="none"
              spellCheck={false}
              {...invalid("password")}
            />
            <Button
              type="button"
              variant="outline"
              size="icon"
              aria-label="Show typed characters"
              aria-pressed={showPassword}
              onClick={() => setShowPassword((v) => !v)}
            >
              {showPassword ? <EyeOff /> : <Eye />}
            </Button>
          </div>
          {error("password")}
        </div>
      </div>
      <p id="eraser-wifi-help" className="text-xs">
        Not needed with a network cable. Use a guest or bench Wi-Fi, not the office network: the
        password is saved readable on every stick. It goes only into the file and is not sent to
        NexWipe.
      </p>
      <Button type="submit" loading={busy}>
        <KeyRound /> Create setup file
      </Button>
    </form>
  );
}

type KeyRow = NonNullable<ReturnType<typeof useEraserStickKeys>["data"]>[number];

function SetupFiles() {
  const { orgId } = useOrg();
  const qc = useQueryClient();
  const keys = useEraserStickKeys();
  const stations = useEraserStations();
  const [ask, setAsk] = useState<{ key: KeyRow; block: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const count = (id: string, ...status: string[]) =>
    (stations.data ?? []).filter((s) => s.stick_key_id === id && status.includes(s.status)).length;

  async function onCancel() {
    if (!ask) return;
    setBusy(true);
    const { data, error } = await supabase.rpc("cancel_eraser_stick_key", {
      _key_id: ask.key.id,
      _block_sticks: ask.block,
    });
    setBusy(false);
    setAsk(null);
    if (error) toast.error(errorMessage(error));
    else toast.success(ask.block ? `Cancelled. Sticks blocked: ${data}.` : "Setup file cancelled.");
    qc.invalidateQueries({ queryKey: ["eraser-stick-keys", orgId] });
    qc.invalidateQueries({ queryKey: ["eraser-stations", orgId] });
  }

  if (keys.error) return <ErrorBlock error={keys.error} />;
  if (!keys.data?.length) return null;
  const active = ask ? count(ask.key.id, "waiting", "approved") : 0;
  return (
    <section aria-labelledby="setup-files" className="space-y-3">
      <h2 id="setup-files" className="text-base font-semibold text-foreground">
        Setup files
      </h2>
      <div className="relative overflow-x-auto rounded-lg border border-border bg-card">
        <table className="w-full text-sm">
          <thead className="border-b border-border text-left text-xs uppercase tracking-wide text-muted-foreground">
            <tr>
              <th scope="col" className="px-3 py-2 font-medium">
                Name
              </th>
              <th scope="col" className="px-3 py-2 font-medium">
                Made
              </th>
              <th scope="col" className="px-3 py-2 font-medium">
                Sticks
              </th>
              <th scope="col" className="px-3 py-2 font-medium">
                <span className="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {keys.data.map((k) => (
              <tr key={k.id}>
                <th scope="row" className="px-3 py-2 text-left font-medium text-foreground">
                  {k.label}
                  {k.cancelled_at && (
                    <ToneBadge tone="neutral" className="ml-2">
                      Cancelled
                    </ToneBadge>
                  )}
                </th>
                <td className="whitespace-nowrap px-3 py-2 text-muted-foreground">
                  {formatDateTime(k.created_at)}
                </td>
                <td className="whitespace-nowrap px-3 py-2 text-muted-foreground">
                  {count(k.id, "approved")} approved, {count(k.id, "waiting")} waiting
                </td>
                <td className="px-3 py-2">
                  <div className="flex flex-wrap justify-end gap-1">
                    {!k.cancelled_at && (
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => setAsk({ key: k, block: false })}
                      >
                        Cancel setup file
                      </Button>
                    )}
                    {(!k.cancelled_at || count(k.id, "waiting", "approved") > 0) && (
                      <Button
                        variant="ghost"
                        size="sm"
                        className="text-danger"
                        onClick={() => setAsk({ key: k, block: true })}
                      >
                        {k.cancelled_at
                          ? "Block all its sticks"
                          : "Cancel and block all its sticks"}
                      </Button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <Dialog open={!!ask} onOpenChange={(v) => !v && setAsk(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>
              {ask?.block
                ? `Block ${active} ${active === 1 ? "stick" : "sticks"} of “${ask.key.label}”?`
                : `Cancel “${ask?.key.label}”?`}
            </DialogTitle>
            <DialogDescription>
              {ask?.block
                ? "The setup file stops working and every stick made with it is blocked. A blocked stick stops erasing at its next contact with NexWipe; one that stays offline can erase until its permit ends, at most 30 days. This cannot be undone: a blocked stick must be written again and approved again."
                : "No new stick can use this file, and its waiting sticks can no longer be approved. Sticks you already approved keep working. This cannot be undone."}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setAsk(null)}>
              Go back
            </Button>
            <Button variant="destructive" loading={busy} onClick={onCancel}>
              {ask?.block ? "Yes, block them" : "Yes, cancel it"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </section>
  );
}
