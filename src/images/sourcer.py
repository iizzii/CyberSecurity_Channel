"""Stage 4: Licensed image sourcing (Wikimedia Commons) + Data Card fallback."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from PIL import Image, ImageDraw, ImageFont

ALLOWED_LICENSES = {"cc0", "public domain", "cc by", "cc-by", "cc by-sa", "cc-by-sa"}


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
            img_url = info.get("thumburl") or info.get("url")
            if not img_url or not _is_allowed_license(lic):
                continue
            h = hashlib.sha256(img_url.encode("utf-8")).hexdigest()[:16]
            out_path = cache_dir / f"{h}.jpg"
            if not out_path.exists():
                img_req = Request(img_url, headers={"User-Agent": "News246Bot/1.0"})
                with urlopen(img_req, timeout=timeout) as r:
                    out_path.write_bytes(r.read())
            results.append(VerifiedImage(path=out_path, source_url=img_url, author=author[:80], license_name=lic))
            if len(results) >= limit:
                break
    except Exception:
        pass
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
    font = ImageFont.load_default()
    draw.rectangle([80, 360, size[0] - 80, 372], fill=accent_hex)
    draw.text((80, 420), headline[:60], fill=(255, 255, 255), font=font)
    draw.text((80, 500), f"Source: {source_name}", fill=(180, 195, 215), font=font)
    img.save(out_path, quality=92)
    return VerifiedImage(
        path=out_path,
        source_url="generated://data-card",
        author=source_name,
        license_name="Generated Data Card",
        is_data_card=True,
    )
