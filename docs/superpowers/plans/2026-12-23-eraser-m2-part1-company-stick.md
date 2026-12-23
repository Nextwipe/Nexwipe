# Eraser M2 part 1 — Company stick: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
> **Owner rule:** one numbered sub-step at a time (1.3, 1.4 …): do it, check it, report in plain words, then the next. Every eraser change adds a plain line to `eraser/CHANGELOG.md`.

**Goal:** A company stick registers itself, erases only after an owner/admin approves it, works offline for 30 days, and can be blocked; the owner gets a guide to train people from.

**Architecture:** New `eraser_*` tables and RPCs (migration 0030) behind three endpoints in the existing station API; the server signs an Ed25519 permit for approved stations. On the stick, a separate network service (`nw_link`, no drive access) registers, checks in and stores the permit; the erase engine checks the permit itself at every erase start. New app group with Prepare stick, Sticks and Training guide.

**Tech Stack:** PostgreSQL RPCs, TanStack Start (TypeScript, zod, WebCrypto), Python 3 + python3-cryptography, NetworkManager, systemd, QEMU on GitHub Actions only.

**Spec:** `docs/superpowers/specs/2026-12-23-eraser-m2-part1-company-stick-design.md`

## Global Constraints
- Permit: 30 days; replaced when older than 1 day; clock tolerance 24 h backwards; credential 90 days without contact.
- Check-in: 30 s waiting, 60 s during a wipe, 300 s approved and idle. Approve at most 100 at once.
- Setup file `nexwipe-eraser-setup.json`; key format `nwesk_` + 64 hex; credential `nwest_` + 64 hex; stick id 32 hex; code = first 6 characters of the stick id, upper case.
- Company access is off by default; only SQL applied through Lovable turns it on.
- Company image: NVMe all supported methods; SATA overwrite only, refused if a hidden area exists or cannot be read; never boot stick, USB, removable, eMMC. The normal image keeps no erase code; the lab image never accepts a permit.
- A running wipe is never stopped by a permit ending, a block or a lost network.
- Screens and guide never say "verified" or "certified"; the app never says "Erased" in part 1. Company report stamp: `Company record — not a certificate (unsigned)`.
- Existing tables, functions, station code and the read-only image are not changed. Tenant pattern, RLS and hidden hashes as in 0028.
- Never SQL on the live database; no VM on the owner's Mac; no real serials or keys in git; private permit key only in the Lovable secret `ERASER_PERMIT_KEY`.

## Review Focus
1. Stick unplugged after start-up: the permit may still be readable from memory cache → starting an erase is refused (Task 5).
2. The reply carrying a new permit is lost → the stick reports the permit it holds and gets another next time (Task 1).
3. Guest Wi-Fi sign-in page or a server error page instead of JSON → "No internet", permit and credential kept (Task 4).
4. Wi-Fi name/password with quotes, spaces, emoji or a leading dash → joined exactly as typed, never read as an option (Tasks 3, 4).
5. Admin approves from an old page where one stick was blocked or registered again → nothing approved, clear message, list reloads (Tasks 1, 3).

---

### Task 1 (1.3): Database — migration 0030

**Files:** Create `drizzle/migrations/0030_eraser_company_sticks.sql`, `drizzle/rollback/0030_eraser_company_sticks.down.sql`, `tests/db/phase3a_eraser_sticks.sql`. Check the number on fresh `origin/main` first.

**Interfaces — tables:**
- `eraser_org_access(org_id PK, enabled bool default false, changed_at)` — staff read, no app writes.
- `eraser_stick_keys(id, org_id, label, key_hash, key_prefix, created_by, created_at, cancelled_at, cancelled_by)`.
- `eraser_stations(id, org_id, stick_key_id, stick_uid, usb_serial, usb_size_bytes, version, status waiting|approved|blocked|replaced, registered_at, last_seen_at, approved_at, approved_by, blocked_at, blocked_by, permit_id, permit_issued_at, permit_expires_at, erasing_laptop jsonb, erasing_since, erase_ended_at)`; at most one non-replaced row per `(org_id, stick_uid)`.
- `eraser_station_events(id, org_id, station_id, event, actor_id, details, created_at)` — append-only.
- Service-only: `eraser_station_credentials`, `eraser_request_nonces`, `eraser_enroll_failures`.

