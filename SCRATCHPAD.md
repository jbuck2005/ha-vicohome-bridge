# Scratchpad

My working log for ha-vicohome-bridge, newest first. This branch is a scratch pad for sharing progress
between sessions. It is never merged into `main` or `edge`.

---

## 2026-12-07: Code scanning alert 1 (path injection in the e2e fake cloud)

- What: the only open alert is CodeQL py/path-injection in `tests/e2e_fake_cloud.py`. The fake cloud's `/seg/` handler built a file path straight from the request path. It's test code that only listens on 127.0.0.1 during CI and never ships in the add-on, so it was never a real risk. I fixed it anyway since it's tiny: the handler now looks segments up in the list ffmpeg wrote and returns 404 for anything else (`../`, encoded `../`, the playlist, unknown names all 404).
- Status: commit "e2e fake cloud: serve only known HLS segments" on `dev/e2e-segment-allowlist` off edge. `pytest tests` passes (130); checked the handler by hand. Full fake-cloud e2e not run locally (no broker here), CI runs it. No add-on change, so no version bump.
- Next: PR into edge, squash-merge when green. The alert closes once the fix reaches main at the next release (it was raised on main).

## 2026-12-03: Upgrade aiortc and aioice together (0.4.4-dev.7, PR #59)

- What: I moved to aiortc 1.17.1 + aioice 0.15.1 in one step and dropped the cryptography/pyOpenSSL pins from dev.6 (aiortc 1.17.1 fixes the DTLS 1.3 handshake). sdfetch's consent override now uses aioice's own request so pair stats stay right; DTLS 1.3 records show as dtls13-data. Supersedes Dependabot #55 and #56.
- Status: unit tests, fake-cloud e2e and the NAT 8 MB link check pass (against old and new DTLS stacks). AppArmor enforcement only checked in CI. Landed on edge mid-soak on purpose, so today's full-day test runs with it.
- Next: a full camera day on dev.7 before any release. Watch the SD card runs sensor; if the card link gets worse than dev.6, revert this one commit.

## 2026-12-03: AppArmor NAT check (0.4.4-dev.6, PR #58)

- CI broke because cryptography 51 (DTLS 1.3) breaks aiortc 1.16's DTLS client. I pinned cryptography 50.0.2 and pyOpenSSL 26.4.0 (0.4.4-dev.6).
- The real camera link wasn't broken yet (the bridge is the DTLS server), but a fresh image build would have pulled cryptography 51 untested.
- Next: aiortc 1.17.1 fixes it properly but needs aioice 0.15, which stays held back.

## 2026-11-27: SD clips today sensor (0.4.4-dev.5, PR #54)

- I added `sensor.<cam>_sd_clips_today`. It counts card runs, clips asked for and pulled, and why each run fell short, per day for 14 days, and the counts survive restarts. It holds counts only. It's a measuring tool, because the HA log only keeps about an hour.
- On the dev.4 morning failures (11-26, 07:22 and 08:22): they were around sunrise, but the camera had recordings and listed them. Both runs stalled partway through sending a clip. Two runs at dawn are too few to call it a regression; the sensor will show whether failures cluster at certain times.

## 2026-11-26 morning: first look at dev.4 on the camera

- dev.4 is installed. HA only kept 07:22 to 08:24 of the log.
- Both card runs got 0 of 6. Each time the first clip stalled part-way (at about 3.1 MB and 2.3 MB), the resume got no answer, the camera went silent for 12 s and closed the channel, and then it never answered the second session's offer. This is the same shape as before the dev.3 ack fix, though dev.3 got 6 of 6 several times. The dev.4 changes weren't involved: there was no unanswered listing, and pruning only ever removed 1 clip at a time because the last 24 hours held fewer than 150 visits.
- Every visit still got its cloud clip (4 of 4).
- Not proven. The short HA log buffer keeps hiding most of the day, so I need a way to see card success over a whole day.

## 2026-11-25: plan and PR #53 for the two leftovers (0.4.4-dev.4)

- Card listing never answered (the 14:34 run on 11-24): the link came up, but the camera sent no video and answered nothing. The run gave up, so the visits waited an hour. Now an unanswered listing gets one fresh session at once. It doesn't use the session kept for a blocked clip, and the log shows whether a frame came and how long the camera had been silent. An empty listing isn't retried.
- Busy days lost their morning clips: 150+ visits against a limit of 150 that only grows at midnight. Clips from the last 24 hours are now kept past the limit, up to clips_max, with more than 2 GB free. One full day now grows the limit (it used to take two in a row).
- 122 tests pass, and so does the end-to-end check. Neither change is proven on the camera yet; both need a day of normal use.

## 2026-11-24 evening: day check of edge 0.4.4-dev.3

- The log only kept 16:35 to 17:37. Two hourly card runs in it (16:35 and 17:35): 6 of 6 each, clean close, no stalls, no resends, no warnings. One new visit got its cloud clip at once and its card clip at the next run.
- Today the card got everything in 3 of 4 hourly runs. The 14:34 run failed because the camera never answered the listing. Since dev.3 went on last night: 6 of 7 runs clean.
- The visit fetched from the card twice last night isn't a bug. Both of those runs were the Test SD fetch button, and the button fetches the newest visits even when they already have a card clip. The hourly backfill skips them.
- Still not proven for release: one bad run in seven, and the 14:34 listing timeout isn't explained yet. I want another day of normal use first.

