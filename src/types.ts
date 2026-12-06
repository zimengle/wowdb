export type SectionKey =
  | 'items'
  | 'item_sets'
  | 'npcs'
  | 'game_objects'
  | 'quests'
  | 'areas'
  | 'spells'
  | 'factions';

export type ExportFormat = 'sqlite' | 'json' | 'csv';

export type LogLevel = 'INFO' | 'WARN' | 'SUCCESS' | 'ERROR';

export interface SectionDefinition {
  key: SectionKey;
  label: string;
  englishLabel: string;
  db2Hint: string;
  tableName: string;
}

export interface BuildInfoEntry {
  product: string;
  version: string;
  branch: string;
  build_key: string;
  active: boolean;
}

export interface SourceDetectionResult {
  valid: boolean;
  mode: 'casc_data_sub' | 'casc_data_root' | 'unpacked_db2' | 'empty' | 'not_found' | 'unknown';
  badge: string;
  detail: string;
  resolved_source: string;
  data_root: string | null;
  wow_root: string | null;
  idx_count: number;
  data_archive_count: number;
  db2_count: number;
  builds: BuildInfoEntry[];
  detected_cache_dirs: string[];
  detected_questie_dirs?: string[];
  cache_valid: boolean;
  cache_wdb_files: string[];
  cache_badge: string;
  questie_valid?: boolean;
  questie_badge?: string;
}

export interface LogEntry {
  id: number;
  timestamp: string;
  level: LogLevel;
  message: string;
}

export interface ExportCounts {
  items: number;
  item_sets: number;
  npcs: number;
  game_objects: number;
  quests: number;
  areas: number;
  spells: number;
  factions: number;
}

export interface ExportEvent {
  type: 'log' | 'progress' | 'counts' | 'complete' | 'error' | 'stopped';
  level?: LogLevel;
  message?: string;
  timestamp?: string;
  percent?: number;
  stage?: string;
  counts?: Partial<ExportCounts>;
  output_dir?: string;
  manifest_path?: string;
  files?: string[];
  elapsed_seconds?: number;
}

export interface AppEnvInfo {
  platform: string;
  arch: string;
  osRelease: string;
  defaultSelfTestPath: string;
  platformDefaultPath: string;
  defaultOutputDir: string;
  pathSep: string;
}

export interface ExportStartConfig {
  sourcePath: string;
  cachePath: string;
  questiePath: string;
  outputDir: string;
  sections: SectionKey[];
  formats: ExportFormat[];
  keepRawDb2: boolean;
  createIndexes: boolean;
  sampleMode: boolean;
  product: string;
}

export interface WowDataForgeBridge {
  getEnv: () => Promise<AppEnvInfo>;
  selectFolder: (options?: { title?: string; defaultPath?: string }) => Promise<string | null>;
  detectSource: (payload: { sourcePath: string; cachePath: string; questiePath?: string }) => Promise<SourceDetectionResult>;
  startExport: (config: ExportStartConfig) => Promise<{ started: boolean; outputDir?: string; error?: string }>;
  stopExport: () => Promise<{ stopped: boolean; error?: string }>;
  openFolder: (targetDir: string) => Promise<{ ok: boolean; path?: string; error?: string }>;
  onExportEvent: (callback: (event: ExportEvent) => void) => () => void;
}

declare global {
  interface Window {
    wowDataForge?: WowDataForgeBridge;
  }
}
