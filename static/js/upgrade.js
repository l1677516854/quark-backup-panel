/* 远程升级页：查看服务端地址与凭据、手动上传升级包、记录、回滚、日志 */
window.Panel = window.Panel || {};
(function (P) {
  var U = P.upgrade = {};

  function $(id) { return P.$('#' + id); }

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function note(text, ok) {
    var n = $('up-upload-note');
    if (!n) return;
    n.textContent = text;
    n.style.color = ok === false ? '#c0392b' : '#1a6fee';
  }

  function copy(text, label) {
    // 面板是 http://NAS IP，navigator.clipboard 不一定可用，用老方法兜底。
    var ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    var ok = false;
    try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
    document.body.removeChild(ta);
    P.toast(ok ? (label + '已复制') : (label + '复制失败，请手动选中输入框内容复制'),
            ok ? 'success' : 'error');
  }

  function renderHistory(rows) {
    var body = $('up-history');
    if (!body) return;
    if (!rows.length) {
      body.innerHTML = '<tr><td colspan="6" class="empty">还没有升级记录</td></tr>';
      return;
    }
    body.innerHTML = rows.map(function (r) {
      return '<tr>' +
        '<td>' + esc(r.time) + '</td>' +
        '<td>' + esc(r.action === 'apply' ? '升级' : (r.action === 'rollback' ? '回滚' : r.action)) + '</td>' +
        '<td>' + esc(r.result) + '</td>' +
        '<td>' + esc(r.files == null ? '—' : r.files) + '</td>' +
        '<td>' + esc([r.version, r.note].filter(Boolean).join(' · ') || r.client || '—') + '</td>' +
        '<td><code>' + esc(r.backup_id || '—') + '</code></td>' +
      '</tr>';
    }).join('');
  }

  U.load = async function () {
    var info, tok, logs;
    try { info = await P.get('/upgrade/info'); }
    catch (e) { P.toast('读取升级信息失败：' + e.message, 'error'); return; }
    try { tok = await P.get('/upgrade/token'); } catch (e) { tok = { token: '' }; }
    try { logs = await P.get('/upgrade/logs?lines=60'); } catch (e) { logs = { lines: [] }; }

    $('up-url').value = location.origin;
    $('up-token').value = tok.token || '';
    P.setBadge($('up-version'), 'v' + info.version, 'ok');
    $('up-code-dir').textContent = info.code_dir;
    $('up-writable').textContent = info.code_writable ? '可写，可以远程升级' : '不可写，远程升级会失败';
    $('up-writable').style.color = info.code_writable ? '' : '#c0392b';
    $('up-runtime').textContent = info.runtime_available ? '可用' : '不可用（升级后需手工重启）';
    $('up-max').textContent = info.max_package_mb;
    renderHistory(info.history || []);
    $('up-backup-count').textContent = '可回滚备份 ' + (info.backups || []).length + ' 份（保留最近 5 份）';
    $('up-logs').textContent = (logs.lines || []).join('\n') || '暂无升级日志';
  };

  function upload(file) {
    var btn = $('btn-upload');
    btn.disabled = true;
    note('正在上传 ' + file.name + '（' + Math.round(file.size / 1024) + ' KB）…', true);
    var xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/upgrade/apply', true);
    xhr.setRequestHeader('Content-Type', 'application/octet-stream');
    xhr.setRequestHeader('Authorization', 'Bearer ' + P.getToken());
    xhr.upload.onprogress = function (e) {
      if (e.lengthComputable) {
        note('上传中 ' + Math.round(e.loaded / e.total * 100) + '% …', true);
      }
    };
    xhr.onload = function () {
      btn.disabled = false;
      var data = {};
      try { data = JSON.parse(xhr.responseText); } catch (e) { data = {}; }
      if (xhr.status >= 200 && xhr.status < 300 && data.ok) {
        note('升级成功：替换 ' + data.files + ' 个文件，备份 ' + data.backup_id + '。' +
             (data.restart_message || ''), true);
        P.toast('升级完成，面板正在重启，稍后自动刷新', 'success', 6000);
        setTimeout(function () { U.load(); }, 6000);
      } else {
        var msg = (data && (data.detail || data.message)) || ('HTTP ' + xhr.status);
        note('升级失败：' + (typeof msg === 'string' ? msg : JSON.stringify(msg)), false);
        P.toast('升级失败：' + msg, 'error', 9000);
      }
    };
    xhr.onerror = function () {
      btn.disabled = false;
      note('上传失败：连接中断（面板可能正在重启）', false);
    };
    xhr.send(file);
  }

  document.addEventListener('DOMContentLoaded', function () {
    $('btn-upgrade-refresh').onclick = function () { U.load(); };
    $('btn-copy-url').onclick = function () { copy($('up-url').value, '服务器地址'); };
    $('btn-copy-token').onclick = function () { copy($('up-token').value, '升级令牌'); };
    $('btn-reset-token').onclick = function () {
      P.confirm('重置升级令牌', '重置后，发布程序里填的旧令牌会立即失效，需要重新复制填写。确认重置？',
        async function () {
          try {
            var r = await P.post('/upgrade/token/reset', {});
            $('up-token').value = r.token;
            P.toast('令牌已重置，请重新填到发布程序', 'success');
          } catch (e) { P.toast(e.message, 'error'); }
        }, true);
    };
    $('btn-upload').onclick = function () {
      var f = $('up-file').files[0];
      if (!f) { P.toast('请先选择 .tar.gz 升级包', 'error'); return; }
      if (!/\.(tar\.gz|tgz)$/i.test(f.name)) {
        P.toast('请选择 .tar.gz 升级包', 'error'); return;
      }
      P.confirm('上传并升级', '会先备份现有代码，再用升级包替换 <b>app/ 与 static/</b>，' +
        '完成后自动重启面板（约 3 秒断连）。配置、数据、备份文件都不会动。确认继续？',
        function () { upload(f); }, true);
    };
    $('btn-up-rollback').onclick = function () {
      P.confirm('回滚到最近一次备份', '会用最近一次升级前的代码覆盖当前代码并重启面板。确认回滚？',
        async function () {
          try {
            var r = await P.post('/upgrade/rollback', {});
            P.toast('已回滚到 ' + r.backup_id + '，面板重启中', 'success', 6000);
            setTimeout(function () { U.load(); }, 6000);
          } catch (e) { P.toast(e.message, 'error', 9000); }
        }, true);
    };
    $('btn-up-restart').onclick = async function () {
      try {
        var r = await P.post('/upgrade/restart', {});
        P.toast(r.message, r.ok ? 'success' : 'warning', 7000);
      } catch (e) { P.toast(e.message, 'error'); }
    };
    $('btn-up-logs').onclick = async function () {
      try {
        var r = await P.get('/upgrade/logs?lines=120');
        $('up-logs').textContent = (r.lines || []).join('\n') || '暂无升级日志';
      } catch (e) { P.toast(e.message, 'error'); }
    };
  });
})(window.Panel);
