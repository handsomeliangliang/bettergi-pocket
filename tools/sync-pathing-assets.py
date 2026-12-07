#!/usr/bin/env python3
"""
Cross-platform (macOS/Linux/Windows) script to download and synchronize
BetterGI Pocket pathing assets into app/src/main/assets/pathing/.

Matches tools/prepare-ci-pathing-assets.ps1 and tools/sync-pathing-assets.ps1.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

MAP_VERSION = "1.0.26"
MAP_SHA256 = "bfe9fa05e5817e2d92510a5bcb5443adab710c02fa4ef886c18df9563559b833"
MAP_NUPKG_URL = (
    f"https://api.nuget.org/v3-flatcontainer/bettergi.assets.map/"
    f"{MAP_VERSION}/bettergi.assets.map.{MAP_VERSION}.nupkg"
)
BGI_COMMIT = "4b550f1aa824b4f17877c0e7d84a1d21545b1489"
TP_URL = (
    f"https://raw.githubusercontent.com/babalae/better-genshin-impact/"
    f"{BGI_COMMIT}/BetterGenshinImpact/GameTask/AutoTrackPath/Assets/tp.json"
)
ROUTES_REPO = "https://github.com/babalae/bettergi-scripts-list.git"
ROUTES_BRANCH = "release"
ROUTES_SPARSE_PATH = "repo/pathing/地方特产"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def download_file(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading {url} -> {dest}")
    curl = shutil.which("curl")
    if curl:
        subprocess.run([curl, "-fsSL", "--retry", "3", "-o", str(dest), url], check=True)
        return
    req = urllib.request.Request(url, headers={"User-Agent": "bettergi-pocket-sync"})
    with urllib.request.urlopen(req, timeout=120) as resp, dest.open("wb") as out:
        shutil.copyfileobj(resp, out)


def matches_teyvat_asset(name: str) -> bool:
    return (
        name.endswith(".json")
        or name.endswith("_color.webp")
        or name.endswith("_gray.webp")
        or name.endswith("_gray.png")
        or name.startswith("Teyvat_0_256_SIFT.")
        or name.startswith("Teyvat_0_2048_SIFT.")
    )


def ensure_routes_checkout(ci_routes_dir: Path) -> Path:
    specialty_dir = ci_routes_dir / "repo" / "pathing" / "地方特产"
    if (ci_routes_dir / ".git").exists():
        print(f"Updating existing route checkout in {ci_routes_dir}")
        subprocess.run(
            ["git", "-C", str(ci_routes_dir), "fetch", "--depth", "1", "origin", ROUTES_BRANCH],
            check=True,
        )
        subprocess.run(
            ["git", "-C", str(ci_routes_dir), "checkout", "FETCH_HEAD"],
            check=True,
        )
    else:
        if ci_routes_dir.exists():
            shutil.rmtree(ci_routes_dir)
        ci_routes_dir.parent.mkdir(parents=True, exist_ok=True)
        print(f"Cloning specialty routes ({ROUTES_BRANCH}) into {ci_routes_dir}")
        subprocess.run(
            [
                "git",
                "clone",
                "--depth",
                "1",
                "--filter=blob:none",
                "--sparse",
                "--branch",
                ROUTES_BRANCH,
                ROUTES_REPO,
                str(ci_routes_dir),
            ],
            check=True,
        )
        subprocess.run(
            ["git", "-C", str(ci_routes_dir), "sparse-checkout", "set", ROUTES_SPARSE_PATH],
            check=True,
        )
    if not specialty_dir.is_dir():
        raise FileNotFoundError(f"Specialty routes directory missing: {specialty_dir}")
    return ci_routes_dir / "repo" / "pathing"


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync BetterGI Pocket pathing assets")
    parser.add_argument(
        "--skip-routes-update",
        action="store_true",
        help="Reuse existing .ci/routes checkout without git fetch",
    )
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parent.parent
    work_dir = repo_root / "build" / "ci-pathing"
    work_dir.mkdir(parents=True, exist_ok=True)

    nupkg_path = work_dir / f"bettergi.assets.map.{MAP_VERSION}.nupkg"
    if not nupkg_path.exists() or sha256_file(nupkg_path) != MAP_SHA256:
        download_file(MAP_NUPKG_URL, nupkg_path)
    actual_hash = sha256_file(nupkg_path)
    if actual_hash != MAP_SHA256:
        raise RuntimeError(f"BetterGI map package SHA-256 mismatch: {actual_hash} != {MAP_SHA256}")

    package_dir = work_dir / "map-package"
    src_teyvat = package_dir / "contentFiles" / "any" / "any" / "Assets" / "Map" / "Teyvat"
    if not src_teyvat.is_dir():
        print(f"Extracting {nupkg_path} -> {package_dir}")
        with zipfile.ZipFile(nupkg_path, "r") as zf:
            zf.extractall(package_dir)
    if not src_teyvat.is_dir():
        raise FileNotFoundError(f"Missing Teyvat directory in package: {src_teyvat}")

    tp_src = work_dir / "tp.json"
    if not tp_src.exists():
        download_file(TP_URL, tp_src)

    ci_routes_dir = repo_root / ".ci" / "routes"
    if args.skip_routes_update and (ci_routes_dir / "repo" / "pathing" / "地方特产").is_dir():
        route_dir = ci_routes_dir / "repo" / "pathing"
    else:
        route_dir = ensure_routes_checkout(ci_routes_dir)

    dest_root = repo_root / "app" / "src" / "main" / "assets" / "pathing"
    dest_teyvat = dest_root / "Map" / "Teyvat"
    dest_teyvat.mkdir(parents=True, exist_ok=True)

    teyvat_files = sorted(
        p for p in src_teyvat.iterdir() if p.is_file() and matches_teyvat_asset(p.name)
    )
    for src in teyvat_files:
        shutil.copy2(src, dest_teyvat / src.name)
    shutil.copy2(tp_src, dest_root / "tp.json")

    dest_routes = dest_root / "routes"
    if dest_routes.is_symlink():
        raise RuntimeError(f"Refusing to clean symlinked routes dir: {dest_routes}")
    if dest_routes.exists():
        shutil.rmtree(dest_routes)
    dest_routes.mkdir(parents=True, exist_ok=True)

    specialty_dir = route_dir / "地方特产"
    index_lines: list[str] = []
    for src in sorted(specialty_dir.rglob("*.json")):
        if not src.is_file():
            continue
        rel = src.relative_to(route_dir).as_posix()
        target = dest_routes / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
        index_lines.append(rel)

    index_lines.sort()
    (dest_root / "routes-index.txt").write_text(
        "\n".join(index_lines) + ("\n" if index_lines else ""),
        encoding="utf-8",
    )

    manifest_lines = [
        f"# 来源：{package_dir / 'contentFiles' / 'any' / 'any'}",
        f"# 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "# 相对路径\t字节数\tSHA-256",
    ]
    all_assets = sorted(
        p
        for p in dest_root.rglob("*")
        if p.is_file()
        and p.name not in {"MANIFEST.txt", "layout.json", "routes-index.txt"}
        and "routes" not in p.relative_to(dest_root).parts
    )
    for asset in all_assets:
        rel = asset.relative_to(dest_root).as_posix()
        manifest_lines.append(f"{rel}\t{asset.stat().st_size}\t{sha256_file(asset)}")
    (dest_root / "MANIFEST.txt").write_text("\n".join(manifest_lines) + "\n", encoding="utf-8")

    total_bytes = sum(p.stat().st_size for p in dest_root.rglob("*") if p.is_file())
    print(
        f"Synced {len(teyvat_files) + 1} map files and {len(index_lines)} routes "
        f"({total_bytes / (1024 * 1024):.1f} MiB) -> {dest_root}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
