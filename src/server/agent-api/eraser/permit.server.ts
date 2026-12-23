// Signs the 30-day permit of an approved company stick (Ed25519). The laptop checks it offline with the public key in
// its image, so the private key exists only in the server secret ERASER_PERMIT_KEY ("<key id>:<base64 PKCS#8>").
// Text: nwp1.<key id>.<base64url JSON>.<base64url signature>; the signature covers everything before the last dot.

/** What public.eraser_checkin returns for a permit that is due. */
export interface PermitClaims {
  permit_id: string;
  station_id: string;
  stick_id: string;
  usb_serial: string;
  usb_size_bytes: number;
  org_id: string;
  org_name: string;
  issued_at: string;
  expires_at: string;
}
export interface PermitKey {
  kid: string;
  key: CryptoKey;
}

function base64url(bytes: Uint8Array): string {
  return btoa(String.fromCharCode(...bytes))
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");
}

/** null when the secret is missing or malformed: sticks then register and wait, and nothing can erase. */
export async function loadPermitKey(secret: string | undefined): Promise<PermitKey | null> {
  if (!secret?.trim()) return null;
  const [, kid, der] = /^([a-z0-9-]{1,32}):([A-Za-z0-9+/]+=*)$/.exec(secret.trim()) ?? [];
  try {
    if (!kid || !der) throw new Error("wrong format");
    const bytes = Uint8Array.from(atob(der), (c) => c.charCodeAt(0));
    return { kid, key: await crypto.subtle.importKey("pkcs8", bytes, "Ed25519", false, ["sign"]) };
  } catch {
    console.error("[agent-api] ERASER_PERMIT_KEY is set but not usable; no permits are issued");
    return null;
  }
}

export async function signPermit(claims: PermitClaims, { kid, key }: PermitKey): Promise<string> {
  const seconds = (iso: string) => Math.floor(Date.parse(iso) / 1000);
  const body = JSON.stringify({
    ...claims,
    issued_at: seconds(claims.issued_at),
    expires_at: seconds(claims.expires_at),
  });
  const text = `nwp1.${kid}.${base64url(new TextEncoder().encode(body))}`;
  const signature = await crypto.subtle.sign("Ed25519", key, new TextEncoder().encode(text));
  return `${text}.${base64url(new Uint8Array(signature))}`;
}
