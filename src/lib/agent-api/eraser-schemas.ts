// NexWipe Eraser company sticks: request schemas for /eraser/* of the station API (docs/agent-api/openapi.yaml).
import { z } from "zod";

/** Laptop text comes from firmware: drop control characters and broken Unicode, then shorten. */
const laptopText = z
  .string()
  .nullish()
  .transform((s) =>
    s == null ? null : [...s.replace(/[\p{Cc}\p{Cs}]/gu, "").trim()].slice(0, 120).join(""),
  );

export const EraserEnrollRequest = z.object({
  stick_key: z.string().regex(/^nwesk_[0-9a-f]{64}$/),
  stick_id: z.string().regex(/^[0-9a-f]{32}$/),
  // Never shortened or cleaned: the permit is tied to the exact serial. Missing = cannot be approved.
  usb_serial: z
    .string()
    .trim()
    .max(120)
    .regex(/^[^\p{Cc}\p{Cs}]*$/u, "usb_serial contains control characters")
    .nullish(),
  usb_size_bytes: z.number().int().positive().max(Number.MAX_SAFE_INTEGER),
  version: z.string().trim().max(40),
});

export const EraserCheckinRequest = z.object({
  version: z.string().trim().max(40),
  // A damaged id counts as "no permit held": the stick then simply gets a new one.
  permit_id: z.string().uuid().nullish().catch(null),
  erasing: z.boolean(),
  laptop: z.object({ manufacturer: laptopText, model: laptopText, serial: laptopText }).nullish(),
});
