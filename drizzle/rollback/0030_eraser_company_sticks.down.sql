-- Undo 0030_eraser_company_sticks. Deletes every eraser stick, setup key, approval and their history. Sticks that already
-- hold a permit can still erase offline until it ends (at most 30 days).
DROP FUNCTION IF EXISTS public.eraser_checkin(uuid, text, uuid, boolean, jsonb, boolean);
DROP FUNCTION IF EXISTS public.eraser_authenticate(text, text, timestamptz);
DROP FUNCTION IF EXISTS public.eraser_enroll(text, text, text, bigint, text, text);
DROP FUNCTION IF EXISTS public.cancel_eraser_stick_key(uuid, boolean);
DROP FUNCTION IF EXISTS public.block_eraser_stations(uuid[]);
DROP FUNCTION IF EXISTS public.approve_eraser_stations(uuid[]);
DROP FUNCTION IF EXISTS public._eraser_lock_stations(uuid[]);
DROP FUNCTION IF EXISTS public.create_eraser_stick_key(uuid, text);
DROP FUNCTION IF EXISTS public._eraser_enabled(uuid);
DROP TABLE IF EXISTS public.eraser_enroll_failures;
DROP TABLE IF EXISTS public.eraser_request_nonces;
DROP TABLE IF EXISTS public.eraser_station_credentials;
DROP TABLE IF EXISTS public.eraser_station_events;
DROP TABLE IF EXISTS public.eraser_stations;
DROP TABLE IF EXISTS public.eraser_stick_keys;
DROP TABLE IF EXISTS public.eraser_org_access;
