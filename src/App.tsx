import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  CheckCircle2,
  Database,
  FolderOpen,
  FolderSearch,
  HardDrive,
  Layers,
  Play,
  ShieldCheck,
  Sparkles,
  Square,
  Terminal,
  Trash2,
  AlertTriangle,
} from 'lucide-react';
import { ALL_SECTION_KEYS, DEFAULT_SELF_TEST_PATH, EMPTY_COUNTS, WOWHEAD_SECTIONS } from './constants';
import {
  AppEnvInfo,
  ExportCounts,
  ExportEvent,
  ExportFormat,
  LogEntry,
  LogLevel,
  SectionKey,
  SourceDetectionResult,
} from './types';

function formatNowTime(): string {
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;
}

const PRODUCT_LABELS: Record<string, string> = {
  wowf: '无限服 / 永久60 (wowf)',
  wow_classic_titan: '泰坦重铸服 / 时光服 (wow_classic_titan)',
  wow_anniversary: '20周年纪念服 (wow_anniversary)',
  wow_classic_era: '经典旧世 (wow_classic_era)',
  wow_classic: '怀旧服 (wow_classic)',
  wow: '正式服 (wow)',
};

function formatBuildOption(product: string, version: string): string {
  const label = PRODUCT_LABELS[product] || product;
  return version ? `${label} · v${version}` : label;
}

function makeDefaultRelativeOutput(): string {
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, '0');
  const stamp = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}_${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
  return `exports/wow_export_${stamp}`;
}

