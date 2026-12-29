# Eraser M2 part 1 — Company stick: connect, approve, erase (design)

Status: **approved by the owner 2026-12-23.** Milestone 2 parts: `docs/plans/blancco-replica/before-we-start/build-order.md`.
Items marked *(call)* are Claude's decisions, not the owner's; change any of them.

## Why
Today only a lab stick erases, and only drives on its test list. A company (an IT warehouse that resells laptops) must
be able to prepare its own sticks and let technicians wipe laptops, also where there is no internet, while a lost or
copied stick can be stopped. The owner will train the people who use it, so the training guide is part of the product.

## Goals
1. An owner/admin prepares many sticks from one company setup file.
2. A stick registers itself, shows "Waiting for approval", and can erase only after an owner/admin approves it.
3. An approved stick keeps working offline for 30 days since it was last online; an admin can block it.
4. A training guide the owner can teach from, for admins and for technicians, extended in every later part.

## Non-goals (later parts)
Report upload, signatures and certificates (part 2); scrap flow (3); process modes, custom fields and other stick
settings (4); missing standards (5); Stick Creator (6; Etcher until then); remote control, credits, 802.1X, VLAN, proxy.
Percentage, time left and results in the app are part 2 (proposed "Live erasures" page). Part 1 sends only the stick's
status and the "being erased" notice below; no drive details.

## Anti-goals (failure even if it works)
- A stick erases without a valid permit, or a changed, copied or expired permit is accepted.
- The read-only stick, its image, tables or keys change in any way.
- The app or guide shows something as available that is not released or built.
- Blocking a stick or losing the network stops a wipe halfway.

## Approaches (owner picked C on 2026-12-23)
- **A. Ask the app before every erase.** Blocks at once; no internet = no wiping.
- **B. One signed setup file for all sticks.** Fully offline; any copy works and a lost stick cannot be stopped.
- **C. Approve each stick once; it then holds a permit (picked).** Offline between renewals, each stick blocked on its
  own; a lost stick that stays offline can erase until its permit ends. Owner accepted 30 days and approving many at once.

## How it works
1. Admin opens **NexWipe Eraser → Prepare stick**, names the setup, optionally types a bench Wi-Fi, and downloads
   `nexwipe-eraser-setup.json`. They write the eraser image with Etcher and copy the file onto the stick's NEXWIPE drive.
2. The stick starts, joins the network and registers. The laptop shows **"Waiting for approval — stick 4F7A2C"**.
3. Admin opens **Sticks**, ticks one or more waiting sticks, checks the codes, and clicks **Approve**.
4. The stick receives its permit within a minute and shows **"Ready to erase — permit until 22 Jan 2027"**.
5. Technician picks a drive, types ERASE, and it runs as on the lab stick today.

### The setup file
Holds the company's eraser stick key, company name and optional Wi-Fi. It **gives no right to erase**; it only lets a
stick ask for approval, so it is not signed *(call)*. The key is shown/downloaded once. Two buttons in the app *(call)*:
**Cancel setup file** (no new sticks; its waiting sticks can no longer be approved; approved sticks keep working) and
**Cancel and block all its sticks**.
The Wi-Fi password is put in the file in the browser and never sent to our server; the page advises a guest/bench Wi-Fi.
Server addresses are fixed in the image from the production list in `src/lib/app-origins.ts`, never read from the file.

### The permit
- Signed by the app with Ed25519; the image carries only the public key(s), each with an id so keys can be changed.
- Contains: format version, permit id, station id, stick id, the USB stick's own serial and size, company id and name,
  issued and expiry time. The stick compares serial and size with the USB stick it is really running from. No drive
  serials: it is the "company's signed stick setup allows offline" case of the two-key rule, for **internal drives only**.
- Lasts 30 days. While online, a permit older than one day is replaced, so each day online restarts the 30 days.
- After more than 30 days offline the permit has ended, but the approval has not: the next contact brings a new permit.
  After **90 days** without contact (the credential's lifetime, as for today's stations) the stick needs approval again;
  the setup key plus a known stick id never inherits an earlier approval *(call)*.
