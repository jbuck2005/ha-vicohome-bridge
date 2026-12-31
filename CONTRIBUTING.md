# Contributing to the Vicohome MQTT Bridge

Thanks for helping! Bug reports, camera reports, docs fixes and code are all welcome. If you're new, look for
issues labelled [`good first issue`](https://github.com/jbuck2005/ha-vicohome-bridge/labels/good%20first%20issue).

This project has no connection with Vicohome. It's tested on the CG625 and the isYoung G19. Reports from other models are very
welcome.

## Before you start

- **Something bigger than a small fix?** Open an issue first, so we can agree on the approach before you
  spend time on it.
- **A security problem, or personal data in the repo?** Don't open an issue. See [SECURITY.md](SECURITY.md).
- **Code from other projects.** Don't copy code from `KIWIDUDE564/vicohome-bridge-addon`: it has no licence.
  Code under a compatible licence (MIT, for example) is fine, with credit in the README.

## Privacy comes first

- **Use made-up data** in tests, docs, issues and pull requests. Never paste real camera serials, clip or
  trace ids, IP addresses, account emails, tokens, or API responses copied from a real account. A clip id
  alone can identify an account.
- **Redact logs** before you share them. Note that `ha addons info` prints your account emails, and any password
  the bridge hasn't saved yet (every password before 0.4.5), in plain text, so never paste its output.
- **Nothing home-specific** goes in the repo: no IPs, hostnames, paths, names or credentials.
- Never log the Vicohome password, the API token or MQTT credentials, at any log level.

## Branches

- `main` holds releases, and `edge` is where work lands. **Open your pull request against `edge`.** GitHub
  offers `main` by default, because Home Assistant installs from it, so change the base when you open it.
- Name your branch `dev/<topic>`, for example `dev/fix-battery-sensor`.

## Running the tests

With Python 3.15:

```sh
pip install -r vicohome_mqtt/requirements.txt pytest
pytest tests
```

For changes to the bridge, also run the end-to-end check. It needs ffmpeg and an MQTT broker that allows
anonymous clients:

```sh
docker run -d --name mqtt -p 1883:1883 eclipse-mosquitto:2 mosquitto -c /mosquitto-no-auth.conf
sudo mkdir -p /data /media /homeassistant && sudo chown "$USER" /data /media /homeassistant
MQTT_HOST=127.0.0.1 python tests/e2e_fake_cloud.py
```

If your change adds a file path or a program the add-on uses, add it to `vicohome_mqtt/apparmor.txt` too.

## Changing the add-on (`vicohome_mqtt/`)

CI fails a pull request into `edge` that changes `vicohome_mqtt/` without a new version, because otherwise the
edge add-on wouldn't offer the update. So:

1. Bump the version in `vicohome_mqtt/config.yaml` and `VERSION` in `vicohome_mqtt/app/bridge.py` to the next
   edge build, for example `0.4.2-dev.1` to `0.4.2-dev.2`, or `0.4.1` to `0.4.2-dev.1` just after a release.
2. Add a line under `## Unreleased` in `vicohome_mqtt/CHANGELOG.md`.

To try your change in Home Assistant, remove the `image:` line from your copy of `config.yaml`. With it, Home
Assistant downloads the published image instead of building your code. Don't commit that.

If another pull request lands first, the maintainer may adjust the number when merging.

## Pull requests

- Keep each pull request to one change, and add or update tests for it.
- Fill in the checklist in the pull request template.
- **How it gets merged.** Your pull request is merged as a single commit under the maintainer's name, with a
  message like "Based on #123 by @you", and you're credited there. Your own commit messages and trailers
  aren't kept.
- **No AI attribution.** Using AI tools is fine, but remove AI co-author trailers and
  "Generated with" lines. They can't be merged. You're responsible for every line you submit.

## Code of conduct

Please follow the [code of conduct](CODE_OF_CONDUCT.md).
