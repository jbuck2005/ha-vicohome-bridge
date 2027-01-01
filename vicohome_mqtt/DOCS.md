# Vicohome MQTT Bridge

Polls the Vicohome or Birdnee cloud for your bird-feeder cameras and publishes them to Home Assistant
over MQTT (with discovery). It can use several accounts at once. Needs the Mosquitto broker add-on and the MQTT integration.

## Supported services

| Service | `provider` | Status | Cameras seen working |
|---|---|---|---|
| **Vicohome** | `vicohome` (default) | Tested, in daily use | Vicohome CG625 bird feeder; isYoung G19 bird feeder, sold online as G08mini |
| **Birdnee** | `birdnee` | Contributed by [@cbattlegear](https://github.com/cbattlegear) in [#62](https://github.com/jbuck2005/ha-vicohome-bridge/pull/62); tested by the contributor only | Birdnee Harymor feeder |

Birdnee cameras run on the same camera cloud as Vicohome; only the sign-in goes through Birdnee's own account
service first. Pick the service your account was created in with the `provider` option, and the cloud region
with `region` (`us` or `eu`). Other cameras on these two services will probably work but haven't been tried. If
you run one, a report in an issue is very welcome.

### Tested cameras

| Camera | Service | Works | Not tested |
|---|---|---|---|
| Vicohome CG625 | Vicohome | Visits, snapshots, cloud clips, SD card clips (these can stall part-way), battery and Wi-Fi | |
| isYoung G19, sold online as G08mini (firmware 1.19.900) | Vicohome | Found automatically; visits, cloud clips, battery, Wi-Fi and status | SD card clips |
| Birdnee Harymor feeder | Birdnee | Reported working by the contributor | Not tested by the maintainer |

**isYoung G19:** check the sticker on the back for the model. It is also sold online as G08mini, but not every
G08mini is necessarily a G19. Update the feeder's firmware to 1.19.900 or later before adding it: with firmware
1.10.5, visits came through without clips.

## Setup
1. Use a **separate account** shared from the main one (the Vicohome and Birdnee apps both let you
   share a camera). Logging in here can sign that account out of the phone app.
2. Choose `provider` (`vicohome` or `birdnee` — match the app your account was created in), fill in
   `email` and `password`, start the add-on, and watch the log for `MQTT connected` and
   `new event(s) (initial history load)`. Once the login has worked, the settings show `saved by the bridge` in
   place of the password (see Passwords).
3. Only run ONE bridge per camera account (stop any other Vicohome add-on). For cameras on other accounts, add
   those accounts to this bridge (see More than one account) instead of running a second copy.

This project has no connection with Vicohome or Birdnee.

## Entities (per camera, e.g. "Bird Cam")
| Entity | What it is |
|---|---|
| `sensor.<cam>_last_bird` | Name of the newest visitor ("Unidentified" if the AI didn't name it). Attributes: latin, confidence, time, period, has_video (the cloud has a video), clip_url (the saved clip), saved_image |
| `sensor.<cam>_last_visit` | Time of the newest visit (timestamp) |
| `sensor.<cam>_visits_today` | Visits since local midnight. Attributes: identified, species, by_bird, first, last, recent (last 10), late (see Late visits) |
| `image.<cam>_snapshot` | The newest snapshot, stored in HA (works remotely; no expiring cloud link) |
| `event.<cam>_visit` | Fires once per NEW visit (`bird` / `unidentified`) - use it to trigger automations |
| `binary_sensor.<cam>_motion` | On for `motion_seconds` after each new visit (not for one found more than 30 minutes late) |
| `sensor.<cam>_battery`, `sensor.<cam>_wifi_signal`, `binary_sensor.<cam>_online`, `binary_sensor.<cam>_charging`, `sensor.<cam>_ip_address` | Camera health |
| `sensor.<cam>_cloud_status`, `sensor.<cam>_last_cloud_poll` | Bridge health (`ok`, `error`, `login error`) |

`<cam>` is the camera's name when Home Assistant first sees it. A camera with a Chinese name, which some have from
the factory, gets the model the cloud reports instead: `sensor.vicohome_cg625_bd2_tng19_battery` for an isYoung G19.
Renaming the camera later changes the names you see, not the entity ids. To change those too, restart Home
Assistant, open the device there and choose **Recreate entity IDs** from its menu. History moves along, but update
any dashboard or automation that uses the old ids.

## Options
| Option | Default | |
|---|---|---|
| `provider` | vicohome | `vicohome` or `birdnee`: the app the account was created in (`birdnee` is for Birdnee feeder cameras such as the CG625-BD2). |
| `email`, `password` | | The Vicohome or Birdnee account (see Setup). Never logged, and moved out of the settings once it works: see Passwords. |
| `region` | us | `us` or `eu`: the cloud region of the account. |
| `extra_accounts` | (none) | More accounts to poll as well, shown as More accounts on the Configuration tab. See More than one account. |
| `api_base_override` | | Leave empty. Only for testing against another API server. |
| `poll_interval` | 60 | Seconds between cloud polls (30-3600). |
| `bootstrap_hours` | 24 | History loaded on the very first start (no events fired for it). |
| `image_source` | keyshot | `keyshot` (the frame the AI picked) or `image` (clip cover); falls back to the other. |
| `save_images` | true | Keep snapshots in `/media/<media_folder>/<camera>/<date>/` (Media panel). |
| `media_folder` | vicohome | Folder under `/media`. |
| `retention_days` | 30 | Delete saved snapshots older than this (0 = keep forever). |
| `motion_seconds` | 60 | How long the motion sensor stays on. |
| `save_clips` | true | Turn each visit's clip into an MP4 in `/config/www/<clip_folder>/`, linked as `clip_url` (`/local/...`). |
| `clip_source` | cloud_first | `cloud_first`: cloud, falling back to the SD card when a cloud clip is incomplete. `sd_only`: from the SD card, with the cloud clip as a stand-in until the card's clip arrives; the longer of the two is kept. `cloud_only`: never use the card. |
| `sd_fetch_hours` | 1 | How often the camera may be woken to pull SD clips (1-24 h). Higher = fewer wakes, longer battery life, later SD clips. No effect with `cloud_only`. |
| `sd_night_pause` | on | Don't wake the camera for its SD card at night. See Nights. |
| `latitude`, `longitude` | (none) | Optional: the camera's rough location, for a night pause that fits it. Never sent anywhere. See Nights. |
| `sd_rx_window_kb` | 1024 | Troubleshooting (64-4096). How much of an SD clip the camera may send before it waits for the bridge's acknowledgements (default 1024 kB). A smaller value, such as 128, sends the clip in smaller bursts. |
| `sd_chunk_kb` | 0 | Troubleshooting. 0: each SD clip in one request. 64-4096: ask for the clip in byte ranges of this many kB, one after another, which may get past stalls that hit long transfers part-way. |
| `sd_nat_candidate` | on | Troubleshooting. Without host networking, offer the camera the LAN address it saw us at last time (learnt automatically and kept in the add-on's `/data`), instead of the add-on network's private address. |
| `sd_send_audio` | on | Troubleshooting. On: the SD card link sends the camera a silent audio stream. Off: it offers two-way audio like the phone app but sends nothing. |
| `sd_delayed_ack` | on | Troubleshooting. On: the SD card link acknowledges every second packet or after 200 ms, like the phone app. Off: one acknowledgement per packet. |
| `visit_source` | cloud | `cloud`: visits come from the cloud's event list, with species. `sd_poll`: the bridge reads the camera's SD card every `sd_poll_minutes` and each new recording is a visit, with its clip and snapshot from the card but no species. See below. |
| `sd_poll_minutes` | 60 | With `sd_poll`, minutes between card reads (15-1440). Each read wakes the camera. |
| `clips_to_keep` | 60 | Starting AND minimum clip limit for each camera (newest N clips kept, about 3 MB each). |
| `clips_max` | 600 | The limit never grows past this (per camera, so allow disk space for each one). |
| `clip_folder` | vicohome | Folder under `/config/www`. |
| `base_topic` | vicohome_mqtt | MQTT topic root. |
| `discovery_prefix` | homeassistant | Home Assistant's MQTT discovery prefix. |
| `log_level` | info | `debug`, `info`, `warning` or `error`. |
| `mqtt_host`, `mqtt_port`, `mqtt_username`, `mqtt_password` | (Supervisor) | Only needed for an external broker. The password is moved out of the settings once it works: see Passwords. |

## More than one account
`email`, `password`, `provider` and `region` are the first account. Add any others under **More accounts** on the
add-on's Configuration tab, then save and restart the add-on. Type each password once, as it is.

If your Configuration tab has no fields for them, choose **Edit in YAML** and type them like this:

```yaml
extra_accounts:
  - email: second@example.com
    password: "its password"
  - email: third@example.com
    password: "its password"
    provider: birdnee
    region: eu
```

`provider` and `region` can be left out (`vicohome` and `us`). All other options apply to every account.

After an account has logged in, the bridge keeps its password and the settings show `saved by the bridge` in its
place. Reload the page to see it. This is how it should look, and there is nothing to fix or fill in:

```yaml
extra_accounts:
  - email: second@example.com
    password: saved by the bridge
  - email: third@example.com
    password: saved by the bridge
    provider: birdnee
    region: eu
```

To add another account later, leave the `saved by the bridge` entries as they are and type only the new account's
password. See [Passwords](#passwords) for changing one.

- Entities, history and clips belong to the camera, not the account: a camera moved from one listed account to
  another keeps them.
- When an account is first added, its visits of the last `bootstrap_hours` are loaded without firing events.
- If one account fails, the others are meant to carry on (so far only covered by automated tests), and its
  visits of up to the last 24 hours are picked up when it is back. `sensor.<cam>_cloud_status` then shows
  `error` or `login error` for every camera; its `accounts` attribute says which account it is. The log and the
  entities use numbers (account 1 is the first), never the email.
- A camera that several accounts can see is only polled through the first of them.

## Late visits
A visit normally shows up within a minute or two. When a camera was offline, or its upload was slow, the cloud can list
a visit hours after it happened. Every 15 minutes the bridge therefore asks the cloud for the last 24 hours instead of
the last half hour. Only the cloud is asked, so no camera wakes up for it.

- A late visit counts on the day it happened, gets its snapshot and clip, and fires the visit event with its real time.
  It doesn't turn the motion sensor on, and the snapshot entity keeps showing the newest visit.
- Visits that reach the cloud more than 24 hours late are not picked up.
- If ten newer visits came first, the late one is not in the `recent` attribute. It is in `late` for a while instead:
  ten minutes with its clip, or an hour without one, 15 visits at a time. un-subscribird reads it there.

## Passwords
Type each password into the settings once. After it has logged in, the bridge saves it in its own `/data` folder
and the settings show `saved by the bridge` in its place, also under **Edit in YAML**. The same goes for
`extra_accounts` and `mqtt_password`.

- **To change a password,** type the new one over it, save and restart the add-on. If it is refused, it stays in
  the settings so you can correct it.
- **If you change an account's email or provider,** type its password again. A saved password belongs to one login.
- **If you remove an account,** its saved password is deleted at the next start.
- **Backups** of the add-on hold the saved passwords, so restoring one brings them back. After a reinstall, type
  them again. The same goes if you go back to a version before 0.4.5 without restoring a backup.
- Settings that use `!secret` names from `secrets.yaml` are left as they are.

This hides the passwords, it doesn't encrypt them. The bridge has to be able to log in by itself, so anyone who can
read the add-on's files or an unencrypted backup can still read them.

## Visits from the SD card (`visit_source: sd_poll`)
With `sd_poll` the bridge stops asking the cloud which visits happened. Every `sd_poll_minutes` it opens the same
local WebRTC link as the SD clip fetch, lists the recordings the camera made since the last read, and treats each
new one as a visit: it pulls the MP4, takes a snapshot frame from it, and fires the usual event and motion
entities. Clips always come from the card in this mode, whatever `clip_source` says.

- **No species.** The card has no AI results, so these visits are "Unidentified".
- **Late.** A visit shows up at the next read, up to `sd_poll_minutes` after it happened. Its `time` is the real
  visit time. A recording that started in the last 90 seconds waits for the following read.
- **Battery.** Each read wakes the camera for about half a minute and signs the phone app out of live view while
  it runs. The floor is 15 minutes and the default 60; the log warns below 30. At 15 minutes that is up to
  about 100 extra wakes a day. At night the card isn't read (see Nights).
- **Still uses the cloud** for the account login, the device list, and to open the link (the WebRTC ticket and
  signalling). Only the media goes over your LAN. This is a step towards a local-only bridge, not the end of it.
- When you switch an existing install to `sd_poll`, recordings that match a visit the cloud already listed are
  not counted twice. The first read loads `bootstrap_hours` of history without firing events.

## Clips
Vicohome serves clips as HLS playlists (`.m3u8`) whose segments are signed cloud links that
expire; most players can't open a downloaded playlist. With `save_clips` on, the bridge
remuxes each clip with ffmpeg (no re-encoding) into an MP4 and sets `clip_url` on the visit.
The cloud can list a visit before its whole video is uploaded, so the bridge waits until the
playlist is the same on two polls in a row (at most 5 minutes after the visit), then checks it
again 2, 5, 15 and 30 minutes later. If it grew, the MP4 is made again under the same name and
`clip_url` stays the same. Once an hour the bridge also lists the last two days of visits again
and makes any kept clip that is still shorter than the cloud's video (or missing) again from a
fresh link, three tries at most; so raising `clips_to_keep` brings back clips of recent visits.
Note: Home Assistant serves `/config/www` at `/local/` **without a login**. Anyone given a link can open
it, and if your Home Assistant can be reached from the internet, so can the saved clips. Turn `save_clips`
off if you don't want that. File names are the cloud's trace id for the visit, or, for visits read from the SD
card, an id keyed with a random secret kept in the add-on's data folder, so a name can't be worked out from the
time of a visit.
Clips are also included in Home Assistant backups (another reason only the newest N are kept).

### SD card as a clip source
Battery cameras sometimes upload only the first seconds of a clip when the link is poor, but keep the whole
recording on their microSD card. The bridge can read that card over a WebRTC data-channel link on the local
network (the same path the app uses). `clip_source` chooses how it is used:

- **`cloud_first`** (default): clips come from the cloud; when the cloud marks a visit incomplete and the camera
  has a card, the bridge pulls the recording from the card and keeps the longer of the two.
- **`sd_only`**: every visit's clip is taken from the card. The cloud clip is saved straight away as a stand-in,
  and the card's recording replaces it after the next SD fetch window when it is longer. Some cameras end the
  card's recording sooner than the cloud's. Named birds are fetched first, then the newest visits (at most 6 per
  wake), so on a busy day some visits keep their cloud clip. If the card link fails, the visit keeps its cloud
  clip. A camera without a card gets all its clips from the cloud, and short or missing ones are looked for there
  again every hour.
- **`cloud_only`**: the card is never touched.

**Battery note.** Every SD fetch *wakes the camera* (and briefly signs the phone app out — a camera serves one
live session at a time), so it costs battery. `sd_fetch_hours` (1-24, default 1) sets how often the camera may
be woken for SD clips: **a low value wakes it often and can noticeably shorten a battery camera's run time**, a
higher value is gentler but makes SD-sourced clips appear later. Each wake pulls up to a few clips at once, and
`cloud_first` only wakes the camera when a clip is actually incomplete. The peer-to-peer link goes from the
add-on to the camera's LAN address, so the Home Assistant host must be on the camera's LAN.

### Nights
The bridge doesn't wake the camera for its SD card from 30 minutes after sunset to 30 minutes before sunrise.
The pause follows the seasons and there is nothing to set up: without a location, the times are estimated for the
main city of Home Assistant's time zone. Far from that city they can be off by an hour or more.

To make them fit the camera, fill in `latitude` and `longitude`. Whole degrees are close enough (within a few minutes
at most latitudes), so there is no need to give the exact spot. South of the equator the latitude is negative, and
west of Greenwich, such as in the Americas, the longitude is. A location that can't fit the time zone is ignored, and
the log says so.

The bridge works out the times itself. The location stays in the add-on's settings and is never logged, published or
sent anywhere. Home Assistant's own location isn't used, because reading it would need access to all of Home
Assistant's API.

Where the sun doesn't set or rise for days, there is no pause. If no location is set and the time zone names no city
(UTC, for example), the bridge fetches around the clock and says so in the log.

- Visits from the cloud, with their snapshots and cloud clips, keep arriving all night. Asking the cloud doesn't
  open a link to the camera.
- SD card clips that are still missing are fetched in the morning, in the usual runs of at most 6 per camera.
- With `visit_source: sd_poll`, visits made at night show up after the first read of the morning.
- The Test SD fetch button and its MQTT command still wake the camera at any hour.

Turn `sd_night_pause` off to use the card around the clock, for example for a camera that watches night animals.

### Self-sizing clip limit (daily audit)
The limit applies to each camera on its own; the audit goes by the camera with the most visits that day.
Just after local midnight the bridge audits the previous day (only days it saw completely):
- A day **fills the space** when its visits alone reach the limit (the limit couldn't hold one day).
- **A filled day** -> the limit grows to max(limit + 30, 1.25 x that day), rounded up to 10,
  capped at `clips_max`, and only if more than 2 GB is free.
- Until then, clips from the **last 24 hours are never pruned** on a busy day: they are kept past the limit,
  up to `clips_max`, while more than 2 GB is free (`keeping` in `sensor.<cam>_clip_storage`).
- **7 days in a row using at most half** of the limit -> it shrinks to 1.5 x the busiest of those days
  (never below `clips_to_keep`).
`sensor.<cam>_clip_storage` (MB) carries count, limit, streaks, free space and the last 14 audits;
`sensor.<cam>_clip_limit` is the current limit.

### Re-fetching clips
`button.<cam>_re_fetch_clips` looks again at the saved clips of the last `number.<cam>_re_fetch_hours`
hours (default 2, up to 24). For each one it compares the MP4's length with the cloud's playlist and
makes the MP4 again, under the same name, when the cloud now has more video. Only clips still on disk
are looked at, so the clip limit holds. The log gets one line, e.g. `Re-fetched clips: checked 12,
re-made 9, unchanged 2, gone from the cloud 1`, and the same counts are in the `last_refetch`
attribute of `sensor.<cam>_clip_storage`.
An automation can also publish a number of hours to `<base_topic>/clips/refetch`, e.g. `6`.

### Testing the SD card link
`button.<cam>_test_sd_fetch` (under the camera's Diagnostic entities) fetches each camera's 2 newest
visits from its SD card right away, even if their clips are already saved, and saves them over the old
ones. It ignores `sd_fetch_hours`, the night pause, the retry limit and the `cloud_first` rule, and doesn't move the next
regular backfill. With `clip_source: cloud_only` there's no button and the camera is never woken. Each
press wakes the camera and briefly signs the phone app out, like any SD fetch. The log shows the link as it
runs and ends with `SD test: camera ... gave N of M clip(s)`. An automation can publish a number of clips
per camera (1 to 6) to `<base_topic>/clips/sd_test` instead.

`sensor.<cam>_sd_clips_today` (Diagnostic) counts the clips pulled from the card today. Its attributes give
today's runs, complete runs, clips asked and pulled, test presses, why runs fell short (`stalled`, `no link`,
`listing unanswered`, `partial`, `nothing pulled`), the last run, and the same per day for the last 14 days.
It holds counts only (no ids, names or addresses) and survives restarts, so a whole day can be judged even
after the log has rolled over.

## Security (AppArmor)
The add-on runs under its own AppArmor profile (`apparmor.txt`). It may run Python, ffmpeg and ffprobe,
write only to `/data`, `/tmp`, `/media` and `<config>/www`, and open IP sockets for MQTT, the cloud and
the camera. It can't read the rest of your Home Assistant config. ffmpeg and ffprobe, which read the video
from the cloud and the camera, run under a narrower profile inside it: the network, `/tmp` and the clip folder
only, so not the saved passwords in `/data`. It runs on Home Assistant's add-on
network, not the host network, and opens no ports. If something is blocked, the host log
(Settings > System > Logs, then **Host**) shows an `apparmor="DENIED"` line naming `vicohome_mqtt` and the
path; please open an issue with that line (remove anything private from it first).

## How it differs from KIWIDUDE564's vicohome-bridge-addon
This add-on was inspired by [KIWIDUDE564/vicohome-bridge-addon](https://github.com/KIWIDUDE564/vicohome-bridge-addon),
with thanks to its author. This is a separate add-on, written from scratch, and shares no code with it. The
comparison was checked against the code of its version 2.0.0 in December 2026; it may have changed since.

- **Events:** this add-on publishes only new visits, oldest first, so "last" is always the newest one.
  KIWIDUDE564's publishes every event it gets on each poll, in the order they come. In use that was newest first,
  which left the oldest one as "last".
- **Times:** they come from the API's unix timestamps. KIWIDUDE564's gets them as local time without a time zone.
- **Snapshot:** it is published as image bytes, so Home Assistant keeps it after the cloud link expires.
  KIWIDUDE564's passes on the cloud link.
- **Going offline:** both mark themselves offline on a normal stop. This one also sets an MQTT last will, so its
  entities become unavailable after a crash or a lost connection too.

This add-on never logs the password, token or MQTT credentials, at any log level.
