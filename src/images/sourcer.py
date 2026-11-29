"""Stage 4: Licensed image sourcing (Wikimedia Commons) + Data Card fallback."""

from __future__ import annotations

import hashlib
import json
import textwrap
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

from PIL import Image, ImageDraw, ImageFont

ALLOWED_LICENSES = {"cc0", "public domain", "cc by", "cc-by", "cc by-sa", "cc-by-sa"}
_ALLOWED_IMAGE_HOSTS = ("upload.wikimedia.org", "commons.wikimedia.org")


@dataclass
class VerifiedImage:
    path: Path
    source_url: str
    author: str
    license_name: str
    is_data_card: bool = False


def _is_allowed_license(lic: str) -> bool:
    low = lic.lower()
    return any(tok in low for tok in ALLOWED_LICENSES)


def _load_font(size: int, *, prefer_devanagari: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    deva_fonts = [
        Path("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf"),
        Path("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf"),
        Path("/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf"),
    ]
    latin_fonts = [
        Path("/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
    ]
    candidates = [*deva_fonts, *latin_fonts] if prefer_devanagari else [*latin_fonts, *deva_fonts]
    for candidate in candidates:
        if candidate.exists():
            try:
                return ImageFont.truetype(str(candidate), size)
            except OSError:
                continue
    return ImageFont.load_default()


def search_wikimedia_commons(
    query: str,
    cache_dir: Path = Path("cache/images"),
    limit: int = 3,
    timeout: float = 10.0,
) -> list[VerifiedImage]:
    """Search Wikimedia Commons for openly licensed images matching `query`."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    params = urlencode({
        "action": "query",
        "generator": "search",
        "gsrsearch": f"{query} filetype:bitmap",
        "gsrnamespace": 6,
        "gsrlimit": limit * 2,
        "prop": "imageinfo",
        "iiprop": "url|extmetadata",
        "iiurlwidth": 1080,
        "format": "json",
    })
    url = f"https://commons.wikimedia.org/w/api.php?{params}"
    results: list[VerifiedImage] = []
    try:
        req = Request(url, headers={"User-Agent": "News246Bot/1.0"})
        with urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        pages = (data.get("query") or {}).get("pages") or {}
        for page in pages.values():
            infos = page.get("imageinfo") or []
            if not infos:
                continue
            info = infos[0]
            meta = info.get("extmetadata") or {}
            lic = (meta.get("LicenseShortName") or {}).get("value", "")
            author = (meta.get("Artist") or {}).get("value", "Wikimedia Commons")
            img_url = str(info.get("thumburl") or info.get("url") or "").strip()
            parsed = urlparse(img_url)
            if (
                not img_url
                or parsed.scheme != "https"
                or parsed.hostname not in _ALLOWED_IMAGE_HOSTS
                or not _is_allowed_license(lic)
            ):
                continue
            h = hashlib.sha256(img_url.encode("utf-8")).hexdigest()[:16]
            out_path = cache_dir / f"{h}.jpg"
            if not out_path.exists():
                img_req = Request(img_url, headers={"User-Agent": "News246Bot/1.0"})
                with urlopen(img_req, timeout=timeout) as r:
                    raw = r.read(15 * 1024 * 1024)
                out_path.write_bytes(raw)
                # Verify downloaded bytes decode as a real image (guards FFmpeg against HTML error pages)
                try:
                    with Image.open(out_path) as im:
                        im.convert("RGB").save(out_path, format="JPEG", quality=92)
                except Exception:
                    out_path.unlink(missing_ok=True)
                    continue
            results.append(VerifiedImage(path=out_path, source_url=img_url, author=author[:80], license_name=lic))
            if len(results) >= limit:
                break
    except Exception:
        return results
    return results


def generate_data_card(
    headline: str,
    source_name: str,
    accent_hex: str,
    out_path: Path,
    size: tuple[int, int] = (1080, 1920),
) -> VerifiedImage:
    """Generate a clean branded data card fallback when no licensed photo is available."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", size, (15, 20, 32))
    draw = ImageDraw.Draw(img)
    use_hi = any("\u0900" <= ch <= "\u097f" for ch in headline)
    title_font = _load_font(56, prefer_devanagari=use_hi)
    sub_font = _load_font(32, prefer_devanagari=False)
    draw.rectangle([80, 340, size[0] - 80, 354], fill=accent_hex)
    lines = textwrap.wrap(headline[:120], width=24)[:4]
    y = 400
    for line in lines:
        draw.text((80, y), line, fill=(255, 255, 255), font=title_font)
        y += 72
    draw.text((80, y + 28), f"Source: {source_name}", fill=(180, 195, 215), font=sub_font)
    img.save(out_path, quality=92)
    return VerifiedImage(
        path=out_path,
        source_url="generated://data-card",
        author=source_name,
        license_name="Generated Data Card",
        is_data_card=True,
    )
