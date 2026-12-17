# -*- coding: utf-8 -*-
"""下载原生 .spk 需要的 Linux 二进制（OpenList / rclone），按 CPU 架构分目录。

用法：python spk/fetch_bins.py
产物：spk/_bins/{amd64,arm64,armv7}/{openlist,rclone}

不猜版本号：从 GitHub 官方 release API 读取最新 tag 与资产名，
并把实际下载的文件名/大小/SHA256 写入 spk/_bins/MANIFEST.json。
"""
import hashlib
import io
import json
import os
import tarfile
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "_bins")
CACHE = os.path.join(HERE, "_cache")
API = {
    "openlist": "https://api.github.com/repos/OpenListTeam/OpenList/releases/latest",
    "rclone": "https://api.github.com/repos/rclone/rclone/releases/latest",
}

# 架构目录 -> (OpenList 资产名模板, rclone 资产名模板)
ARCH_ASSETS = {
    "amd64": ("openlist-linux-amd64.tar.gz", "rclone-{ver}-linux-amd64.zip"),
    "arm64": ("openlist-linux-arm64.tar.gz", "rclone-{ver}-linux-arm64.zip"),
    "armv7": ("openlist-linux-arm-7.tar.gz", "rclone-{ver}-linux-arm-v7.zip"),
}


def get(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": "QuarkBackup-SPK-Builder"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def latest_assets():
    out = {}
    for kind, url in API.items():
        d = json.loads(get(url).decode("utf-8"))
        out[kind] = {
            "tag": d["tag_name"],
            "assets": {a["name"]: a["browser_download_url"] for a in d["assets"]},
        }
        print("[%s] latest = %s" % (kind, d["tag_name"]))
    return out


def download(url, path):
    if os.path.isfile(path) and os.path.getsize(path) > 1024 * 1024:
        print("  cached  %s (%.1f MB)" % (os.path.basename(path), os.path.getsize(path) / 1048576))
        return open(path, "rb").read()
    print("  download %s" % os.path.basename(path))
    data = get(url, timeout=300)
    with open(path, "wb") as f:
        f.write(data)
    return data


def extract_openlist(data, dest):
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as t:
        for m in t.getmembers():
            if m.isfile() and os.path.basename(m.name) in ("openlist", "alist"):
                raw = t.extractfile(m).read()
                with open(dest, "wb") as f:
                    f.write(raw)
                os.chmod(dest, 0o755)
                return len(raw)
    raise RuntimeError("openlist 归档里没找到可执行文件")


def extract_rclone(data, dest):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for n in z.namelist():
            if n.endswith("/rclone") and not n.endswith(".exe"):
                raw = z.read(n)
                with open(dest, "wb") as f:
                    f.write(raw)
                os.chmod(dest, 0o755)
                return len(raw)
    raise RuntimeError("rclone 归档里没找到可执行文件")


def main():
    os.makedirs(CACHE, exist_ok=True)
    info = latest_assets()
    rver = info["rclone"]["tag"].lstrip("v")
    manifest = {"sources": {}, "files": {}}
    for kind, v in info.items():
        manifest["sources"][kind] = v["tag"]

    for arch, (ol_name, rc_tpl) in ARCH_ASSETS.items():
        d = os.path.join(OUT, arch)
        os.makedirs(d, exist_ok=True)
        rc_name = rc_tpl.format(ver=rver)
        for kind, name, extractor, target in (
            ("openlist", ol_name, extract_openlist, os.path.join(d, "openlist")),
            ("rclone", rc_name, extract_rclone, os.path.join(d, "rclone")),
        ):
            url = info[kind]["assets"].get(name)
            if not url:
                raise SystemExit("缺少官方资产：%s（%s %s）" % (name, kind, info[kind]["tag"]))
            data = download(url, os.path.join(CACHE, name))
            size = extractor(data, target)
            sha = hashlib.sha256(open(target, "rb").read()).hexdigest()
            manifest["files"]["%s/%s" % (arch, os.path.basename(target))] = {
                "asset": name, "bytes": size, "sha256": sha,
            }
            print("  -> %s/%s  %.1f MB  sha256=%s" %
                  (arch, os.path.basename(target), size / 1048576, sha[:16]))

    with open(os.path.join(OUT, "MANIFEST.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print("完成：%s" % OUT)


if __name__ == "__main__":
    main()
