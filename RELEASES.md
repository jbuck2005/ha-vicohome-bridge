# Release log

A narrative history of the Vicohome MQTT Bridge add-on. Each release is the code tagged `v<version>` on
`main`; the short, bullet form of every change is in [`vicohome_mqtt/CHANGELOG.md`](vicohome_mqtt/CHANGELOG.md),
and this file is the readable story behind each version.

How versions move (since 0.4.1):

- Changes merge into the `edge` branch first. Home Assistant can install the **edge add-on** alongside the
  released one from `https://github.com/jbuck2005/ha-vicohome-bridge#edge`; it carries a `-dev.N` version and
  offers an update after each merge, so new work can be tried before it is released.
- A release promotes `edge` into `main`: the version loses its `-dev.N` suffix and the changelog's pending notes
  are renamed to the version. The add-on store (and HA's update button) then offers the new release.
- Every new version on `edge` or `main` is also published as a ready-made image,
  `ghcr.io/jbuck2005/vicohome-mqtt-bridge:<version>`, once all checks pass (`.github/workflows/publish.yml`). It holds
  the code in this repository and public packages, never an account or a setting. An image is not a release.
- Merging the release into `main` drafts a GitHub Release for `v<version>` with that version's changelog notes
  (`.github/workflows/release.yml`). Nothing is published automatically: the maintainer reviews the draft and
  presses **Publish**, which creates the tag.
- At most one release a day, counted in the time zone of the `RELEASE_TZ` repository variable (UTC when unset).
  A release's day is when it was published (or an annotated tag's tagger date), not the tag's git date. If a
  release was already made that day, the draft says when it may be published, and a second release or hand-pushed
  tag on the same day fails the Release workflow.

Releasing, step by step:

1. Open a PR from `edge` into `main` that sets the plain version (`0.4.2`) in `vicohome_mqtt/config.yaml` and
   `VERSION` in `bridge.py`, renames `## Unreleased` in the changelog to it, and adds a section here.
2. Merge it. The Release workflow drafts `v0.4.2`.
3. Check the draft under Releases and publish it (on another day if it says to hold).
4. On `edge`, the next change starts the following edge build (`0.4.3-dev.1`).

---

## 0.5.0 — 2026-12-27

This release covers everything since 0.4.4. One bridge can now look after cameras on **more than one account**, your
passwords stay out of the add-on's settings, the camera rests at night, and less private data leaves the add-on.
Version 0.4.5 was offered by the add-on store but never had a GitHub release of its own, so its changes are summed up
here. The full story of each is in the 0.4.5 section below.

**Check your templates before updating.** The Last bird sensor no longer has the attributes `image_url`,
`keyshot_url` and `video_url`. If a template or automation reads `video_url`, use `has_video` (does the cloud have a
video?) or `clip_url` (the saved clip) instead. If you copied the example dashboard, its "clip still processing" note
needs the updated line from `dashboard/bird_cam.yaml`. The visits, clips and entities themselves stay as they were.

**New since 0.4.5**

- **A night pause that fits your location.** The pause for the SD card goes by sunset and sunrise, estimated for the
  main city of Home Assistant's time zone. Far from that city the times can be off by an hour or more. With the new
  optional settings `latitude` and `longitude`, they fit the camera. Whole degrees are close enough, so there is no
  need to give the exact spot. The location is used only inside the add-on and is never logged, published or sent
  anywhere. One that can't fit the time zone, such as one with a missing minus sign, is ignored, and the log says so.
- **Better clips for cameras without an SD card.** With `clip_source: sd_only`, such a camera's short or missing clips
  could stay that way. They are now looked for again in the cloud every hour, for two days.

**Less private data in MQTT.** The cloud's links to a visit's picture and video open without a login until they
expire. The bridge used to publish them, so the broker and Home Assistant's history kept them. They now stay inside
the add-on. The Wi-Fi network's name, the location name and the Wi-Fi channel are no longer published either; no
entity used them.

**More hardening.** ffmpeg, which reads the video from the cloud and the camera, now runs under a narrower AppArmor
profile of its own. It can't read the login token and saved passwords, and it no longer gets the Supervisor token.
When the bridge fetches a playlist or a picture from the cloud, it follows at most three redirects, and only to
`https` addresses. A
camera with unexpected characters in its serial is left out, since the serial names its MQTT topics, and a visit whose
id can't name a file is shown without a clip.

