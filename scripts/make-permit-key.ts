// Makes the key pair that signs company eraser permits.
//   bun scripts/make-permit-key.ts <key id> <file outside the repository>
// The private key goes only into that file (content of the server secret ERASER_PERMIT_KEY); only the public key is
// printed, for eraser/engine/nw_eraser/permit_keys.json.
import { existsSync, realpathSync, writeFileSync } from "node:fs";
import { basename, dirname, join, sep } from "node:path";

const [kid = "", file = ""] = process.argv.slice(2);
if (!/^[a-z0-9-]{1,32}$/.test(kid) || !file) {
  console.error(
    "Usage: bun scripts/make-permit-key.ts <key id: a-z 0-9 -> <file outside the repository>",
  );
  process.exit(2);
}
const target = join(realpathSync(dirname(file)), basename(file));
for (let d = dirname(target); ; d = dirname(d)) {
  if (existsSync(join(d, ".git"))) {
    console.error(`${target} is inside a git repository (${d}${sep}). Choose another folder.`);
    process.exit(2);
  }
  if (d === dirname(d)) break;
}
const pair = (await crypto.subtle.generateKey("Ed25519", true, [
  "sign",
  "verify",
])) as CryptoKeyPair;
const b64 = async (format: "pkcs8" | "raw", key: CryptoKey) =>
  Buffer.from(await crypto.subtle.exportKey(format, key)).toString("base64");
// wx: never overwrites an existing key
writeFileSync(target, `${kid}:${await b64("pkcs8", pair.privateKey)}\n`, {
  mode: 0o600,
  flag: "wx",
});
console.log(JSON.stringify({ [kid]: await b64("raw", pair.publicKey) }));
