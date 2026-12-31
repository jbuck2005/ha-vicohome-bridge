# Licences of the software in the add-on image

The bridge's own code is under the MIT licence (`vicohome-mqtt-bridge.txt`). The ready-made image also contains
software made by others, each part under its own licence. Nothing in it was changed. This file and the texts next to it
are in the image too, in `/usr/share/doc/vicohome-mqtt-bridge/`.

## ffmpeg and the other Debian packages

The image is built on the official Python image, which uses Debian 12 (bookworm), and adds Debian's `ffmpeg` package.
Debian's ffmpeg is under the **GNU General Public License, version 2 or later**. Many of the libraries it uses, and
several base packages, are under the GPL or LGPL as well. A few have parts under GPL version 2 only.

- **Licences:** each package's copyright file is in the image at `/usr/share/doc/<package>/copyright`. The full GPL and
  LGPL texts are in `/usr/share/common-licenses/`.
- **Exact versions:** this lists every source package and version in an image:

  ```sh
  docker run --rm --entrypoint dpkg-query ghcr.io/jbuck2005/vicohome-mqtt-bridge:<version> \
    -W -f '${source:Package} ${source:Version}\n' | sort -u
  ```

- **Source code:** Debian keeps the source of every version, with its build scripts, at
  <https://snapshot.debian.org/>. Search there for the source package name and pick the version. There is no charge.

## The second ffmpeg, inside PyAV

The Python package `av` 19.1.0 (PyAV, BSD-3-Clause) comes with its own ffmpeg 9.1 libraries. They are built with
x264 and x265, which are under the GPL version 2 or later, so together they are under the **GPL, version 3 or later**.
The same libraries are in the amd64 and aarch64 images, except where noted.

| Licence | Libraries inside `av` |
|---|---|
| GPL 2 or later | x264, x265 |
| LGPL (2.1 or 3, or later) | ffmpeg, GnuTLS, Nettle (with Hogweed), GMP, libtasn1, libunistring, FriBidi, alsa-lib, bwlame |
| Permissive, texts in `av-libraries.txt` | opus, dav1d, SVT-AV1, libvpx, libwebp (with libsharpyuv), libvmaf, FreeType, HarfBuzz, libunibreak, libass, nv-codec-headers; on amd64 also libvpl and the AMF headers |
| Permissive (MIT), from AlmaLinux 8 | libxcb, libXau, libdrm. The licences are in the copyright files of Debian's `libxcb1`, `libxau6` and `libdrm2` |

- **Source code and build scripts:** <https://github.com/PyAV-Org/pyav-ffmpeg/tree/9.1-2>. `scripts/pkg.py` gives the
  version and download address of each library, except the three from AlmaLinux. PyAV itself:
  <https://github.com/PyAV-Org/PyAV/tree/v19.1.0>.
- **bwlame 4.1.0** (the MP3 encoder) is no longer at the address in `pkg.py`. Its source code is in
  `source/bwlame-4.1.0.tar.gz` next to this file. It is the same file: its SHA-256 matches the one in `pkg.py`.

## Python and the other Python packages

Python's licence is at `/usr/local/lib/python3.15/LICENSE.txt`. Each package's licence is in its `.dist-info` folder in
`/usr/local/lib/python3.15/site-packages/`. `certifi` is under the Mozilla Public License 2.0, and its source is what
is installed.

Some packages contain compiled libraries whose licence they leave out:

- `python-libraries.txt` has the texts for libsrtp (in `pylibsrtp`), crc32c (in `google-crc32c`), and the Rust
  libraries asn1, pem and openssl-sys (in `cryptography`).
- OpenSSL, in `cryptography` and `pylibsrtp`, is under the Apache License 2.0. So are the other Rust libraries in
  `cryptography`, which are listed in its `.dist-info/sboms`: where they offer a choice, Apache 2.0 is the one used. The
  text is in `/usr/share/common-licenses/Apache-2.0`.

`vicolocal.txt` is for the SDP code in the bridge's `vico_sdp.py`, from averagenative/vicolocal.

## Written offer

For every version of the image published at `ghcr.io/jbuck2005/vicohome-mqtt-bridge`, the publisher, jbuck2005, offers
to give anyone who asks a complete machine-readable copy of the source code of the GPL and LGPL software in it. The
charge is at most the cost of physically sending it. The offer is valid for at least three years after that version was
last distributed. To ask, open an issue at <https://github.com/jbuck2005/ha-vicohome-bridge/issues> and name the
version.
