# Vicohome MQTT Bridge (Home Assistant add-on)

![vicohome-bridge: Camera in. Wings out.](images/banner.png)

The bridge between your Vicohome camera and [un-subscribird](https://github.com/jbuck2005/unsubscribird).
Brings Vicohome bird-feeder cameras into Home Assistant over MQTT: newest bird, snapshot,
visit events, today's visit counts, battery and Wi-Fi. A ground-up Python rewrite inspired by
[KIWIDUDE564/vicohome-bridge-addon](https://github.com/KIWIDUDE564/vicohome-bridge-addon)
and the API work in [dydx/vico-cli](https://github.com/dydx/vico-cli).

Works with Vicohome and Birdnee accounts, one or several at once: see [Supported services](#supported-services).

- Add-on: [`vicohome_mqtt/`](vicohome_mqtt/) - docs in [`DOCS.md`](vicohome_mqtt/DOCS.md)
- Example dashboard: [`dashboard/bird_cam.yaml`](dashboard/bird_cam.yaml)
- Tests: `pytest tests` (unit) and `tests/e2e_fake_cloud.py` (fake cloud + real broker)
- Brand: [`BRANDING.md`](BRANDING.md), a sibling of un-subscribird

## Supported services

| Service | `provider` | Status | Cameras seen working |
|---|---|---|---|
| **Vicohome** | `vicohome` (default) | Tested, in daily use | Vicohome CG625 bird feeder; isYoung G19 bird feeder, sold online as G08mini |
| **Birdnee** | `birdnee` | Contributed by [@cbattlegear](https://github.com/cbattlegear) in [#62](https://github.com/jbuck2005/ha-vicohome-bridge/pull/62); tested by the contributor only | Birdnee Harymor feeder |

Birdnee cameras run on the same camera cloud as Vicohome; only the sign-in goes through Birdnee's own account
service first. Pick the service your account was created in with the `provider` option, and the cloud region
with `region` (`us` or `eu`). Other cameras on these two services will probably work but haven't been tried. If
you run one, a report in an issue is very welcome. What works on each camera is under Tested cameras in
[`DOCS.md`](vicohome_mqtt/DOCS.md#tested-cameras).

## Install
[![Open your Home Assistant instance and show the add add-on repository dialog with this repository pre-filled.](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fjbuck2005%2Fha-vicohome-bridge)
[![Open your Home Assistant instance and show the Vicohome MQTT Bridge add-on.](https://my.home-assistant.io/badges/supervisor_addon.svg)](https://my.home-assistant.io/redirect/supervisor_addon/?addon=d4fab3cf_vicohome_mqtt&repository_url=https%3A%2F%2Fgithub.com%2Fjbuck2005%2Fha-vicohome-bridge)

The first button adds this repository to your add-on store; the second opens the add-on, adding
the repository first if needed. Then click **Install**.

Or by hand: Settings -> Add-ons -> Add-on store -> ... -> Repositories -> add this repository's
URL, then install **Vicohome MQTT Bridge**. Or copy `vicohome_mqtt/` into the `/addons` (local
add-ons) folder and reload the store.

### Edge (every merged change, before a release)
Changes are merged into the `edge` branch first and reach `main` as a release. To run them
before that, add the repository with `#edge` on the end:
`https://github.com/jbuck2005/ha-vicohome-bridge#edge`

[![Open your Home Assistant instance and show the add add-on repository dialog with the edge branch pre-filled.](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fjbuck2005%2Fha-vicohome-bridge%23edge)

Home Assistant shows it as a second **Vicohome MQTT Bridge** with a version like `0.4.2-dev.2`,
and offers an update after each merge. The update can fail for the first few minutes, until its image is published:
try again a little later. It is a separate add-on with its own options and state:
copy the options over, type your passwords again (`saved by the bridge` only works in the add-on that saved it),
and stop the other one first (only one bridge per account).
It publishes the same MQTT topics and entities, so dashboards and automations keep working.

This project has no connection with Vicohome or Birdnee. The dashboard assumes a camera named "Bird Cam": replace `bird_cam` with
your camera's name.

## Security rating
The add-on ships its own AppArmor profile, and since 0.4.3 it runs on Home Assistant's add-on network instead of
the host network and opens no ports. That gives it the top security rating. The SD card link still reaches the
camera on your LAN, through the add-on network's NAT.

What was looked at to get there (November 2026):

- **Signed images.** Signing no longer counts. The Supervisor dropped its Codenotary check in 2025.11 and gives
  no add-on a signing point today, cosign included. The add-on is downloaded as a ready-made
  image, which doesn't change the rating.
- **No host networking.** This was the step that mattered. SD clips first seemed to need the host network, but
  the failures had other causes: the camera only answers the download address in its own card listing (fixed in
  0.4.3-dev.7), and a "peer left" message, sent when the phone app is signed out as our session joins, was taken
  as the camera ending the session (fixed in 0.4.3-dev.21). With both fixed, full clips come through
  the NAT, though a run can still stall part-way.

## Contributing

Help is welcome, and so are reports from other Vicohome cameras. See [CONTRIBUTING.md](CONTRIBUTING.md) for how
to run the tests and send a pull request (into `edge`), and [SECURITY.md](SECURITY.md) to report a security
problem privately.

## Contributors

🎉 Thank you to [@cbattlegear](https://github.com/cbattlegear), who sent this project's first outside pull request,
[#62](https://github.com/jbuck2005/ha-vicohome-bridge/pull/62) (December 2026): signing in with a Birdnee account,
for Birdnee feeder cameras such as the CG625-BD2.

## Licence

The bridge's code is MIT, see [LICENSE](LICENSE). The add-on image also contains ffmpeg and other software under the
GPL and other licences. [What is in it, where to get the source code, and the offer for it](vicohome_mqtt/licenses/README.md).

## Credits

- WebRTC signalling for the SD-card backfill follows the MIT project [averagenative/vicolocal](https://github.com/averagenative/vicolocal); its compact-SDP codec is vendored as `vico_sdp.py`.