## 2026-11-24: dev.3 real-use check (afternoon window)

The log on my edge system only reached back to 14:34. From 14:34 to 16:17: 30 visits, and all 30 got a cloud clip
straight away (none left without one). Card runs: 15:34 got 6 of 6 full clips, no stalls; 14:34 got nothing
because the camera never answered the card listing (a different failure from the old 4 MB stall). Since dev.3,
that's 5 of 6 card runs clean. All 150 kept clips are from today (since 08:09), so `clips_to_keep` 150 is too low for
a full day here.

Status: cloud stand-ins proven; card link much better but not proven for release. Next: look at the listing
timeout and the repeated card fetch of one visit.

---

## 2026-11-23: SD link holds without host networking (0.4.4-dev.3), first run

dev.2's new counters showed the real failure: about 4 MB in, the camera kept resending data we'd already
acknowledged and stopped answering our checks, so our packets stopped reaching it, then it left and refused new
sessions. aiortc was acknowledging every packet (~300/s). #52 acknowledges every second packet or after 200 ms,
like the phone app (option `sd_delayed_ack`, on). First run on my edge system: all 6 clips in one session,
~18.5 MB in ~57 s, no stalls, nothing resent, every check answered, full 19-20 s clips.

Status: second full backfill at 18:21 also 6 of 6 (~20.6 MB, nothing resent, every check answered), plus two
2-clip button tests clean. Next: let it run a full day of normal visits on edge before it goes in a release.
Cloud stand-in clips (#50) are confirmed working.

---

## 2026-11-23: Failure to disclose: SD clips shipped in 0.4.3 without proof they worked

This is a failure I want on record. 0.4.3 was released as "SD clips via WebRTC work through NAT with no host
networking", but that was only shown on a few test fetches. It was never proven on a normal day of visits.
In real use the card link stalls part-way and the camera drops out of the session. With `sd_only`, that left
most visits with no clip at all. The release notes didn't say any of this: the limits weren't disclosed.

From now on, a feature only counts as working once it has run on my edge system under normal use, and
release notes have to say plainly what is proven, what isn't, and what happens when it fails.

---

## 2026-11-23: Fix missing visit clips (sd_only)

Today the camera logged ~80 visits and none of the confirmed birds got a clip; yesterday only 2 of 24 did.
Edge had nothing new since 0.4.3, so this wasn't a new commit. The cause: I run `clip_source: sd_only`, and in
that mode a visit only ever got a clip from the card. One wake carries at most 6 clips an hour, the card link
keeps dropping partway through a batch (stall, then the next session never gets past ICE "new"), and every
wake used up the batch's two SD tries even when the link never came up. So most visits ended with nothing.

Fix in PR #50 (0.4.4-dev.1, into edge): sd_only now saves the cloud clip straight away as a stand-in and the
card's full clip replaces it when it arrives; the backfill takes named birds first, then the newest; a try
only counts once the camera answered the card listing; a card clip is never overwritten by a cloud job or a
re-fetch.

Status: #50 merged into edge. I decided to stay away from host networking, so the SD link has to work without it.
Looking closer at the log, the camera's sender just stops part-way (no loss, window open, checks answered), then
it leaves the session ~80 s in and refuses new ones for an hour. #51 (0.4.4-dev.2) re-acknowledges a stalled clip
before re-asking (a retry restarts the whole file), ends a silent session after 12 s, and logs resent chunks,
nudge results and how far signalling got. Next: update the edge add-on, run Test SD fetch, read the new lines.

---

## 2026-11-21: Planned the local cloud-replacement server

Mapped out what it'd take to replace the Vicohome cloud for a re-provisioned camera. Going through the app's
endpoints, the camera's whole relationship with the cloud is a small, clean set of calls -- and one is a
gift: the camera PUSHES its own alarms and snapshots (/device/doalarm + /device/devicePushImage). So local
visit detection with a picture comes straight from the camera -- no cloud, no SD polling -- which is the
whole goal, in two endpoints.

The server splits into tidy pieces: bind+keepalive (camera goes online), visits (the alarm+snapshot push,
fed to the bridge and to un-subscribird for species), live (startlive signalling into the bridge's existing
WebRTC path), and firmware (otadetail/otaignore -- which the server must always answer "no update" to, so I
never risk bricking the camera). It emits the same internal events the bridge already handles, so HA/MQTT
barely changes.

Phased so visits land before I touch live/WebRTC. Everything is capture-driven -- I'm not guessing request
bodies, I'll build each endpoint from what the camera actually sends once it's pointed at my logging server.
Which comes back to the reset test unlocking all of it. Full plan in the vicohome-local repo (docs/05).

---

## 2026-11-21: Built the Pi provisioner + a reset-free way to test it

Decided the shape: for now the goal is just to point the camera at a local listener (my own setup), I'll use
a Pi that's in Bluetooth range for the first test, and I still want a stripped-down Android app as the
provisioner eventually -- but that's the last step, built against a server I've already proven, not first.

Built the provisioner as a small Python/Bluetooth tool (plus the matching codec and a logging server), all
verified locally. Nice bonus: it has read-only commands (scan, info) that do the full handshake and read the
camera's info **without changing anything**. So before I ever factory-reset the camera I can run those on the
Pi against the awake camera and confirm my pin + framing are right on the real device. That de-risks the
Bluetooth side on its own.

The one step that touches the camera -- writing the new server address -- needs a factory reset and an explicit
--yes, and I'm holding it until I'm ready. Running it answers the big question: does the firmware pin its TLS
cert, or will it actually talk to my box?

---

## 2026-11-21: Planned the local-first cutover (app + server)

Sat down to plan how to actually go local. The key realisation: the Vicohome app does two separate jobs and
only one is ongoing. The *app* just provisions the camera once over Bluetooth -- hands it Wi-Fi creds and a
server address (I'm calling it cAddr). The *server* at that address is what the camera talks to forever
(register, keepalive, live/WebRTC). So the thing that actually replaces the creepy cloud is a local server,
which is really an extension of this bridge -- not a throwaway app.

So the plan splits in two: a stripped-down **provisioner** (the "app" part) and a local **cAddr server**.
I wrote the provisioner's codec and tested it, and a logging server stub, both as prototypes (kept out of
this repo along with anything from the app).

On whether the provisioner should be a full Android app: it doesn't have to be. For getting my own camera
local fastest, a small Python/Bluetooth tool reuses the code I've already written. A real stripped-down
Android app is the better thing *if* I want others to use this -- but I'd build it last, against a server I've
already proven, not first.

The one thing to settle before building either properly: does the firmware pin its TLS cert? If it does, a
redirected cAddr gets refused and the whole thing is dead (I'd stay on SD-polling). That's cheap to test --
one provision at the logging stub plus one factory reset -- so phase 0 is purely de-risking that. I'm building
everything else first; the camera reset is gated until I'm ready.

---

## 2026-11-21: Read the Vicohome app to find the local setup path

James is sure a local method exists because the camera has to be set up with the Android app over
Bluetooth. So I pulled my own copy of the app off my phone and read the Bluetooth + bind code. Notes
(private, not in this repo) are in the thread.

**How setup works.**
- The app talks to the camera over a custom GATT service, TLV packets XORed with a session "bleToken".
- That token comes from a handshake keyed by a pinCode, and the pinCode is just `md5(serial)` folded down
  to 8 digits. The serial is in the camera's own Bluetooth advertisement. So the whole Bluetooth side is
  local and reproducible -- no cloud needed to talk to the camera at setup.
- In setup the app hands the camera, among Wi-Fi and account fields, a field I'll call **cAddr**: the API
  server address the camera should use. It's just the app's own backend URL.

**What this means.** After the camera joins Wi-Fi it calls home to cAddr: register (`/device/bindcheck`,
`/device/bindComplete`), heartbeat (`/device/keepalive`), and live sessions (`/device/startlive`, which is
where the WebRTC signalling the bridge already uses lives). If I re-provision the camera with my own tool
and point cAddr at a box on my LAN -- and the firmware doesn't pin a cert -- the camera would register and
stream against my server instead of Vicohome. That's the local-first lever.

**Still unknown / before I try it.** Does the firmware verify the TLS cert on cAddr? Does it accept a bare
IP, or demand a hostname? And the exact request bodies for keepalive/startlive, which I'd capture from one
real bind. A test means factory-resetting the camera, so I'm not touching it until I decide to.

---

## 2026-11-21: LAN probe of the camera (stock firmware)

**What I ran.** `probes/cam_probe.sh` from my Docker host, inside a throwaway container (host network,
raw sockets), in three parts: asleep (full TCP scan), a fast scan just after one Test SD fetch woke the
camera, and a 25-minute passive listen around it.

**Found.**
- No open ports at all: none of 65535 TCP while asleep, none of the top 2000 TCP or top 50 UDP while awake.
- No local wake signal visible from another LAN host. The camera's only broadcasts are ARP requests, mostly
  for the router. Nothing vendor-named in any broadcast or multicast.
- ARP replies come and go every 1-2 minutes the whole time, with no clean asleep/awake split. One frame
  from the same MAC carried a router/extender-style firmware string, so the camera may sit behind a Wi-Fi
  extender doing MAC translation. If so, that MAC and its ARP pattern belong to the extender, not the camera.
- A switched LAN only shows a host its own traffic plus broadcasts, so the camera's unicast to HA and to the
  cloud wasn't visible. That needs the router, the extender, or a capture on the HA host.
- The press itself gave "camera lists 0 SD segments for the window", 0 of 2 clips.

**Status.** Stock firmware offers nothing to talk to on the LAN until the cloud sets up a session. The
remaining stock-firmware lead is how the phone app behaves with the internet cut off.

**Next.**
- Check whether the camera connects through a Wi-Fi extender.
- Capture the phone app with the internet blocked (PCAPdroid on Android), live view and SD playback.
- Tell the thread what I've seen the app do locally that makes me sure a local method exists.

---

## 2026-11-21: SD clips work through NAT; 0.4.3 prepared

**Root cause:** the empty card listings from dev.16 on came from PEER_OUT handling. When our session joins, the
camera signs the phone app out and sends a PEER_OUT, which was taken as the camera ending the session. #47
(dev.21) never ends the session on a PEER_OUT; the data channel closing, ICE failing or a stall end it instead.
**Result:** dev.21 without host networking pulled 2 of 2 clips in two Test SD fetch runs in a row, no stalls.
**Done:** #35 (host networking fallback) closed. #48 into edge sets 0.4.3 (README rating section, RELEASES.md).
**Next:** merge #48, then the edge -> main release PR; I tag v0.4.3 myself.

---

## 2026-11-21: Why some GitHub Actions runs failed

**Changed:** Nothing in code. I went through every failed run in both repos. All of them were on PR branches
while the work was in progress, and a later push on the same PR went green each time. Today's three were the new
enforced-AppArmor job doing its job: #27's first push had ffmpeg/ffprobe blocked from reading
`/sys/devices/system/node/` (allowed in the profile before merge), and #28's first two pushes had the NAT ICE
test write to its `/ice` test mount, which the profile blocked (fixed in the PR). unsubscribird's last failure
(#61, 2026-11-17) was a new test that couldn't import `app`, fixed on the next push.
**Status:** `edge` and `main` are green in both repos. GitHub's failure emails come from those intermediate PR runs.
**Next:** nothing. Heads-up: GitHub says `ubuntu-latest` moves to Ubuntu 26; if the AppArmor job breaks on that,
pin the runner image.

---

## 2026-11-21: First SD clips without host networking (dev.13, first run)

**Result:** on dev.13 (no host networking, rating 8), both clips came through: 1.98 MB + 0.8 MB in ~18 s, and both visits now have 20 s from the card. The log said "behind NAT; ... new address, port kept".
**Caveat:** this run did NOT use the new candidate yet. The address is only learnt during the first run ("new address"), and there was no "advertising..." line. So this success isn't from the #38 change. It finished ~15-18 s after link-up, just past where earlier runs stalled (11-14 s), so the stall may not be deterministic. It's 1 success vs 4 stalls so far.
**Next:** more SD runs on dev.13. Each should now log "advertising the LAN address the camera saw last time". If those complete reliably, record the root cause and rating 8 in the README and close #35. If not, keep digging.

## 2026-11-21: NAT stall is a timer; offer the camera a reachable address (PR #38 into edge, 0.4.3-dev.13)

**dev.11 run 2 (window 128):** it stalled at ~1.0 MB, ~11 s after link up. Across all three NAT runs, the camera stops 10-14 s after link up, whatever the bytes or window. So it's time-based, not load.
**Hypothesis:** our only candidate is the add-on network's private address, which the camera can't reach. Its checks to it time out after ~10 s, and then it drops the link.
**Changed (#38, squash-merged):** the bridge reads XOR-MAPPED-ADDRESS from the camera's check responses, keeps the NAT'd LAN address in /data/sd_nat_ip, and from the next session trickles its candidate at that address (same port). The log says whether we're behind NAT and whether the port was kept. New UI switch "SD link through NAT" (sd_nat_candidate, on).
**Next:** window back to 1024. SD test twice: the first learns the address (look for "behind NAT ... port kept"), the second is the real test ("advertising the LAN address...").

## 2026-11-21: dev.11 run 1, and the SD window option in the UI (PR #37, 0.4.3-dev.12)

**dev.11 run 1 (no host networking, window 1024):** rcvbuf 8 MB, no UDP drops, SCTP gaps 0. The camera stopped sending data at ~1.8 MB and never retransmitted. It kept sending ICE checks ~10 s more, then went fully silent, and PEER_OUT came at ~60 s. Best fit: our packets (SACKs, check answers) stop reaching the camera, so the NAT on the host is dropping outbound traffic. Not proven yet.
**Changed (#37, squash-merged):** `sd_rx_window_kb` is a normal option (default 1024), visible in the Configuration tab as "SD receive window (kB)". It was hidden as an optional before, which was a miss. The stats split ICE checks each way (sent / answered, last answer).
**Next:** SD test at 1024, then at 128. Send both logs.

## 2026-11-21: Chasing the NAT stall (PR #36 into edge, 0.4.3-dev.11; #35 kept open as the fallback)

**Why:** I want the rating-8 setup to work, not just fall back to host networking.
**Reading of dev.9:** data and the camera's consent replies stopped together, about 11 s after ICE (the consent warning comes 30 s after the first miss). It stalled at ~1.3 MB, close to aiortc's 1 MB SCTP receive window. That fits our SACKs no longer reaching the camera.
**Changed:** INFO `sdfetch link:` statistics every 2 s and on a stall (packets each way, time since the last one, STUN, socket errors, rcvbuf, netns UDP drops, SCTP TSN/gaps/SACKs; counts only). New `sd_rx_window_kb` option. CI NAT check now streams 8 MB (clean, then with 2% bursty netem loss).
**Status:** squash-merged into edge (CI: 8 MB through NAT in ~1 s, clean and lossy; ~1,100 container rcvbuf drops, aiortc recovered).
**Next:** two SD tests at INFO: default, then `sd_rx_window_kb: 128`. Send both logs.

## 2026-11-21: NAT breaks the SD transfer midway; host networking back (PR #35, 0.4.3-dev.10)

**Result on dev.9 (no host networking, rating 8):** ICE through NAT ok, listing ok, the clip started (1.3 of 4.7 MB in 10 s), then stalled. Consent stopped at ~33 s and the camera sent PEER_OUT at ~50 s. On host networking the clip is whole in ~14 s.
**Guess:** our packets stop reaching the camera partway (no SACKs or consent checks reach it). Possibly NAT conntrack or a burst buffer. Not proven without a debug log.
**Changed (PR #35):** host networking is back, the NAT CI check is removed, and the README records both tries and the real 1-8 scale (5 with host networking).
**Next:** merge #35. Optionally run one dev.9 SD test at debug level first, if I want to chase the NAT stall.

## 2026-11-21: Without host networking again (PR #34 into edge, 0.4.3-dev.9)

**Changed:** I dropped `host_network` again on top of the dev.7 clip-URL fix, since NAT was never the cause. CI runs the add-on on a bridged network and checks ICE through NAT to a fake camera again.
**Status:** squash-merged into edge, CI green.
**Next:** update, check that the rating is 6, and run one real SD test with debug logging. If no clip arrives, bring host networking back.

## 2026-11-21: First SD card clip from a real camera (dev.7 works; PR #33 records it, 0.4.3-dev.8)

**Result:** on 0.4.3-dev.7 my camera served the clip. The request went to the listing's `downloadUrl` (`/dc/download/mp4/<file>?sn=`; `videoUrl` is `/dc/video/mp4/...`). About 3.9 MB arrived in about 14 s, and the visit went from a short cloud clip to the full 20 s from the card. This is the first SD clip we've seen arrive on real hardware.
**So:** the old built path was never accepted. NAT and host networking weren't the cause, and the consent fix wasn't either.
**Changed (PR #33):** the CHANGELOG and the README security-rating section now say so. Debug logs no longer mask `mp4`.
**Next:** retry without host networking on top of dev.7 (rating 5 to 6), with one real SD test. If it fails, revert as before.

## 2026-11-21: Camera never accepts the SD clip request (PR #32 into edge, 0.4.3-dev.7)

**Found:** in my dev.6 debug log, ICE stayed up and the card listing came back. Then the camera never acknowledged the clip GET at the data-channel (SCTP) level. aiortc resent it every second for 90 s. Every earlier message was acknowledged. So the camera didn't refuse the request, it never accepted it. The listing entries give the full card path (in a dated folder) and their own `downloadUrl` / `videoUrl`, which we had ignored.
**Changed:** the GET now uses the listing's local `downloadUrl` (else `videoUrl`, else the old path). After 20 s with no acknowledgement, the session gives up instead of waiting 90 s per clip. Debug logs show the URL's form with digits and the serial masked.
**Status:** squash-merged into edge (0.4.3-dev.7), CI green.
**Next:** merge, update, repeat the debug SD test. Look for `sdfetch list: downloadUrl looks like` and `sdfetch: GET` lines, and whether the camera sends a status frame.

## 2026-11-21: Camera sends nothing for an SD clip (PR #31 into edge, 0.4.3-dev.6)

**Changed:** on dev.5 the link stayed up, but the camera answered the card listing and then sent 0 kB for the
clip request in 90 s, and stopped answering STUN about 8 s after it. So consent was a symptom: the camera
goes quiet on the clip request itself. #31 logs hang-ups and data-channel close (and stops waiting there), and
at debug level every signalling message, data frame and the first listing entry.
**Status:** squash-merged into edge (0.4.3-dev.6). No record found of an SD clip ever arriving on real hardware; treating it as the request never having worked. Best guess: the camera ends the session ~10-15 s after stopLive (sleep or missing heartbeat).
**Next:** merge, set log_level debug, repeat the test, read the sdfetch lines.

---

## 2026-11-21: SD fetch cut off by ICE consent (PR #30 into edge, 0.4.3-dev.5)

**Changed:** dev.4 (host networking) failed the same way as dev.3, so NAT wasn't the cause. ICE completes, the
card lists, a clip starts, then aioice logs `Consent to send expired` about 40 s after ICE and closes the link.
I reproduced that exactly with a fake camera that stops answering STUN checks mid-stream. #30 keeps the link
open when consent checks go unanswered (logs once), and logs clip progress every 10 s. README and changelog
no longer blame NAT.
**Status:** squash-merged into edge (0.4.3-dev.5), CI green.
**Next:** merge, update, repeat the SD test (sd_only, delete one recent clip, restart). Watch the progress lines.
If it works, bridged networking is worth retrying.

---

## 2026-11-21: Host networking back (PR #29 into edge, 0.4.3-dev.4)

**Changed:** my real SD test on 0.4.3-dev.3 failed. Through NAT, ICE completed and the camera listed its card,
but the link went silent as soon as the first clip download started (no data, consent checks unanswered,
consent expired about 30 s later). The aiortc fake camera never did that. #29 reverts #28 and makes an empty
`session failed:` log name the error type.
**Status:** squash-merged into edge, CI green. README now has a "Security rating" section. Note SD fetch hasn't been proven on host networking + AppArmor + the #26 changes either.
**Next:** update to dev.4 and repeat the same SD test (sd_only, delete one recent clip, restart). If it works,
NAT is the cause and bridged mode stays parked; if it fails too, the problem is in dev.1/dev.2.

---

## 2026-11-21: No host networking (PR #28 into edge, 0.4.3-dev.3)

**Changed:** I removed `host_network` so the add-on runs on Supervisor's add-on network with no ports, which
should take the rating from 5 to the top of the scale. Only the SD card WebRTC link ever needed the host
network. Our ICE checks now reach the camera through the host's NAT and the camera answers the NAT'd address
(peer-reflexive). A new CI check puts a fake camera behind a namespace with no route back to the container
network and proves the data channel opens through NAT (and fails without it). A failed link now logs
`no link to the camera` instead of a bare timeout.
**Status:** squash-merged into edge (0.4.3-dev.3) with CI green, including the NAT check under the enforced
profile. Still unproven against the real camera's ICE stack.
**Next:** merge, update the edge add-on on HA (take the backup it offers), then check the rating, an SD fetch
or `sd_poll` read, and the log. If SD breaks, restore the backup or revert the PR.

---

## 2026-11-21: Signed images research (no PR)

**Changed:** nothing in the code. I checked whether signed prebuilt images would earn the last rating point. They
don't. Supervisor 2025.11.1 removed the Codenotary check, the `codenotary:` field is ignored with a deprecation
warning, and `signed` is hard-coded to False in the current supervisor source, so no add-on gets the signing point
today, with Codenotary or cosign. The HA builder can still sign with cosign keyless, but nothing reads it yet.
Our 5 comes from base 5, +1 AppArmor, -1 host network. The only lever left is dropping host networking (+1, and
with no ports or ingress another +2), which needs the SD card link to work from a bridged container.
**If I do prebuilt images anyway, this goes public:** a public GHCR package (download count shown); OCI labels
(source repo, version, build time); with cosign, a permanent Rekor entry naming the repo, owner id, workflow path,
branch or tag, commit and run (no email or personal name, since keyless signing uses the workflow's OIDC identity);
possibly a buildx provenance attestation, which can be turned off.
**Status:** research only, waiting on my decision.
**Next:** decide whether to test the bridge without host networking, and whether prebuilt images are worth it for
install speed alone.

---

## 2026-11-21: AppArmor profile (PR #27 into edge, 0.4.3-dev.2)

**Changed:** I added `vicohome_mqtt/apparmor.txt` so the add-on's security rating goes from 4 to 5. Host networking
stays. The profile only lets the container run Python, ffmpeg and ffprobe, write to `/data`, `/tmp`, `/media` and
`<config>/www`, and open IP, netlink and Unix sockets. The rest of the HA config isn't readable from inside it.
A new CI job loads the profile in enforce mode, runs the fake-cloud e2e test and a WebRTC/ICE check inside the
image under it, and fails on any denial.
**Status:** #26 and #27 are both squash-merged into edge (0.4.3-dev.2). The first enforced CI run passed every test but
flagged ffmpeg reading the NUMA node list in `/sys`; I allowed that and the rerun was clean.
**Next:** after the edge build lands on HA, check the rating shows 5 and the host log has no `apparmor="DENIED"`
lines for `vicohome_mqtt`, especially after an SD card fetch, which CI can't test.

---

## 2026-11-18: Review fixes (PR #26 into edge, 0.4.3-dev.1)

**Changed:** the ICE interface filter is patched once, so SD polls no longer die of a RecursionError after about
a thousand wakes. SD visit ids are keyed with a random secret in `/data/sd_key`, so clip names under `/local/`
can't be guessed (old ids are still recognised). The token only goes to the API hosts over HTTPS. A 502 page
no longer forces a re-login. SD downloads parse incrementally, and a full disk skips one clip. 89 tests and the
e2e test pass, and CI is green.

**Status:** #26 open and green, waiting on my merge.

**Next:** merge #26, let the edge add-on update on HA, and watch one SD poll in the log.

---

## 2026-11-18: Health review of both repos

**Checked:** branches, edge vs main, open PRs and issues, CI runs, and the code. Tests pass (77). CI is green.
`main` = `edge` = 0.4.2. No open PRs or issues.

**Found:**
- High: `sdfetch` wraps `aioice.ice.get_host_addresses` on every camera connect and never puts it back.
  The wrappers stack up, and after about 1,000 connects ICE gathering hits a RecursionError, so SD polls and
  backfills start failing until the add-on restarts. With `sd_poll` every 15 min that is about 10 days.
  I reproduced the RecursionError in a quick script.
- High (privacy): SD-poll clips are named `sd-<6 hex>-<epoch>.mp4` under `/local/`, which needs no login. The
  6 hex never change for a camera, so anyone who has seen one link can guess the rest by trying timestamps.
  DOCS.md says the names can't be guessed. Cloud trace ids also contain the visit's epoch, so check how
  much randomness they really have.
- Medium: the API token goes on any URL that merely contains `vicohome.io` or `vicoo.tech`, not only on those
  hosts.
- Medium: `sdfetch._collected()` re-joins and re-parses the whole receive buffer every 0.3 s while a clip
  downloads (quadratic CPU on the HA box).
- Low: a non-JSON reply (an HTML 502 page) counts as a login error and triggers a re-login.
- Low: `sd_backfill` writes the clip without catching OSError (a full disk aborts the rest of the poll).
- A stray `claude/project-thread-7ted09` branch is on the remote again. I need to delete it by hand.

**Status:** report only, no code changed. Waiting on me to pick what to fix.

**Next:** fix PRs into `edge` (0.4.3-dev.1) for whatever I pick, starting with the two High items.

---

## 2026-11-15: 0.4.2 prepared

**What changed.** I merged everything that was waiting into `edge` and set it to 0.4.2:
- #22: each SD card recording goes to one visit only.
- #21: visits from the SD card (`visit_source: sd_poll`). I merged `edge` into it, fixed the
  version and changelog conflicts, and bumped it to 0.4.2-dev.3.
- #23: Python 3.15, replacing Dependabot's #18, which was built on old history and conflicted.
  The requirements install and the tests pass on 3.15, and the image builds on both
  architectures. Dependabot then closed #18 itself.
- #24: version 0.4.2, with the changelog and RELEASES.md notes.

**Status.** #25 is merged into `main` with a merge commit, so `main` has the same files as `edge`, and 0.4.2 is
in the add-on store. The Release workflow drafted `v0.4.2` with no hold note.

**Next.**
- Review the draft under Releases and press Publish. That creates the tag, and today is still free.
- Fix the v0.3.5 release notes, which show a raw `sed` command instead of the changelog.

---

## 2026-11-14: SD backfill could give one recording to two visits (PR #22)

**What I checked.** I was worried the SD card path was double counting. It wasn't, in the cases I saw: every
clip on the station is unique, and those visits came from the cloud.

**What I found anyway.** `sdfetch._run` gave a matched SD recording to every visit that fell inside it. Two visits
inside one long recording would both get the same file.

**What I changed** (PR #22, `dev/sd-one-clip-per-visit`, edge 0.4.2-dev.2):
- `assign_segments()` gives each recording to the visit that started closest to it. The others keep their cloud
  clip, and the log says how many were left out.
- `pytest tests`: 66 passed.

**Status.** Merged into `edge` on 2026-11-15.

**Next.** #21 (sd_poll) now needs a rebase and the next dev number, because this took 0.4.2-dev.2.
`_sd_known` in #21 already skips recordings that a cloud visit covers, so cloud plus SD poll doesn't double up.

---

## 2026-11-14: Daily release check fixed for lightweight tags

**What I found.** My Zeus review spotted that PR #20's one-a-day check read tag creation dates. When I
press Publish, GitHub makes a lightweight tag, and git dates that by its commit, which can be days older
than the release. The check could miss a second release on the same day, or hold one that was fine.

**What I changed** (PR #20, `dev/draft-releases`):
- A release's day now comes from its publish time in GitHub's release list, or an annotated tag's
  tagger date, counted in `RELEASE_TZ`. The logic is in `.github/scripts/release_day.py`, with tests in
  `tests/test_release_day.py`, including the lightweight-tag case.
- The check also runs when I publish a release, not only on a tag push.
- `pytest tests`: 61 passed.

**Status.** PR #20 merged into `edge`. `RELEASE_TZ` is set to America/Toronto, and the ruleset now protects `main` and `edge`.

**Next.**
- The draft workflow starts working with the next release into `main`. 0.4.1 still needs its tag, on another day.

---

## 2026-11-14: Local checkout on my PC checked

**What I found**
- My local clone is on `main`, level with `origin/main` (0.4.1). Tracked files look untouched since my pull.
- No local `edge` branch yet; `origin/edge` is one PR ahead of `main` (#19).
- Two old desktop worktrees under `.claude/worktrees/` and their local branches are already merged.

**Status:** Nothing lost. Cleanup is optional.

**Next**
- Make a local `edge` that tracks `origin/edge` and work from it.

---

## 2026-11-14: Local-only work paused until the LAN probe runs at home

**Where it stands.** I'm sticking with the camera's stock firmware; the modified-firmware route is dropped.
The probe script (`cam_probe.sh`, kept in my project files, not this repo) scans the camera asleep and
awake, records its broadcasts, and walks me through trying the app with the internet blocked. It prints a
summary with the camera's IP and MAC removed. PR #21 (`visit_source: sd_poll`) is green and open for my review.

**Status.** Paused until I set up the probe on my Docker host.

**Next.**
- Run `sudo ./cam_probe.sh <camera-ip>` on the Docker host and paste the summary in the thread.
- If my phone allows it, capture the app's traffic with PCAPdroid while the internet is blocked.
- Review and merge #21 into `edge`, then try `sd_poll` and watch the battery.

---

## 2026-11-14: Visits from the SD card (sd_poll), and local-only leads

**What I changed** (branch `dev/sd-poll-visits`, PR #21 into `edge`, edge build 0.4.2-dev.2):
- New `visit_source: cloud | sd_poll` and `sd_poll_minutes` (15-1440, default 60). With `sd_poll` the bridge
  reads the camera's SD card on that interval and each new recording is a visit, with its clip and a
  snapshot frame from the card, no species. Clips always come from the card in this mode.
- Recordings under 90 s old wait for the next read; windows overlap by 15 min; a failed read is retried
  next time; a restart doesn't wake the camera early. Cloud-listed visits aren't counted twice.
- `pytest tests`: 64 passed. `e2e_fake_cloud.py`: OK.

**What I found (reverse engineering).** Stock cameras show no open ports and no LAN signalling in what
others have published. The only local method reported is modified vendor firmware (encrypted `.fw`
update zip opened with bkcrack, SD-card bootstrap, then root SSH, local RTSP and a local events API).
It's unpublished and has no licence, so I'd have to redo the steps myself. UART pads (LOG_TX/LOG_RX) are
reported on the board.

**Status.** PR #21 waiting on CI and my review. Reverse engineering waiting on LAN probes from me.

**Next.**
- Review #21; try `sd_poll` on the edge add-on and watch battery for a few days.
- Run the LAN probes (in the findings doc), or open a Remote Control session at home.
- Capture one firmware update download to get the `.fw` file.

---

## 2026-11-14: Can the bridge run local only?

**What I found.** Not yet. `clip_source: sd_only` already pulls the video off the SD card peer to peer on
my LAN, but the bridge still needs Vicohome's servers for login, the event list (how it learns a visit
happened, plus species), the snapshot, the card check, and the WebRTC ticket and signalling that wake the
camera and set up each SD session. The `api-local.safemo.com` / `127.0.0.1:15000` names in `sdfetch.py`
are the phone app's own proxy, not a service on the camera.

**Plan.**
1. I run LAN probes on the camera (full port scan asleep and awake, mDNS/SSDP, ARP while asleep, a router
   capture across one visit) to see if it has any local service or a clear wake signal.
2. SD polling as a visit source: `visit_source: cloud | sd_poll`, `sd_poll_minutes` 15-1440 (default 60).
   New SD segments become visits, snapshot is a frame from the clip, species left blank. Each poll wakes
   the camera and signs the app out of live view for ~30 s, so battery sets the floor, not the code.
3. Local wake watcher, if the probes show one: poll the card only after the camera is seen waking.
4. Species from un-subscribird instead of the cloud.
5. Local stand-in for the signalling servers, only if the camera doesn't pin TLS certificates.

**Status.** Findings written up; nothing in code yet.

**Next.**
- Run the probes and share redacted output, or open a Remote Control session on my home machine.
- Decide whether to start step 2 now.

---

## 2026-11-14: The "missing" 09:04 clip wasn't missing

**What I found.** In my log, the 09:04 visit got "Removed 1 old clip(s)" and no "Saved clip" after it,
and 09:09:21 saved a clip with no new event before it. No clip was lost. The trace ids carry the visit
time, and they line up one-to-one: the 09:04 visit's clip is the one saved at 09:06:15, the 09:05 visit's
is 09:07:17, the 09:07 visit's is 09:09:21 (it took one more poll to stop growing), and 09:09's is 09:11:25.
A fresh clip is only saved once two fetches a poll apart agree, so its "Saved clip" line lands under the
next visit's lines. "Removed 1 old clip(s)" is the clip limit dropping the oldest file; it never touches
a clip that is still being made.

**What I changed** (branch `dev/clip-log-visit`, PR into `edge`, edge build 0.4.2-dev.1):
- "Saved clip" now ends with "for the visit at HH:MM:SS".
- "Removed N old clip(s)" now says how many clips it keeps.
- A test that retention running between a visit's event and its clip leaves that clip alone, and one for
  the new log line. `pytest tests`: 55 passed. `e2e_fake_cloud.py`: OK.

**Status.** Merged into `edge` (#19). CI was green.

**Next.**
- Check the edge add-on's log reads clearly on the next few visits.

---

## 2026-11-14: Draft-only releases and a once-a-day tag limit

**What I found.** `main` and `edge` both exist and sit on the same commit (0.4.1). The README already
explains installing the edge add-on with `#edge`. CI builds amd64 and aarch64, runs the unit and
end-to-end tests, and fails any PR into `edge` that changes the add-on without a new version.
Dependabot targets `edge`. Releases were drafted and published by hand, and nothing stopped two in a day.

**What I changed** (branch `dev/draft-releases`, PR into `edge`):
- New `.github/workflows/release.yml`. A version change landing on `main` drafts a GitHub Release with
  that version's changelog notes. Nothing publishes on its own; I press Publish, which creates the tag.
- One tagged release a day, counted in the time zone set by the `RELEASE_TZ` repository variable
  (UTC when unset; I want America/Toronto). If a `v*` tag already exists that day, the draft says when it can go
  out, and a second tag pushed by hand the same day turns the Release run red.
- Release steps written out in `RELEASES.md`, and its note about which versions are tagged corrected.
- `pytest tests`: 53 passed.

**Status.** In review as PR #20 into `edge`.

**Next.**
- Set the `RELEASE_TZ` repository variable to `America/Toronto`.
- Tag 0.4.1 on another day: v0.3.6 and v0.4.0 were both tagged today.
