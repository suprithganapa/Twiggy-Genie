"""Put the challenge dataset in data/. The dataset is not part of this repository.

    python scripts/get_data.py

Does nothing if data/ is complete. Otherwise it unpacks the zip from dataset/ if you have it, or downloads it from the
organisers' link. Either way the archive must match a known checksum. Standard library only, so Docker can run it first.
"""

import hashlib
import io
import os
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
NAME = "1797832421911-twiggy_genie_v1.zip"
URL = os.getenv("DATASET_URL") or f"https://d2ufls9ug2ki79.cloudfront.net/uploaded/{NAME}"
SHA256 = "c05d33d4d9099778d618b759b38c6c995690047e83b50cb12ba56ad35ce5c68f"
FILES = ("README.md", "restaurants.json", "restaurants.csv", "dishes.json", "dishes.csv", "intents.json")


def main() -> int:
    if all((DATA / f).is_file() for f in FILES):
        print("Dataset already in place.")
        return 0
    local = ROOT / "dataset" / NAME
    if local.is_file():
        raw, source = local.read_bytes(), "dataset/"
    else:
        source = "the organisers' link"
        for left in (2, 1, 0):
            try:
                with urllib.request.urlopen(URL, timeout=60) as r:  # noqa: S310 (checksum verified below)
                    raw = r.read(5_000_000)
                break
            except OSError as e:
                if not left:
                    print(f"Could not download the dataset: {e}", file=sys.stderr)
                    return 1
                time.sleep(2)
    if hashlib.sha256(raw).hexdigest() != SHA256:
        print(f"The archive from {source} is not the expected dataset. Nothing was written.", file=sys.stderr)
        return 1
    DATA.mkdir(exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for member in z.infolist():
            if (name := Path(member.filename).name) in FILES:
                (DATA / name).write_bytes(z.read(member))
    print(f"Dataset unpacked from {source} into data/.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
