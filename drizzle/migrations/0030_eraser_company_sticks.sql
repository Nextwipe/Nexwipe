-- 0030 Company eraser sticks (NexWipe Eraser milestone 2, part 1). A stick registers itself with the company's setup key,
-- waits until an owner/admin approves it, and then receives a 30-day permit that the app server signs.
-- All new tables; nothing existing is altered. Keys and credentials are stored only as SHA-256. Re-runnable.

-- Which companies may use the eraser. Off by default (no row = off); no app user can change it, only SQL through Lovable.
CREATE TABLE IF NOT EXISTS public.eraser_org_access (
  org_id uuid PRIMARY KEY REFERENCES public.organizations(id) ON DELETE CASCADE,
  enabled boolean NOT NULL DEFAULT false,
  changed_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.eraser_stick_keys (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id uuid NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
  label text NOT NULL CHECK (char_length(trim(label)) BETWEEN 1 AND 120),
  key_hash text NOT NULL UNIQUE,
  key_prefix text NOT NULL,
  created_by uuid DEFAULT auth.uid(),
  created_at timestamptz NOT NULL DEFAULT now(),
  cancelled_at timestamptz,
  cancelled_by uuid,
  UNIQUE (org_id, id)
);

CREATE TABLE IF NOT EXISTS public.eraser_stations (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  org_id uuid NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
  stick_key_id uuid NOT NULL,
  stick_uid text NOT NULL CHECK (stick_uid ~ '^[0-9a-f]{32}$'),
  usb_serial text CHECK (char_length(usb_serial) BETWEEN 1 AND 120),  -- NULL = the stick reports none; it cannot be approved
  usb_size_bytes bigint NOT NULL CHECK (usb_size_bytes > 0),
  version text CHECK (char_length(version) <= 40),
  status text NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'approved', 'blocked', 'replaced')),
  registered_at timestamptz NOT NULL DEFAULT now(),
  last_seen_at timestamptz NOT NULL DEFAULT now(),
  approved_at timestamptz,
  approved_by uuid,
  blocked_at timestamptz,
  blocked_by uuid,
  permit_id uuid,
  permit_issued_at timestamptz,
  permit_expires_at timestamptz,
  erasing_laptop jsonb,
  erasing_since timestamptz,
  erase_ended_at timestamptz,
  UNIQUE (org_id, id),
  FOREIGN KEY (org_id, stick_key_id) REFERENCES public.eraser_stick_keys(org_id, id) ON DELETE RESTRICT
);
CREATE UNIQUE INDEX IF NOT EXISTS eraser_stations_current_idx ON public.eraser_stations(org_id, stick_uid) WHERE status <> 'replaced';
CREATE INDEX IF NOT EXISTS eraser_stations_key_idx ON public.eraser_stations(stick_key_id);

