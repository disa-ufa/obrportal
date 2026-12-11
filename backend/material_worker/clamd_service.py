import hashlib
import io
import json
import os
import re
import socket
import struct
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("/var/lib/clamav/db")
SOCKET = "/tmp/obr-clamd.sock"
MAX_BYTES = 500 * 1024 * 1024

EXPECTED = {
    "bytecode.cvd":
        "6d4aa01f219e988060fc419f495d07f27"
        "e0cdf1a2cccc065971da922c76f7ffb",
    "daily.cvd":
        "9e78fa1a680c9833b01b8e570b92931b"
        "9a2369e30636d7cec847bee6ccd1532e",
    "main.cvd":
        "0b2182d229f46981ec8f535382222f7c"
        "9dfdd656b250ad47988b910a8d302365"
}

def require(condition, code):
    if not condition:
        raise RuntimeError(code)

def signatures():
    require(os.geteuid() != 0, "root_denied")
    require(
        os.statvfs("/").f_flag & os.ST_RDONLY,
        "root_not_readonly"
    )
    require(
        os.statvfs(ROOT).f_flag & os.ST_RDONLY,
        "signatures_not_readonly"
    )

    files = {
        p.name for p in ROOT.iterdir()
        if p.suffix.lower() in {".cvd", ".cld"}
    }

    require(files == set(EXPECTED), "signature_set")

    for name, digest in EXPECTED.items():
        p = ROOT / name

        require(
            p.is_file() and not p.is_symlink(),
            "signature_file"
        )

        with p.open("rb") as f:
            actual = hashlib.file_digest(f, "sha256").hexdigest()

        require(actual == digest, "signature_hash")

def reply(s):
    out = bytearray()

    while b"\0" not in out:
        chunk = s.recv(4096)

        require(bool(chunk), "incomplete_response")

        out.extend(chunk)

        require(len(out) <= 65536, "response_limit")

    require(
        out.endswith(b"\0") and out.count(b"\0") == 1,
        "invalid_response"
    )

    return bytes(out[:-1]).decode("ascii")

def command(cmd):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(5)
        s.connect(SOCKET)
        s.sendall(b"z" + cmd + b"\0")
        return reply(s)

def version():
    value = command(b"VERSION")

    match = re.fullmatch(
        r"ClamAV (1\.4\.6)/(28203)/(.+)", value
    )

    require(match is not None, "engine_identity")

    date = datetime.strptime(
        match.group(3), "%a %b %d %H:%M:%S %Y"
    ).replace(tzinfo=timezone.utc)

    age = (datetime.now(timezone.utc) - date).total_seconds()

    require(0 <= age <= 172800, "signature_expired")

    return value

def scan_stream(stream, size, expected_hash):
    require(
        type(size) is int and 0 < size <= MAX_BYTES,
        "invalid_size"
    )

    require(
        re.fullmatch(r"[a-f0-9]{64}", expected_hash) is not None,
        "invalid_hash"
    )

    identity = version()
    digest = hashlib.sha256()
    remaining = size

    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(180)
        s.connect(SOCKET)

        s.sendall(b"zINSTREAM\0")

        while remaining:
            chunk = stream.read(min(65536, remaining))

            require(bool(chunk), "incomplete_input")

            remaining -= len(chunk)
            digest.update(chunk)

            s.sendall(struct.pack("!I", len(chunk)) + chunk)

        require(not stream.read(1), "excess_input")

        require(
            digest.hexdigest() == expected_hash,
            "input_hash_mismatch"
        )

        s.sendall(struct.pack("!I", 0))

        result = reply(s)

    require(version() == identity, "engine_changed")

    return result

def clean_scan(stream, size, digest):
    signatures()

    result = scan_stream(stream, size, digest)

    signatures()

    require(result == "stream: OK", "scan_not_clean")

    return {
        "engine": "ClamAV",
        "engine_version": "1.4.6",
        "source_sha256": digest,
        "source_size_bytes": size,
        "scan_clean": True
    }

def serve():
    signatures()

    config = Path("/tmp/obr-clamd.conf")

    config.write_text("""
Foreground yes
LocalSocket /tmp/obr-clamd.sock
LocalSocketMode 0600
DatabaseDirectory /var/lib/clamav/db
TemporaryDirectory /tmp
OfficialDatabaseOnly yes
FailIfCvdOlderThan 2
MaxThreads 1
MaxFileSize 500M
MaxScanSize 1024M
StreamMaxLength 500M
MaxFiles 10000
MaxRecursion 24
MaxScanTime 180000
AlertExceedsMax yes
AlertEncrypted yes
AlertOLE2Macros yes
ScanArchive yes
ScanPDF yes
ScanOLE2 yes
ScanXMLDOCS yes
ConcurrentDatabaseReload no
ExitOnOOM yes
ReadTimeout 180
""".strip() + "\n", encoding="ascii")

    print("PINNED_SIGNATURES=PASS", flush=True)

    os.execvp("clamd", [
        "clamd",
        "--config-file=" + str(config)
    ])

def selftest():
    eicar = (
        b"X5O!P%@AP[4\\PZX54(P^)7CC)7}"
        b"$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!"
        b"$H+H*"
    )

    result = scan_stream(
        io.BytesIO(eicar),
        len(eicar),
        hashlib.sha256(eicar).hexdigest()
    )

    require(
        result.endswith(" FOUND")
        and "EICAR" in result.upper(),
        "detection_failed"
    )

    print("EICAR_DETECTION=PASS")

    data = b"OBRPORTAL CLEAN CONTROL AFTER DETECTION"

    result = scan_stream(
        io.BytesIO(data),
        len(data),
        hashlib.sha256(data).hexdigest()
    )

    require(result == "stream: OK", "clean_control_failed")

    print("CLEAN_AFTER_DETECTION=PASS")

def main():
    mode = sys.argv[1]

    if mode == "serve":
        serve()

    elif mode == "probe":
        require(command(b"PING") == "PONG", "not_ready")
        print(version())

    elif mode == "selftest":
        selftest()

    elif mode == "scan":
        receipt = clean_scan(
            sys.stdin.buffer,
            int(sys.argv[2]),
            sys.argv[3]
        )

        print(json.dumps(receipt, separators=(",", ":")))

    else:
        raise RuntimeError("unknown_mode")

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        code = str(exc)

        if not re.fullmatch(r"[a-z_]{1,80}", code):
            code = "scanner_unavailable"

        print("SCANNER_ERROR=" + code, file=sys.stderr)
        raise SystemExit(2)