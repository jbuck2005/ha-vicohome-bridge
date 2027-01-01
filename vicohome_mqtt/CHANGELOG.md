# Changelog

## Unreleased
- When a visit has both a cloud clip and one from the camera's SD card, the longer one is kept. Until now the card's
  clip always replaced the cloud's, even when it was shorter: some cameras end the card's recording sooner. When both
  are about equally long the cloud's stays. Each card clip is also fetched only once.
- A visit is much less likely to get the SD card recording made just before it. The card can stamp a recording several
  seconds after the visit's time, and then the previous recording could be taken instead. Stamps up to 8 seconds late
  are now allowed for; with later ones it can still happen. This is tested with made-up visits, not yet on a real
  camera. A visit whose own recording isn't found on the card keeps its cloud clip.
- "Re-fetch clips" now also looks at clips that came from the SD card, and replaces one when the cloud's is longer.
- Visits that reach the cloud late are found up to 24 hours after they happened, for example when a camera was offline
  and uploads them afterwards. Until now a visit listed more than 30 minutes late was missed. Every 15 minutes, and at
  the start, one poll asks the cloud for the whole last day; the others still ask for the last half hour. This never
  wakes a camera. The first poll after this update can bring in visits that were missed during the last day.
- A visit found more than 30 minutes after it happened fires the visit event, with its real time, but no longer turns
  the motion sensor on. This includes visits picked up after an outage.
- The snapshot stays the newest visit's: an older visit that arrives later no longer replaces it.
- `sensor.<cam>_visits_today` has a new attribute `late`: visits that turned up too late to be among the last 10 in
  `recent`, for as long as another program needs to pick them up (ten minutes with a clip, an hour without).
- Home Assistant downloads the add-on ready-made from GitHub's container registry instead of building it on your
  machine. Settings and saved clips stay as they are, and the security rating is the same.
- The add-on image now carries the licences of the software in it, such as ffmpeg, and says where to get the source
  code. The bridge itself works as before.
- Docs and example dashboard: removed the last mentions of the Last bird sensor's old `video_url` attribute. The
  docs now list `has_video` and `clip_url`. The bridge itself works as before.

## 0.5.0
Everything since 0.4.4. That includes 0.4.5, which the add-on store offered but which never had a GitHub release of
its own. Its full list is under 0.4.5 in this changelog.

**Check before updating**
- The Last bird sensor no longer has the attributes `image_url`, `keyshot_url` and `video_url`. If a template or
  automation reads `video_url`, use `has_video` or `clip_url` instead. If you copied the example dashboard, its
  "clip still processing" note needs the updated line too.
- Going back to 0.4.4 or older: type your passwords into the settings again, or restore a backup made before the
  update. The older version can't read the saved ones.

**New since 0.4.5**
- Optional settings `latitude` and `longitude`: with them, the night pause goes by sunset and sunrise at the
  camera's location instead of the time zone's main city. Whole degrees are close enough. The location is used only
  inside the add-on and is never logged, published or sent anywhere. Left empty, nothing changes. A location that
  can't fit the time zone, such as one with a missing minus sign, is ignored and the log says so.
- `clip_source: sd_only` with a camera that has no SD card: its missing and short clips of the last two days are now
  made again from the cloud every hour, as with `cloud_first`. Before, a clip that was still short after 30 minutes
  stayed short. Cameras with a card work as before, and nothing extra wakes a camera.

**Hardening since 0.4.5**
- The `last` message of a camera, and so the attributes of its Last bird sensor, no longer carries the cloud's own
  links to the picture and the video. Those links open without a login until they expire, and the broker and Home
  Assistant's history kept them. The new `has_video` attribute says whether the cloud has a video. `clip_url`, the
  saved clip, is unchanged.
- Telemetry no longer carries the Wi-Fi network's name, the location name or the Wi-Fi channel. No entity used them.
- When the bridge fetches a playlist or a picture from the cloud, it follows at most three redirects, and only to
  `https` addresses.
- ffmpeg and ffprobe run under a narrower AppArmor profile of their own, without the add-on's data folder (the login
  token and saved passwords) or the media folder, and without the Supervisor token in their environment. If clips or
  SD snapshots stop appearing after this update, look for an `apparmor="DENIED"` line in the host log.