- Checked **when an erase starts** (and on the screen's status). The stick must be plugged in to start an erase, and the
  permit is read from it then, so one stick cannot start many laptops and be carried on *(call)*. A running wipe finishes even if the permit ends, the
  stick is blocked or the network drops.
- Blocked in the app: at the next contact the stick deletes its permit and only shows drives. A blocked stick cannot
  register again; writing the image again gives it a new identity that needs a new approval.

### Stick identity and copies
Random stick id made at first start and kept on the hidden NW-ERASER section with the stick's credential and permit.
It is tied to the USB stick's own serial number and size: if they differ (the stick was cloned), the saved identity,
credential and permit are dropped and the copy registers as a new waiting stick. A stick that reports no serial cannot be
approved ("Use another USB stick") *(call)*. Accepted limit: cheap sticks that all report the same serial cannot be told apart. The 6-character code shown on screen and in the app comes from the stick id.

### Time (laptop clocks are often wrong)
- Online: the network time service corrects the running system's clock (not the BIOS); requests use the server's time.
- Offline: a clock more than **24 hours** earlier than the permit's issue time or the last server time the stick has seen
  (Windows keeps the BIOS clock in local time, so a correct laptop can look up to 12 hours slow) → no erase, with
  "The laptop's clock is wrong. Connect to the internet or set the clock in BIOS." A clock past the expiry → expired.
- Only server times are remembered, so a laptop whose clock is years ahead cannot spoil the stick for the next laptop.
- Accepted limit: someone holding the stick can set a laptop's clock back inside the 30 days, plus the 24 hours.

### What the company stick may erase
- Internal **NVMe**: every method the drive supports, as proven on the Dell. Refused when the drive is known to have
  hidden sections; a drive that does not say (the Dell) is erased with a note in the result (added 2026-12-29).
- Internal **SATA**: overwrite standards only, until a SATA laptop is tested. No hidden-area removal and no sleep-wake
  either (also untested), so a SATA drive with a hidden area is refused with the reason *(call: never "Erased" with
  data possibly left)*. A SATA drive whose hidden areas cannot be read is refused too: unknown is never guessed.
- Never: the boot stick, USB or removable drives, eMMC (not built).
- All lab-stick checks stay: typed ERASE, drive re-checked before opening, mains power for firmware erase, dry run.
- Reports stay on the stick, marked **"Company record — not a certificate (unsigned)"** instead of the lab stamp.

### On the stick
- New image variant `company`: contains the erase engine and the permit check, no lab list. The normal image still has no
  erase code; the lab image keeps its test list and never accepts a permit. `verify-image.sh` learns the third variant,
  and `eraser/AGENTS.md` (today: only the lab image carries erase code) is updated in the same change.
- Network packages and Wi-Fi drivers copied from the read-only stick's list. Cable works with no setup; Wi-Fi comes from
  the setup file or is chosen on the laptop screen (name + password, kept in memory only).
- The part that talks to the internet runs as its own service with **no access to drives**; it hands over the permit
  file, and the erase engine checks the signature itself. The screen server stays reachable only from the laptop.
- Screen states, always with what to do next: No setup file · No internet · Waiting for approval · Ready (until date) ·
  Permit ends soon (≤ 5 days) · Permit ended · Blocked · Clock wrong. Without a permit, drives are still shown.

### In the app
- New sidebar group **NexWipe Eraser**, marked **Preview**: **Prepare stick**, **Sticks**, **Training guide**.
- **Sticks:** code, setup name, status (Waiting / Approved / Blocked), last online, permit end, version, who approved.
  Approve many (tick boxes, at most 100 at once) and Block. Staff can see it; only owner/admin with two-step sign-in acts.
- **"Being erased" notice (owner asked 2026-12-23):** when online, a stick tells the app at once when a wipe starts and
  when the last one ends, with the laptop's maker, model and serial. **Sticks** then shows "Erasing — Dell Inspiron 3585, since
  10:42", afterwards "Stopped erasing, reported 11:30 — read the result in the report on the stick" (changed 2026-12-29 from "Finished": it can also be a power cut). It never says "Erased": the result comes with the
  report in part 2. No contact during a wipe → "Was erasing, last seen 10:55", never a guess. Failing to send the notice
  never delays or stops a wipe.
- **Image download** reuses the existing upload/promote/download code with its own folder `eraser-image/`. The company
  image is **not promoted until it passes the milestone's Dell session**; until then the page says "Not released yet".

### Which companies may use it (owner approved the switch 2026-12-23)
Public sign-up is open, so without a limit anyone with a verified email could create a company, download an image that
erases and approve their own sticks. So: a **per-company switch, off by default**, that only NexWipe can turn on
(through Lovable; no app user can). The database checks it when a setup file is made, a stick registers or is approved, and
before the image download and each permit. Turning it off stops new permits; it ends within 30 days on offline sticks.

### Database (migration 0030, with undo file)
All new, nothing existing altered: `eraser_stick_keys`, `eraser_stations`, `eraser_station_events` (append-only: registered,
approved, blocked, permit issued), and service-only tables for credentials, used nonces and failed keys. Tenant pattern,
RLS, hidden key hashes and rate limits follow 0028. App users only read; changes go through RPCs that use `has_org_role`
(AAL2). Approval is done by the database function; the app server then signs a permit for approved stations only.

### Station API
New files under `src/server/agent-api/eraser/`, same handler and address: register, check in (sends idle/erasing and the laptop; returns status, server time
and, when due, a permit) and credential renewal. Same sign-in rules as today: credential, timestamp, one-time nonce.
Check-in every 30 s while waiting, every 5 min once approved, every minute during a wipe *(call)*.

### Signing key
A small script makes the key pair. The private key goes only into a Lovable secret, added by the owner; the public key goes
into the repository. If the secret is missing, sticks register and wait, and the Sticks page says why; nothing erases.

## The training guide
- A page in the app (**NexWipe Eraser → Training guide**), printable to paper or PDF, so there is one current copy to
  teach from *(call)*. Plain words, short numbered steps, no Blancco comparison and no technical terms.
- Contents in part 1:
  1. **What NexWipe Eraser does**, and the five safety rules everyone must know (what is erased cannot come back; check
     model and serial before typing ERASE; plug in the charger; never pull the stick or switch off during an erase;
     only "Erased" means erased).
  2. **For admins:** prepare a stick, approve sticks, block a lost stick at once, what the 30 days mean.
  3. **For technicians:** start the laptop from the stick, connect, read the screen, erase a drive, read the result.
  4. **When something is wrong:** every screen state and what to do, in one table.
  5. **For the trainer:** a 30-minute session plan, a practice run that erases nothing ("Show what would happen"), and a
     10-question check with answers.
  6. A one-page card for each role to print and keep at the bench.
- Every later part must update the guide before it closes. Anything not built is left out or marked "Planned". Real
  screen photos are added in part 7, after the Dell session.

## How we prove it
- Database: `tests/db` checks (other company, technician, no two-step, blocked, wrong/expired key, rate limit), and the
  usual local rehearsal: apply on data, apply twice, undo restores an identical schema.
- Permit tests: missing, changed, wrong key, other stick, expired, clock back over 24 h, cloned stick, stick unplugged → refused; valid → erases.
- CI on GitHub: image checks for all three variants; the company image started in a virtual machine there registers over
  the network with a test server, waits, gets approved, then erases a virtual NVMe disk. Never on the owner's Mac.
- Wi-Fi, a real laptop and the pending marker check: the one Dell session in part 7.

## Sub-steps
1.1 this design · 1.2 build plan · 1.3 database · 1.4 station API and permit signing · 1.5 app pages · 1.6 networking and
registration on the stick · 1.7 permit check and company image · 1.8 image download · 1.9 training guide · 1.10 full run on
CI, review, handover (migration through Lovable, then the signing secret, check preview, Publish).

## Done when
On CI, a freshly made company stick registers, cannot erase while waiting, erases after approval, still erases offline, and
refuses after its permit ends or it is blocked; the pages work in the Lovable preview; the owner has read the guide.

## Left to the builder
Table columns, function and route names, permit encoding, service names, wording details, how CI hosts the test server.
