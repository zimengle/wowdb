#!/bin/zsh
# Also used by the two launcher scripts in a release.
set -eu
mode=$1
arch=$(uname -m)
[[ "$arch" != arm64 ]] || arch=aarch64
target="$arch-apple-darwin"
while read -r name digest url; do
    if [[ "$name" == "$target" ]]; then break; fi
done < packaging/runtimes.txt
[[ "$name" == "$target" && ${#digest} == 64 ]] || { echo '不支持此处理器。'; exit 1; }

cache=runtime
if [[ "$mode" == build ]]; then
    cache=.build-cache
    mkdir -p "$cache"
fi
archive="$cache/$digest.tar.gz"
dest="$cache/python-${digest[1,16]}"
if [[ ! -f "$dest/.ready" || ! -x "$dest/python/bin/python3" ]]; then
    if [[ "$mode" == build && ! -f "$archive" ]]; then
        echo '首次构建，正在下载 Mac 构建环境…'
        /usr/bin/curl -fL --retry 3 -C - "$url" -o "$archive.part"
        mv -f "$archive.part" "$archive"
    fi
    echo '正在校验并准备便携运行环境…'
    if ! echo "$digest  $archive" | /usr/bin/shasum -a 256 -c -; then
        echo "运行环境缺失或损坏，请重新解压发布包。构建者可移走 $archive 后重试。"
        exit 1
    fi
    mkdir -p "$dest"
    /usr/bin/tar -xzf "$archive" -C "$dest"
    "$dest/python/bin/python3" -I -B -c 'import sqlite3, zlib, ssl'
    touch "$dest/.ready"
fi
py="$dest/python/bin/python3"
if [[ "$mode" == build ]]; then
    exec "$py" -E -s -B -X utf8 -u packaging/release.py
fi
exec "$py" -E -s -B -X utf8 -u app/deploy.py "$mode"
