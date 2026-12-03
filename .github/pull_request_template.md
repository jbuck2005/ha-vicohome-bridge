## What this changes

<!-- One or two sentences. Link the issue if there is one: "Fixes #123". -->

## How I tested it

<!-- Commands you ran, and the camera model if you tried it on a real camera. -->

## Checklist

- [ ] The base branch is `edge`, not `main`
- [ ] `pytest tests` passes
- [ ] For bridge changes: `tests/e2e_fake_cloud.py` passes
- [ ] For changes in `vicohome_mqtt/`: the version is bumped in `config.yaml` and `bridge.py`, with a line under `## Unreleased` in `CHANGELOG.md`
- [ ] New file paths or programs are added to `vicohome_mqtt/apparmor.txt`
- [ ] Tests, docs and logs use made-up data only: no real serials, clip or trace ids, IPs, emails or tokens
- [ ] The Vicohome password, API token and MQTT credentials are never logged
- [ ] No AI attribution (`Co-Authored-By` trailers, "Generated with" lines)
