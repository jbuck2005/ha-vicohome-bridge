import hashlib
import re
from pathlib import Path

ADDON = Path(__file__).resolve().parent.parent / "vicohome_mqtt"
NOTE = (ADDON / "licenses" / "README.md").read_text()


def test_note_names_the_installed_av_version():
    # `av` brings its own ffmpeg, so a new version changes which source code the note has to point to.
    av = re.search(r"^av==(\S+)$", (ADDON / "requirements.txt").read_text(), re.M).group(1)
    assert f"`av` {av} " in NOTE and f"/PyAV/tree/v{av}>" in NOTE


def test_licences_go_into_the_image():
    assert "COPY licenses/ /usr/share/doc/vicohome-mqtt-bridge/" in (ADDON / "Dockerfile").read_text()


def test_listed_licence_files_exist():
    names = set(re.findall(r"`([\w-]+\.txt)`", NOTE))
    assert names == {p.name for p in (ADDON / "licenses").glob("*.txt")}


def test_bridge_licence_copy_matches():
    assert (ADDON / "licenses" / "vicohome-mqtt-bridge.txt").read_bytes() == (ADDON.parent / "LICENSE").read_bytes()


def test_bwlame_source_is_the_file_av_was_built_from():
    # The SHA-256 from pyav-ffmpeg 9.1-2, scripts/pkg.py. The original download address is gone.
    source = (ADDON / "licenses" / "source" / "bwlame-4.1.0.tar.gz").read_bytes()
    assert hashlib.sha256(source).hexdigest() == "f07647a8db7cf511cb6a82e69483bc3c1ad87355995a74193801029c368cb45c"
