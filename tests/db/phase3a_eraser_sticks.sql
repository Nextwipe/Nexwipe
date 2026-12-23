-- NexWipe Phase 3a checks: company eraser sticks (migration 0030). Company switch, setup keys, registration, approval,
-- 30-day permits, blocking, "being erased" notice, org isolation. Single DO block; always rolls back.
DO $$
DECLARE
  ua uuid := gen_random_uuid(); ut uuid := gen_random_uuid(); ub uuid := gen_random_uuid();
  oa uuid; ob uuid; tok text; k jsonb; key text; key2 text; key3 text; kid uuid; kid2 uuid; kid3 uuid;
  res jsonb; res2 jsonb; p jsonb; s1 uuid; s2 uuid; s3 uuid; s4 uuid; c1 text; pid uuid; n int; ok boolean; st text;
  r text := ''; i int; ts timestamptz; nonce text; msg text;
  ca text; ct text; cb text; ca1 text; svc text := json_build_object('role','service_role')::text;
  u1 text := repeat('a1', 16); u2 text := repeat('b2', 16); u3 text := repeat('c3', 16); u4 text := repeat('d4', 16); u5 text := repeat('e5', 16);
  lap jsonb := '{"manufacturer":"Dell Inc.","model":"Inspiron 3585","serial":"TESTSN1","other":"x"}';