- A camera whose serial has anything other than letters, digits, `_` or `-` is left out, since the serial names its
  MQTT topics. A visit whose id can't name a file is still shown, without a clip.

**Also new since 0.4.4 (already in 0.4.5)**
- More than one account at once, with the new `extra_accounts` option.
- Passwords that have logged in are kept by the bridge and no longer stay readable in the add-on's settings. They
  are hidden, not encrypted.
- Nights off: the camera isn't woken for its SD card from 30 minutes after sunset to 30 minutes before sunrise. Turn
  off `sd_night_pause` to use the card around the clock as before.
- Fixed: after one kind of expired login, no visits came in, even after a restart. The bridge now logs in again by
  itself.
- `clips_to_keep` and `clips_max` now count for each camera on its own. With several cameras, allow disk space for
  each.
- Fixed: visits whose video link came late stayed without a clip, a camera on no account showed as online, the model
  was missing after a restart, and new cameras with a Chinese factory name got pinyin entity ids.
- Clips and snapshots from the cloud are only fetched over https, `media_folder` is kept to a single folder name,
  and an SD card recording over 256 MB is refused.
- New tested camera: the isYoung G19, on a Vicohome account with firmware 1.19.900. SD card clips aren't tested on
  this model.

**Proven or not**
- Seen working on a test system: two Vicohome accounts at once, passwords moved out of the settings, logging in
  again after an expiry, a camera moved between accounts, and the night pause with the time zone's estimate (it
  started after sunset and ended in the morning, over one night). How well the estimate fits other homes, and how much battery the
  pause saves, isn't measured.
- New, and seen working on a test system for hours and not days: the narrower ffmpeg profile. New cloud clips and SD
  card clips were saved under it. Saving snapshot files (`save_images`) under it is covered by automated tests only.
- Only covered by automated tests: `latitude` and `longitude`, cloud repairs for a camera without a card in
  `sd_only`, the redirect limit, the serial and visit id checks, late video links, the separate clip limits once
  they are full, one account failing while another works, changing a password, a refused password and
  `mqtt_password`. Restoring a backup hasn't been tried.
- Not tried on real cameras: SD card clips through an extra account, and Birdnee next to Vicohome. The Birdnee login
  still hasn't been tested by the maintainer.
- Not fixed: SD card downloads can still stall or fail. The cloud clip is used instead when there is one.

## 0.4.5
**New**
- More than one account at once. List extra accounts under the new `extra_accounts` option, each with its own
  email, password, provider and region. Your current login stays where it is, and with one account nothing
  changes.
  - A camera moved from one listed account to another keeps its entities, history and clips.
  - If one account fails, the others are meant to carry on, and its visits of up to the last 24 hours are picked
    up when it is back.
- Passwords no longer stay readable in the add-on's settings. Home Assistant's "Edit in YAML" view shows them as
  plain text. Once a password has logged in, the bridge now keeps it in its own data folder and the settings show
  `saved by the bridge` instead. This covers the main account, extra accounts and `mqtt_password`, with nothing
  for you to do. To change a password, type the new one over it and restart the add-on.
  - Type a password again after changing an account's email or provider (for MQTT, the broker or user), after a
    reinstall, or after going back to 0.4.4 or older without restoring a backup.
  - The passwords are hidden, not encrypted. Anyone who can read the add-on's files or an unencrypted backup can
    still read them.
- Nights off for the camera. The bridge no longer wakes it for its SD card from 30 minutes after sunset to 30
  minutes before sunrise. The times are estimated for the main city of Home Assistant's time zone, so there is
  nothing to set up, but far from that city they can be off by an hour or more. If the time zone names no city,
  such as UTC, there is no pause. Clips still missing are fetched in the morning, and visits from the cloud keep
  arriving all night. With `visit_source: sd_poll`, night visits show up in the morning. To use the card around
  the clock as before, turn off the new option `sd_night_pause`.

**Fixed**
- Expired login: the bridge took the cloud's "login expired" answer for an outage and kept retrying with the old
  login, so no visits came in, even after a restart. It now logs in again by itself.
- Clip limit: it was shared by all cameras, so one camera's visits could delete another's clips. `clips_to_keep`
  and `clips_max` now count for each camera on its own. With several cameras, allow disk space for each.