**Also new since 0.4.4, from 0.4.5**

- **More than one account.** The new `extra_accounts` list takes the other accounts, each with its own email,
  password, provider and region. With one account nothing changes.
- **Passwords out of the settings.** Once a password has logged in, the settings show `saved by the bridge` instead.
  There is nothing to do. The passwords are hidden, not encrypted: anyone who can read the add-on's files or an
  unencrypted backup can still read them.
- **Nights off for the camera.** The bridge doesn't wake it for its SD card from 30 minutes after sunset to 30 minutes
  before sunrise. Visits and clips from the cloud keep arriving. If your camera watches night animals, turn off
  `sd_night_pause`.
- **Logging in again by itself.** After one kind of expired login, no visits came in, even after a restart. The bridge
  now logs in again and picks up the visits it missed, up to 24 hours back.
- **Each camera has its own clip limit.** `clips_to_keep` and `clips_max` count for each camera, so allow disk space
  for each one.
- **A second tested camera: the isYoung G19**, on a Vicohome account with firmware 1.19.900. SD card clips aren't
  tested on this model.
- Fixes for late video links, cameras that are on no account any more, the model name after a restart, and pinyin
  entity ids of new cameras.

**What's proven and what isn't**

- **Seen working on a test system:** two Vicohome accounts side by side, their passwords moved out of the settings,
  logging in again after an expiry, a camera moved to another account, and the night pause with the time zone's
  estimate, which started after sunset and ended in the morning, over one night. How well the estimate fits other homes, and how much
  battery the pause saves, isn't measured.
- **New, and seen working on a test system for hours and not days:** the narrower ffmpeg profile. New cloud clips and
  SD card clips were saved under it. Saving snapshot files (`save_images`) under it is covered by automated tests only. If clips or SD snapshots stop appearing after this update, look for an
  `apparmor="DENIED"` line in the host log (Settings > System > Logs, then Host).
- **Only covered by automated tests:** the location settings, the cloud repairs for a camera without a card, the
  redirect limit, the serial and visit id checks, late video links, the separate clip limits once a camera reaches its
  limit, one account failing while another works, changing a password, a refused one and `mqtt_password`. Restoring a
  backup hasn't been tried.
- **Not tried on real cameras:** SD card clips through an extra account, and a Birdnee account next to a Vicohome one.
  The Birdnee login still hasn't been tested by the maintainer.
- **Not fixed: SD card clips.** SD card downloads can still stall or fail. The cloud clip is used instead when there
  is one.

**Good to know**

- **Going back to 0.4.4 or older:** type your passwords into the settings again, or restore a backup made before the
  update. The older version can't read the saved ones.
- Home Assistant serves saved clips without a login. If yours can be reached from the internet, so can the clips. Turn
  `save_clips` off if you don't want that.

---

## 0.4.5 — 2026-12-24

This release lets one bridge look after cameras on **more than one account**, keeps your passwords out of the
add-on's settings, lets the camera rest at night, and fixes a login problem that could stop all visits until the
add-on was updated.

**More than one account.** If your feeders are on separate accounts, one add-on can now poll them all. Your
current login stays as it is, and a new `extra_accounts` list takes the others, each with its own email, password,
provider and region. Entities, history and clips belong to the camera, so a feeder moved from one listed account
to another carries on where it left off. An account's visits from the last 24 hours (`bootstrap_hours`) are loaded
without setting off automations when you first add it. If one account has an outage or a refused login, the others
are meant to carry on. The setup is in the add-on's documentation under More than one account.

**Passwords out of the settings.** Home Assistant's "Edit in YAML" view shows an add-on's passwords as plain text.
Once a password has logged in, the bridge now keeps it in its own data folder and the settings show
`saved by the bridge` instead, for the main account, the extra accounts and `mqtt_password`. There is nothing to
do: type a password as before, and type a new one over it to change it. A password that is refused stays in the
settings so you can correct it. This hides the passwords, it doesn't encrypt them: anyone who can read the
add-on's files or an unencrypted backup can still read them.

**Nights off for the camera.** The bridge no longer wakes the camera for its SD card from 30 minutes after sunset
to 30 minutes before sunrise, so the pause follows the seasons. The times are estimated for the main city of Home
Assistant's time zone, so there is nothing to set up, but far from that city they can be off by an hour or more.
If the time zone names no city, such as UTC, there is no pause. Visits, snapshots and clips from the cloud keep
arriving all night, and SD card clips still missing are fetched in the morning. With `visit_source: sd_poll`,
night visits show up in the morning. If your camera watches night animals, turn off `sd_night_pause`.

