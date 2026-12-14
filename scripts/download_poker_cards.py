"""Download poker card images referenced by the local Bilibili HTML dump.

The source file in this project is `牌库.txt`. It contains both rendered HTML
image tags and escaped server-rendered JSON, so this script extracts both.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable


DEFAULT_SOURCE = "牌库.txt"
DEFAULT_OUTPUT_DIR = Path("out") / "legacy_poker_cards"
ARTICLE_PATH = "/bfs/article/"
INTRO_IMAGE_COUNT = 4
RANK_ORDER = ("A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K")
SUIT_ORDER = ("S", "H", "C", "D")
CARD_CODES = [f"{rank}{suit}" for suit in SUIT_ORDER for rank in RANK_ORDER] + ["SJ", "BJ"]
IMAGE_RE = re.compile(r"(?:https?://|//)[^\"'<>\\\s)]+", re.IGNORECASE)
IMAGE_EXT_RE = re.compile(r"\.(?:jpg|jpeg|png|webp)$", re.IGNORECASE)


@dataclass(frozen=True)
class ImageRecord:
    index: int
    key: str
    extension: str
    urls: tuple[str, ...]


@dataclass(frozen=True)
class DownloadItem:
    source_index: int
    asset_index: int
    card_code: str | None
    filename: str
    urls: tuple[str, ...]


def read_text(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def normalize_dump_text(text: str) -> str:
    text = html.unescape(text)
    replacements = {
        "\\u002F": "/",
        "\\u002f": "/",
        "\\/": "/",
        "\\u003A": ":",
        "\\u003a": ":",
        "\\u0026": "&",
    }
    for old, new in replacements.items():
        text = text.replace(old, new)
    return text


def strip_bilibili_resize_suffix(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    path = parsed.path
    if "@" in path:
        path = path.split("@", 1)[0]
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


def normalize_url(raw_url: str) -> str | None:
    url = raw_url.strip().rstrip(".,;")
    if url.startswith("//"):
        url = "https:" + url
    url = strip_bilibili_resize_suffix(url)
    parsed = urllib.parse.urlsplit(url)
    if ARTICLE_PATH not in parsed.path:
        return None
    if not IMAGE_EXT_RE.search(parsed.path):
        return None
    return urllib.parse.urlunsplit(("https", parsed.netloc, parsed.path, "", ""))


def fallback_urls(url: str) -> list[str]:
    parsed = urllib.parse.urlsplit(url)
    urls = [url]
    if parsed.netloc.endswith(".hdslb.com"):
        for host in ("i0.hdslb.com", "i1.hdslb.com", "i2.hdslb.com"):
            candidate = urllib.parse.urlunsplit(("https", host, parsed.path, "", ""))
            if candidate not in urls:
                urls.append(candidate)
    return urls


def extract_article_images(text: str) -> list[ImageRecord]:
    normalized = normalize_dump_text(text)
    by_key: dict[str, list[str]] = {}
    order: list[str] = []

    for match in IMAGE_RE.finditer(normalized):
        url = normalize_url(match.group(0))
        if not url:
            continue
        parsed = urllib.parse.urlsplit(url)
        key = Path(parsed.path).name
        if key not in by_key:
            by_key[key] = []
            order.append(key)
        for candidate in fallback_urls(url):
            if candidate not in by_key[key]:
                by_key[key].append(candidate)

    records: list[ImageRecord] = []
    for index, key in enumerate(order, start=1):
        extension = Path(key).suffix.lower() or ".jpg"
        records.append(ImageRecord(index=index, key=key, extension=extension, urls=tuple(by_key[key])))
    return records


def safe_filename_prefix(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", value).strip("_")


def build_download_items(
    records: Iterable[ImageRecord],
    *,
    cards_only: bool = True,
    skip_intro: int = INTRO_IMAGE_COUNT,
) -> list[DownloadItem]:
    selected = list(records)
    if cards_only:
        selected = selected[skip_intro:]

    items: list[DownloadItem] = []
    for asset_index, record in enumerate(selected, start=1):
        card_code = CARD_CODES[asset_index - 1] if cards_only and asset_index <= len(CARD_CODES) else None
        if card_code:
            filename = f"{card_code}{record.extension}"
        else:
            stem = Path(record.key).stem[:12]
            filename = f"{asset_index:03d}_{safe_filename_prefix(stem)}{record.extension}"
        items.append(
            DownloadItem(
                source_index=record.index,
                asset_index=asset_index,
                card_code=card_code,
                filename=filename,
                urls=record.urls,
            )
        )
    return items


def ensure_stdout_utf8() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")


def download_one(
    item: DownloadItem,
    output_dir: Path,
    *,
    timeout: float,
    overwrite: bool,
    delay: float,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    target = output_dir / item.filename
    if target.exists() and target.stat().st_size > 0 and not overwrite:
        return {
            "status": "skipped",
            "file": str(target),
            "cardCode": item.card_code,
            "sourceIndex": item.source_index,
            "url": item.urls[0],
        }

    errors: list[str] = []
    for url in item.urls:
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (compatible; RicePokerCardCrawler/1.0)",
                "Referer": "https://www.bilibili.com/",
                "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                payload = response.read()
                if not payload:
                    raise OSError("empty response body")
                part = target.with_suffix(target.suffix + ".part")
                part.write_bytes(payload)
                part.replace(target)
                if delay:
                    time.sleep(delay)
                return {
                    "status": "downloaded",
                    "file": str(target),
                    "bytes": len(payload),
                    "cardCode": item.card_code,
                    "sourceIndex": item.source_index,
                    "url": url,
                }
        except (OSError, urllib.error.URLError, urllib.error.HTTPError) as exc:
            errors.append(f"{url}: {exc}")

    return {
        "status": "failed",
        "file": str(target),
        "cardCode": item.card_code,
        "sourceIndex": item.source_index,
        "url": item.urls[0] if item.urls else None,
        "errors": errors,
    }


def write_manifest(output_dir: Path, source: Path, items: list[DownloadItem], results: list[dict[str, Any]]) -> None:
    manifest = {
        "source": str(source),
        "outputDir": str(output_dir),
        "count": len(items),
        "downloaded": sum(1 for result in results if result["status"] == "downloaded"),
        "skipped": sum(1 for result in results if result["status"] == "skipped"),
        "failed": sum(1 for result in results if result["status"] == "failed"),
        "items": results,
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")


def crawl_cards(
    source: Path,
    output_dir: Path,
    *,
    cards_only: bool = True,
    skip_intro: int = INTRO_IMAGE_COUNT,
    overwrite: bool = False,
    dry_run: bool = False,
    timeout: float = 20.0,
    delay: float = 0.1,
) -> dict[str, Any]:
    records = extract_article_images(read_text(source))
    items = build_download_items(records, cards_only=cards_only, skip_intro=skip_intro)
    if dry_run:
        return {
            "ok": True,
            "source": str(source),
            "outputDir": str(output_dir),
            "extractedImages": len(records),
            "plannedDownloads": len(items),
            "items": [
                {
                    "sourceIndex": item.source_index,
                    "assetIndex": item.asset_index,
                    "cardCode": item.card_code,
                    "filename": item.filename,
                    "url": item.urls[0],
                }
                for item in items
            ],
        }

    results = [
        download_one(item, output_dir, timeout=timeout, overwrite=overwrite, delay=delay)
        for item in items
    ]
    write_manifest(output_dir, source, items, results)
    failed = [result for result in results if result["status"] == "failed"]
    return {
        "ok": not failed,
        "source": str(source),
        "outputDir": str(output_dir),
        "extractedImages": len(records),
        "plannedDownloads": len(items),
        "downloaded": sum(1 for result in results if result["status"] == "downloaded"),
        "skipped": sum(1 for result in results if result["status"] == "skipped"),
        "failed": len(failed),
        "manifest": str(output_dir / "manifest.json"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Download poker card images from 牌库.txt.")
    parser.add_argument("--source", default=DEFAULT_SOURCE, help="HTML/text source file")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR), help="download directory")
    parser.add_argument("--all", action="store_true", help="download every article image, including cover/overview")
    parser.add_argument("--skip-intro", type=int, default=INTRO_IMAGE_COUNT, help="leading non-card images to skip")
    parser.add_argument("--overwrite", action="store_true", help="redownload existing files")
    parser.add_argument("--dry-run", action="store_true", help="only print the download plan")
    parser.add_argument("--timeout", type=float, default=20.0, help="per-request timeout in seconds")
    parser.add_argument("--delay", type=float, default=0.1, help="delay after each successful download")
    args = parser.parse_args(argv)

    ensure_stdout_utf8()
    result = crawl_cards(
        Path(args.source),
        Path(args.output_dir),
        cards_only=not args.all,
        skip_intro=args.skip_intro,
        overwrite=args.overwrite,
        dry_run=args.dry_run,
        timeout=args.timeout,
        delay=args.delay,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

