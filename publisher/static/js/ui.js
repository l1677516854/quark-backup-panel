/* 表单读写、日志、进度、结果展示 */
window.Pub = window.Pub || {};
(function (P) {
  var FIELDS = ['server_url', 'auth_mode', 'token', 'username', 'password',
                'local_dir', 'note'];
  var CHECKS = ['include_app', 'include_static', 'include_requirements', 'auto_restart'];
  var lines = [];

  P.$ = function (sel) { return document.querySelector(sel); };

  P.esc = function (s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  };

  P.fmtBytes = function (n) {
    n = Number(n || 0);
    var units = ['B', 'KB', 'MB', 'GB'], i = 0;
    while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
    return (i ? n.toFixed(1) : n) + ' ' + units[i];
  };

  P.badge = function (id, text, kind) {
    var el = P.$('#' + id);
    if (!el) return;
    el.textContent = text;
    el.className = 'badge' + (kind ? ' ' + kind : '');
  };

  P.result = function (id, text, kind) {
    var el = P.$('#' + id);
    if (!el) return;
    el.textContent = text;
    el.className = 'result' + (kind ? ' ' + kind : '');
  };

  P.progress = function (pct) {
    P.$('#progress-fill').style.width = Math.max(0, Math.min(100, pct)) + '%';
  };

  P.clearLog = function () {
    lines = [];
    P.$('#log').textContent = '';
    P.progress(0);
  };

  P.log = function (text) {
    var stamp = new Date().toLocaleTimeString('zh-CN', { hour12: false });
    lines.push('[' + stamp + '] ' + text);
    var el = P.$('#log');
    el.textContent = lines.join('\n');
    el.scrollTop = el.scrollHeight;
  };

  P.collect = function () {
    var out = {};
    FIELDS.forEach(function (k) {
      var el = P.$('#' + k);
      if (el) out[k] = (k === 'password') ? el.value : el.value.trim();
    });
    CHECKS.forEach(function (k) {
      var el = P.$('#' + k);
      if (el) out[k] = el.checked;
    });
    return out;
  };

  P.fill = function (cfg) {
    FIELDS.forEach(function (k) {
      var el = P.$('#' + k);
      if (el && cfg[k] != null) el.value = cfg[k];
    });
    CHECKS.forEach(function (k) {
      var el = P.$('#' + k);
      if (el && cfg[k] != null) el.checked = !!cfg[k];
    });
    P.toggleAuth();
  };

  P.toggleAuth = function () {
    var mode = P.$('#auth_mode').value;
    P.$('#token-box').hidden = mode !== 'token';
    P.$('#pwd-box').hidden = mode !== 'password';
  };

  P.showPkg = function (pkg) {
    P.$('#pkg-info').innerHTML =
      '升级包：<code>' + P.esc(pkg.name) + '</code> · ' + P.fmtBytes(pkg.size) +
      ' · ' + P.esc(pkg.files) + ' 个文件 · 代码版本 v' + P.esc(pkg.version || '?') + '<br>' +
      'SHA256：<code>' + P.esc(pkg.sha256) + '</code><br>' +
      '本地路径：<code>' + P.esc(pkg.path) + '</code>';
  };
})(window.Pub);