**Logging in again by itself.** When the cloud expired the bridge's login with one particular code, the bridge
took it for an outage and kept retrying with the old login. No visits came in, and a restart didn't help. It now
logs in again and picks up the visits it missed, up to 24 hours back.

**Each camera has its own clip limit.** The limit used to be shared, so a second feeder's visits could delete the
first one's oldest clips, even when those visits had no clip themselves. `clips_to_keep` and `clips_max` now count
for each camera, so allow disk space for each one.

**Hardening.** Clips and snapshots from the cloud are only fetched over https, `media_folder` is kept to a single
folder name, and an SD card recording over 256 MB is refused. Clip names and saved clips are unchanged.

**A second tested camera: the isYoung G19.** Check the sticker on the back for the model. It is also sold online
as G08mini, but not every G08mini is necessarily a G19. It works on a Vicohome account with firmware 1.19.900: it
was found automatically, and visits, cloud clips, battery and Wi-Fi come through. With firmware 1.10.5, visits
came through without clips, so update to 1.19.900 or later before adding it. Other things changed during that test
too, so the firmware may not be the only reason. SD card clips aren't tested on this model.

**Smaller fixes**

- A visit first listed without a video link gets its clip when the link comes later.
- A camera that is no longer on any account shows as offline instead of online with an old battery level.
- The device shows its real model after a restart, not just "Camera".
- A new camera with a Chinese factory name gets readable entity ids from the model the cloud reports, such as
  `sensor.vicohome_cg625_bd2_tng19_battery` for an isYoung G19, instead of pinyin ones. Existing entities keep
  their ids and history; the docs say how to change them.
- The docs list the supported services, Vicohome and Birdnee.

**What's proven and what isn't**

- **Seen working on a test system, for hours and not days:** logging in again after an expiry and recovering a
  missed visit, two Vicohome accounts side by side, a camera moved to another account (it kept its entities and
  history, and its new visits saved clips), and a camera on no account going offline.
- **Only covered by automated tests:** the late video link fix, the separate clip limits once a camera reaches its
  limit, and one account failing while another works.
- **New on a test system:** the bridge moved the passwords of two Vicohome accounts out of the settings, and both
  logged in again after a restart. Changing a password, a refused one and `mqtt_password` are only covered by
  automated tests, and restoring a backup hasn't been tried. The hardening changes are new too.
- **Not run through a real night yet:** the night pause, and how well its estimated sunset and sunrise fit a real
  home. The pause is meant to spare the camera's battery, but how much it saves isn't measured.
- **Not tried on real cameras:** SD card clips through an extra account, and a Birdnee account next to a Vicohome
  one. The Birdnee login still hasn't been tested by the maintainer.
- **Not fixed: SD card clips.** SD card downloads can still stall or fail. The cloud clip is used instead when there
  is one.

**Good to know**

- **Going back to 0.4.4 or older:** type your passwords into the settings again, or restore a backup made before
  the update. The older version can't read the saved ones. You also need to type a password again after changing an
  account's email or provider (for MQTT, the broker or user), and after a reinstall.
- Home Assistant serves saved clips without a login. If yours can be reached from the internet, so can the clips.
  Turn `save_clips` off if you don't want that.
- While any account is failing, `sensor.<cam>_cloud_status` shows an error for every camera. Its `accounts`
  attribute says which account it is, by number and never by email.

---

## 0.4.4 — 2026-12-07

This release brings the bridge's first outside contribution: **Birdnee accounts**. It also makes sure every visit
gets a clip when the SD card link falls short, and it moves the WebRTC stack forward.

