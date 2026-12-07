# Security policy

## Reporting a problem

Please report security problems **privately**: open the repository's **Security** tab and choose
**Report a vulnerability** ([direct link](https://github.com/jbuck2005/ha-vicohome-bridge/security/advisories/new)).
Only the maintainer sees the report. Please don't open a public issue, pull request or discussion for it.

Report it this way, too, if you find personal data in the repository or its history, such as a camera serial,
an IP address, an email, a token or a clip id.

Include what you found, how to reproduce it, and which version you ran. Leave out your own passwords and tokens,
and any real camera footage. Made-up values are enough to show the problem.

## What to expect

This is a one-person hobby project, so there are no guaranteed response times. The aim is to acknowledge a report
within a week, fix it on `edge` first, then ship the fix in the next release. With your permission, you'll be
credited in the release notes.

## Supported versions

Only the latest release (`main`) and the current `edge` build get fixes.

## Scope

In scope: the add-on (`vicohome_mqtt/`): how it handles your Vicohome login and token, MQTT, the clips and
snapshots it saves, and its AppArmor profile. Out of scope: problems in Home Assistant itself, or in Vicohome's
apps, cloud or camera firmware. This project has no connection with Vicohome and can't fix those.
