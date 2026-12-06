# WoW DataForge — 魔兽世界全量八大板块本地数据提取桌面工作台

**WoW DataForge** 是一款面向 **macOS** 与 **Windows** 双平台的本地离线数据提取与导出桌面工作台，采用 **Electron + React (Vite + TypeScript) + 纯标准库 Python 3 后端引擎**，用于从《魔兽世界》（经典怀旧服 / 周年服 / 泰坦服等）本地客户端 `Data/data` 存储、已解包 `.db2` 文件及可选 `Cache/WDB` 缓存目录中提取结构化数据，并导出为统一 **Wowhead 八大核心板块 Schema** 的 `SQLite (.db)`、`JSON` 与 `CSV (UTF-8 BOM)`，供后续搭建 Web 数据库与制造业套利分析直接使用。

> **纯本地只读合规声明**：本工具仅以只读方式读取磁盘上的静态客户端文件与本地缓存，严禁注入运行中的游戏进程、严禁读取游戏内存、严禁任何自动化按键或模拟操作。

---

## 核心特性

1. **跨平台桌面端与原生系统集成**
   - 调用操作系统原生目录选择器，完整兼容含空格路径（如 `/Applications/World of Warcraft/Data/data`）、Windows 盘符反斜杠路径（如 `C:\Program Files (x86)\World of Warcraft\Data\data`）及中文路径。
   - 一键“打开输出文件夹”支持 macOS Finder (`open`) 与 Windows Explorer (`explorer` / `os.startfile`)。
2. **智能目录探测 + 纯 Python CASC / WDC3~5 DB2 / WDB 解析引擎**
   - 选中 `Data/data` 时自动向上关联父级 `Data/config`、`*.idx` 索引及 `.build.info` 分支配置；也支持直接读取已解包的 `.db2` 目录。
   - 内置纯 Python 标准库 **CASC（idx / BLTE / encoding / MFST v1~v2 root）读取器**、通用 **WDC3 / WDC4 / WDC5 `.db2` 解析器** 与 **`.wdb` 缓存融合引擎**（`creaturecache.wdb`、`gameobjectcache.wdb`、`questcache.wdb`、`itemcache.wdb`），零第三方 Python 依赖。
   - **防卡死兜底保障**：对暴雪 TACT 加密表或缺少原生源文件的环境，自动输出清晰日志并支持一键“生成样例测试包”与单表 Schema 兜底。
3. **Wowhead 八大核心板块 & 多格式零依赖导出**
   - 完整覆盖：**物品 (`items`)、物品套装 (`item_sets`)、NPCs (`npcs`)、道具 (`game_objects`)、任务 (`quests`)、地区 (`areas`)、法术与配方 (`spells`)、声望 (`factions`)**。
   - 单文件 `wow_full_database.db`（自动建立主键、外键声明及高频查询索引）、8 个独立 UTF-8 `.json`、8 个带 UTF-8 BOM 的 `.csv`（Windows Excel 双击不乱码），以及 `export_manifest.json`。

---

## 项目结构

```text
wowdb/
├── electron/
│   ├── main.cjs              # Electron 主进程（原生目录选择、IPC 流式通信、打开输出目录）
│   └── preload.cjs           # 安全 contextBridge 预加载脚本
├── src/
│   ├── App.tsx               # 桌面端一屏三段式工作台 UI
│   ├── constants.ts          # 八大板块定义与默认自测路径
│   ├── types.ts              # TypeScript 接口定义
│   ├── styles.css            # 暗色工坊桌面样式
│   └── main.tsx              # React 入口
├── backend/                  # 纯 Python 3 标准库解析与导出引擎（零外部 pip 依赖）
│   ├── cli.py                # CLI / Electron IPC 入口（支持 detect / export / open-folder）
│   ├── detector.py           # 跨平台 Data/data、DB2、.build.info 与 Cache/WDB 智能探测器
│   ├── casc_reader.py        # CASC 本地 idx / BLTE / encoding / root MFST 读取器
│   ├── db2_parser.py         # 通用 WDC3 / WDC4 / WDC5 二进制 .db2 反序列化器与映射器
│   ├── wdb_parser.py         # Cache/WDB 二进制解析与主键字段合并引擎
│   ├── sample_data.py        # 内置全量八大板块 Schema 样例测试数据集
│   ├── exporter.py           # SQLite（含索引）/ JSON / CSV (UTF-8 BOM) / Manifest 导出器
│   ├── pipeline.py           # 全量提取、融合、兜底与实时进度推送管线
│   └── tests/
│       └── test_end_to_end.py
├── package.json
├── vite.config.ts
└── tsconfig.json
```