**🎉 Birdnee accounts, from the first outside contributor.** A new `provider` option signs in with a Birdnee
account instead of a Vicohome one, for Birdnee feeder cameras such as the CG625-BD2. The bridge exchanges the
Birdnee session for the usual camera-cloud token, and from there everything works as before: the same entities,
visits and clips. Thank you to [@cbattlegear](https://github.com/cbattlegear), who sent it as
[#62](https://github.com/jbuck2005/ha-vicohome-bridge/pull/62), the first pull request to this project from
outside. It's opt-in: `vicohome` stays the default, and nothing changes unless you pick `birdnee`.

**Every visit gets a clip.** With `clip_source: sd_only`, a visit whose card clip didn't arrive used to get no clip
at all. Each visit now gets its cloud clip straight away as a stand-in, and the card's full clip replaces it when
it comes. Named birds are fetched from the card first, and clips from the last 24 hours are no longer deleted on a
busy day.

**SD card link work.** A run of changes aimed at the card link stalling part-way through a busy run: delayed
acknowledgements like the phone app's (`sd_delayed_ack`), a fresh session when the camera never answers the card
listing, and a new option to ask for each clip in smaller byte ranges (`sd_chunk_kb`, off by default). A new
diagnostic sensor, `sensor.<cam>_sd_clips_today`, counts card runs and clips pulled per day and why runs fell
short, kept for 14 days.

**Newer WebRTC libraries.** aiortc 1.17.1 and aioice 0.15.1, upgraded together. This fixes the encrypted
handshake that broke when cryptography 51 came out on 2 December.

**What's proven and what isn't**

- **Proven on a real camera:** the Vicohome login, all entities, and SD clips pulled through the card link on this
  build (a 2 of 2 test fetch).
- **Not yet tested by the maintainer: the Birdnee login.** It has only been checked by its author and by the
  tests. If you try it, please report how it went in an issue.
- **Not fixed: SD card clips on busy runs.** Card runs with one or two clips come through cleanly, but busy
  afternoon runs with three to six clips still stall. In testing, a busy day got fewer than half the clips asked
  for from the card, and lighter days got most or all of them. Every visit still got its cloud clip as a stand-in,
  so no visit went without one. `sd_chunk_kb` is there to experiment with, but it isn't proven to help yet.

---

## 0.4.3 — 2026-11-21

This release gets SD card clips working without host networking, which gives the add-on Home Assistant's top
security rating, and fixes the problems found in a review of the code.

**No host networking, and SD clips that arrive.** The add-on now runs on Home Assistant's add-on network, opens no
ports and ships its own AppArmor profile. Pulling clips off the camera's card took a long chase on a real camera.
The camera only answers the download address it gives in its own card listing, not a path the bridge builds. And
when the bridge's session joins, the camera signs the phone app out and sends a "peer left" message, which the
bridge took as the camera ending the session. That cut every request short and gave empty card listings. With both
fixed, real cameras hand over full clips through the add-on network's NAT.

**Sturdier card transfers.** A clip that stalls part-way is asked for again from the byte it stopped at. A
recording the camera won't serve no longer holds up the rest of the batch: the bridge finishes the others in a
fresh session and tries that file last. Large clips are no longer cut off after about 30 s.

**Test SD fetch.** A new button under each camera's Diagnostic entities (or MQTT `<base>/clips/sd_test`) pulls the
newest clips from the card on demand and logs how it went, so the card link can be checked without waiting for a
visit.

**Troubleshooting options.** `sd_rx_window_kb`, `sd_nat_candidate` and `sd_send_audio` show in the Configuration
tab with their defaults. The SD log reports link statistics, progress every 10 s, and why a card listing came
back empty.

**Review fixes.** Clips read from the card no longer get guessable names. The API token is only sent to the
Vicohome API's own hosts over HTTPS. SD polling no longer stops after about a thousand camera wakes. Card
downloads use much less CPU. A full disk skips one clip rather than the rest of the poll. A cloud error page
counts as a cloud error.

## 0.4.2 — 2026-11-15

This release lets the camera's microSD card stand in for the cloud's visit list, and tidies up how card
recordings and clip logs line up with visits.

**Visits from the SD card.** A new option, `visit_source`, is `cloud` by default. Set to **`sd_poll`**, the
bridge learns about visits by reading the camera's card every **`sd_poll_minutes`** (15-1440, default 60) instead
of the cloud's event list. Each new recording becomes a visit with its clip and a snapshot frame from the card,
but no species name. Every read wakes the camera, so a short interval costs battery. The cloud is still used to
log in, list devices and open the local link.

**One card recording per visit.** When two visits fell inside one long recording, both were given the same file,
so one recording showed up as two visits with the same video. The recording now goes to the visit that started
closest to it, and the other visit keeps its cloud clip.

**Clearer clip logs.** `Saved clip` now names the visit it belongs to, and `Removed old clip(s)` says how many
clips are kept, so the clip limit dropping the oldest file no longer looks like a lost new clip.

**Python 3.15.** The add-on image moves from Python 3.12 to 3.15, and CI tests on 3.15 to match.

## 0.4.1 — 2026-11-14

Today's release bundles three things: a manual complement to the automatic clip recovery, the edge channel for trying changes before release, and the SD card as a first-class clip source.

**Re-fetch clips, on demand.** A **Re-fetch clips** button and a **Re-fetch hours** number (default 2, up to 24) as Home Assistant entities. Pressing the button — or publishing a number of hours to `<base_topic>/clips/refetch` — re-lists the visits of that many hours, compares each clip still on disk with the cloud's current video, and remakes the file (same name) wherever the cloud now has more. The counts are logged and published as `last_refetch` on the Clip storage entity. It is the on-demand companion to the hourly repair added in 0.3.6.

**SD card as a clip source.** `clip_source` now has three settings: `cloud_first` (default — cloud, with the card as a fallback for incomplete clips), **`sd_only`** (every clip comes from the card; the cloud is still used for events and snapshots), and `cloud_only` (never touch the card). New **`sd_fetch_hours`** (1–24, default 1) sets how often the camera may be woken to pull SD clips: each wake costs battery, so a low value wakes a battery camera often and can shorten its run time, while a higher value is gentler but makes SD-sourced clips appear later.

**Edge channel.** Changes now merge into `edge` first and reach `main` as a release; the edge add-on can be installed alongside the released one from `https://github.com/jbuck2005/ha-vicohome-bridge#edge`.

## 0.4.0 — 2026-11-13

**Backfill from the camera's microSD card.** When a visit's cloud video is incomplete (the cloud reports
`receivedAllSlice` false) and the camera has a card, the bridge pulls the full recording straight off the card
over a WebRTC data-channel tunnel on the local network — the same path the Vicohome app uses — and replaces the
short clip. This recovers clips the camera uploaded short because of a poor link. A new option `clip_source`
(`cloud_first` by default; `cloud_only` never touches the card) controls it. Because a card fetch wakes the
battery camera and briefly signs the phone app out (a camera serves one live session at a time), it runs only for
genuinely incomplete clips, at most a few per hourly repair and at most twice per visit. The add-on moved to a
glibc base image (so the WebRTC libraries install from prebuilt wheels instead of compiling on the HA host) and
runs on the host network for the peer-to-peer link. WebRTC signalling follows the MIT project
averagenative/vicolocal, whose compact-SDP codec is vendored.

## 0.3.6 — 2026-11-13

**Clips cut short are made again.** Once an hour (in the first two minutes after a start) the bridge re-lists the
last two days of visits, compares each kept clip's length with the cloud's video, and remakes the MP4 from a
fresh link when the cloud has more — repairing clips saved by 0.3.4 and earlier, and clips the cloud finished
after the 0.3.5 rechecks. A kept visit with no file on disk gets one too. A clip the cloud never offers more for
is tried three times, then left alone. Each clip's length is kept in the state file as `clip_seconds`.

## 0.3.5 — 2026-11-12

**No more two-second clips.** From 12 November 2026 the Vicohome cloud began listing a visit with a
finished-looking playlist while only the first two seconds were uploaded. The bridge now waits until a new
visit's playlist is stable across two polls (and at least as long as the cloud's stated length, for up to five
minutes) before saving, then re-checks at 2, 5, 15 and 30 minutes and remakes the clip if it grew. A visit's
`period` follows the cloud's newer value.

## 0.3.4 — 2026-11-09

Branding: a wifi symbol replaces the dot on the "i" of "-bridge".

## 0.3.3 — 2026-11-09

The bridge reports the correct version in MQTT discovery and its status; option names and descriptions tidied;
every option documented in DOCS.md.

## 0.3.2 and earlier — 2026-11

Early releases: the MQTT bridge itself, camera discovery and entities, clip saving to `/config/www`, the daily
budget/audit, and connection-retry fixes. See [`vicohome_mqtt/CHANGELOG.md`](vicohome_mqtt/CHANGELOG.md) for the
full list (0.1.0 through 0.3.2).

---

Note: releases 0.3.3–0.3.5 are tagged on GitHub; 0.3.6 and 0.4.0 were tagged when this release log was added.
0.4.1 shipped from `main` without a tag. Releases before 0.3.3 were not tagged.
