# Company stick: test run against the real station API

Recorded 2026-12-23 (milestone 2, step 1.6). The stick's own network service (`eraser/engine/nw_link`) ran as a normal
program against the app's real `/eraser/*` API and a local test database with migration 0030. The USB stick was a
pretend one, made of files; no real laptop, Wi-Fi or drive was involved. Approving and blocking used the same database functions as
the Sticks page. Keys, credentials and permits are left out; the codes and names are test values.

```
no setup file        -> no_setup
setup file copied    -> waiting, code matches the app: waiting
approved in the app  -> approved, permit days: 30
permit               -> signature good, tied to this USB serial and size
wipe starts          -> caller waited 0 ms, app shows it after 0.0 s: Inspiron 3585
service restarted    -> app still shows the wipe as running
wipe ends            -> app shows it as finished
90 days without contact -> registers again, waiting, permit gone
no internet          -> no_internet, permit kept
stick copied to another USB stick -> new code, waiting, permit gone
blocked in the app   -> blocked, permit deleted
tries to register again -> refused, still blocked
written on the stick: identity.json, server_time; setup key in them: False
```

"90 days without contact" was made by ending the stick's sign-in in the test database.
Not covered here: Wi-Fi, the service's sandbox and starting from a real stick (step 1.7 on CI, then the Dell session).
