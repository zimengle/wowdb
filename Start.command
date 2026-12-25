#!/bin/zsh
set -eu
cd -- "${0:A:h}"

if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))'; then
    echo '需要 Python 3.9 或更高版本。可在终端运行 xcode-select --install 安装命令行工具。' >&2
    exit 1
fi

if [[ ! -s data/wow_full_database.db ]]; then
    echo '首次启动，正在读取本机无限服客户端并建立数据库…'
    python3 -X utf8 -u build_db.py
fi

exec python3 -X utf8 -u server.py --open --sync-tips