export default function App() {
  const [envInfo, setEnvInfo] = useState<AppEnvInfo | null>(null);
  const [sourcePath, setSourcePath] = useState<string>(DEFAULT_SELF_TEST_PATH);
  const [cachePath, setCachePath] = useState<string>('');
  const [questiePath, setQuestiePath] = useState<string>('');
  const [selectedProduct, setSelectedProduct] = useState<string>('');
  const [detection, setDetection] = useState<SourceDetectionResult | null>(null);
  const [detecting, setDetecting] = useState<boolean>(false);

  const [selectedSections, setSelectedSections] = useState<SectionKey[]>(ALL_SECTION_KEYS);
  const [formats, setFormats] = useState<ExportFormat[]>(['sqlite', 'json', 'csv']);
  const [keepRawDb2, setKeepRawDb2] = useState<boolean>(false);
  const [createIndexes, setCreateIndexes] = useState<boolean>(true);
  const [outputDir, setOutputDir] = useState<string>(makeDefaultRelativeOutput());
  const [lastExportDir, setLastExportDir] = useState<string>('');

  const [running, setRunning] = useState<boolean>(false);
  const [progress, setProgress] = useState<number>(0);
  const [stageText, setStageText] = useState<string>('就绪 — 请选择魔兽世界 Data/data 目录后点击“开始全量导出”');
  const [counts, setCounts] = useState<ExportCounts>(EMPTY_COUNTS);
  const [logs, setLogs] = useState<LogEntry[]>([]);

  const logIdRef = useRef(1);
  const logEndRef = useRef<HTMLDivElement | null>(null);
  const isElectron = Boolean(window.wowDataForge);

  const appendLog = useCallback((level: LogLevel, message: string, timestamp?: string) => {
    setLogs((prev) => {
      const next = [
        ...prev,
        {
          id: logIdRef.current++,
          timestamp: timestamp || formatNowTime(),
          level,
          message,
        },
      ];
      return next.length > 600 ? next.slice(-600) : next;
    });
  }, []);

  useEffect(() => {
    logEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [logs]);

  const runDetection = useCallback(
    async (src: string, cache: string, questie: string) => {
      if (!window.wowDataForge) {
        return;
      }
      if (!src.trim()) {
        setDetection(null);
        return;
      }
      setDetecting(true);
      try {
        const res = await window.wowDataForge.detectSource({
          sourcePath: src.trim(),
          cachePath: cache.trim(),
          questiePath: questie.trim(),
        });
        setDetection(res);
        if (res.builds && res.builds.length > 0) {
          setSelectedProduct((prev) => {
            if (prev && res.builds.some((b) => b.product === prev)) {
              return prev;
            }
            const active = res.builds.find((b) => b.active) || res.builds[0];
            return active.product;
          });
        } else {
          setSelectedProduct('');
        }
      } catch (err) {
        appendLog('WARN', `目录检测失败: ${err instanceof Error ? err.message : String(err)}`);
      } finally {
        setDetecting(false);
      }
    },
    [appendLog]
  );

  useEffect(() => {
    let mounted = true;
    if (!window.wowDataForge) {
      appendLog('WARN', '当前处于纯浏览器预览模式，原生目录选择与本地导出需在 Electron 桌面客户端中运行。');
      return;
    }

    window.wowDataForge
      .getEnv()
      .then((info) => {
        if (!mounted) return;
        setEnvInfo(info);
        setOutputDir(info.defaultOutputDir);
        appendLog(
          'INFO',
          `WoW DataForge 已启动 (${info.platform} / ${info.arch}) — 纯本地只读模式，支持含空格与中文跨平台路径。`
        );
      })
      .catch((err) => {
        appendLog('ERROR', `读取运行环境失败: ${err instanceof Error ? err.message : String(err)}`);
      });

    const unsubscribe = window.wowDataForge.onExportEvent((evt: ExportEvent) => {
      if (evt.type === 'log' && evt.message) {
        appendLog(evt.level || 'INFO', evt.message, evt.timestamp);
      } else if (evt.type === 'progress') {
        if (typeof evt.percent === 'number') setProgress(evt.percent);
        if (evt.stage) setStageText(evt.stage);
      } else if (evt.type === 'counts' && evt.counts) {
        setCounts((prev) => ({ ...prev, ...evt.counts }));
      } else if (evt.type === 'complete') {
        setRunning(false);
        setProgress(100);
        if (evt.counts) {
          setCounts((prev) => ({ ...prev, ...evt.counts }));
        }
        if (evt.output_dir) {
          setLastExportDir(evt.output_dir);
        }
        const elapsed = typeof evt.elapsed_seconds === 'number' ? `，耗时 ${evt.elapsed_seconds.toFixed(2)}s` : '';
        setStageText(`导出完成${elapsed} — 输出至 ${evt.output_dir || ''}`);
        appendLog('SUCCESS', evt.message || `全量导出完成！输出目录：${evt.output_dir || ''}`);
      } else if (evt.type === 'stopped') {
        setRunning(false);
        setStageText('已停止导出');
        appendLog('WARN', evt.message || '导出已停止。');
      } else if (evt.type === 'error') {
        setRunning(false);
        setStageText('导出失败，请查看下方日志');
        appendLog('ERROR', evt.message || '导出发生未知错误。');
      }
    });

    return () => {
      mounted = false;
      unsubscribe();
    };
  }, [appendLog]);

  useEffect(() => {
    const timer = setTimeout(() => {
      runDetection(sourcePath, cachePath, questiePath);
    }, 280);
    return () => clearTimeout(timer);
  }, [sourcePath, cachePath, questiePath, runDetection]);

  const handleBrowseSource = async () => {
    if (!window.wowDataForge) return;
    const chosen = await window.wowDataForge.selectFolder({
      title: '选择魔兽世界 Data/data（或已解包 .db2）目录',
      defaultPath: sourcePath || envInfo?.platformDefaultPath || DEFAULT_SELF_TEST_PATH,
    });
    if (chosen) {
      setSourcePath(chosen);
      appendLog('INFO', `已选择主数据源目录: ${chosen}`);
    }
  };

  const handleBrowseCache = async () => {
    if (!window.wowDataForge) return;
    const chosen = await window.wowDataForge.selectFolder({
      title: '选择可选 Cache/WDB 缓存目录',
      defaultPath: cachePath || detection?.detected_cache_dirs?.[0] || detection?.wow_root || sourcePath,
    });
    if (chosen) {
      setCachePath(chosen);
      appendLog('INFO', `已关联 Cache/WDB 缓存目录: ${chosen}`);
    }
  };

  const handleBrowseOutput = async () => {
    if (!window.wowDataForge) return;
    const chosen = await window.wowDataForge.selectFolder({
      title: '选择导出输出目录',
      defaultPath: outputDir,
    });
    if (chosen) {
      setOutputDir(chosen);
    }
  };

  const handleFillDefaultPath = () => {
    const target = envInfo?.defaultSelfTestPath || DEFAULT_SELF_TEST_PATH;
    setSourcePath(target);
    appendLog('INFO', `已填入默认自测路径: ${target}`);
  };

  const toggleSection = (key: SectionKey) => {
    setSelectedSections((prev) =>
      prev.includes(key) ? prev.filter((item) => item !== key) : [...prev, key]
    );
  };

  const toggleFormat = (fmt: ExportFormat) => {
    setFormats((prev) =>
      prev.includes(fmt) ? prev.filter((item) => item !== fmt) : [...prev, fmt]
    );
  };

  const handleSelectAllSections = () => setSelectedSections([...ALL_SECTION_KEYS]);

  const handleInvertSections = () => {
    setSelectedSections((prev) => ALL_SECTION_KEYS.filter((k) => !prev.includes(k)));
  };

  const handleStartExport = async (sampleMode: boolean) => {
    if (!window.wowDataForge) {
      appendLog('ERROR', '请在 Electron 桌面端中执行导出。');
      return;
    }
    if (selectedSections.length === 0) {
      appendLog('WARN', '请至少勾选一个 Wowhead 数据板块后再开始导出。');
      return;
    }
    if (formats.length === 0) {
      appendLog('WARN', '请至少选择一种导出格式（SQLite / JSON / CSV）。');
      return;
    }
    if (!sampleMode && !sourcePath.trim()) {
      appendLog('WARN', '请先选择魔兽世界 Data/data 或 .db2 源目录，或点击“生成样例测试包”。');
      return;
    }

    setRunning(true);
    setProgress(2);
    setCounts(EMPTY_COUNTS);
    setStageText(sampleMode ? '正在生成八大板块标准 Schema 样例测试包...' : '正在启动全量数据提取管线...');
    appendLog(
      'INFO',
      sampleMode
        ? `启动内置八大板块 Schema 样例测试导出 -> ${outputDir}`
        : `启动全量导出：源目录="${sourcePath}"，板块=${selectedSections.length} 个，格式=${formats.join('/')}`
    );

    try {
      const res = await window.wowDataForge.startExport({
        sourcePath: sourcePath.trim(),
        cachePath: cachePath.trim(),
        questiePath: questiePath.trim(),
        outputDir: outputDir.trim(),
        sections: selectedSections,
        formats,
        keepRawDb2,
        createIndexes,
        sampleMode,
        product: selectedProduct,
      });
      if (!res.started) {
        setRunning(false);
        appendLog('ERROR', res.error || '未能启动导出任务。');
      } else if (res.outputDir) {
        setLastExportDir(res.outputDir);
      }
    } catch (err) {
      setRunning(false);
      appendLog('ERROR', `启动导出异常: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleStopExport = async () => {
    if (!window.wowDataForge) return;
    await window.wowDataForge.stopExport();
    appendLog('WARN', '正在请求停止当前导出任务...');
  };

  const handleOpenOutputFolder = async () => {
    if (!window.wowDataForge) return;
    const target = lastExportDir || outputDir;
    const res = await window.wowDataForge.openFolder(target);
    if (!res.ok) {
      appendLog('ERROR', `打开输出目录失败: ${res.error || target}`);
    } else {
      appendLog('INFO', `已在系统文件管理器中打开: ${res.path || target}`);
    }
  };

  const totalExportedRecords = useMemo(
    () => Object.values(counts).reduce((sum, val) => sum + val, 0),
    [counts]
  );

  const platformLabel = useMemo(() => {
    if (!envInfo) return isElectron ? 'Desktop' : 'Web Preview';
    if (envInfo.platform === 'darwin') return `macOS (${envInfo.arch})`;
    if (envInfo.platform === 'win32') return `Windows (${envInfo.arch})`;
    return `${envInfo.platform} (${envInfo.arch})`;
  }, [envInfo, isElectron]);

  return (
    <div className="app-shell">
      {/* Header */}
      <header className="app-header">
        <div className="brand">
          <div className="brand-icon">
            <Database size={18} />
          </div>
          <div>
            <h1 className="brand-title">WoW DataForge</h1>
            <div className="brand-subtitle">
              魔兽世界全量八大板块本地数据提取与 Wowhead Schema 导出工作台
            </div>
          </div>
        </div>
        <div className="env-pills">
          <span className="pill pill-safe">
            <ShieldCheck size={13} />
            纯本地静态只读合规
          </span>
          <span className="pill">
            <HardDrive size={13} />
            {platformLabel}
          </span>
        </div>
      </header>

      {/* Top Section 3.1: Data Source Selection */}
      <section className="panel">
        <div className="panel-header">
          <div className="panel-title">
            <FolderSearch size={15} />
            <span>数据源目录选择</span>
          </div>
          {detection?.builds && detection.builds.length > 0 && (
            <div className="btn-group">
              <span style={{ fontSize: 11.5, color: 'var(--text-secondary)' }}>客户端分支：</span>
              <select
                className="select-input"
                value={selectedProduct}
                onChange={(e) => setSelectedProduct(e.target.value)}
                disabled={running}
              >
                {detection.builds.map((b) => (
                  <option key={`${b.product}-${b.build_key}`} value={b.product}>
                    {formatBuildOption(b.product, b.version)}
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>

        <div className="source-grid">
          <div className="path-row">
            <label className="path-label">
              主数据目录<span className="req">*</span>
            </label>
            <input
              className="input-text"
              type="text"
              value={sourcePath}
              onChange={(e) => setSourcePath(e.target.value)}
              placeholder="/Applications/World of Warcraft/Data/data 或 C:\...\Data\data"
              disabled={running}
            />
            <div className="btn-group">
              <button className="btn" onClick={handleBrowseSource} disabled={running}>
                <FolderOpen size={14} />
                浏览文件夹
              </button>
              <button className="btn btn-accent" onClick={handleFillDefaultPath} disabled={running}>
                填入默认自测路径
              </button>
              <button
                className="btn"
                onClick={() => {
                  setSourcePath('');
                  setDetection(null);
                }}
                disabled={running}
                title="清空主目录"
              >
                <Trash2 size={14} />
                清空
              </button>
            </div>
          </div>

          <div className="path-row">
            <label className="path-label">缓存目录 (可选)</label>
            <input
              className="input-text"
              type="text"
              value={cachePath}
              onChange={(e) => setCachePath(e.target.value)}
              placeholder="可选关联 Cache/WDB/zhCN 目录以融合服务端动态缓存字段"
              disabled={running}
            />
            <div className="btn-group">
              <button className="btn" onClick={handleBrowseCache} disabled={running}>
                <FolderOpen size={14} />
                关联 Cache/WDB 目录
              </button>
              <button
                className="btn"
                onClick={() => setCachePath('')}
                disabled={running || !cachePath}
              >
                清空
              </button>
            </div>
          </div>

          {/* Detection status strip */}
          <div className="status-strip">
            <div className="status-left">
              {detecting ? (
                <span className="badge badge-info">正在探测目录结构...</span>
              ) : detection ? (
                <>
                  <span className={`badge ${detection.valid ? 'badge-ok' : 'badge-warn'}`}>
                    {detection.valid ? <CheckCircle2 size={12} /> : <AlertTriangle size={12} />}
                    {detection.badge}
                  </span>
                  <span style={{ color: 'var(--text-secondary)' }}>{detection.detail}</span>
                </>
              ) : (
                <span className="badge badge-warn">未选择主数据目录（仍可使用内置样例测试导出）</span>
              )}

              {detection?.cache_valid && (
                <span className="badge badge-ok">{detection.cache_badge}</span>
              )}
              {detection?.questie_valid && (
                <span className="badge badge-ok">{detection.questie_badge}</span>
              )}
            </div>

            <div className="cache-suggestions">
              {!cachePath && detection?.detected_cache_dirs && detection.detected_cache_dirs.length > 0 && (
                <>
                  <span style={{ color: 'var(--text-muted)' }}>发现 WDB：</span>
                  {detection.detected_cache_dirs.slice(0, 3).map((dir) => {
                    const parts = dir.split(/[\\/]/);
                    const shortName = parts.slice(-4, -2).join('/') || dir;
                    return (
                      <button
                        key={dir}
                        className="chip-btn"
                        onClick={() => setCachePath(dir)}
                        disabled={running}
                        title={dir}
                      >
                        + {shortName}
                      </button>
                    );
                  })}
                </>
              )}
              {!questiePath && detection?.detected_questie_dirs && detection.detected_questie_dirs.length > 0 && (
                <>
                  <span style={{ color: 'var(--text-muted)' }}>发现 QuestieDB：</span>
                  {detection.detected_questie_dirs.slice(0, 2).map((dir) => {
                    const parts = dir.split(/[\\/]/);
                    const shortName = parts.slice(-4, -3)[0] || 'QuestieDB';
                    return (
                      <button
                        key={dir}
                        className="chip-btn"
                        onClick={() => {
                          setQuestiePath(dir);
                          appendLog('INFO', `已关联 QuestieDB 插件库: ${dir}`);
                        }}
                        disabled={running}
                        title={dir}
                      >
                        + QuestieDB ({shortName})
                      </button>
                    );
                  })}
                </>
              )}
              {questiePath && (
                <button
                  className="chip-btn"
                  onClick={() => setQuestiePath('')}
                  disabled={running}
                  title="取消 QuestieDB 关联（导出无限服时如留空仍会自动匹配）"
                >
                  × 取消 QuestieDB
                </button>
              )}
            </div>
          </div>
        </div>
      </section>

      {/* Middle Section 3.2: 8 Wowhead Sections & Export Options */}
      <section className="panel">
        <div className="panel-header">
          <div className="panel-title">
            <Layers size={15} />
            <span>Wowhead 八大核心板块与导出配置（已选 {selectedSections.length} / 8）</span>
          </div>
          <div className="btn-group">
            <button className="btn btn-sm" onClick={handleSelectAllSections} disabled={running}>
              全选
            </button>
            <button className="btn btn-sm" onClick={handleInvertSections} disabled={running}>
              反选
            </button>
          </div>
        </div>

        <div className="sections-grid">
          {WOWHEAD_SECTIONS.map((sec) => {
            const checked = selectedSections.includes(sec.key);
            return (
              <label
                key={sec.key}
                className={`section-card ${checked ? 'selected' : ''}`}
              >
                <input
                  type="checkbox"
                  checked={checked}
                  onChange={() => toggleSection(sec.key)}
                  disabled={running}
                />
                <div style={{ minWidth: 0 }}>
                  <div className="section-name">
                    {sec.label}
                    <span className="section-en">({sec.englishLabel})</span>
                  </div>
                  <div className="section-db2" title={sec.db2Hint}>
                    {sec.db2Hint}
                  </div>
                </div>
              </label>
            );
          })}
        </div>

        <div className="config-bar">
          <div className="check-row">
            <span style={{ color: 'var(--text-secondary)', fontWeight: 600 }}>输出格式：</span>
            <label className="check-item">
              <input
                type="checkbox"
                checked={formats.includes('sqlite')}
                onChange={() => toggleFormat('sqlite')}
                disabled={running}
              />
              SQLite (.db)
            </label>
            <label className="check-item">
              <input
                type="checkbox"
                checked={formats.includes('json')}
                onChange={() => toggleFormat('json')}
                disabled={running}
              />
              JSON (.json)
            </label>
            <label className="check-item">
              <input
                type="checkbox"
                checked={formats.includes('csv')}
                onChange={() => toggleFormat('csv')}
                disabled={running}
              />
              CSV (.csv, UTF-8 BOM)
            </label>
          </div>

          <div className="check-row">
            <label className="check-item">
              <input
                type="checkbox"
                checked={keepRawDb2}
                onChange={(e) => setKeepRawDb2(e.target.checked)}
                disabled={running}
              />
              保留提取出的原始 .db2 文件
            </label>
            <label className="check-item">
              <input
                type="checkbox"
                checked={createIndexes}
                onChange={(e) => setCreateIndexes(e.target.checked)}
                disabled={running}
              />
              自动建立 SQLite 外键与查询索引（推荐 Web 数据库使用）
            </label>
          </div>
        </div>

        <div className="path-row">
          <label className="path-label">输出目录配置</label>
          <input
            className="input-text"
            type="text"
            value={outputDir}
            onChange={(e) => setOutputDir(e.target.value)}
            disabled={running}
          />
          <div className="btn-group">
            <button className="btn" onClick={handleBrowseOutput} disabled={running}>
              更改目录
            </button>
            <button className="btn" onClick={handleOpenOutputFolder}>
              <FolderOpen size={14} />
              打开输出文件夹
            </button>
          </div>
        </div>
      </section>

      {/* Bottom Section 3.3: Execution Controls, 8 Stats Cards & Live Logs */}
      <section className="panel bottom-panel">
        <div className="exec-bar">
          <div className="btn-group">
            <button
              className="btn btn-primary"
              onClick={() => handleStartExport(false)}
              disabled={running}
            >
              <Play size={14} />
              开始全量导出
            </button>
            <button
              className="btn btn-danger"
              onClick={handleStopExport}
              disabled={!running}
            >
              <Square size={13} />
              停止
            </button>
            <button
              className="btn btn-accent"
              onClick={() => handleStartExport(true)}
              disabled={running}
              title="使用内置全量八大板块 Schema 样例测试导出"
            >
              <Sparkles size={14} />
              生成样例测试包
            </button>
          </div>

          <div className="progress-wrap">
            <div className="progress-meta">
              <span>{stageText}</span>
              <span>
                {progress}% · 累计 {totalExportedRecords.toLocaleString()} 条
              </span>
            </div>
            <div className="progress-track">
              <div className="progress-fill" style={{ width: `${Math.min(100, Math.max(0, progress))}%` }} />
            </div>
          </div>
        </div>

        <div className="stats-grid">
          {WOWHEAD_SECTIONS.map((sec) => {
            const val = counts[sec.key] || 0;
            return (
              <div className="stat-card" key={sec.key}>
                <div className={`stat-value ${val === 0 ? 'zero' : ''}`}>
                  {val.toLocaleString()}
                </div>
                <div className="stat-label">{sec.label}</div>
              </div>
            );
          })}
        </div>

        <div className="log-terminal" aria-label="实时日志终端">
          {logs.length === 0 ? (
            <div className="log-line">
              <span className="log-ts">[{formatNowTime()}]</span>
              <span className="log-lvl log-lvl-INFO">INFO</span>
              <span className="log-msg">
                <Terminal size={11} style={{ marginRight: 5, verticalAlign: 'middle' }} />
                等待启动导出任务...
              </span>
            </div>
          ) : (
            logs.map((entry) => (
              <div className="log-line" key={entry.id}>
                <span className="log-ts">[{entry.timestamp}]</span>
                <span className={`log-lvl log-lvl-${entry.level}`}>{entry.level}</span>
                <span className="log-msg">{entry.message}</span>
              </div>
            ))
          )}
          <div ref={logEndRef} />
        </div>
      </section>
    </div>
  );
}
