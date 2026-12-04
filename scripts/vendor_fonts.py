"""CI-only helper to vendor pinned-commit open-source OFL fonts into ``assets/fonts/``.

Never run locally on authoring machines (see AGENTS.md / Rule #0).
Triggered remotely via GitHub Actions (`0_ci_verify.yml` with `vendor_assets=true`)
so that bold display fonts and emoji/symbol fallback fonts are committed directly
to the repository with full SHA256 verification and OFL license files.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

ALLOWED_HOSTS = frozenset({"raw.githubusercontent.com"})
MAX_FILE_BYTES = 5 * 1024 * 1024  # 5 MiB safety cap per vendored file
MIN_FONT_BYTES = 10_000
VALID_FONT_MAGIC: tuple[bytes, ...] = (
    b"\x00\x01\x00\x00",  # TrueType
    b"OTTO",              # OpenType CFF
    b"true",              # Apple TrueType
)
MANIFEST_FILENAME = "MANIFEST.json"

MONTSERRAT_COMMIT = "555facfb2a18c72c3c0380f0d9c0f060453a9058"
GOOGLE_FONTS_COMMIT = "ea38d571f5afd617cab890d5e86377c75ced3e99"


@dataclass(frozen=True)
class FontAssetSpec:
    filename: str
    url: str
    kind: str  # "font" | "license"
    family: str
    license_id: str


VENDORED_ASSETS: tuple[FontAssetSpec, ...] = (
    FontAssetSpec(
        filename="Montserrat-ExtraBold.ttf",
        url=f"https://raw.githubusercontent.com/JulietaUla/Montserrat/{MONTSERRAT_COMMIT}/fonts/ttf/Montserrat-ExtraBold.ttf",
        kind="font",
        family="Montserrat",
        license_id="OFL-1.1",
    ),
    FontAssetSpec(
        filename="Montserrat-Bold.ttf",
        url=f"https://raw.githubusercontent.com/JulietaUla/Montserrat/{MONTSERRAT_COMMIT}/fonts/ttf/Montserrat-Bold.ttf",
        kind="font",
        family="Montserrat",
        license_id="OFL-1.1",
    ),
    FontAssetSpec(
        filename="Montserrat-OFL.txt",
        url=f"https://raw.githubusercontent.com/JulietaUla/Montserrat/{MONTSERRAT_COMMIT}/OFL.txt",
        kind="license",
        family="Montserrat",
        license_id="OFL-1.1",
    ),
    FontAssetSpec(
        filename="NotoEmoji-Variable.ttf",
        url=f"https://raw.githubusercontent.com/google/fonts/{GOOGLE_FONTS_COMMIT}/ofl/notoemoji/NotoEmoji%5Bwght%5D.ttf",
        kind="font",
        family="Noto Emoji",
        license_id="OFL-1.1",
    ),
    FontAssetSpec(
        filename="NotoEmoji-OFL.txt",
        url=f"https://raw.githubusercontent.com/google/fonts/{GOOGLE_FONTS_COMMIT}/ofl/notoemoji/OFL.txt",
        kind="license",
        family="Noto Emoji",
        license_id="OFL-1.1",
    ),
    FontAssetSpec(
        filename="NotoSansSymbols2-Regular.ttf",
        url=f"https://raw.githubusercontent.com/google/fonts/{GOOGLE_FONTS_COMMIT}/ofl/notosanssymbols2/NotoSansSymbols2-Regular.ttf",
        kind="font",
        family="Noto Sans Symbols 2",
        license_id="OFL-1.1",
    ),
    FontAssetSpec(
        filename="NotoSansSymbols2-OFL.txt",
        url=f"https://raw.githubusercontent.com/google/fonts/{GOOGLE_FONTS_COMMIT}/ofl/notosanssymbols2/OFL.txt",
        kind="license",
        family="Noto Sans Symbols 2",
        license_id="OFL-1.1",
    ),
)


def _safe_target(output_dir: Path, filename: str) -> Path:
    base_name = os.path.basename(filename)
    if base_name != filename or not base_name or base_name in (".", ".."):
        raise ValueError(f"Unsafe font filename: {filename!r}")
    root = output_dir.resolve()
    dest = (root / base_name).resolve()
    if not str(dest).startswith(str(root) + os.sep):
        raise ValueError(f"Resolved path escapes output directory: {dest}")
    return dest


def _validate_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
        raise ValueError(f"Blocked non-allowlisted download URL: {url}")


def _validate_content(spec: FontAssetSpec, data: bytes) -> None:
    if len(data) > MAX_FILE_BYTES:
        raise ValueError(f"{spec.filename} exceeds max allowed size ({MAX_FILE_BYTES} bytes).")
    if spec.kind == "font":
        if len(data) < MIN_FONT_BYTES:
            raise ValueError(f"{spec.filename} is too small ({len(data)} bytes) to be a valid font.")
        if data[:4] not in VALID_FONT_MAGIC:
            raise ValueError(f"{spec.filename} has invalid font magic bytes: {data[:4]!r}")
    elif spec.kind == "license":
        text = data.decode("utf-8")
        if "SIL OPEN FONT LICENSE" not in text.upper():
            raise ValueError(f"{spec.filename} does not contain SIL Open Font License text.")
    else:
        raise ValueError(f"Unknown asset kind: {spec.kind}")


def _download_capped(url: str, timeout_sec: float = 30.0) -> bytes:
    _validate_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": "TrapBlock-CI-FontVendor/1.0"})
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = resp.read(65_536)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_FILE_BYTES:
                raise ValueError(f"Download from {url} exceeded {MAX_FILE_BYTES} bytes cap.")
            chunks.append(chunk)
    return b"".join(chunks)


def fetch_and_vendor(output_dir: Path) -> dict[str, object]:
    """Download all pinned font assets into ``output_dir`` and write MANIFEST.json."""
    output_dir.mkdir(parents=True, exist_ok=True)
    entries: list[dict[str, object]] = []
    for spec in VENDORED_ASSETS:
        data = _download_capped(spec.url)
        _validate_content(spec, data)
        dest = _safe_target(output_dir, spec.filename)
        dest.write_bytes(data)
        entries.append(
            {
                "filename": spec.filename,
                "family": spec.family,
                "kind": spec.kind,
                "license": spec.license_id,
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "source_url": spec.url,
            }
        )
        print(f"Vendored {spec.filename} ({len(data):,} bytes)")

    manifest: dict[str, object] = {
        "schema_version": "1.0.0",
        "assets": entries,
    }
    manifest_path = _safe_target(output_dir, MANIFEST_FILENAME)
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest


def verify_vendored(output_dir: Path) -> list[str]:
    """Verify vendored font binaries, license texts, and MANIFEST.json SHA256 digests."""
    errors: list[str] = []
    manifest_path = _safe_target(output_dir, MANIFEST_FILENAME)
    if not manifest_path.is_file():
        return [f"Missing {manifest_path}. Run CI workflow with vendor_assets=true."]

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    by_name = {entry["filename"]: entry for entry in manifest.get("assets", [])}
    for spec in VENDORED_ASSETS:
        dest = _safe_target(output_dir, spec.filename)
        if not dest.is_file():
            errors.append(f"Missing vendored file: {dest}")
            continue
        if spec.filename not in by_name:
            errors.append(f"Missing MANIFEST entry for {spec.filename}")
            continue
        data = dest.read_bytes()
        try:
            _validate_content(spec, data)
        except ValueError as exc:
            errors.append(str(exc))
            continue
        actual_sha = hashlib.sha256(data).hexdigest()
        expected_sha = by_name[spec.filename].get("sha256")
        if actual_sha != expected_sha:
            errors.append(f"SHA256 mismatch for {spec.filename}: expected {expected_sha}, got {actual_sha}")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Vendor or verify pinned OFL fonts in assets/fonts/.")
    parser.add_argument("--output-dir", type=Path, default=Path("assets/fonts"))
    parser.add_argument("--fetch", action="store_true", help="Download pinned fonts and write MANIFEST.json.")
    parser.add_argument("--verify", action="store_true", help="Verify vendored fonts and SHA256 hashes.")
    args = parser.parse_args(argv)

    if not args.fetch and not args.verify:
        parser.error("Specify --fetch and/or --verify.")

    if args.fetch:
        fetch_and_vendor(args.output_dir)

    if args.verify:
        errors = verify_vendored(args.output_dir)
        if errors:
            for err in errors:
                print(f"ERROR: {err}", file=sys.stderr)
            return 1
        print(f"OK: Verified {len(VENDORED_ASSETS)} vendored font/license files in {args.output_dir}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
