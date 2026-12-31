#!/usr/bin/env bash
# Usage: image_wanted.sh <image> <branch>
# Prints image=, version= and publish=true|false for publish.yml. Run from the repo root with the full history.
#
# An existing version is never replaced from edge. On main it is replaced only if the files that go into the
# image differ from the commit it was built from, so a released version always matches main.
set -euo pipefail
image=$1 branch=$2
version=$(sed -n 's/^version: "\(.*\)"/\1/p' vicohome_mqtt/config.yaml)
[ -n "$version" ] || { echo "No version in vicohome_mqtt/config.yaml" >&2; exit 1; }
if [ "$branch" = main ] && ! [[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "main has $version; a release needs a plain x.y.z version" >&2
  exit 1
fi

publish=true
err=$(mktemp)
if found=$(docker buildx imagetools inspect "$image:$version" \
             --format '{{ index (index .Image "linux/amd64").Config.Labels "org.opencontainers.image.revision" }}' 2>"$err"); then
  publish=false
  if [ "$branch" = main ] && ! { git cat-file -e "$found^{commit}" 2>/dev/null &&
       git diff --quiet "$found" HEAD -- vicohome_mqtt/app vicohome_mqtt/licenses \
         vicohome_mqtt/Dockerfile vicohome_mqtt/requirements.txt; }; then
    publish=true
  fi
  echo "$image:$version exists, built from ${found:-an unknown commit}; publish: $publish" >&2
elif ! grep -qiE 'not found|manifest unknown|name unknown|denied' "$err"; then
  # Anything else (a timeout, say) must not end in replacing an image that is there.
  cat "$err" >&2
  exit 1
fi
printf 'image=%s\nversion=%s\npublish=%s\n' "$image" "$version" "$publish"
