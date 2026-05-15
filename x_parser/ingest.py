from __future__ import annotations

import os
import re
import shutil
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

from .json_loaders import parse_x_export_body
from .media_index import MediaIndex, build_media_index
from .pgp_io import is_empty_responsive_body, strip_cleartext_signed_body
from .readme_catalog import RecordTypeInfo, parse_readme_contents
from .record_registry import build_record_profiles


@dataclass
class Dataset:
    stem: str
    source_path: str
    source_relpath: str
    description: str
    empty: bool
    parsed_ok: bool
    error: str | None
    data: object | None


@dataclass
class ProductionLoad:
    root_dir: str
    extracted_temp_dir: str | None
    readme_text: str | None
    catalog: dict[str, RecordTypeInfo]
    datasets: dict[str, Dataset]
    media_index: MediaIndex


ACCOUNT_PREFIX_RE = re.compile(r"^(?P<account>\d+)-(?P<stem>.+)$")

def _dig(obj: object, path: list[str]) -> object | None:
    cur: object = obj
    for p in path:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(p)
    return cur


def _is_effectively_empty(stem: str, data: object | None) -> bool:
    """
    Determine whether a parsed dataset contains any meaningful records.

    This complements `is_empty_responsive_body()` which only detects literal empty bodies like `[]`.
    """
    if data is None:
        return True
    if isinstance(data, list):
        if len(data) == 0:
            return True
        # Lists with only empty dicts are effectively empty.
        if all(isinstance(x, dict) and not x for x in data):
            return True
        # Some datasets are a JSON array containing a single wrapper object with an empty payload.
        if stem in ("account-label", "expanded-profile", "verified-organization") and len(data) == 1:
            only = data[0]
            if isinstance(only, dict) and len(only) == 1:
                only_val = next(iter(only.values()))
                if isinstance(only_val, dict) and not only_val:
                    return True
        return False
    if isinstance(data, dict):
        if not data:
            return True

        # Simple "wrapper object with empty payload" records.
        if stem in ("account-label", "expanded-profile", "verified-organization"):
            # e.g. {"accountLabel": {}}
            if len(data) == 1:
                only_val = next(iter(data.values()))
                if isinstance(only_val, dict) and not only_val:
                    return True
            return False

        if stem == "ads-revenue-sharing":
            # e.g. {"adsRevenueSharing": {"payoutHistory": []}}
            ph = _dig(data, ["adsRevenueSharing", "payoutHistory"])
            return isinstance(ph, list) and len(ph) == 0

        if stem == "key-registry":
            # Consider empty if both device lists are empty, even if userId is present.
            a = _dig(data, ["keyRegistryData", "registeredDevices", "deviceMetadataList"])
            b = _dig(data, ["keyRegistryData", "deregisteredDevices", "deRegisteredDeviceMetadataList"])
            return isinstance(a, list) and len(a) == 0 and isinstance(b, list) and len(b) == 0

        return False
    return False


def _source_relpath(root: Path, txt: Path) -> str:
    try:
        rel = txt.resolve().relative_to(root.resolve())
        return str(rel).replace("\\", "/")
    except Exception:
        return txt.name.replace("\\", "/")


def extract_zip_to_temp(zip_path: str) -> str:
    temp_dir = tempfile.mkdtemp(prefix="xparser_prod_")
    with zipfile.ZipFile(zip_path, "r") as z:
        z.extractall(temp_dir)
    return temp_dir


def discover_production_root(path: str) -> tuple[str, str | None]:
    """
    Accept zip or directory. Returns (root_dir, extracted_temp_dir?)
    """
    p = Path(path)
    if p.is_file() and p.suffix.lower() == ".zip":
        temp_dir = extract_zip_to_temp(str(p))
        root = Path(temp_dir)
        # Many productions are a single top-level directory in the ZIP.
        subdirs = [d for d in root.iterdir() if d.is_dir()]
        txts = list(root.glob("*.txt"))
        if len(subdirs) == 1 and not txts:
            return str(subdirs[0]), temp_dir
        return temp_dir, temp_dir
    if p.is_dir():
        # If user selects the parent folder that contains exactly one production dir, prefer the child.
        subdirs = [d for d in p.iterdir() if d.is_dir()]
        txts = list(p.glob("*.txt"))
        if len(subdirs) == 1 and not txts:
            return str(subdirs[0]), None
        return str(p), None
    raise ValueError(f"Not a zip or directory: {path}")


def read_text_if_exists(path: Path) -> str | None:
    if not path.exists() or not path.is_file():
        return None
    return path.read_text(encoding="utf-8", errors="replace")


def load_production(path: str) -> ProductionLoad:
    root_dir, extracted_temp_dir = discover_production_root(path)
    root = Path(root_dir)

    readme_text = None
    # prefer README at root, else any README.txt
    rt = read_text_if_exists(root / "README.txt")
    if rt:
        readme_text = rt
    else:
        for cand in root.rglob("README.txt"):
            readme_text = read_text_if_exists(cand)
            if readme_text:
                break

    catalog = parse_readme_contents(readme_text or "")
    profiles = build_record_profiles(list(catalog.keys()))

    datasets: dict[str, Dataset] = {}

    # Index actual files under root; support accountID-stem.txt naming.
    for txt in root.rglob("*.txt"):
        name = txt.name
        if name.lower() == "readme.txt":
            continue
        stem = txt.stem
        m = ACCOUNT_PREFIX_RE.match(stem)
        if m:
            stem = m.group("stem")

        info = catalog.get(stem)
        desc = info.description if info else ""

        raw = txt.read_text(encoding="utf-8", errors="replace")
        sp = str(txt)
        srel = _source_relpath(root, txt)
        strip = strip_cleartext_signed_body(raw)
        if not strip.ok:
            datasets[stem] = Dataset(
                stem=stem,
                source_path=sp,
                source_relpath=srel,
                description=desc,
                empty=False,
                parsed_ok=False,
                error=strip.error,
                data=None,
            )
            continue
        body = strip.body
        empty = is_empty_responsive_body(body)
        if empty:
            datasets[stem] = Dataset(
                stem=stem,
                source_path=sp,
                source_relpath=srel,
                description=desc,
                empty=True,
                parsed_ok=True,
                error=None,
                data=[],
            )
            continue

        parsed = parse_x_export_body(body)
        empty2 = (not parsed.ok) or _is_effectively_empty(stem, parsed.data)
        datasets[stem] = Dataset(
            stem=stem,
            source_path=sp,
            source_relpath=srel,
            description=desc,
            empty=empty2,
            parsed_ok=parsed.ok,
            error=parsed.error,
            data=parsed.data,
        )

    # Ensure every README-listed stem appears even if missing on disk
    for stem, info in catalog.items():
        if stem not in datasets:
            datasets[stem] = Dataset(
                stem=stem,
                source_path="(not present in production)",
                source_relpath="(not present in production)",
                description=info.description,
                empty=True,
                parsed_ok=True,
                error=None,
                data=[],
            )

    media_index = build_media_index(root_dir)

    return ProductionLoad(
        root_dir=root_dir,
        extracted_temp_dir=extracted_temp_dir,
        readme_text=readme_text,
        catalog=catalog,
        datasets=datasets,
        media_index=media_index,
    )


def cleanup_production_load(load: ProductionLoad) -> None:
    if load.extracted_temp_dir and os.path.isdir(load.extracted_temp_dir):
        shutil.rmtree(load.extracted_temp_dir, ignore_errors=True)

