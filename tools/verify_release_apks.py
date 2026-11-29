#!/usr/bin/env python3
"""Validate release APK identity, debug flags, signatures, and checksums."""
import argparse
import glob
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import zipfile


def signing_schemes(path):
    """Find APK signing records without treating any verifier error as unsigned."""
    schemes = []
    with zipfile.ZipFile(path) as apk:
        if apk.testzip() is not None:
            raise ValueError(f"{path}: corrupt ZIP entry")
        if re.search(r"^META-INF/[^/]+\.(RSA|DSA|EC|SF)$", "\n".join(apk.namelist()), re.I | re.M):
            schemes.append("v1")
        central = apk.start_dir
    with path.open("rb") as apk:
        if central < 24:
            raise ValueError(f"{path}: invalid central directory")
        apk.seek(central - 24)
        footer = apk.read(24)
        if footer[8:] != b"APK Sig Block 42":
            return schemes
        size = struct.unpack_from("<Q", footer)[0]
        start = central - size - 8
        if size < 24 or start < 0:
            raise ValueError(f"{path}: invalid APK signing block")
        apk.seek(start)
        if struct.unpack("<Q", apk.read(8))[0] != size:
            raise ValueError(f"{path}: signing block size mismatch")
        end = central - 24
        while apk.tell() < end:
            if end - apk.tell() < 8:
                raise ValueError(f"{path}: truncated signing entry")
            length = struct.unpack("<Q", apk.read(8))[0]
            if length < 4 or length > end - apk.tell():
                raise ValueError(f"{path}: invalid signing entry length")
            identifier = struct.unpack("<I", apk.read(4))[0]
            if identifier in (0x7109871A, 0xF05368C0, 0x1B93AD61):
                schemes.append(hex(identifier))
            apk.seek(length - 4, 1)
    return schemes


def verify(path, expected_package, signing, build_tools):
    badging = subprocess.run([str(build_tools / "aapt2"), "dump", "badging", str(path)],
                             check=True, capture_output=True, text=True).stdout
    package = re.search(r"^package: name='([^']+)' versionCode='([^']+)' versionName='([^']*)'", badging, re.M)
    if package is None or package[1] != expected_package:
        raise ValueError(f"{path}: unexpected package identity")
    if re.search(r"^application-debuggable(?:\s|$)", badging, re.M):
        raise ValueError(f"{path}: DEBUGGABLE is enabled")
    schemes = signing_schemes(path)
    certificate = None
    if signing == "unsigned":
        if schemes:
            raise ValueError(f"{path}: expected unsigned APK, found {schemes}")
    else:
        result = subprocess.run([str(build_tools / "apksigner"), "verify", "--verbose", "--print-certs", str(path)],
                                check=True, capture_output=True, text=True).stdout
        if "android debug" in result.lower():
            raise ValueError(f"{path}: Android Debug certificate is forbidden")
        fingerprint = re.search(r"Signer #1 certificate SHA-256 digest: ([0-9a-fA-F]+)", result)
        if not schemes or fingerprint is None:
            raise ValueError(f"{path}: no verified signing certificate")
        certificate = fingerprint[1].lower()
    with path.open("rb") as apk:
        digest = hashlib.file_digest(apk, "sha256").hexdigest()
    return {"file": str(path), "package": package[1], "versionCode": package[2],
            "versionName": package[3], "debuggable": False, "signing": signing,
            "certificateSha256": certificate, "sha256": digest, "size": path.stat().st_size}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--signing", choices=("signed", "unsigned"), required=True)
    parser.add_argument("--build-tools", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("apks", nargs="+", metavar="PACKAGE=GLOB")
    args = parser.parse_args()
    tools = args.build_tools
    if tools is None:
        sdk = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
        if not sdk:
            raise ValueError("ANDROID_HOME or --build-tools is required")
        candidates = [p.parent for p in (Path(sdk) / "build-tools").glob("*/aapt2")
                      if (p.parent / "apksigner").is_file()]
        if not candidates:
            raise ValueError("Android SDK build-tools are missing")
        tools = max(candidates, key=lambda p: tuple(int(n) for n in re.findall(r"\d+", p.name)))
    records = []
    for spec in args.apks:
        package, pattern = spec.split("=", 1)
        paths = sorted(Path(p) for p in glob.glob(pattern))
        if not paths:
            raise ValueError(f"No APK found for {package}: {pattern}")
        records.extend(verify(p, package, args.signing, tools) for p in paths)
    report = {"commit": os.environ.get("GITHUB_SHA"), "apks": records}
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError, zipfile.BadZipFile) as exc:
        print(f"Release verification failed: {exc}", file=sys.stderr)
        sys.exit(1)
