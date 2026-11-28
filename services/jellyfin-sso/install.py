import hashlib
import io
import json
import zipfile
from pathlib import Path
from urllib.request import urlopen

VERSION = "5.1.1"

SHA256 = (
    "db126b4763bda3a3754fa2103232fc03e"
    "f1bf929cfeda35f2e9af39c875233b1"
)

URL = (
    "https://github.com/K0lin/jellyfin-plugin-sso/"
    f"releases/download/v{VERSION}/"
    f"sso-authentication_{VERSION}.zip"
)

with urlopen(URL, timeout=60) as response:
    data = response.read()

assert hashlib.sha256(data).hexdigest() == SHA256

expected = {
    "meta.json",
    "Duende.IdentityModel.dll",
    "SSO-Auth.dll",
    "Duende.IdentityModel.OidcClient.dll",
}

destination = Path("/opt/sso")
destination.mkdir(parents=True, exist_ok=True)

with zipfile.ZipFile(io.BytesIO(data)) as archive:
    assert set(archive.namelist()) == expected

    for name in expected:
        path = destination / name
        path.write_bytes(archive.read(name))
        path.chmod(0o644)

metadata = json.loads(
    (destination / "meta.json").read_text()
)

print("Plugin:", metadata.get("name"))
print("Version:", metadata.get("version"))
print("PASS: Plugin SHA256 verification")
print("PASS: Plugin extracted")
