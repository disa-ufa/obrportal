import json
import re
import subprocess
import sys
from pathlib import Path

DOCKER = r"C:\Program Files\Docker\Docker\resources\bin\docker.exe"

def main():
    container, filename, digest, size = sys.argv[1:]
    size = int(size)
    source = Path(filename)

    if not re.fullmatch(r"[a-f0-9]{64}", container):
        raise RuntimeError("invalid_container")

    if not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise RuntimeError("invalid_hash")

    if (
        not source.is_file()
        or source.is_symlink()
        or source.stat().st_size != size
        or not 0 < size <= 500 * 1024 * 1024
    ):
        raise RuntimeError("invalid_source")

    with source.open("rb") as stream:
        process = subprocess.run(
            [
                DOCKER, "--context", "desktop-linux",
                "exec", "-i", container,
                "python3", "-B",
                "/opt/obr-clamd-service.py",
                "scan", str(size), digest
            ],
            stdin=stream,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=210,
            creationflags=subprocess.CREATE_NO_WINDOW
        )

    if (
        process.returncode != 0
        or len(process.stdout) > 4096
    ):
        raise RuntimeError("scan_rejected")

    receipt = json.loads(process.stdout)

    expected = {
        "engine": "ClamAV",
        "engine_version": "1.4.6",
        "source_sha256": digest,
        "source_size_bytes": size,
        "scan_clean": True
    }

    if receipt != expected or receipt["scan_clean"] is not True:
        raise RuntimeError("receipt_invalid")

    print(json.dumps(receipt, separators=(",", ":")))

if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("CLAMD_SCAN_REJECTED", file=sys.stderr)
        raise SystemExit(2)