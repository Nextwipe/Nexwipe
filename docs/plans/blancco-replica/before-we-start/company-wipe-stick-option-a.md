# Company wipe stick — Option A (quick, wipe only)

**Status:** not started. Owner decision 2026-12-21: build this **only if the client asks** to start wiping before
milestone 2. Otherwise milestone 2 does it properly (Option B below).

## What it is
A NexWipe Eraser stick the company can use on its own laptops to **erase drives and keep a report** — nothing else
(no cloud upload, no certificate, no signatures, no inventory link). Built from today's eraser (milestone 1).

## What changes from today's lab stick
| Today (lab stick) | Option A (company stick) |
|---|---|
| Erases only drives on `nexwipe-lab-serials.txt` | Erases any **internal** drive, if the stick carries a valid **signed setup file** |
| Report says "TEST REPORT — lab stick, not for customers" | Report says "Company record — not a certificate (unsigned)" |
| All methods on every drive | SATA drives: **overwrite only** until a SATA laptop is tested; NVMe: Purge as proven on the Dell |

Unchanged safety (already built and tested): never the boot stick or any USB/removable drive, technician types
ERASE, firmware erase refused on battery, "Show what would happen" dry run, interrupted = **not** erased, read-back
check, report saved on the stick.

## The signed setup file
- `nexwipe-erase-setup.json` on the stick's NEXWIPE section: company name, stick id, **expiry date** (suggest 90 days),
  allowed methods, plus a signature.
- Signed by a small script on the owner's Mac with a **private key that never goes on a stick or into git**. The
  image carries only the public key. No valid signature, wrong key, or expired → the stick stays read-only.
- Python's standard library has no public-key signatures: verify with the `openssl` command or
  `python3-cryptography` inside the image (add to the image's allowed-tools check, `verify-image.sh`).
- A separate image variant (`ND_VARIANT=company`); the normal read-only image never gains erase tools (AGENTS.md).

## Rule exception the owner must approve
AGENTS.md says a stick may erase only when trusted code marks it erase-capable **after an owner/admin approves it in
the app with two-step sign-in**, or when "the company's signed stick setup allows offline". Option A signs the setup
on the owner's Mac, not in the app. Owner approves this as a **temporary** exception, limited by the expiry date,
and it ends when Option B ships.

## Work and time (estimate)
| Step | Who | Time |
|---|---|---|
| 1. Company image variant + signed-setup check (tests: no file / bad signature / expired / wrong company → refuse) | Claude | 1–2 days |
| 2. Signing script for the Mac + how-to | Claude | ½ day |
| 3. Report wording, SATA overwrite-only rule | Claude | ½ day |
| 4. CI: build + refusal tests on loop disks, marker test fill → erase → PASS on CI | Claude | ½–1 day |
| 5. One Dell session (≈1 h): erase with the company stick + marker check PASS (also closes milestone 1's pending check) | Owner | ≈1 h |
| 6. Try on 1–2 company laptops (ideally one with a SATA drive) | Owner / company | ≈1 h |
**Total: about 3–5 working days of Claude's work + about 2 hours of owner time.** No database change, no Lovable step.

## Not included (milestone 2)
Cloud upload, "Fetch Certificate", signed reports, company/customer/technician fields, approval in the app, the
"drive can't be erased" flow, NVMe Sanitize / SATA firmware erase / self-encrypting drives (need hardware).

## Option B (the proper version, first piece of milestone 2)
Same stick, but the owner/admin approves it **in the NexWipe app** (two-step sign-in) and the app signs the setup.
About 2 weeks, one database migration through Lovable, follows AGENTS.md as written. Option A's signing script is
then retired; the image check and refusal tests carry over.
