/* 夸克扫码登录弹窗：二维码展示 + 状态轮询 + 成功后自动刷新配置 */
window.Panel = window.Panel || {};
(function (P) {
  var Q = P.qrLogin = {};
  var sid = null;
  var timer = null;
  var stopped = true;
  var autoRefreshed = 0;          // 连续自动换码次数，避免无人扫码时无限刷新
  var MAX_AUTO_REFRESH = 8;

  function setText(text, kind) {
    var el = P.$('#qr-state');
    if (!el) return;
    el.textContent = text;
    el.className = 'qr-state' + (kind ? ' ' + kind : '');
  }

  function cleanup() {
    if (timer) { clearInterval(timer); timer = null; }
    if (sid) {
      P.post('/quark/login/cancel', { sid: sid }).catch(function () {});
      sid = null;
    }
    stopped = true;
  }

  Q.open = function () {
    stopped = false;
    autoRefreshed = 0;
    P.onModalClose = cleanup;
    P.showModal({
      title: '扫码登录夸克网盘',
      bodyHtml:
        '<div class="qr-wrap">' +
        '  <div class="qr-box"><img id="qr-img" class="qr-img" alt="夸克登录二维码"></div>' +
        '  <div class="qr-hint">打开<b>手机夸克 App</b> → 搜索框右侧<b>相机</b> → 扫码 → 在手机上点「确认登录」</div>' +
        '  <div id="qr-state" class="qr-state">正在生成二维码…</div>' +
        '  <div class="qr-tip">二维码由夸克服务端直接生成。确认后系统自动获取<b>可续期的登录凭证</b>并写入挂载；若提示过期会自动换一张，也可点「换一张二维码」。</div>' +
        '</div>',
      buttons: [
        { label: '换一张二维码', cls: 'btn-outline', onClick: begin },
        { label: '关闭', cls: 'btn-ghost', onClick: P.closeModal }
      ]
    });
    begin();
  };

  async function begin() {
    if (timer) { clearInterval(timer); timer = null; }
    if (sid) {
      try { await P.post('/quark/login/cancel', { sid: sid }); } catch (e) { /* 忽略 */ }
    }
    var img = P.$('#qr-img');
    if (img) img.removeAttribute('src');
    setText('正在生成二维码…', '');
    try {
      var r = await P.post('/quark/login/start', {});
      if (stopped) return;
      sid = r.sid;
      if (img) img.src = r.qr_data_url;
      setText('等待手机扫码…', '');
      timer = setInterval(step, 2000);
      step();
    } catch (e) {
      setText('生成二维码失败：' + e.message, 'error');
    }
  }

  async function step() {
    if (!sid || stopped) return;
    var r;
    try {
      r = await P.get('/quark/login/poll?sid=' + encodeURIComponent(sid));
    } catch (e) {
      setText('查询扫码状态失败：' + e.message, 'error');
      return;
    }
    if (r.state === 'waiting') {
      var secs = (typeof r.remaining === 'number') ? '（剩余 ' + r.remaining + ' 秒）' : '';
      // 后端 waiting 已给友好文案，这里不再把夸克原始错误信息刷给用户
      var extra = (r.code && r.detail) ? ' ' + r.detail : '';
      setText('等待手机扫码并确认…' + secs + extra, '');
      return;
    }
    if (timer) { clearInterval(timer); timer = null; }
    if (r.state === 'expired') {
      sid = null;                    // 后端已销毁会话，无需再 cancel
      if (r.auto_refresh && autoRefreshed < MAX_AUTO_REFRESH && !stopped) {
        autoRefreshed += 1;
        setText((r.detail || '二维码已失效') + '，正在自动换一张…（第 ' + autoRefreshed + ' 次）', 'warn');
        setTimeout(function () { if (!stopped) begin(); }, 1200);
      } else {
        setText((r.detail || '二维码已失效') + '，请点「换一张二维码」', 'warn');
      }
      return;
    }
    if (r.state === 'error') {
      setText(r.detail, 'error');
      return;
    }
    if (r.state === 'success') {
      setText('登录成功，正在刷新状态…', 'ok');
      sid = null;
      stopped = true;
      P.onModalClose = null;
      setTimeout(P.closeModal, 700);
      P.toast('夸克登录成功，Cookie 已自动提取' + (r.warning ? '（挂载待确认）' : ''),
              r.warning ? 'warning' : 'success', 8000);
      if (r.warning) P.toast(r.warning, 'warning', 10000);
      if (P.settings) P.settings.load();
      if (P.dashboard) P.dashboard.load();
    }
  }
})(window.Panel);