BEGIN
  ca  := json_build_object('sub', ua, 'role','authenticated','aal','aal2')::text;
  ca1 := json_build_object('sub', ua, 'role','authenticated','aal','aal1')::text;
  ct  := json_build_object('sub', ut, 'role','authenticated','aal','aal2')::text;
  cb  := json_build_object('sub', ub, 'role','authenticated','aal','aal2')::text;
  INSERT INTO auth.users(id, email, email_confirmed_at, aud, role) VALUES
    (ua, 'p3aa@test.local', now(), 'authenticated','authenticated'), (ut, 'p3at@test.local', now(), 'authenticated','authenticated'),
    (ub, 'p3ab@test.local', now(), 'authenticated','authenticated');
  PERFORM set_config('role', 'authenticated', true);
  PERFORM set_config('request.jwt.claims', cb, true);
  ob := public.create_organization('P3A B', 'p3a-b-' || substr(ub::text,1,8));
  PERFORM set_config('request.jwt.claims', ca, true);
  oa := public.create_organization('P3A A', 'p3a-a-' || substr(ua::text,1,8));
  tok := public.create_invitation(oa, 'p3at@test.local', 'technician');
  PERFORM set_config('request.jwt.claims', ct, true);
  PERFORM public.accept_invitation(tok);

  -- The company switch: off by default, and no app user can turn it on
  PERFORM set_config('request.jwt.claims', ca, true);
  BEGIN PERFORM public.create_eraser_stick_key(oa, 'Off'); r := r || ' [company_off_no_key FAIL]';
  EXCEPTION WHEN others THEN r := r || ' [company_off_no_key ' || CASE WHEN SQLSTATE = 'ND403' THEN 'PASS' ELSE 'FAIL:' || SQLERRM END || ']'; END;
  BEGIN INSERT INTO public.eraser_org_access(org_id, enabled) VALUES (oa, true); r := r || ' [owner_cannot_switch_on FAIL]';
  EXCEPTION WHEN others THEN r := r || ' [owner_cannot_switch_on ' || CASE WHEN SQLSTATE = '42501' THEN 'PASS' ELSE 'FAIL:' || SQLERRM END || ']'; END;
  PERFORM set_config('role', 'postgres', true);
  INSERT INTO public.eraser_org_access(org_id, enabled) VALUES (oa, true), (ob, true);
  PERFORM set_config('role', 'authenticated', true);

  -- Only an owner/admin with two-step sign-in may make a setup file
  PERFORM set_config('request.jwt.claims', ct, true);
  BEGIN PERFORM public.create_eraser_stick_key(oa, 'Tech'); r := r || ' [technician_no_key FAIL]';
  EXCEPTION WHEN others THEN r := r || ' [technician_no_key ' || CASE WHEN SQLSTATE = 'ND403' THEN 'PASS' ELSE 'FAIL:' || SQLERRM END || ']'; END;
  PERFORM set_config('request.jwt.claims', ca1, true);
  BEGIN PERFORM public.create_eraser_stick_key(oa, 'No MFA'); r := r || ' [owner_aal1_no_key FAIL]';
  EXCEPTION WHEN others THEN r := r || ' [owner_aal1_no_key ' || CASE WHEN SQLSTATE = 'ND403' THEN 'PASS' ELSE 'FAIL:' || SQLERRM END || ']'; END;
  PERFORM set_config('request.jwt.claims', ca, true);
  k := public.create_eraser_stick_key(oa, 'Warehouse 1'); key := k->>'key'; kid := (k->>'id')::uuid;
  k := public.create_eraser_stick_key(oa, 'Warehouse 2'); key2 := k->>'key'; kid2 := (k->>'id')::uuid;
  k := public.create_eraser_stick_key(oa, 'Warehouse 3'); key3 := k->>'key'; kid3 := (k->>'id')::uuid;
  r := r || ' [key_format ' || CASE WHEN key ~ '^nwesk_[0-9a-f]{64}$' THEN 'PASS' ELSE 'FAIL' END || ']';

  -- Registering
  PERFORM set_config('role', 'service_role', true); PERFORM set_config('request.jwt.claims', svc, true);
  res := public.eraser_enroll(key, u1, ' USB-1 ', 16008609792, '0.6.0', '10.0.0.1'); s1 := (res->>'station_id')::uuid; c1 := res->>'credential';
  r := r || ' [enroll_waiting ' || CASE WHEN (res->>'ok')::boolean AND res->>'status' = 'waiting' AND c1 ~ '^nwest_[0-9a-f]{64}$' THEN 'PASS' ELSE 'FAIL:' || res::text END || ']';
  s2 := (public.eraser_enroll(key, u2, 'USB-2', 16008609792, '0.6.0', '10.0.0.1')->>'station_id')::uuid;
  s3 := (public.eraser_enroll(key, u3, '  ', 16008609792, '0.6.0', '10.0.0.1')->>'station_id')::uuid;   -- reports no serial
  s4 := (public.eraser_enroll(key2, u4, 'USB-4', 16008609792, '0.6.0', '10.0.0.1')->>'station_id')::uuid;
  BEGIN PERFORM public.eraser_enroll(key, 'NOT-HEX', 'X', 1, '0', '10.0.0.1'); r := r || ' [bad_stick_id FAIL]';
  EXCEPTION WHEN others THEN r := r || ' [bad_stick_id ' || CASE WHEN SQLSTATE = 'ND422' THEN 'PASS' ELSE 'FAIL:' || SQLERRM END || ']'; END;
  BEGIN PERFORM public.eraser_enroll(key, u5, 'X', 0, '0', '10.0.0.1'); r := r || ' [bad_size FAIL]';
  EXCEPTION WHEN others THEN r := r || ' [bad_size ' || CASE WHEN SQLSTATE = 'ND422' THEN 'PASS' ELSE 'FAIL:' || SQLERRM END || ']'; END;
  res := public.eraser_checkin(s1, '0.6.1', NULL, true, lap, true);
  r := r || ' [waiting_no_permit ' || CASE WHEN res->>'status' = 'waiting' AND res->'permit' = 'null'::jsonb THEN 'PASS' ELSE 'FAIL:' || res::text END || ']';
  r := r || ' [waiting_cannot_say_erasing ' || CASE WHEN (SELECT erasing_since IS NULL AND version = '0.6.1' FROM public.eraser_stations WHERE id = s1) THEN 'PASS' ELSE 'FAIL' END || ']';

  -- What app users can and cannot reach
  PERFORM set_config('role', 'authenticated', true); PERFORM set_config('request.jwt.claims', ca, true);
  BEGIN PERFORM key_hash FROM public.eraser_stick_keys LIMIT 1; r := r || ' [no_key_hash_read FAIL]';
  EXCEPTION WHEN insufficient_privilege THEN r := r || ' [no_key_hash_read PASS]'; END;
  BEGIN PERFORM 1 FROM public.eraser_station_credentials LIMIT 1; r := r || ' [no_credential_read FAIL]';
  EXCEPTION WHEN insufficient_privilege THEN r := r || ' [no_credential_read PASS]'; END;
  BEGIN UPDATE public.eraser_stations SET status = 'approved' WHERE id = s1; r := r || ' [no_direct_approve FAIL]';
  EXCEPTION WHEN insufficient_privilege THEN r := r || ' [no_direct_approve PASS]'; END;
  BEGIN DELETE FROM public.eraser_station_events; r := r || ' [no_event_delete FAIL]';
  EXCEPTION WHEN insufficient_privilege THEN r := r || ' [no_event_delete PASS]'; END;
  BEGIN PERFORM public.eraser_checkin(s1, '0', NULL, false, NULL, true); r := r || ' [app_cannot_checkin FAIL]';
  EXCEPTION WHEN insufficient_privilege THEN r := r || ' [app_cannot_checkin PASS]'; END;
  PERFORM set_config('role', 'postgres', true);
  BEGIN UPDATE public.eraser_station_events SET event = 'approved' WHERE station_id = s1; r := r || ' [events_append_only FAIL]';
  EXCEPTION WHEN others THEN r := r || ' [events_append_only ' || CASE WHEN SQLERRM LIKE '%append-only%' THEN 'PASS' ELSE 'FAIL:' || SQLERRM END || ']'; END;
  PERFORM set_config('role', 'authenticated', true);

  -- Approving
  PERFORM set_config('request.jwt.claims', ct, true);
  BEGIN PERFORM public.approve_eraser_stations(ARRAY[s1]); r := r || ' [technician_cannot_approve FAIL]';
  EXCEPTION WHEN others THEN r := r || ' [technician_cannot_approve ' || CASE WHEN SQLSTATE = 'ND403' THEN 'PASS' ELSE 'FAIL:' || SQLERRM END || ']'; END;
  BEGIN PERFORM public.block_eraser_stations(ARRAY[s1]); r := r || ' [technician_cannot_block FAIL]';
  EXCEPTION WHEN others THEN r := r || ' [technician_cannot_block ' || CASE WHEN SQLSTATE = 'ND403' THEN 'PASS' ELSE 'FAIL:' || SQLERRM END || ']'; END;
  SELECT count(*) INTO n FROM public.eraser_stations WHERE org_id = oa;
  r := r || ' [technician_sees_sticks ' || CASE WHEN n = 4 THEN 'PASS' ELSE 'FAIL:' || n END || ']';
  PERFORM set_config('request.jwt.claims', ca1, true);
  BEGIN PERFORM public.approve_eraser_stations(ARRAY[s1]); r := r || ' [owner_aal1_cannot_approve FAIL]';
  EXCEPTION WHEN others THEN r := r || ' [owner_aal1_cannot_approve ' || CASE WHEN SQLSTATE = 'ND403' THEN 'PASS' ELSE 'FAIL:' || SQLERRM END || ']'; END;
  PERFORM set_config('request.jwt.claims', cb, true);
  SELECT count(*) INTO n FROM public.eraser_stations WHERE org_id = oa;
  SELECT n + count(*) INTO n FROM public.eraser_stick_keys WHERE org_id = oa;
  SELECT n + count(*) INTO n FROM public.eraser_station_events WHERE org_id = oa;
  SELECT n + count(*) INTO n FROM public.eraser_org_access WHERE org_id = oa;
  r := r || ' [other_org_sees_nothing ' || CASE WHEN n = 0 THEN 'PASS' ELSE 'FAIL:' || n END || ']';
  ok := true;
  BEGIN PERFORM public.approve_eraser_stations(ARRAY[s1]); ok := false; EXCEPTION WHEN others THEN ok := ok AND SQLSTATE = 'ND403'; END;
  BEGIN PERFORM public.block_eraser_stations(ARRAY[s1]); ok := false; EXCEPTION WHEN others THEN ok := ok AND SQLSTATE = 'ND403'; END;
  BEGIN PERFORM public.cancel_eraser_stick_key(kid, true); ok := false; EXCEPTION WHEN others THEN ok := ok AND SQLSTATE = 'ND403'; END;
  r := r || ' [other_org_changes_nothing ' || CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END || ']';
  PERFORM set_config('request.jwt.claims', ca, true);
  BEGIN PERFORM public.approve_eraser_stations(ARRAY[s3]); r := r || ' [no_serial_no_approval FAIL]';
  EXCEPTION WHEN others THEN r := r || ' [no_serial_no_approval ' || CASE WHEN SQLSTATE = 'ND409' THEN 'PASS' ELSE 'FAIL:' || SQLERRM END || ']'; END;
  BEGIN PERFORM public.approve_eraser_stations((SELECT array_agg(gen_random_uuid()) FROM generate_series(1, 101))); r := r || ' [max_100 FAIL]';
  EXCEPTION WHEN others THEN r := r || ' [max_100 ' || CASE WHEN SQLSTATE = 'ND422' THEN 'PASS' ELSE 'FAIL:' || SQLERRM END || ']'; END;
  n := public.block_eraser_stations(ARRAY[s2]);
  BEGIN PERFORM public.approve_eraser_stations(ARRAY[s1, s2]); r := r || ' [mixed_list_none_approved FAIL]';
  EXCEPTION WHEN others THEN r := r || ' [mixed_list_none_approved ' || CASE WHEN SQLSTATE = 'ND409' AND n = 1 AND (SELECT status FROM public.eraser_stations WHERE id = s1) = 'waiting' THEN 'PASS' ELSE 'FAIL:' || SQLERRM END || ']'; END;
  n := public.approve_eraser_stations(ARRAY[s1, s1]);
  r := r || ' [approve ' || CASE WHEN n = 1 AND (SELECT status = 'approved' AND approved_by = ua FROM public.eraser_stations WHERE id = s1) THEN 'PASS' ELSE 'FAIL:' || n END || ']';

  -- Permits
  PERFORM set_config('role', 'service_role', true); PERFORM set_config('request.jwt.claims', svc, true);
  res := public.eraser_checkin(s1, '0.6.1', NULL, false, NULL, false);
  r := r || ' [no_signing_key_no_permit ' || CASE WHEN res->>'status' = 'approved' AND res->'permit' = 'null'::jsonb AND (SELECT permit_id IS NULL FROM public.eraser_stations WHERE id = s1) THEN 'PASS' ELSE 'FAIL:' || res::text END || ']';
  p := public.eraser_checkin(s1, '0.6.1', NULL, false, NULL, true)->'permit'; pid := (p->>'permit_id')::uuid;
  r := r || ' [permit_30_days ' || CASE WHEN (p->>'expires_at')::timestamptz - (p->>'issued_at')::timestamptz = interval '30 days' THEN 'PASS' ELSE 'FAIL:' || p::text END || ']';
  r := r || ' [permit_bound_to_stick ' || CASE WHEN p->>'stick_id' = u1 AND p->>'usb_serial' = 'USB-1' AND (p->>'usb_size_bytes')::bigint = 16008609792 AND p->>'org_id' = oa::text AND p->>'org_name' = 'P3A A' AND p->>'station_id' = s1::text THEN 'PASS' ELSE 'FAIL:' || p::text END || ']';
  res := public.eraser_checkin(s1, '0.6.1', pid, false, NULL, true);
  r := r || ' [fresh_permit_kept ' || CASE WHEN res->'permit' = 'null'::jsonb THEN 'PASS' ELSE 'FAIL' END || ']';
  p := public.eraser_checkin(s1, '0.6.1', NULL, false, NULL, true)->'permit';
  r := r || ' [lost_permit_replaced ' || CASE WHEN p->>'permit_id' <> pid::text THEN 'PASS' ELSE 'FAIL' END || ']';
  pid := (p->>'permit_id')::uuid;
  UPDATE public.eraser_stations SET permit_issued_at = now() - interval '25 hours' WHERE id = s1;
  p := public.eraser_checkin(s1, '0.6.1', pid, false, NULL, true)->'permit';
  r := r || ' [day_old_permit_replaced ' || CASE WHEN p->>'permit_id' <> pid::text THEN 'PASS' ELSE 'FAIL' END || ']';
  pid := (p->>'permit_id')::uuid;
  PERFORM set_config('role', 'postgres', true); UPDATE public.eraser_org_access SET enabled = false WHERE org_id = oa; PERFORM set_config('role', 'service_role', true);
  res := public.eraser_checkin(s1, '0.6.1', NULL, false, NULL, true); res2 := public.eraser_enroll(key, u5, 'USB-5', 1000, '0', '10.0.0.1');
  r := r || ' [company_off_no_permit ' || CASE WHEN res->>'status' = 'not_enabled' AND res->'permit' = 'null'::jsonb THEN 'PASS' ELSE 'FAIL:' || res::text END || ']';
  r := r || ' [company_off_no_enroll ' || CASE WHEN res2->>'error' = 'not_enabled' AND res2->>'http_status' = '403' THEN 'PASS' ELSE 'FAIL:' || res2::text END || ']';
  PERFORM set_config('role', 'authenticated', true); PERFORM set_config('request.jwt.claims', ca, true);
  BEGIN PERFORM public.approve_eraser_stations(ARRAY[s4]); r := r || ' [company_off_no_approval FAIL]';
  EXCEPTION WHEN others THEN r := r || ' [company_off_no_approval ' || CASE WHEN SQLSTATE = 'ND403' THEN 'PASS' ELSE 'FAIL:' || SQLERRM END || ']'; END;
  PERFORM set_config('role', 'postgres', true); UPDATE public.eraser_org_access SET enabled = true WHERE org_id = oa;
  PERFORM set_config('role', 'service_role', true); PERFORM set_config('request.jwt.claims', svc, true);

  -- "Being erased" notice
  PERFORM public.eraser_checkin(s1, '0.6.1', pid, true, lap, true);
  SELECT erasing_since IS NOT NULL AND erase_ended_at IS NULL AND erasing_laptop = lap - 'other' INTO ok FROM public.eraser_stations WHERE id = s1;
  r := r || ' [erasing_notice_set ' || CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END || ']';
  UPDATE public.eraser_stations SET erasing_since = now() - interval '1 hour' WHERE id = s1 RETURNING erasing_since INTO ts;
  PERFORM public.eraser_checkin(s1, '0.6.1', pid, true, lap, true);
  r := r || ' [erasing_keeps_start ' || CASE WHEN (SELECT erasing_since = ts FROM public.eraser_stations WHERE id = s1) THEN 'PASS' ELSE 'FAIL' END || ']';
  PERFORM public.eraser_checkin(s1, '0.6.1', pid, false, NULL, true);
  r := r || ' [erasing_notice_ends ' || CASE WHEN (SELECT erase_ended_at IS NOT NULL AND erasing_laptop->>'serial' = 'TESTSN1' FROM public.eraser_stations WHERE id = s1) THEN 'PASS' ELSE 'FAIL' END || ']';

  -- Credentials
  nonce := 'p3a-nonce-' || gen_random_uuid();
  res := public.eraser_authenticate(c1, nonce, now());
  r := r || ' [credential_works ' || CASE WHEN res->>'station_id' = s1::text AND res->>'org_id' = oa::text THEN 'PASS' ELSE 'FAIL' END || ']';
  BEGIN PERFORM public.eraser_authenticate(c1, nonce, now()); r := r || ' [replay_refused FAIL]';
  EXCEPTION WHEN others THEN r := r || ' [replay_refused ' || CASE WHEN SQLSTATE = 'ND409' THEN 'PASS' ELSE 'FAIL:' || SQLERRM END || ']'; END;
  BEGIN PERFORM public.eraser_authenticate(c1, nonce || 'x', now() - interval '6 minutes'); r := r || ' [old_request_refused FAIL]';
  EXCEPTION WHEN others THEN r := r || ' [old_request_refused ' || CASE WHEN SQLSTATE = 'ND401' THEN 'PASS' ELSE 'FAIL:' || SQLERRM END || ']'; END;
  UPDATE public.eraser_station_credentials SET expires_at = now() + interval '1 day' WHERE station_id = s1;
  PERFORM public.eraser_checkin(s1, '0.6.1', pid, false, NULL, true);
  r := r || ' [checkin_extends_90_days ' || CASE WHEN (SELECT expires_at = now() + interval '90 days' FROM public.eraser_station_credentials WHERE station_id = s1) THEN 'PASS' ELSE 'FAIL' END || ']';
  UPDATE public.eraser_station_credentials SET expires_at = now() - interval '1 second' WHERE station_id = s1;
  BEGIN PERFORM public.eraser_authenticate(c1, nonce || 'y', now()); r := r || ' [expired_credential_refused FAIL]';
  EXCEPTION WHEN others THEN r := r || ' [expired_credential_refused ' || CASE WHEN SQLSTATE = 'ND401' THEN 'PASS' ELSE 'FAIL:' || SQLERRM END || ']'; END;

  -- Registering again never inherits the approval
  res := public.eraser_enroll(key, u1, 'USB-1', 16008609792, '0.6.0', '10.0.0.1');
  r := r || ' [reregister_waits_again ' || CASE WHEN res->>'status' = 'waiting' AND (SELECT status FROM public.eraser_stations WHERE id = s1) = 'replaced' THEN 'PASS' ELSE 'FAIL:' || res::text END || ']';
  BEGIN PERFORM public.eraser_authenticate(c1, nonce || 'z', now()); r := r || ' [replaced_credential_dead FAIL]';
  EXCEPTION WHEN others THEN r := r || ' [replaced_credential_dead ' || CASE WHEN SQLSTATE = 'ND401' THEN 'PASS' ELSE 'FAIL:' || SQLERRM END || ']'; END;
  PERFORM set_config('role', 'authenticated', true); PERFORM set_config('request.jwt.claims', ca, true);
  ok := true;
  BEGIN PERFORM public.approve_eraser_stations(ARRAY[s1]); ok := false; EXCEPTION WHEN others THEN ok := ok AND SQLSTATE = 'ND409'; END;
  BEGIN PERFORM public.block_eraser_stations(ARRAY[s1]); ok := false; EXCEPTION WHEN others THEN ok := ok AND SQLSTATE = 'ND409'; END;
  r := r || ' [old_page_row_refused ' || CASE WHEN ok THEN 'PASS' ELSE 'FAIL' END || ']';

  -- Blocking: the stick can still ask, learns it, gets nothing and cannot come back
  s1 := (res->>'station_id')::uuid; c1 := res->>'credential';
  PERFORM public.approve_eraser_stations(ARRAY[s1]);
  n := public.block_eraser_stations(ARRAY[s1]);
  PERFORM set_config('role', 'service_role', true); PERFORM set_config('request.jwt.claims', svc, true);
  res2 := public.eraser_authenticate(c1, nonce || 'b', now());
  res := public.eraser_checkin(s1, '0.6.1', NULL, false, NULL, true);
  r := r || ' [blocked_learns_it ' || CASE WHEN n = 1 AND res2->>'station_id' = s1::text AND res->>'status' = 'blocked' AND res->'permit' = 'null'::jsonb THEN 'PASS' ELSE 'FAIL:' || res::text END || ']';
  res := public.eraser_enroll(key, u1, 'USB-1', 16008609792, '0.6.0', '10.0.0.1');
  r := r || ' [blocked_cannot_return ' || CASE WHEN res->>'error' = 'blocked' AND res->>'http_status' = '403' THEN 'PASS' ELSE 'FAIL:' || res::text END || ']';

  -- Cancelling setup files
  PERFORM set_config('role', 'authenticated', true); PERFORM set_config('request.jwt.claims', ca, true);
  PERFORM public.cancel_eraser_stick_key(kid2, false);
  BEGIN PERFORM public.approve_eraser_stations(ARRAY[s4]); r := r || ' [cancelled_file_no_approval FAIL]';
  EXCEPTION WHEN others THEN r := r || ' [cancelled_file_no_approval ' || CASE WHEN SQLSTATE = 'ND409' THEN 'PASS' ELSE 'FAIL:' || SQLERRM END || ']'; END;
  PERFORM set_config('role', 'service_role', true); PERFORM set_config('request.jwt.claims', svc, true);
  res := public.eraser_enroll(key2, u5, 'USB-5', 1000, '0', '10.0.0.1');
  SELECT count(*) INTO n FROM public.eraser_enroll_failures;
  r := r || ' [cancelled_file_no_enroll ' || CASE WHEN res->>'http_status' = '401' AND res->>'error' = 'setup_cancelled' AND n = 0 THEN 'PASS' ELSE 'FAIL:' || n || res::text END || ']';
  s2 := (public.eraser_enroll(key3, u5, 'USB-5', 1000, '0', '10.0.0.1')->>'station_id')::uuid;
  PERFORM set_config('role', 'authenticated', true); PERFORM set_config('request.jwt.claims', ca, true);
  PERFORM public.approve_eraser_stations(ARRAY[s2]);
  PERFORM public.cancel_eraser_stick_key(kid3, false);
  SELECT status INTO st FROM public.eraser_stations WHERE id = s2;
  n := public.cancel_eraser_stick_key(kid3, true);
  r := r || ' [cancel_keeps_then_blocks ' || CASE WHEN st = 'approved' AND n = 1 AND (SELECT status FROM public.eraser_stations WHERE id = s2) = 'blocked' THEN 'PASS' ELSE 'FAIL:' || st || n END || ']';
  SELECT string_agg(event, ',' ORDER BY id) INTO msg FROM public.eraser_station_events WHERE station_id = s2;
  r := r || ' [history_written ' || CASE WHEN msg = 'registered,approved,blocked' THEN 'PASS' ELSE 'FAIL:' || coalesce(msg, 'none') END || ']';

  -- 20 wrong keys from one place, then even a good key is refused from there, not from elsewhere
  PERFORM set_config('role', 'service_role', true); PERFORM set_config('request.jwt.claims', svc, true);
  FOR i IN 1..20 LOOP res := public.eraser_enroll('nwesk_' || repeat('0', 64), u5, 'X', 1000, '0', '10.9.9.9'); END LOOP;
  r := r || ' [wrong_key_refused ' || CASE WHEN res->>'http_status' = '401' THEN 'PASS' ELSE 'FAIL' END || ']';
  res := public.eraser_enroll(key, repeat('f6', 16), 'USB-6', 1000, '0', '10.9.9.9');
  res2 := public.eraser_enroll(key, repeat('f6', 16), 'USB-6', 1000, '0', '10.0.0.6');
  r := r || ' [rate_limited ' || CASE WHEN res->>'http_status' = '429' AND (res2->>'ok')::boolean THEN 'PASS' ELSE 'FAIL' END || ']';

  RAISE EXCEPTION 'RESULTS: %', r;
END $$;