- Late video links: a visit first listed without a video link could stay without a clip. The link is now taken
  whenever it comes, and the log says when it was late or still missing after 20 minutes.
- A camera that is no longer on any account kept showing as online with its last battery level. After three polls
  without it, it shows as offline, with battery and Wi-Fi unknown.
- After a restart, the device showed its model as just "Camera". The model and name are now filled in as soon as
  the cloud sends them.
- A new camera that still had its Chinese factory name got entity ids in pinyin, such as
  `sensor.zhi_neng_she_xiang_ji_battery`. It now gets ids from the model the cloud reports, such as
  `sensor.vicohome_cg625_bd2_tng19_battery` for an isYoung G19. Entities Home Assistant already has keep their ids
  and history; the add-on's docs say how to change them.

**Hardening**
- Clips and snapshots from the cloud are only fetched over https.
- `media_folder` is kept to a single folder name. A name with slashes in it is changed to fit.
- An SD card recording over 256 MB is refused.
- Clip file names and saved clips are unchanged.

**Docs**
- The note on saved clips now says they can also be opened without a login from the internet, if your Home
  Assistant can be reached from there. Turn `save_clips` off if you don't want that.
- New tested camera: the isYoung G19 bird feeder (sold online as G08mini; the model is on the sticker on its
  back), on a Vicohome account. Visits, cloud clips, battery and Wi-Fi work on firmware 1.19.900. On 1.10.5 its
  visits had no clips, so update its firmware first. SD card clips aren't tested on this model.
- A Supported services list for Vicohome and Birdnee, and sections on using more than one account and on passwords.

**Proven or not**
- Seen working on a test system, over hours and not days: logging in again after an expiry, two Vicohome accounts
  at once, a camera moved between accounts, and a removed camera going offline.
- Only covered by automated tests so far: late video links, the separate clip limits once they are full, and one
  account failing while another works.
- Not run through a real night yet: the night pause, and how well its estimated sunset and sunrise fit a real
  home. The pause is meant to spare the camera's battery, but how much it saves isn't measured.
- Not tried on real cameras: SD card clips through an extra account, and Birdnee next to Vicohome. The Birdnee
  login still hasn't been tested by the maintainer.
- New on a test system: moving passwords out of the settings worked for two Vicohome accounts, and both logged in
  again after a restart. Changing a password, a refused one and `mqtt_password` are only covered by automated
  tests, and restoring a backup hasn't been tried. The hardening changes are new too.
- Not fixed: SD card downloads can still stall or fail. The cloud clip is used instead when there is one.

## 0.4.4
- New `provider` option: `vicohome` (default) or `birdnee` (0.4.4-dev.10). Birdnee feeder cameras (such as the
  CG625-BD2) sign in through Birdnee's account API and exchange that session for an A4x/Vicohome token before
  polling devices, visits and clips as usual. Contributed by cbattlegear (#62). Not yet tested on a real Birdnee
  account by the maintainer.
- Fix: `sd_chunk_kb` got nothing from the camera (0.4.4-dev.9). On the camera, a closed range comes back with
  just the bytes asked for, but the status frame still declares the whole file's length, so dev.8 took every
  answer for a camera that ignores ranges and gave up (0 of 2 in the first test). The first answer now gives the
  file size, each range counts as done once its own bytes are in (no 6 s stall wait between ranges), and the last
  range stops at the end of the file. Plain HTTP range lengths still work. Not yet proven on the camera.
- New troubleshooting option `sd_chunk_kb` (0.4.4-dev.8), off by default. With a size such as 512, the SD link
  asks for each clip in closed byte ranges of that size, one after another, instead of the whole file in one
  request. On the camera the card link's stalls hit single long transfers, usually 2 to 4 MB in, so smaller
  requests may each finish before one sets in. The file ends at the first range that comes back short or empty
  (or with an HTTP error past the end); a camera that ignores the range and sends the whole file is taken as it
  is; a range that stalls part-way is asked for again from where it stopped, as before. The log says how many
  range requests each clip took. Not yet proven on the camera.
- aiortc 1.17.1 and aioice 0.15.1, upgraded together, and the cryptography and pyOpenSSL pins are gone
  (0.4.4-dev.7). aiortc 1.17.1 fixes the DTLS 1.3 handshake that cryptography 51 broke, so the image now builds
  with cryptography 51 and pyOpenSSL 26.5. aioice 0.15 hands each nominated pair's packets to a new statistics
  hook; the SD link's patches (consent checks kept open, link counters, delayed acknowledgements, receive
  window, LAN-only candidates) still apply, and the consent checks now go through aioice's own request so its
  pair statistics stay right. DTLS 1.3 records show as `dtls13-data` in the link statistics. aiortc 1.17 also
  checks the camera's SCTP acknowledgements more strictly (one that acknowledges data never sent now ends the
  association), sends DTLS in datagrams of at most 1200 bytes, and drops data chunks more than 65535 ahead.
  In CI and local tests an 8 MB transfer through NAT worked against both the old and the new DTLS stacks.
  Not yet proven on the camera.
