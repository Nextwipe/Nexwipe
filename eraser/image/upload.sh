#!/usr/bin/env bash
# Uploads a company eraser image to the app's private storage, in checked pieces, as a candidate (never offered by itself).
# Usage: STICK_UPLOAD_TOKEN=... NEXWIPE_URL=https://nexwipe.co upload.sh <...-company.img.xz> <short commit id>
set -euo pipefail
IMG="${1:?image}"; COMMIT="${2:?commit id}"
[[ "$IMG" == *-company.img.xz ]] || { echo "not a company image: $IMG" >&2; exit 1; }
BASE="$(basename "$IMG" -company.img.xz)"
VERSION="${BASE#nexwipe-eraser-preview-}-company-$COMMIT"
P="$(mktemp -d)"; trap 'rm -rf "$P"' EXIT
split -b 32M -d -a 3 "$IMG" "$P/part-"
python3 - "$IMG" "$VERSION" "$P" > "$P/manifest.json" <<'PY'
import hashlib, json, os, sys
img, version, folder = sys.argv[1:]
def h(p):
    with open(p, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()
parts = sorted(n for n in os.listdir(folder) if n.startswith("part-"))
print(json.dumps({"version": version, "file": f"nexwipe-eraser-company-{version.replace('-company', '')}.img.xz",
                  "size": os.path.getsize(img), "sha256": h(img),
                  "parts": [{"name": n, "size": os.path.getsize(f"{folder}/{n}"), "sha256": h(f"{folder}/{n}")} for n in parts]}))
PY
for f in "$P"/part-* "$P/manifest.json"; do   # the token goes in through a file descriptor, not the process list
  curl -sS --fail-with-body --retry 3 --retry-all-errors -X PUT -H @<(printf 'authorization: Bearer %s' "$STICK_UPLOAD_TOKEN") \
    --data-binary "@$f" "$NEXWIPE_URL/api/public/eraser-image/upload/$VERSION/$(basename "$f")" >&2; echo >&2
done
echo "Uploaded candidate $VERSION. Offer it only after its test on a real laptop: Actions -> Promote NexWipe stick image -> image: eraser -> $VERSION"
