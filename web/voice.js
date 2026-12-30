(() => {
  'use strict';
  if (!['127.0.0.1', 'localhost'].includes(location.hostname)) return;
  const el = name => document.getElementById('voice' + name);
  const open = el('Open'), dialog = el('Dialog'), login = el('Login');
  const check = el('Check'), action = el('Action'), result = el('Result');
  const labels = {install: '安装并启动', start: '启动', pause: '暂停', resume: '继续'};
  let state, pending, timer;

  function render(s) {
    state = s;
    const ready = s.running && !s.paused;
    const name = s.running ? (s.paused ? '已暂停' : '运行中') : (s.installed ? '未启动' : '待安装或更新');
    open.hidden = false;
    open.classList.toggle('active-voice', ready && s.addon && s.game && s.wetype);
    open.title = '语音快聊 · Alt + S · ' + name;
    el('State').textContent = name;
    el('State').classList.toggle('voice-ok', ready);
    el('Addon').textContent = s.addon ? '已安装' : '缺失或版本不同';
    el('Addon').classList.toggle('voice-ok', s.addon);
    login.checked = s.login;
    action.value = !s.installed || !s.addon ? 'install' : !s.running ? 'start' : s.paused ? 'resume' : 'pause';
    action.textContent = labels[action.value];
    el('Help').textContent = !s.game ? '未找到无限服客户端，请检查金脉的游戏目录。'
      : !s.wetype ? '请先用微信输入法完成一次语音输入，再刷新状态。'
      : !s.installed || !s.addon ? '将安装本机托盘程序和 WeTypeChat。首次安装插件后需重启游戏。'
      : '仅在无限服游戏窗口中生效。关闭金脉后，托盘程序仍可使用。';
  }

  async function refresh(command = 'status', silent = false) {
    const write = command !== 'status';
    if (pending) {
      if (!write || !pending.silent) return;
      pending.abort();
    }
    const request = new AbortController();
    request.silent = silent;
    pending = request;
    if (!silent) {
      check.disabled = action.disabled = login.disabled = true;
      result.textContent = command === 'install' ? '正在安装语音组件…' : '';
    }
    try {
      const response = await fetch('/api/voice/' + command, {
        method: write ? 'POST' : 'GET', cache: 'no-store', headers: {'X-Goldvein-Voice': '1'},
        signal: request.signal
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || '操作失败，请刷新状态。');
      if (!data.supported) return;
      render(data);
      if (data.newlyAdded) result.textContent = '已安装插件，请重启魔兽并启用 WeTypeChat。';
      else if (command === 'install') result.textContent = '语音组件已就绪。';
    } catch (error) {
      if (request.signal.aborted) return;
      if (state) login.checked = state.login;
      result.textContent = error instanceof SyntaxError ? '无法连接语音服务，请重启金脉。' : error.message;
    } finally {
      if (pending !== request) return;
      pending = null;
      check.disabled = false;
      login.disabled = !state?.installed;
      action.disabled = !state || (action.value !== 'pause' && (!state.game || !state.wetype));
    }
  }

  open.onclick = () => {
    dialog.showModal();
    refresh();
    timer = setInterval(() => { if (!document.hidden) refresh('status', true); }, 5000);
  };
  dialog.onclose = () => clearInterval(timer);
  el('Close').onclick = () => dialog.close();
  action.onclick = () => refresh(action.value);
  check.onclick = () => refresh();
  login.onchange = () => refresh(login.checked ? 'login-on' : 'login-off');
  window.addEventListener('focus', () => refresh('status', true));
  refresh();
})();