CREATE TABLE IF NOT EXISTS public.eraser_station_events (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  org_id uuid NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
  station_id uuid NOT NULL,
  event text NOT NULL CHECK (event IN ('registered', 'approved', 'blocked', 'replaced', 'permit_issued')),
  actor_id uuid,  -- NULL = the stick itself or the system
  details jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (org_id, station_id) REFERENCES public.eraser_stations(org_id, id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS eraser_station_events_station_idx ON public.eraser_station_events(station_id, id);
DROP TRIGGER IF EXISTS eraser_station_events_append_only ON public.eraser_station_events;
CREATE TRIGGER eraser_station_events_append_only BEFORE UPDATE OR DELETE ON public.eraser_station_events
  FOR EACH ROW EXECUTE FUNCTION public.append_only();

-- Service role only: credentials (one per station), used nonces, wrong setup keys (only a hash of the source address).
CREATE TABLE IF NOT EXISTS public.eraser_station_credentials (
  station_id uuid PRIMARY KEY,
  org_id uuid NOT NULL,
  credential_hash text NOT NULL UNIQUE,
  expires_at timestamptz NOT NULL DEFAULT now() + interval '90 days',
  FOREIGN KEY (org_id, station_id) REFERENCES public.eraser_stations(org_id, id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS public.eraser_request_nonces (
  station_id uuid NOT NULL REFERENCES public.eraser_stations(id) ON DELETE CASCADE,
  nonce text NOT NULL,
  seen_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (station_id, nonce)
);
CREATE TABLE IF NOT EXISTS public.eraser_enroll_failures (
  at timestamptz NOT NULL DEFAULT now(),
  source_hash text NOT NULL
);
CREATE INDEX IF NOT EXISTS eraser_enroll_failures_at_idx ON public.eraser_enroll_failures(at);

ALTER TABLE public.eraser_org_access ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.eraser_stick_keys ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.eraser_stations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.eraser_station_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.eraser_station_credentials ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.eraser_request_nonces ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.eraser_enroll_failures ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.eraser_org_access, public.eraser_stick_keys, public.eraser_stations, public.eraser_station_events,
  public.eraser_station_credentials, public.eraser_request_nonces, public.eraser_enroll_failures
  FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT ON public.eraser_org_access, public.eraser_stations, public.eraser_station_events TO authenticated;
GRANT SELECT (id, org_id, label, key_prefix, created_by, created_at, cancelled_at, cancelled_by)
  ON public.eraser_stick_keys TO authenticated;
GRANT SELECT ON public.eraser_org_access, public.eraser_station_events TO service_role;
GRANT ALL ON public.eraser_stick_keys, public.eraser_stations, public.eraser_station_credentials,
  public.eraser_request_nonces, public.eraser_enroll_failures TO service_role;

DROP POLICY IF EXISTS eraser_org_access_select ON public.eraser_org_access;
CREATE POLICY eraser_org_access_select ON public.eraser_org_access FOR SELECT TO authenticated USING (public.is_org_staff(org_id));
DROP POLICY IF EXISTS eraser_stick_keys_select ON public.eraser_stick_keys;
CREATE POLICY eraser_stick_keys_select ON public.eraser_stick_keys FOR SELECT TO authenticated USING (public.is_org_staff(org_id));
DROP POLICY IF EXISTS eraser_stations_select ON public.eraser_stations;
CREATE POLICY eraser_stations_select ON public.eraser_stations FOR SELECT TO authenticated USING (public.is_org_staff(org_id));
DROP POLICY IF EXISTS eraser_station_events_select ON public.eraser_station_events;
CREATE POLICY eraser_station_events_select ON public.eraser_station_events FOR SELECT TO authenticated USING (public.is_org_staff(org_id));

CREATE OR REPLACE FUNCTION public._eraser_enabled(_org uuid)
RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT EXISTS (SELECT 1 FROM public.eraser_org_access a JOIN public.organizations o ON o.id = a.org_id
                 WHERE a.org_id = _org AND a.enabled AND o.status = 'active')
$$;

-- ---------------------------------------------------------------- app RPCs (owner/admin, AAL2 via has_org_role)
CREATE OR REPLACE FUNCTION public.create_eraser_stick_key(_org uuid, _label text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, extensions AS $$
DECLARE v_key text; v_id uuid;
BEGIN
  IF NOT public.has_org_role(_org, ARRAY['owner','admin']::public.org_role[]) THEN
    RAISE EXCEPTION 'Only owners and administrators can prepare eraser sticks' USING ERRCODE = 'ND403';
  END IF;
  IF NOT public._eraser_enabled(_org) THEN
    RAISE EXCEPTION 'NexWipe Eraser is not switched on for your company' USING ERRCODE = 'ND403';
  END IF;
  v_key := 'nwesk_' || encode(extensions.gen_random_bytes(32), 'hex');
  INSERT INTO public.eraser_stick_keys(org_id, label, key_hash, key_prefix, created_by)
  VALUES (_org, trim(coalesce(_label, '')), encode(extensions.digest(v_key, 'sha256'), 'hex'), left(v_key, 12), auth.uid())
  RETURNING id INTO v_id;
  RETURN jsonb_build_object('id', v_id, 'key', v_key);
END $$;

-- Locks and checks a list of stations for one admin action. Unknown ids and other companies' ids get the same answer.
CREATE OR REPLACE FUNCTION public._eraser_lock_stations(_ids uuid[])
RETURNS SETOF public.eraser_stations LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE v_ids uuid[] := ARRAY(SELECT DISTINCT i FROM unnest(_ids) i WHERE i IS NOT NULL);
BEGIN
  IF cardinality(v_ids) NOT BETWEEN 1 AND 100 THEN
    RAISE EXCEPTION 'Choose between 1 and 100 sticks' USING ERRCODE = 'ND422';
  END IF;
  PERFORM 1 FROM public.eraser_stations WHERE id = ANY(v_ids) ORDER BY id FOR UPDATE;
  IF (SELECT count(*) FROM public.eraser_stations s WHERE s.id = ANY(v_ids)
        AND public.has_org_role(s.org_id, ARRAY['owner','admin']::public.org_role[])) <> cardinality(v_ids) THEN
    RAISE EXCEPTION 'Not allowed' USING ERRCODE = 'ND403';
  END IF;
  RETURN QUERY SELECT * FROM public.eraser_stations WHERE id = ANY(v_ids);
END $$;

-- All or nothing: a list from an old page approves no one.
CREATE OR REPLACE FUNCTION public.approve_eraser_stations(_ids uuid[])
RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE s public.eraser_stations; n integer := 0;
BEGIN
  FOR s IN SELECT * FROM public._eraser_lock_stations(_ids) LOOP
    IF NOT public._eraser_enabled(s.org_id) THEN
      RAISE EXCEPTION 'NexWipe Eraser is not switched on for your company' USING ERRCODE = 'ND403';
    ELSIF s.status <> 'waiting' THEN
      RAISE EXCEPTION 'Stick % is no longer waiting (now: %). Nothing was approved; reload the page.', upper(left(s.stick_uid, 6)), s.status USING ERRCODE = 'ND409';
    ELSIF s.usb_serial IS NULL THEN
      RAISE EXCEPTION 'Stick % reports no serial number and cannot be approved. Use another USB stick. Nothing was approved.', upper(left(s.stick_uid, 6)) USING ERRCODE = 'ND409';
    ELSIF EXISTS (SELECT 1 FROM public.eraser_stick_keys WHERE id = s.stick_key_id AND cancelled_at IS NOT NULL) THEN
      RAISE EXCEPTION 'The setup file of stick % was cancelled. Nothing was approved.', upper(left(s.stick_uid, 6)) USING ERRCODE = 'ND409';
    END IF;
    UPDATE public.eraser_stations SET status = 'approved', approved_at = now(), approved_by = auth.uid() WHERE id = s.id;
    INSERT INTO public.eraser_station_events(org_id, station_id, event, actor_id) VALUES (s.org_id, s.id, 'approved', auth.uid());
    n := n + 1;
  END LOOP;
  RETURN n;
END $$;

-- Works even when the company is switched off. Already blocked sticks are skipped; returns how many were blocked now.
CREATE OR REPLACE FUNCTION public.block_eraser_stations(_ids uuid[])
RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE s public.eraser_stations; n integer := 0;
BEGIN
  FOR s IN SELECT * FROM public._eraser_lock_stations(_ids) LOOP
    IF s.status = 'replaced' THEN  -- blocking the old row would leave the stick's current row free
      RAISE EXCEPTION 'Stick % registered again since this page was loaded. Nothing was blocked; reload the page.', upper(left(s.stick_uid, 6)) USING ERRCODE = 'ND409';
    END IF;
    CONTINUE WHEN s.status = 'blocked';
    UPDATE public.eraser_stations SET status = 'blocked', blocked_at = now(), blocked_by = auth.uid() WHERE id = s.id;
    INSERT INTO public.eraser_station_events(org_id, station_id, event, actor_id) VALUES (s.org_id, s.id, 'blocked', auth.uid());
    n := n + 1;
  END LOOP;
  RETURN n;
END $$;

-- Cancels a setup file: no new sticks, its waiting sticks cannot be approved. With _block_sticks also blocks every
-- stick made with it. Returns how many sticks were blocked. May be called again later to block after all.
CREATE OR REPLACE FUNCTION public.cancel_eraser_stick_key(_key_id uuid, _block_sticks boolean)
RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE v_org uuid; n integer := 0;
BEGIN
  SELECT org_id INTO v_org FROM public.eraser_stick_keys WHERE id = _key_id FOR UPDATE;  -- no stick can register meanwhile
  IF v_org IS NULL OR NOT public.has_org_role(v_org, ARRAY['owner','admin']::public.org_role[]) THEN
    RAISE EXCEPTION 'Not allowed' USING ERRCODE = 'ND403';
  END IF;
  UPDATE public.eraser_stick_keys SET cancelled_at = now(), cancelled_by = auth.uid() WHERE id = _key_id AND cancelled_at IS NULL;
  IF _block_sticks THEN
    WITH b AS (
      UPDATE public.eraser_stations SET status = 'blocked', blocked_at = now(), blocked_by = auth.uid()
      WHERE org_id = v_org AND stick_key_id = _key_id AND status IN ('waiting', 'approved') RETURNING org_id, id
    ), e AS (
      INSERT INTO public.eraser_station_events(org_id, station_id, event, actor_id, details)
      SELECT org_id, id, 'blocked', auth.uid(), '{"reason":"setup file cancelled"}'::jsonb FROM b RETURNING 1
    ) SELECT count(*) INTO n FROM e;
  END IF;
  RETURN n;
END $$;

-- ---------------------------------------------------------------- service-role RPCs (station API)
-- Refusals come back as {ok:false, http_status, error, message}: a raised exception would roll back the failure row.
CREATE OR REPLACE FUNCTION public.eraser_enroll(_key text, _stick_uid text, _usb_serial text, _usb_size bigint, _version text, _source text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, extensions AS $$
DECLARE
  v_src text := encode(extensions.digest(coalesce(nullif(_source, ''), 'unknown'), 'sha256'), 'hex');
  v_k public.eraser_stick_keys; v_old public.eraser_stations; v_id uuid; v_cred text; v_serial text := nullif(trim(_usb_serial), '');
BEGIN
  IF _stick_uid IS NULL OR _stick_uid !~ '^[0-9a-f]{32}$' THEN
    RAISE EXCEPTION 'stick_id must be 32 lowercase hex characters' USING ERRCODE = 'ND422';
  END IF;
  -- never shortened: the permit is tied to the exact serial and size
  IF _usb_size IS NULL OR _usb_size <= 0 OR char_length(v_serial) > 120 THEN
    RAISE EXCEPTION 'USB stick size or serial is not valid' USING ERRCODE = 'ND422';
  END IF;
  DELETE FROM public.eraser_enroll_failures WHERE at < now() - interval '1 day';
  IF (SELECT count(*) FROM public.eraser_enroll_failures WHERE source_hash = v_src AND at > now() - interval '10 minutes') >= 20
     OR (SELECT count(*) FROM public.eraser_enroll_failures WHERE at > now() - interval '10 minutes') >= 500 THEN
    RETURN jsonb_build_object('ok', false, 'http_status', 429, 'error', 'rate_limited',
      'message', 'Too many wrong setup keys. Wait 10 minutes and try again.');
  END IF;
  SELECT * INTO v_k FROM public.eraser_stick_keys WHERE key_hash = encode(extensions.digest(coalesce(_key, ''), 'sha256'), 'hex') FOR UPDATE;
  IF NOT FOUND THEN
    INSERT INTO public.eraser_enroll_failures(source_hash) VALUES (v_src);
    RETURN jsonb_build_object('ok', false, 'http_status', 401, 'error', 'unauthorized', 'message', 'The setup key is not valid');
  ELSIF v_k.cancelled_at IS NOT NULL THEN  -- a real key, not a guess: not counted, or old sticks would lock out the whole site
    RETURN jsonb_build_object('ok', false, 'http_status', 401, 'error', 'setup_cancelled', 'message', 'This setup file was cancelled. Ask your administrator for a new one.');
  ELSIF NOT public._eraser_enabled(v_k.org_id) THEN
    RETURN jsonb_build_object('ok', false, 'http_status', 403, 'error', 'not_enabled', 'message', 'NexWipe Eraser is not switched on for this company');
  END IF;

  SELECT * INTO v_old FROM public.eraser_stations WHERE org_id = v_k.org_id AND stick_uid = _stick_uid AND status <> 'replaced' FOR UPDATE;
  IF FOUND THEN
    IF v_old.status = 'blocked' THEN
      RETURN jsonb_build_object('ok', false, 'http_status', 403, 'error', 'blocked', 'message', 'This stick was blocked by an administrator');
    END IF;
    -- registering again never inherits the approval
    UPDATE public.eraser_stations SET status = 'replaced' WHERE id = v_old.id;
    DELETE FROM public.eraser_station_credentials WHERE station_id = v_old.id;
    INSERT INTO public.eraser_station_events(org_id, station_id, event) VALUES (v_old.org_id, v_old.id, 'replaced');
  END IF;
  INSERT INTO public.eraser_stations(org_id, stick_key_id, stick_uid, usb_serial, usb_size_bytes, version)
  VALUES (v_k.org_id, v_k.id, _stick_uid, v_serial, _usb_size, left(_version, 40)) RETURNING id INTO v_id;
  v_cred := 'nwest_' || encode(extensions.gen_random_bytes(32), 'hex');
  INSERT INTO public.eraser_station_credentials(station_id, org_id, credential_hash)
  VALUES (v_id, v_k.org_id, encode(extensions.digest(v_cred, 'sha256'), 'hex'));
  INSERT INTO public.eraser_station_events(org_id, station_id, event) VALUES (v_k.org_id, v_id, 'registered');
  RETURN jsonb_build_object('ok', true, 'station_id', v_id, 'credential', v_cred, 'status', 'waiting');
END $$;

-- Same rules as agent_authenticate. A blocked stick still signs in, so that it learns it is blocked and deletes its permit.
CREATE OR REPLACE FUNCTION public.eraser_authenticate(_credential text, _nonce text, _timestamp timestamptz)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, extensions AS $$
DECLARE v_c public.eraser_station_credentials;
BEGIN
  SELECT * INTO v_c FROM public.eraser_station_credentials WHERE credential_hash = encode(extensions.digest(coalesce(_credential, ''), 'sha256'), 'hex');
  IF NOT FOUND OR v_c.expires_at <= now() THEN
    RAISE EXCEPTION 'Stick credential is invalid or has expired' USING ERRCODE = 'ND401';
  END IF;
  IF _timestamp IS NULL OR abs(extract(epoch FROM (now() - _timestamp))) > 300 THEN
    RAISE EXCEPTION 'Request timestamp is outside the allowed 5-minute window' USING ERRCODE = 'ND401';
  END IF;
  IF _nonce IS NULL OR _nonce !~ '^[A-Za-z0-9_-]{16,128}$' THEN
    RAISE EXCEPTION 'Missing or malformed request nonce' USING ERRCODE = 'ND401';
  END IF;
  DELETE FROM public.eraser_request_nonces WHERE station_id = v_c.station_id AND seen_at < now() - interval '15 minutes';
  BEGIN
    INSERT INTO public.eraser_request_nonces(station_id, nonce) VALUES (v_c.station_id, _nonce);
  EXCEPTION WHEN unique_violation THEN
    RAISE EXCEPTION 'Replayed request: this nonce was already used' USING ERRCODE = 'ND409';
  END;
  RETURN jsonb_build_object('station_id', v_c.station_id, 'org_id', v_c.org_id);
END $$;

-- One contact of a signed-in stick. Returns {status, permit}; the app server signs the permit. _can_sign = false (no
-- signing key set up) means no permit is recorded, because none could be handed over.
CREATE OR REPLACE FUNCTION public.eraser_checkin(_station uuid, _version text, _held_permit uuid, _erasing boolean, _laptop jsonb, _can_sign boolean)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE s public.eraser_stations; v_status text; v_permit jsonb; v_id uuid; v_now timestamptz := date_trunc('second', now());
BEGIN
  SELECT * INTO s FROM public.eraser_stations WHERE id = _station AND status <> 'replaced' FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'Stick is no longer registered' USING ERRCODE = 'ND401'; END IF;
  UPDATE public.eraser_stations SET last_seen_at = now(), version = coalesce(left(_version, 40), version) WHERE id = s.id;
  UPDATE public.eraser_station_credentials SET expires_at = now() + interval '90 days' WHERE station_id = s.id;

  -- Server time only. Starting needs an approved stick; the end of a wipe is recorded even if it was blocked meanwhile.
  IF _erasing AND s.status = 'approved' AND (s.erasing_since IS NULL OR s.erase_ended_at IS NOT NULL
      OR s.erasing_laptop->>'serial' IS DISTINCT FROM left(_laptop->>'serial', 120)) THEN
    UPDATE public.eraser_stations SET erasing_since = now(), erase_ended_at = NULL, erasing_laptop = jsonb_build_object(
      'manufacturer', left(_laptop->>'manufacturer', 120), 'model', left(_laptop->>'model', 120), 'serial', left(_laptop->>'serial', 120))
      WHERE id = s.id;
  ELSIF NOT _erasing AND s.erasing_since IS NOT NULL AND s.erase_ended_at IS NULL THEN
    UPDATE public.eraser_stations SET erase_ended_at = now() WHERE id = s.id;
  END IF;

  v_status := CASE WHEN s.status <> 'blocked' AND NOT public._eraser_enabled(s.org_id) THEN 'not_enabled' ELSE s.status END;
  IF v_status = 'approved' AND _can_sign
     AND (s.permit_id IS NULL OR _held_permit IS DISTINCT FROM s.permit_id OR s.permit_issued_at < now() - interval '1 day') THEN
    v_id := gen_random_uuid();
    UPDATE public.eraser_stations SET permit_id = v_id, permit_issued_at = v_now, permit_expires_at = v_now + interval '30 days' WHERE id = s.id;
    INSERT INTO public.eraser_station_events(org_id, station_id, event, details)
    VALUES (s.org_id, s.id, 'permit_issued', jsonb_build_object('permit_id', v_id, 'expires_at', v_now + interval '30 days'));
    v_permit := jsonb_build_object('permit_id', v_id, 'station_id', s.id, 'stick_id', s.stick_uid, 'usb_serial', s.usb_serial,
      'usb_size_bytes', s.usb_size_bytes, 'org_id', s.org_id, 'org_name', (SELECT name FROM public.organizations WHERE id = s.org_id),
      'issued_at', v_now, 'expires_at', v_now + interval '30 days');
  END IF;
  RETURN jsonb_build_object('status', v_status, 'permit', v_permit);
END $$;

REVOKE EXECUTE ON FUNCTION public._eraser_enabled(uuid), public._eraser_lock_stations(uuid[]),
  public.create_eraser_stick_key(uuid, text), public.cancel_eraser_stick_key(uuid, boolean),
  public.approve_eraser_stations(uuid[]), public.block_eraser_stations(uuid[]),
  public.eraser_enroll(text, text, text, bigint, text, text), public.eraser_authenticate(text, text, timestamptz),
  public.eraser_checkin(uuid, text, uuid, boolean, jsonb, boolean) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.create_eraser_stick_key(uuid, text), public.cancel_eraser_stick_key(uuid, boolean),
  public.approve_eraser_stations(uuid[]), public.block_eraser_stations(uuid[]) TO authenticated;
GRANT EXECUTE ON FUNCTION public.eraser_enroll(text, text, text, bigint, text, text), public.eraser_authenticate(text, text, timestamptz),
  public.eraser_checkin(uuid, text, uuid, boolean, jsonb, boolean) TO service_role;
