import type { SupabaseClient } from "@supabase/supabase-js";
import type { Database } from "@/integrations/supabase/types";
import {
  ERASER_IMAGE_DIR,
  STICK_IMAGE_BUCKET,
  StickImageManifest,
  type ImageDir,
  type StickImageLinks,
} from "@/lib/stick-image";

type Client = SupabaseClient<Database>;
type Bucket = ReturnType<Client["storage"]["from"]>;

const serverBucket = async (): Promise<Bucket> =>
  (await import("@/integrations/supabase/client.server")).supabaseAdmin.storage.from(
    STICK_IMAGE_BUCKET,
  );

/**
 * One-hour download links for the promoted image in `dir`, or null when none is promoted. Owners/administrators only
 * (two-step sign-in is checked by has_org_role in the database); the eraser image also needs the company's switch.
 */
export async function imageLinks(
  user: Client,
  getBucket: () => Promise<Bucket> = serverBucket,
  orgId: string,
  dir: ImageDir,
): Promise<StickImageLinks> {
  const { data: allowed, error } = await user.rpc("has_org_role", {
    _org: orgId,
    _roles: ["owner", "admin"],
  });
  if (error || allowed !== true)
    throw new Error(
      "Only owners and administrators (signed in with two-step verification) can download the stick image",
    );
  if (dir === ERASER_IMAGE_DIR) {
    const access = await user
      .from("eraser_org_access")
      .select("enabled")
      .eq("org_id", orgId)
      .maybeSingle();
    if (access.error || access.data?.enabled !== true)
      throw new Error("NexWipe Eraser is not switched on for this company");
  }
  const bucket = await getBucket();
  const latest = await bucket.download(`${dir}/latest.json`);
  if (latest.error || !latest.data) return null; // nothing promoted yet
  const manifest = StickImageManifest.parse(JSON.parse(await latest.data.text()));
  const signed = await bucket.createSignedUrls(
    manifest.parts.map((p) => `${dir}/builds/${manifest.version}/${p.name}`),
    3600,
  );
  if (signed.error || signed.data.some((s) => !s.signedUrl))
    throw new Error("The stick image is incomplete in storage; ask NexWipe support");
  return { manifest, urls: signed.data.map((s) => s.signedUrl as string) };
}