**Interfaces — functions:**
- Owner/admin with AAL2: `create_eraser_stick_key(_org uuid, _label text) → {id, key}`; `cancel_eraser_stick_key(_key_id uuid, _block_sticks boolean) → integer`; `approve_eraser_stations(_ids uuid[]) → integer`; `block_eraser_stations(_ids uuid[]) → integer`.
- Service role: `eraser_enroll(_key, _stick_uid, _usb_serial, _usb_size bigint, _version, _source) → jsonb` (`ok, station_id, credential, status`; counted refusals as in 0028); `eraser_authenticate(_credential, _nonce, _timestamp) → {station_id, org_id}` (blocked stations still authenticate, so they learn it); `eraser_checkin(_station uuid, _version text, _held_permit uuid, _erasing boolean, _laptop jsonb, _can_sign boolean) → {status, permit}` where `status` is waiting|approved|blocked|not_enabled and `permit` is null or `{permit_id, station_id, stick_id, usb_serial, usb_size_bytes, org_id, org_name, issued_at, expires_at}`.

Rules: approve is all-or-nothing and refuses a station that is not waiting, has no USB serial, has a cancelled key or whose company is off. Check-in slides the credential's expiry to now + 90 days. A permit is due when approved, enabled, `_can_sign`, and the held id differs from `permit_id` or `permit_issued_at` is over 1 day old. A known stick id registering again becomes a new waiting row and the old one `replaced`; a blocked one is refused. Erasing times use server time, and only approved stations may set them.

- [ ] **Step 1:** Write the test file in the house style, one named PASS/FAIL per rule: technician and AAL1 owner refused; company off refuses key, enroll, approve and permit; key hash and credentials unreadable; no direct writes or event changes by app users; waiting gives no permit; approve → permit of exactly 30 days bound to serial and size; wrong/lost held permit → new permit; current permit under 1 day → none; `_can_sign` false → none; blocked → status blocked, no permit, cannot register again; re-register → waiting and old replaced; no serial → cannot approve; mixed list with one blocked → none approved; 101 ids refused; cancel key with and without blocking; other company sees and changes nothing; 21st wrong key 429; replayed nonce refused; credential expired after 90 days, slid by a check-in; erasing notice sets and clears.
- [ ] **Step 2:** Local throwaway Supabase in the scratchpad (ports 553xx; recipe in the memory progress note), migrations 0000–0029 with data. Run the test → FAIL, functions missing.
- [ ] **Step 3:** Write the migration (safe to re-run) and the undo file.
- [ ] **Step 4:** Apply twice; all PASS; all other `tests/db` unchanged (known `_sweep_jobs` stop in phase2_acceptance); undo → identical schema dump; apply again.
- [ ] **Step 5:** Commit `eraser M2 1.3: database for company sticks (migration 0030)`.

### Task 2 (1.4): Station API and permit signing

**Files:** Create `src/lib/agent-api/eraser-schemas.ts`, `src/server/agent-api/eraser/{handler,permit}.server.ts` with `.test.ts` files, `scripts/make-permit-key.ts`. Modify `src/server/agent-api/handler.server.ts` (hand `eraser/*` over before `authenticate`), `docs/agent-api/openapi.yaml`, `docs/SETUP.md`.

