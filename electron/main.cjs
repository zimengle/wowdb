const { app, BrowserWindow, ipcMain, dialog, shell } = require('electron');
const path = require('path');
const fs = require('fs');
const os = require('os');
const { spawn } = require('child_process');

let mainWindow = null;
let activeExportProcess = null;

function getTimestampSlug() {
  const now = new Date();
  const pad = (n) => String(n).padStart(2, '0');
  return [
    now.getFullYear(),
    pad(now.getMonth() + 1),
    pad(now.getDate()),
    '_',
    pad(now.getHours()),
    pad(now.getMinutes()),
    pad(now.getSeconds()),
  ].join('');
}

function getBackendEntry() {
  if (app.isPackaged) {
    const resPath = path.join(process.resourcesPath, 'backend', 'cli.py');
    if (fs.existsSync(resPath)) {
      return resPath;
    }
  }
  return path.join(__dirname, '..', 'backend', 'cli.py');
}

function getProjectRoot() {
  if (app.isPackaged) {
    return app.getPath('documents');
  }
  return path.resolve(__dirname, '..');
}

function getDefaultOutputDir() {
  return path.join(getProjectRoot(), 'exports', `wow_export_${getTimestampSlug()}`);
}

function getDefaultSelfTestPath() {
  // PRD default/preferred local self-test baseline path
  return path.join('/', 'Applications', 'World of Warcraft', 'Data', 'data');
}

function getPlatformDefaultWoWPath() {
  if (process.platform === 'win32') {
    return path.join('C:', 'Program Files (x86)', 'World of Warcraft', 'Data', 'data');
  }
  return getDefaultSelfTestPath();
}

function resolvePythonCommand() {
  if (process.env.WOW_DATAFORGE_PYTHON) {
    return { cmd: process.env.WOW_DATAFORGE_PYTHON, baseArgs: [] };
  }
  if (process.platform === 'win32') {
    return { cmd: 'python', baseArgs: [] };
  }
  return { cmd: 'python3', baseArgs: [] };
}

function runPythonJson(args, stdinPayload = null) {
  return new Promise((resolve, reject) => {
    const { cmd, baseArgs } = resolvePythonCommand();
    const backendCli = getBackendEntry();
    const child = spawn(cmd, [...baseArgs, backendCli, ...args], {
      cwd: getProjectRoot(),
      env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUNBUFFERED: '1' },
      windowsHide: true,
    });

    let stdout = '';
    let stderr = '';

    child.stdout.on('data', (chunk) => {
      stdout += chunk.toString('utf-8');
    });
    child.stderr.on('data', (chunk) => {
      stderr += chunk.toString('utf-8');
    });
    child.on('error', (err) => {
      reject(new Error(`无法启动 Python 解析引擎 (${cmd}): ${err.message}`));
    });
    child.on('close', (code) => {
      if (code !== 0) {
        reject(new Error(stderr.trim() || `Python exited with code ${code}`));
        return;
      }
      try {
        resolve(JSON.parse(stdout.trim()));
      } catch (parseErr) {
        reject(new Error(`解析引擎返回了无效 JSON: ${parseErr.message}\n${stdout}`));
      }
    });

    if (stdinPayload !== null) {
      child.stdin.write(JSON.stringify(stdinPayload));
      child.stdin.end();
    }
  });
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1320,
    height: 900,
    minWidth: 1080,
    minHeight: 760,
    backgroundColor: '#0c1018',
    title: 'WoW DataForge — 魔兽世界全量八大板块本地数据提取工作台',
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
    },
  });

  const devUrl = process.env.VITE_DEV_SERVER_URL || 'http://localhost:5173';
  const distIndex = path.join(__dirname, '..', 'dist', 'index.html');

  if (!app.isPackaged && fs.existsSync(distIndex) && process.env.WOW_USE_DIST === '1') {
    mainWindow.loadFile(distIndex);
  } else if (!app.isPackaged && !fs.existsSync(distIndex)) {
    mainWindow.loadURL(devUrl);
  } else if (!app.isPackaged && process.env.NODE_ENV !== 'production') {
    mainWindow.loadURL(devUrl).catch(() => {
      if (fs.existsSync(distIndex)) {
        mainWindow.loadFile(distIndex);
      }
    });
  } else {
    mainWindow.loadFile(distIndex);
  }

  mainWindow.on('closed', () => {
    mainWindow = null;
  });
}

app.whenReady().then(() => {
  createWindow();

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow();
    }
  });
});

app.on('window-all-closed', () => {
  if (activeExportProcess) {
    try {
      activeExportProcess.kill();
    } catch (_) {
      // ignore
    }
    activeExportProcess = null;
  }
  if (process.platform !== 'darwin') {
    app.quit();
  }
});

ipcMain.handle('app:getEnv', async () => {
  return {
    platform: process.platform,
    arch: process.arch,
    osRelease: os.release(),
    defaultSelfTestPath: getDefaultSelfTestPath(),
    platformDefaultPath: getPlatformDefaultWoWPath(),
    defaultOutputDir: getDefaultOutputDir(),
    pathSep: path.sep,
  };
});

