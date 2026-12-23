import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { loadPermitKey, signPermit, type PermitClaims } from "./permit.server";

const claims: PermitClaims = {
  permit_id: "11111111-1111-4111-8111-111111111111",
  station_id: "22222222-2222-4222-8222-222222222222",
  stick_id: "a1".repeat(16),
  usb_serial: "TESTSN-USB1",
  usb_size_bytes: 16008609792,
  org_id: "33333333-3333-4333-8333-333333333333",
  org_name: "Müller & Söhne",
  issued_at: "2026-12-23T10:00:00+00:00",
  expires_at: "2027-01-22T10:00:00+00:00",
};
const b64 = (b: ArrayBuffer) => Buffer.from(b).toString("base64");

async function newKey(kid = "test-1") {
  const pair = (await crypto.subtle.generateKey("Ed25519", true, [
    "sign",
    "verify",
  ])) as CryptoKeyPair;
  return {
    secret: `${kid}:${b64(await crypto.subtle.exportKey("pkcs8", pair.privateKey))}`,
    publicKey: pair.publicKey,
  };
}

async function verify(token: string, publicKey: CryptoKey) {
  const cut = token.lastIndexOf(".");
  return crypto.subtle.verify(
    "Ed25519",
    publicKey,
    Buffer.from(token.slice(cut + 1), "base64url"),
    new TextEncoder().encode(token.slice(0, cut)),
  );
}

describe("signPermit", () => {
  it("signs a permit the public key accepts, with whole-second times", async () => {
    const { secret, publicKey } = await newKey();
    const token = await signPermit(claims, (await loadPermitKey(secret))!);
    const [prefix, kid, body] = token.split(".");
    expect([prefix, kid]).toEqual(["nwp1", "test-1"]);
    expect(await verify(token, publicKey)).toBe(true);
    expect(JSON.parse(Buffer.from(body!, "base64url").toString("utf8"))).toEqual({
      ...claims,
      issued_at: 1798020000,
      expires_at: 1800612000,
    });
  });

  it("fails the check when one character of the content or key id changes", async () => {
    const { secret, publicKey } = await newKey();
    const token = await signPermit(claims, (await loadPermitKey(secret))!);
    const i = token.indexOf(".", 5) + 20;
    const changed = token.slice(0, i) + (token[i] === "A" ? "B" : "A") + token.slice(i + 1);
    expect(await verify(changed, publicKey)).toBe(false);
    expect(await verify(token.replace("test-1", "test-2"), publicKey)).toBe(false);
  });
});

describe("loadPermitKey", () => {
  it("returns null for a missing or malformed secret instead of failing", async () => {
    const { secret } = await newKey();
    const bad = [undefined, "", "no-colon", "k:", "k:!!!", "k:AAAA", ":" + secret.split(":")[1]];
    for (const s of [...bad, "bad kid." + secret, secret.slice(0, -12)])
      expect(await loadPermitKey(s)).toBeNull();
  });

  it("accepts a secret pasted with spaces or a line break around it", async () => {
    expect((await loadPermitKey(` ${(await newKey()).secret}\n`))?.kid).toBe("test-1");
  });
});

// The laptop program checks the same file (eraser/tests/test_permit.py): it locks the format between both sides.
it("the fixture shared with the stick is still valid", async () => {
  const f = JSON.parse(readFileSync("eraser/tests/fixtures/permit-ok.json", "utf8"));
  const kid = f.token.split(".")[1];
  const key = await crypto.subtle.importKey(
    "raw",
    Buffer.from(f.keys[kid], "base64"),
    "Ed25519",
    false,
    ["verify"],
  );
  expect(await verify(f.token, key)).toBe(true);
  expect(JSON.parse(Buffer.from(f.token.split(".")[2], "base64url").toString())).toEqual(f.claims);
});