**Interfaces:**
- `POST eraser/enroll {stick_key, stick_id, usb_serial?, usb_size_bytes, version}` → 201 `{station_id, credential, status}`.
- `POST eraser/checkin {version, permit_id?, erasing, laptop?: {manufacturer, model, serial}}` → 200 `{status, server_time, permit?: string, signing_ready: boolean, next_checkin_seconds}`. Same sign-in headers as other stations.
- `signPermit(claims, secret: string) → Promise<string>`; text is `nwp1.<kid>.<base64url JSON>.<base64url signature>`, signature over everything before the last dot; times in whole Unix seconds.
- `ERASER_PERMIT_KEY` = `<kid>:<base64 PKCS#8>`. The script writes the secret to a local file outside the repository and prints only the public entry `{kid: base64}` for `eraser/engine/nw_eraser/permit_keys.json`.
- Credential renewal needs no endpoint: check-ins extend it (simpler than the design's separate call; same 90-day rule).

- [ ] **Step 1:** Tests: round trip checked with WebCrypto; one changed character fails; missing or malformed secret → `signing_ready: false`, never a 500; bad stick id, key and size → 422; blocked → 200 with status, no permit; `laptop` text capped at 120.
- [ ] **Step 2:** `bunx vitest run src/server/agent-api/eraser` → FAIL.
- [ ] **Step 3:** Implement. Export one fixture permit made with a throwaway test key to `eraser/tests/fixtures/permit-ok.json` for Task 5.
- [ ] **Step 4:** All vitest pass; type check and `bun run build` pass.
- [ ] **Step 5:** Commit `eraser M2 1.4: stick registration, check-in and signed permits`.

### Task 3 (1.5): App pages

**Files:** Create `src/lib/eraser.ts` + test, `src/routes/_authenticated/app.eraser.{prepare-stick,sticks}.tsx`. Modify `app.tsx` (NAV), `src/lib/permissions.ts` (`eraser.view`: owner, admin, technician, auditor; `eraser.manage`: owner, admin), `src/lib/queries.ts`, `src/integrations/supabase/types.ts` (hand-add in generated style).

**Interfaces:** `buildSetupFile({key, orgName, wifi?}) → string`; `stickCode(uid) → string`; `stationLine(station, now) → {status, activity, tone}`. Activity texts exactly: `Erasing — <laptop>, since HH:MM` · `Finished HH:MM — see the report on the stick` · `Was erasing, last seen HH:MM` (no contact for over 3 minutes).

- [ ] **Step 1:** Load `modern-web-guidance` before writing UI. Write tests for the three functions, including Wi-Fi text with quotes, spaces, emoji and a leading dash, name 1–32 bytes, password 8–63 or empty.
- [ ] **Step 2:** Run → FAIL; implement; run → PASS.
- [ ] **Step 3:** Pages. Prepare stick: name → create → download file (shown once), guest Wi-Fi advice, Etcher steps, setup file list with both cancel buttons and a confirmation naming how many sticks get blocked. Sticks: tick boxes, Approve, Block, refreshed every 15 s; a refused approval shows the reason and reloads. Company off → "NexWipe Eraser is not switched on for your company." Every route sets `staticData.sitemap: false`; the group says Preview.
- [ ] **Step 4:** Test that the Wi-Fi password never appears in any RPC argument. vitest, type check, build pass; look at both pages in the browser against the local database.
- [ ] **Step 5:** Commit `eraser M2 1.5: Prepare stick and Sticks pages`.

### Task 4 (1.6): Networking and registration on the stick

**Files:** Create `eraser/engine/nw_link/{__init__,__main__,client,identity,network,setup_file}.py`, `eraser/tests/test_link.py`, `eraser/image/rootfs-company/etc/systemd/system/nw-link.service`.

**Interfaces:**
- State in `/var/lib/nweraser/link/`: `identity.json`, `credential`, `permit`, `server_time`. Written with temp file, fsync, rename.
- `identity.usb_identity(sysroot) → {usb_serial: str|None, size_bytes: int, present: bool}` for the disk behind the `/var/lib/nweraser` mount, found through mountinfo and sysfs.
- Socket `/run/nw-link/link.sock`, one JSON line each way: `status`, `wifi_list`, `wifi_join {ssid, password}`, `erasing {on, laptop}`. Status: `{state, code, org_name, network, permit_expires_at}` with state no_setup|bad_setup|no_internet|waiting|approved|blocked|not_enabled|no_usb_serial.
- Servers only from `/etc/nw-eraser/servers.json`, filled at build from `src/lib/app-origins.ts`.
- Service: `PrivateDevices=yes`, `DevicePolicy=closed`, read-only system, may write only its own state folder.

- [ ] **Step 1:** Tests with a fake server: registers once and keeps its id; other USB serial or size → identity, credential and permit dropped; permit saved and its id reported at next check-in; `blocked` → permit deleted; HTML reply, 500, timeout or DNS failure → `no_internet`, files unchanged; expired credential (401) → registers again as waiting; laptop clock off → requests use server time from `/health`; Wi-Fi arguments passed as separate values with `--` protection where nmcli allows and exact text; server name in the setup file ignored; erasing notice sent at once and retried without blocking the caller.
- [ ] **Step 2:** `cd eraser && python3 -m unittest tests.test_link` → FAIL; implement; PASS; whole suite passes.
- [ ] **Step 3:** Run the client against the **real** handler on the local database: enroll → waiting → approve → permit → block. Save the masked transcript in `docs/agent-api/`.
- [ ] **Step 4:** Commit `eraser M2 1.6: stick goes online, registers and receives its permit`.

### Task 5 (1.7): Permit check, laptop screen and company image

**Files:** Create `eraser/engine/nw_eraser/{permit.py,permit_keys.json}`, `eraser/tests/test_permit.py`, `eraser/tests/vm/{run.sh,fake_server.py,guest_check.py}`, `eraser/image/packages-company.txt`. Modify `nw_erase/jobs.py`, `nw_eraser/{__main__,server,erasure_report}.py`, `screen/*`, `image/build.sh`, `image/verify-image.sh`, `eraser/AGENTS.md`, `.github/workflows/eraser-image.yml`.

**Interfaces:**
- `permit.check(token, keys, usb, stick_id, now, last_server_time) → claims`; raises `PermitRefused(code, message)` with code missing|damaged|other_stick|expired|clock|unplugged.
- `Jobs(..., gate: Callable[[dict, str], str | None] | None = None)`: when set it replaces the lab list; a returned text refuses the start. The company gate re-reads permit and stick presence at every start, then applies the NVMe/SATA rules. Company passes no `unlocker` or `sleepwake`.
- `GET /api/link`, `GET /api/wifi`, `POST /api/wifi` on the laptop screen's server; POST keeps the existing host and header checks.
- Variants: `company`, and `company-test` (test key, test server, guest check) for CI only.

- [ ] **Step 1:** Permit tests: the Task 2 fixture passes; changed, unknown kid, other stick id, serial or size, expired by 1 s, clock 23 h back accepted, 25 h back refused, unplugged with the file still readable → refused.
- [ ] **Step 2:** Job tests: company NVMe starts; SATA with a firmware method refused; SATA with HPA, DCO or unreadable hidden area refused; SATA clean overwrite starts; USB and eMMC refused; permit ending mid-wipe does not stop it; dry run needs no permit and writes nothing; lab stick with a valid permit still refuses unlisted drives; report stamp is the company text.
- [ ] **Step 3:** Run → FAIL; implement; whole suite passes.
- [ ] **Step 4:** Screen: status bar with every state from the design and what to do next; Wi-Fi window; stick code large while waiting. All text through `append()`, never as HTML.
- [ ] **Step 5:** Image: company packages (network list copied from `agent-handoff/usb-image/packages.txt`, plus `systemd-timesyncd`, `python3-cryptography`). `verify-image.sh company` fails on a lab list, a test key, a non-production server or erase strings outside `nw_erase`; the normal image still fails on any erase code. Update `eraser/AGENTS.md` in the same commit.
- [ ] **Step 6:** CI job: boot `company-test` from an emulated USB stick with a virtual NVMe disk full of data. Expect in order: waiting and erase refused; approved and erased with the disk read back clean; restarted without network and erased again; blocked and refused; permit from another stick refused.
- [ ] **Step 7:** Push the branch, all three variants green, then commit `eraser M2 1.7: company stick erases only with a valid permit`.

### Task 6 (1.8): Image download

**Files:** Modify `src/lib/stick-image.ts`, `src/lib/stick-image.functions.ts`, `src/server/stick-image/handler.server.ts` (folder becomes a parameter, default unchanged), `src/components/nd/stick-image-download.tsx`, `eraser-image.yml`, `stick-image-promote.yml`. Create `src/routes/api/public/eraser-image/$.ts`.

- [ ] **Step 1:** Tests: the eraser route writes only under `eraser-image/`, the stick route only under `stick-image/`; links refused when the company is off or the user is not owner/admin; nothing promoted → page says "Not released yet".
- [ ] **Step 2:** FAIL → implement → PASS; existing stick-image tests unchanged.
- [ ] **Step 3:** CI uploads the company image from `main` as a candidate only. **Not promoted until the part 7 Dell session passes.**
- [ ] **Step 4:** Commit `eraser M2 1.8: company image download (not released)`.

### Task 7 (1.9): Training guide

**Files:** Create `src/routes/_authenticated/app.eraser.guide.tsx`, `src/lib/eraser-guide.ts` + test.

- [ ] **Step 1:** Test: the "when something is wrong" table has one entry for every screen state of Task 4 and every permit refusal of Task 5 (shared list), exactly 10 questions with answers, and no "verified", "certified" or "Blancco".
- [ ] **Step 2:** Write the six sections from the design with the screen's exact wording. State clearly that reports are not in the app yet and the company image is not released.
- [ ] **Step 3:** Print layout: each bench card on one A4 page, menus hidden. Check the print preview.
- [ ] **Step 4:** Commit `eraser M2 1.9: training guide`.

### Task 8 (1.10): Full check and handover

- [ ] **Step 1:** Compare the build with the design line by line; list anything missing.
- [ ] **Step 2:** All tests, build and CI green; one fresh whole-branch review; fix findings.
- [ ] **Step 3:** Update `docs/STATUS.md` (works in CI, not on a real laptop, not released), `docs/HOW_IT_WORKS.md`, CHANGELOG, `build-order.md`. The availability panel stays unchanged: nothing is released.
- [ ] **Step 4:** Handover to the owner in this order: push → Lovable prompt "Apply the SQL in `drizzle/migrations/0030_eraser_company_sticks.sql` to the database exactly as written. Do not modify it." → add the `ERASER_PERMIT_KEY` secret → turn on the pilot company with the SQL given then → check preview → Publish. Name the undo file.