- cryptography and pyOpenSSL are pinned to 50.0.2 and 26.4.0 (0.4.4-dev.6). cryptography 51 came out on
  2 December with OpenSSL 4.1, which offers DTLS 1.3, and aiortc 1.16 can't finish a DTLS handshake as the
  client with it: the CI check of the SD link through NAT failed with no data-channel reply. The bridge is the
  DTLS server on the SD link, and in a local test it still connected with cryptography 51, so the add-on
  wasn't broken yet; the pin keeps a fresh image build on the versions proven on the camera. aiortc 1.17.1
  fixes this but needs aioice 0.15, which stays held back. The CI camera now uses the same pins.
- New `sensor.<cam>_sd_clips_today` (0.4.4-dev.5): daily counts of SD card runs, clips asked and pulled, and why
  runs fell short, kept for 14 days across restarts (counts only). The Home Assistant log keeps about an hour,
  too little to judge the card link over a day. Each run also logs a one-line summary. A measuring tool, not
  a fix.
- SD link: a fresh session when the camera never answers the card listing (0.4.4-dev.4). In one run the link
  came up but the camera sent no video and answered nothing; the run gave up and the visits waited an hour.
  The bridge now opens one more session at once (it doesn't use up the session kept for a blocked clip) and
  logs whether a video frame came and how long the camera had been silent. Not yet proven on the camera.
- Clip limit: clips from the last 24 hours are no longer deleted on a busy day (0.4.4-dev.4). The limit only
  grows at the midnight audit, so a day with more visits than the limit lost its morning's clips. Recent clips
  are now kept past the limit, up to `clips_max` and only with more than 2 GB free, and one full day (not two
  in a row) grows the limit. `sensor.<cam>_clip_storage` shows how many are being kept as `keeping`.
- aioice is pinned to 0.14.0, the version proven on the camera (0.4.4-dev.4). aioice 0.15 came out the same day
  and changes the internals the SD link patches; a new image build would otherwise have picked it up untested.
- SD link: delayed acknowledgements (0.4.4-dev.3). In the dev.2 logs the camera kept resending data the bridge had
  already acknowledged and stopped answering its checks about 4 MB into a session, then left: the bridge's packets
  stopped getting through to it. aiortc acknowledged every packet (about 300 a second); the bridge now
  acknowledges every second packet or after 200 ms, as the phone app's stack does, and still at once on a gap or
  duplicate. New option `sd_delayed_ack` (on) to turn it off. Not yet proven on the camera.
- SD link, without host networking (0.4.4-dev.2). On real hardware the camera stopped sending part-way through a
  clip with nothing lost and the bridge's receive window open, then left the session about 80 s in and refused new
  ones. The bridge now:
  - re-acknowledges what it has 2 s into a stall (a duplicate SACK, harmless) before asking for the clip
    again, since a retry makes the camera send the whole file from the start;
  - ends the session after 12 s of total silence from the camera instead of waiting out the clip's timeout;
  - logs how often the camera sent data again (resent chunks mean the bridge's acknowledgements weren't reaching
    it), whether it resumed after the re-acknowledgement, and how far the signalling got when no link comes up
    (auth, join, offers, answer, candidates: counts only, no ids).
- Fix: with `clip_source: sd_only`, visits whose clip the card didn't deliver got no clip at all (0.4.4-dev.1).
  One wake carries at most 6 clips and the card link often drops partway through, so on a busy day most visits
  were left with nothing. Each visit now gets its cloud clip straight away as a stand-in, and the card's full
  clip replaces it when it arrives.
- SD backfill fetches named birds first, then the newest visits, so the visits worth watching get the card's clip.
- A wake where the link never came up no longer uses up the visits' SD tries; a try only counts once the camera
  answered the card listing. A card clip is never overwritten by a later cloud job or a re-fetch.
- Tests: the link-statistics test's fake ICE receiver now answers aioice 0.14's paired-address check.

## 0.4.3
- A PEER_OUT no longer ends the SD session at all (0.4.3-dev.21). On real hardware dev.20 still ended a
  session on one that named the camera, 4 s before the link came up, and the link then came up fine; the
  listing then gave up at once, as in dev.16 to dev.19. The session now ends when the camera closes the
  data channel, ICE fails, or a request stalls. The log names a PEER_OUT's fields (never their values)
  and which of them hold the camera's serial.
- Fix: another viewer leaving no longer ends the SD session (0.4.3-dev.20). When the bridge's session joins, the
  camera signs the phone app out, and the "peer left" message for the app was taken as the camera leaving. The
  bridge then stopped waiting for video and gave up every request at once, which gave the empty card listings and
  instant failures seen in 0.4.3-dev.16 to dev.19. A PEER_OUT now ends the session only when it names the camera,
  or names no one after the link is up. The log names the message's fields.
- Clearer SD log when the card listing is empty (0.4.3-dev.19): it now says whether the camera didn't
  answer the listing or answered with nothing, and when no video frame arrived before the listing, with
  the link statistics for both. The `sd_send_audio` description no longer claims the camera needs the
  audio: with it on, the listing came back empty the same way.
- The SD link sends its silent audio stream again by default (0.4.3-dev.18): without it, the camera never
  answered the card listing. `sd_send_audio` is now on by default.
- SD link no longer sends the camera a silent audio stream (0.4.3-dev.17). It still offers two-way audio like the
  phone app but sends nothing, which cuts the bridge's packets to the camera to about a quarter. In every stall so
  far, the camera first stopped answering the bridge's checks while still sending its own, and then stopped
  acknowledging the bridge's data: what the bridge sends stops reaching it. New option `sd_send_audio` (off)
  brings the old behaviour back. The log now says when that happens. A second session no longer waits 35 s for a
  video frame from a camera that is already awake.
- One SD recording no longer costs the rest of the batch (0.4.3-dev.16). Some recordings' requests are
  never acknowledged by the camera, and that blocks the whole data channel. The bridge now closes that
  session and fetches the remaining recordings in a fresh one, trying the stuck recording last there by
  its next path (videoUrl, then one built from the name). The log names the path each GET uses.
- SD clips that stall part-way are asked for again from the byte they stopped at (0.4.3-dev.15), up to 3
  times, after 6 s without data. Through NAT a 4.5 MB clip now came off the card in full at about
  300 kB/s, so the link itself works; the stalls hit single transfers. The log says whether the camera
  answers the new request and whether it honours the range.
- New "Test SD fetch" button (0.4.3-dev.14), under each camera's Diagnostic entities: it fetches the 2
  newest visits from the card now, even if their clips exist, without waiting for `sd_fetch_hours` or a
  restart. An automation can publish a count (1-6) to `<base_topic>/clips/sd_test`.
- SD link statistics now also sort the datagrams each way by kind: STUN, DTLS records (data, handshake,
  alert), RTCP (receiver reports, NACK, PLI) and RTP. In the last NAT run the bridge kept sending about
  50 packets a second after the camera stopped, and this shows what they are.
- SD link without host networking (0.4.3-dev.13): in all three real tests through Home Assistant's NAT, the camera
  stopped sending 10-14 s after the link came up, whatever the window and however much had arrived, then went
  quiet. The bridge's only ICE candidate is the add-on network's private address, which the camera can't reach, so
  its checks to that address keep failing for about that long. The camera now reports the address it sees the
  bridge at, the bridge keeps that LAN address in `/data`, and from the next session it offers the camera that
  address instead. The log says when the link is behind NAT and whether the NAT kept the bridge's port. New option
  `sd_nat_candidate` (on) turns this off.
- `sd_rx_window_kb` now shows in the add-on's Configuration tab with its default (1024), instead of being a
  hidden optional setting (0.4.3-dev.12).
- SD link statistics split the ICE checks each way: how many checks the bridge sent and how many the camera
  answered (with the time of the last answer), and how many checks the camera sent and the bridge answered. That
  tells the bridge's packets no longer reaching the camera apart from the camera going quiet.
- Debugging the SD clip stall without host networking (0.4.3-dev.11, still without host networking). In
  0.4.3-dev.9 a clip started through Home Assistant's NAT, then stopped after about 1.3 MB, and the camera stopped
  answering ICE consent checks at about the same moment. While a clip comes off the card, the log now shows link
  statistics every 2 s and when data stops: datagrams each way and how long since the last one, STUN messages,
  socket errors, the receive buffer the kernel granted, the kernel's UDP drop counters, and SCTP progress
  (received TSN, gaps, the bridge's acknowledgements). It shows counts only, no addresses or contents. When the
  link comes up, the log names the ICE candidate types in use.
- New troubleshooting option `sd_rx_window_kb`. It sets how much the camera may send before it waits for the
  bridge's acknowledgements (aiortc's default is 1 MB). A smaller window, such as 128, sends a clip in smaller
  bursts.
- CI: after ICE through NAT, the fake camera now streams 8 MB, once on a clean link and once with bursty 2%
  loss, so a link that sets up but stalls during a transfer fails the check.
- Trying again without host networking (0.4.3-dev.9), now that SD clips work. The add-on runs on Home
  Assistant's add-on network and opens no ports, which should raise the security rating from 5 to the top.
  The SD card link reaches the camera through that network's NAT, which got through ICE and listed the card in
  0.4.3-dev.3. CI again checks ICE through NAT to a fake camera that has no route back. If a real SD clip
  fails on this build, host networking comes back.
- Confirmed on a real camera (0.4.3-dev.7): the first SD card clip pulled end to end, about 3.9 MB in about
  14 s, which replaced a short cloud clip with the full 20 s recording. The camera answers only the
  `downloadUrl` from its own card listing (`/dc/download/...`). The path the add-on used to build was never
  accepted, which is why no SD clip had arrived before. That also corrects two earlier guesses below: NAT
  (0.4.3-dev.3) and host networking were not the cause, and the ICE consent change (0.4.3-dev.5) kept the
  link open but wasn't what stopped the clip.
- Debug logs no longer mask the `4` in `mp4` path segments.
- SD card clips: the camera never took the clip request. In a debug log from a real camera, the card listing
  came back, but the camera's data channel never acknowledged the GET that followed, while it kept
  answering ICE. The listing names each file by its full card path, in a dated folder, and carries the
  camera's own `downloadUrl` and `videoUrl`. The clip request now uses that URL when it points at the
  camera, and falls back to the old `/dc/video/mp4/<file>` path otherwise. With `log_level: debug` the log
  shows the URL's form (digits and serial masked) and the request sent.
- When the camera stops acknowledging a request for 20 s, the bridge gives up on that session instead of
  waiting out the 90 s clip timeout, and skips the remaining clips in it. The progress line shows how long
  the request has gone unacknowledged.
- More SD card logging. The log says when the camera ends the session or closes the data channel, and
  a clip wait stops there instead of running to its timeout. With `log_level: debug` it also shows each
  signalling message and data frame, and the first entry of the card listing.
- Fixed: an SD card clip that took more than about 30 s to arrive was cut off. The camera appears to stop
  answering ICE consent checks while it streams a clip, and the WebRTC library closed the link after six
  unanswered checks (`Consent to send expired`, then `no data`). The link now stays open, and the log says once when
  the camera stops answering. The bridge's own timeouts still end a session that has really died.
- While a clip comes off the card, the log shows its progress every 10 s, e.g. `sdfetch: <file>: 640 of
  1957 kB after 20 s`.
- Tried and reverted: running without host networking (0.4.3-dev.3). Dropping `host_network` would raise
  the security rating from 5 to the top of the scale. On a real camera, the SD card link got through ICE
  over the add-on network's NAT and the card listing came back. But the link went silent as soon as the
  first clip download started, and ICE consent expired about 30 s later. 0.4.3-dev.4 brought host
  networking back, and the same thing happened there, so NAT wasn't the cause (see the consent fix above).
  Running without host networking can be tried again on top of that fix. See "Security rating" in the README.
- A failed SD session names the error's type when the error has no message, instead of logging
  `session failed:` with nothing after it.
- Fixed: SD polling and SD backfill stopped working after about a thousand camera wakes (about ten days with
  `sd_poll` every 15 minutes) until the add-on was restarted. Each wake added another layer around the
  network-interface lookup, until it hit Python's recursion limit.
- Privacy: clips of visits read from the SD card got names that could be guessed (`sd-<camera hash>-<time>`).
  Home Assistant serves `/local/` without a login, so anyone who had seen one link could find the others by
  trying times. New SD visits get an id keyed with a random secret kept in the add-on's `/data`. Clips saved
  under the old names keep them until the clip limit removes them.
- The API token is only sent to the Vicohome API's own hosts over HTTPS. Before, it went to any URL that
  just contained `vicohome.io` or `vicoo.tech`.
- An HTML error page from the cloud (a 502 or 503) is reported as a cloud error. Before, it counted as a
  rejected token, so the bridge logged in again during every outage.
- Downloading a clip from the SD card uses much less CPU: the received data is read once, not again every
  0.3 s.
- A full disk during an SD backfill skips that clip, rather than stopping the rest of the poll.
- The add-on ships its own AppArmor profile, which raises its Home Assistant security rating from 4 to 5.
  The container may now only run Python, ffmpeg and ffprobe, write to `/data`, `/tmp`, `/media` and
  `<config>/www`, and open IP sockets. The rest of the Home Assistant config is no longer readable from
  inside it. Host networking stays, because the SD card link reaches the camera on the LAN. If a
  feature stops working, look for `apparmor="DENIED"` lines with `profile="vicohome_mqtt"` in the host's
  kernel log (Settings > System > Logs > Host).

## 0.4.2
- The add-on now runs on Python 3.15 (was 3.12), and CI tests on 3.15 to match.
- New option **`visit_source`**: `cloud` (default) or **`sd_poll`**. With `sd_poll` the bridge learns about
  visits by reading the camera's microSD card every **`sd_poll_minutes`** (15-1440, default 60) instead of the
  cloud's event list. Each new recording becomes a visit with its clip and a snapshot frame from the card, but
  no species. Each read wakes the camera, so short intervals cost battery. The cloud is still used to log in,
  list devices and open the local link.
- SD backfill gives each recording on the card to one visit only. When two visits fell inside one long
  recording, both got the same file, so one recording showed up as two visits with the same video. The
  recording now goes to the visit that started closest to it, and the other visit keeps its cloud clip.
- Clearer clip log lines. A new visit's clip is saved a poll or two after its event line, so in the log it
  often sits under the next visit's lines and looked like it belonged to that one. `Saved clip` now names
  the visit it is for (`... for the visit at 09:04:00`), and `Removed old clip(s)` says how many clips are
  kept, which shows it is the clip limit dropping the oldest file, not the new visit's clip.

## 0.4.1
- A **Re-fetch clips** button and a **Re-fetch hours** number (default 2, up to 24) as Home Assistant
  entities. Pressing the button, or publishing a number of hours to `<base_topic>/clips/refetch`,
  re-lists the visits of that many hours, compares each saved clip with the cloud's current video and
  makes the file again, under the same name, where the cloud now has more. Only clips still on disk are
  touched, so the clip limit holds. The counts (checked, re-made, unchanged, gone from the cloud) are
  logged and published as `last_refetch` on the Clip storage entity. This is the on-demand companion to
  the hourly repair added in 0.3.6.
- An **edge channel**: changes now merge into the `edge` branch first and reach `main` as a release.
  Home Assistant can install the edge add-on alongside the released one from
  `https://github.com/jbuck2005/ha-vicohome-bridge#edge`; it carries a `-dev.N` version and offers an
  update after each merge. See the README.
- New clip source **`sd_only`**: take every visit's clip from the camera's microSD card rather than the cloud
  (the cloud is still used for the bird events and snapshots). `clip_source` is now `cloud_first` (default),
  `sd_only`, or `cloud_only`.
- New option **`sd_fetch_hours`** (1-24, default 1): how often the camera may be woken to pull clips from its
  card, for both `cloud_first` and `sd_only`. A low value wakes a battery camera often and can shorten its run
  time; a higher value is gentler but makes SD-sourced clips appear later. `cloud_only` never wakes the camera.

## 0.4.0
- Clips the cloud only has part of are backfilled from the camera's microSD card. When a visit's
  cloud video is incomplete (the cloud reports `receivedAllSlice` false) and the camera has a card,
  the bridge pulls the full recording straight off the card over a WebRTC data-channel tunnel on the
  local network, the same path the Vicohome app uses, and replaces the short clip. This recovers
  clips the camera uploaded short because of a poor link. New option `clip_source`: `cloud_first`
  (default) does this backfill; `cloud_only` never touches the card.
- A card fetch wakes the battery camera and briefly signs the phone app out of the account (a camera
  serves one live session at a time), so it only runs for genuinely incomplete clips, at most a few
  per hourly repair, and at most twice per visit.
- The add-on now uses a glibc base image so the WebRTC libraries install from prebuilt wheels instead
  of compiling on the Home Assistant host, and runs on the host network (needed for the peer-to-peer
  link to the camera).
- WebRTC signalling follows the MIT project averagenative/vicolocal; its compact-SDP codec is vendored.

## 0.3.6
- Clips cut short are made again. Once an hour (first 2 minutes after a start) the bridge lists
  the last two days of visits again, compares each kept clip's length with the cloud's video
  length, and makes the MP4 again from a fresh link when the cloud has more, under the same name.
  This repairs clips saved by 0.3.4 and earlier, and clips whose video the cloud finished after
  the 0.3.5 rechecks. A kept visit with no file (after `clips_to_keep` was raised, say) gets one
  too. A clip the cloud never offers more for is tried 3 times, then left alone. The clip's
  length is kept in the state file as `clip_seconds`.
- Clips made for a visit older than 45 minutes are not rechecked afterwards.

## 0.3.5
- Clips are no longer cut short. Since 12 November 2026 the Vicohome cloud lists a visit, with a
  playlist that looks finished, when only the first 2 seconds are uploaded, and adds the rest
  later. The bridge now waits until a new visit's playlist is the same on two polls in a row (and
  as long as the cloud's video length, for at most 5 minutes), so `clip_url` arrives about one poll
  later than before. It then checks the playlist again 2, 5, 15 and 30 minutes after saving and
  makes the MP4 again under the same name if it grew.
- A visit's `period` (video length) in the `last` topic and the state file follows the cloud's
  newer value instead of keeping the one from when the visit was first listed. The `event` topic
  still carries the first value.
## 0.3.4
- Logo: a wifi symbol replaces the dot on the "i" of "-bridge", as on the "i" of un-subscribird's "bird".

## 0.3.3
- The bridge now reports the right version in MQTT discovery and its status (it said 0.3.1 in 0.3.2).
- Option names and descriptions in the add-on's Configuration tab.
- Every option is documented in DOCS.md.
- Icon and logo in the un-subscribird sibling brand (see BRANDING.md).
- Python 3.13 base image; paho-mqtt 2.2.0, requests 2.34.2, tzdata 2026.6.

## 0.3.2
- Removed `init`, `startup` and `boot` from the add-on config. They were set to the
  Supervisor defaults, so the add-on behaves the same.

## 0.3.1
- A poll no longer fails when the Vicohome cloud has just closed the connection: the request is
  sent once more on a new connection. The cloud closes idle connections after less than a minute,
  about as often as the bridge polls, so Cloud status used to show "error" for a minute many times
  a day. Timeouts are still not retried.

## 0.3.0
- Self-sizing clip limit with a daily audit (grow after 2 filled days in a row, shrink after 7
  light days); default minimum 60, maximum 600. New sensors: Clip storage (MB) and Clip limit.
- Clip pruning keeps the newest N across all cameras; history holds up to 1000 visits.
- The state file is only rewritten when something changed (fewer SD-card writes).

## 0.2.0
- Clips: each visit's HLS clip is remuxed to an MP4 in /config/www/vicohome and linked as
  `clip_url` (plays in any browser or app; the raw .m3u8 didn't play in VLC). Newest 30 kept.
- Dashboard: "play clip" uses the MP4; the recent-visits table has a ▶ link per visit.

## 0.1.0
- First release: Python rewrite talking to the Vicohome API directly (no vico-cli/bash),
  new-events-only publishing, image entity, visit event entity, today summary, saved snapshots.