ipcMain.handle('dialog:selectFolder', async (_event, options = {}) => {
  const { title = '选择文件夹', defaultPath } = options;
  let initialPath = defaultPath && typeof defaultPath === 'string' ? path.normalize(defaultPath) : undefined;
  if (initialPath && !fs.existsSync(initialPath)) {
    const parent = path.dirname(initialPath);
    initialPath = fs.existsSync(parent) ? parent : undefined;
  }

  const result = await dialog.showOpenDialog(mainWindow, {
    title,
    defaultPath: initialPath,
    properties: ['openDirectory', 'createDirectory'],
  });

  if (result.canceled || !result.filePaths || result.filePaths.length === 0) {
    return null;
  }
  return result.filePaths[0];
});

ipcMain.handle('source:detect', async (_event, payload = {}) => {
  const { sourcePath = '', cachePath = '', questiePath = '' } = payload;
  return runPythonJson(['detect', '--config-stdin'], {
    source_path: sourcePath,
    cache_path: cachePath,
    questie_path: questiePath,
  });
});

ipcMain.handle('export:start', async (event, config) => {
  if (activeExportProcess) {
    return { started: false, error: '当前已有导出任务正在运行，请先等待完成或点击停止。' };
  }

  const { cmd, baseArgs } = resolvePythonCommand();
  const backendCli = getBackendEntry();

  const resolvedOutputDir = config.outputDir
    ? path.resolve(getProjectRoot(), config.outputDir)
    : getDefaultOutputDir();

  const payload = {
    source_path: config.sourcePath || '',
    cache_path: config.cachePath || '',
    questie_path: config.questiePath || '',
    output_dir: resolvedOutputDir,
    sections: config.sections || [],
    formats: config.formats || ['sqlite', 'json', 'csv'],
    keep_raw_db2: Boolean(config.keepRawDb2),
    create_indexes: config.createIndexes !== false,
    sample_mode: Boolean(config.sampleMode),
    product: config.product || '',
  };

  const child = spawn(cmd, [...baseArgs, backendCli, 'export', '--config-stdin'], {
    cwd: getProjectRoot(),
    env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUNBUFFERED: '1' },
    windowsHide: true,
  });

  activeExportProcess = child;

  let buffer = '';
  const sendEvent = (msg) => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      event.sender.send('export:event', msg);
    }
  };

  child.stdout.on('data', (chunk) => {
    buffer += chunk.toString('utf-8');
    let newlineIdx = buffer.indexOf('\n');
    while (newlineIdx !== -1) {
      const line = buffer.slice(0, newlineIdx).trim();
      buffer = buffer.slice(newlineIdx + 1);
      if (line) {
        try {
          sendEvent(JSON.parse(line));
        } catch (_) {
          sendEvent({ type: 'log', level: 'INFO', message: line });
        }
      }
      newlineIdx = buffer.indexOf('\n');
    }
  });

  child.stderr.on('data', (chunk) => {
    const text = chunk.toString('utf-8').trim();
    if (text) {
      sendEvent({ type: 'log', level: 'ERROR', message: text });
    }
  });

  child.on('error', (err) => {
    activeExportProcess = null;
    sendEvent({
      type: 'error',
      message: `无法启动后端进程 (${cmd}): ${err.message}`,
    });
  });

  child.on('close', (code, signal) => {
    activeExportProcess = null;
    if (buffer.trim()) {
      try {
        sendEvent(JSON.parse(buffer.trim()));
      } catch (_) {
        sendEvent({ type: 'log', level: 'INFO', message: buffer.trim() });
      }
      buffer = '';
    }
    if (signal === 'SIGTERM' || signal === 'SIGINT') {
      sendEvent({ type: 'stopped', message: '导出任务已被用户手动停止。' });
    } else if (code !== 0) {
      sendEvent({ type: 'error', message: `导出进程异常退出 (exit code ${code})` });
    }
  });

  child.stdin.write(JSON.stringify(payload));
  child.stdin.end();

  return { started: true, outputDir: resolvedOutputDir };
});

ipcMain.handle('export:stop', async () => {
  if (!activeExportProcess) {
    return { stopped: false };
  }
  try {
    activeExportProcess.kill('SIGTERM');
    return { stopped: true };
  } catch (err) {
    return { stopped: false, error: err.message };
  }
});

ipcMain.handle('shell:openFolder', async (_event, targetDir) => {
  if (!targetDir || typeof targetDir !== 'string') {
    return { ok: false, error: '输出目录路径为空' };
  }
  const resolved = path.resolve(getProjectRoot(), targetDir);
  if (!fs.existsSync(resolved)) {
    fs.mkdirSync(resolved, { recursive: true });
  }

  const openError = await shell.openPath(resolved);
  if (!openError) {
    return { ok: true, path: resolved };
  }

  // Platform-specific native fallback
  try {
    if (process.platform === 'darwin') {
      spawn('open', [resolved], { detached: true, stdio: 'ignore' }).unref();
    } else if (process.platform === 'win32') {
      spawn('explorer', [resolved], { detached: true, stdio: 'ignore' }).unref();
    } else {
      spawn('xdg-open', [resolved], { detached: true, stdio: 'ignore' }).unref();
    }
    return { ok: true, path: resolved };
  } catch (err) {
    return { ok: false, error: err.message };
  }
});