---

## 环境要求

- **Node.js** `>= 18.x`（推荐 Node 18 LTS 或 Node 20+）
- **Python** `>= 3.9`（仅使用 Python 标准库，无需安装任何 `pip` 第三方包）

---

## 本地启动与开发指南

### 1. 安装前端与桌面端依赖

```bash
npm install
```

### 2. 启动桌面客户端（开发模式，热更新）

```bash
npm run dev
```

启动后将打开 **WoW DataForge** 原生桌面窗口：
1. 点击 **“填入默认自测路径”**（填入 `/Applications/World of Warcraft/Data/data`）或点击 **“浏览文件夹”** 选择你的魔兽世界 `Data/data` 或已解包 `.db2` 目录。
2. 如检测到本地 `Cache/WDB` 目录，可直接点击状态条右侧的快捷标签一键关联。
3. 勾选需要导出的八大板块与输出格式（默认全选 `SQLite` / `JSON` / `CSV` 及自动建立索引）。
4. 点击 **“开始全量导出”**（或点击 **“生成样例测试包”** 进行离线全链路自测），完成后点击 **“打开输出文件夹”** 查看产物。

### 3. 以生产构建启动桌面客户端

```bash
npm run build
WOW_USE_DIST=1 npm start
```

### 4. 纯命令行 (CLI) 直接运行导出

无需启动 GUI 也可直接通过 Python CLI 自动化导出：

```bash
# 针对 macOS 默认自测路径执行全量导出（带 Cache/WDB 融合与原始 .db2 保留）
python3 backend/cli.py export \
  --source "/Applications/World of Warcraft/Data/data" \
  --cache "/Applications/World of Warcraft/_classic_titan_/Cache/WDB/zhCN" \
  --output "./exports/self_test_export" \
  --keep-raw-db2

# 一键导出内置全量八大板块 Schema 样例包
python3 backend/cli.py export --sample --output "./exports/sample_pack"
```

### 5. 运行自动化自测套件

```bash
npm run test:backend
```

---

## 制造业套利 SQL 查询示例

导出生成的 `wow_full_database.db` 可直接供 FastAPI / Next.js / Node / Python 挂载。以下 SQL 可直接查询制造业配方及其成品与材料清单：

```sql
SELECT
  s.spell_id,
  s.name AS recipe_name,
  s.profession_id,
  i.item_id AS crafted_item_id,
  i.name AS crafted_item_name,
  i.sell_price_copper,
  s.crafted_qty_min,
  s.reagents_json
FROM spells s
JOIN items i ON s.crafted_item_id = i.item_id
WHERE s.crafted_item_id > 0;
```

---

## 双平台桌面应用打包指南（macOS & Windows）

本项目已内置 `electron-builder` 打包配置（位于 `package.json` 的 `"build"` 字段），会自动将前端 `dist/`、`electron/` 以及 `backend/*.py` 一并打包进安装包中。

### 在 macOS 上打包（生成 `.dmg` / `.app` / `.zip`）

在 macOS 终端中执行：

```bash
npm install
npm run pack:mac
```

打包完成后，产物位于 `release/` 目录：
- `release/WoW DataForge-1.0.0-arm64.dmg`（或 `x64.dmg`，取决于当前 Mac 芯片架构）
- `release/mac-arm64/WoW DataForge.app`

> **提示**：如需打包通用二进制或指定架构，可运行 `npx electron-builder --mac --universal` 或 `--arm64` / `--x64`。打包后的应用在用户机器上会调用系统 `python3`（若需完全免 Python 环境分发，可使用 `PyInstaller` 将 `backend/cli.py` 打包为独立可执行文件并放入 `extraResources`）。

### 在 Windows 上打包（生成 `.exe` 安装包与便携版）

在 Windows（PowerShell 或命令提示符）中执行：

```powershell
npm install
npm run pack:win
```

打包完成后，产物位于 `release\` 目录：
- `release\WoW DataForge Setup 1.0.0.exe`（NSIS 安装向导，支持自定义安装路径）
- `release\WoW DataForge 1.0.0.exe`（免安装绿色便携版 Portable）

> **Windows 环境变量提示**：如 Windows 机器上 Python 命令为 `py` 或安装于自定义路径，启动客户端前可设置环境变量 `WOW_DATAFORGE_PYTHON=C:\Path\To\python.exe`，或在安装 Python 时勾选 `Add Python to PATH`。
