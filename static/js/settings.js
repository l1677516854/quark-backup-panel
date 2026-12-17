/* 备份设置：账号、目录、同步模式、调度 */
window.Panel = window.Panel || {};
(function (P) {
  var S = P.settings = {};
  var CHECKBOX_KEYS = ['schedule_enabled', 'catch_up_enabled', 'verify_after_run',
                       'notify_enabled', 'notify_on_success', 'notify_on_failure'];
  var TEXT_KEYS = ['quark_cookie', 'source_path', 'target_rel', 'schedule_time',
                   'schedule_kind', 'notify_keyword', 'transfers', 'streams'];
  var saved = {};

  function el(id) { return P.$('#cfg-' + id); }

  function applyWeekdays(value) {
    var set = (value || '').split(',').map(function (x) { return x.trim(); });
    P.$$('#weekday-row input').forEach(function (cb) { cb.checked = set.indexOf(cb.value) >= 0; });
  }

  function toggleWeekdays() {
    P.$('#weekday-box').hidden = el('schedule_kind').value !== 'weekly';
  }

  S.load = async function () {
    var data;
    try { data = await P.get('/config'); }
    catch (e) { P.toast('读取配置失败：' + e.message, 'error'); return; }
    var c = data.config || {};
    saved = c;
    TEXT_KEYS.forEach(function (k) { if (el(k)) el(k).value = c[k] || ''; });
    CHECKBOX_KEYS.forEach(function (k) { if (el(k)) el(k).checked = c[k] === '1'; });
    var radios = P.$$('input[name=sync_mode]');
    radios.forEach(function (r) { r.checked = r.value === (c.sync_mode || 'incremental'); });
    applyWeekdays(c.schedule_weekdays);
    toggleWeekdays();
    var root = data.backup_root || '/nas';
    P.$('#backup-root-prefix').textContent = P.fmtRoot(root);
    P.$('#desc-backup-root').textContent = root;
    P.$('#side-backup-root').textContent = root;
    var warn = P.$('#nas-local-warn');
    if (warn) {
      // /volume1 是 NAS 上的正常挂载根，不能当成「本机预览」误报。
      var isWin = /^[A-Za-z]:/.test(root) || (root.indexOf('\\') >= 0 && root.indexOf('/') < 0);
      warn.textContent = isWin
        ? ' ⚠ 当前是本机预览：「浏览 NAS 目录」列出的只是本机目录，部署到 NAS 后才会列出真实共享文件夹。'
        : '';
    }
    var has = data.has || {};
    var configured = has.credential_configured || has.quark_cookie;
    P.setBadge(P.$('#cookie-badge'), configured ? '已配置' : '未配置', configured ? 'ok' : 'warn');
    P.setBadge(P.$('#feishu-badge'), has.feishu_webhook ? '已配置' : '未配置', has.feishu_webhook ? 'ok' : '');
    P.setBadge(P.$('#dingtalk-badge'), has.dingtalk_webhook ? '已配置' : '未配置', has.dingtalk_webhook ? 'ok' : '');
    S.refreshLoginStatus();
    await S.refreshSchedule();
  };

  // 「定时没执行」的自检信息，直接从后端诊断接口拿，不靠猜。
  S.refreshSchedule = async function () {
    if (!P.$('#schedule-diag')) return;
    try {
      var d = await P.get('/system/scheduler');
      P.$('#diag-next-run').textContent = d.next_run_time || '未排期（定时已停用）';
      P.$('#diag-now').textContent = d.now_beijing;
      P.$('#diag-local').textContent = d.now_system_local +
        (d.system_tz !== '(未设置)' ? ' [TZ=' + d.system_tz + ']' : '');
      P.$('#diag-jobs').textContent = '调度进程：' + (d.scheduler_running ? '运行中' : '未运行') +
        ' · 时区 ' + d.timezone + ' · 设定 ' + d.schedule_time +
        ' · 今天已跑 ' + d.today_scheduled_runs + ' 次' +
        (d.catch_up_enabled ? ' · 补跑已开' : ' · 补跑已关');
      P.$('#diag-today').textContent = (d.notes || []).join(' ｜ ');
      var ev = (d.recent_events || [])[0];
      P.$('#diag-last-tick').textContent = ev
        ? ('最近触发记录：' + ev.at + ' [' + ev.outcome + '] ' + ev.reason)
        : '暂无定时触发记录。';
    } catch (e) {
      P.$('#diag-next-run').textContent = '读取诊断失败：' + e.message;
    }
  };

  S.refreshLoginStatus = async function () {
    var r;
    try { r = await P.get('/quark/status'); } catch (e) { return; }
    var summary = P.$('#quark-login-summary');
    var sub = P.$('#quark-login-sub');
    if (!summary || !sub) return;
    if (!r.cookie_configured) {
      summary.textContent = '未登录';
      sub.textContent = '点「扫码登录夸克」，用手机夸克 App 扫一次码即可。';
      P.setBadge(P.$('#cookie-badge'), '未配置', 'warn');
      return;
    }
    var ok = r.health === 'ok';
    summary.textContent = ok ? '已登录' : '登录态异常';
    var parts = [];
    if (r.cookie_source) parts.push('来源：' + r.cookie_source);
    if (r.cookie_updated_at) parts.push('获取时间：' + r.cookie_updated_at);
    parts.push(ok ? '校验通过' : (r.detail || '校验未通过'));
    sub.textContent = parts.join(' · ');
    P.setBadge(P.$('#cookie-badge'), ok ? '正常' : '异常', ok ? 'ok' : 'bad');
  };

  S.collect = function () {
    var out = {};
    TEXT_KEYS.forEach(function (k) { if (el(k)) out[k] = el(k).value; });
    CHECKBOX_KEYS.forEach(function (k) { if (el(k)) out[k] = el(k).checked ? '1' : '0'; });
    var picked = P.$$('#weekday-row input:checked').map(function (cb) { return cb.value; });
    out.schedule_weekdays = picked.join(',');
    var mode = P.$('input[name=sync_mode]:checked');
    out.sync_mode = mode ? mode.value : 'incremental';
    return out;
  };

  async function saveAll(confirmMirror) {
    var payload = { config: S.collect(), confirm_mirror: !!confirmMirror };
    try {
      var res = await P.post('/config', payload);
      P.toast('设置已保存，下次运行 ' + (res.next_run_time || '未排期'),
              res.warning ? 'warning' : 'success', res.warning ? 8000 : 3800);
      if (res.warning) P.toast(res.warning, 'warning', 9000);
      await S.load();
      if (P.dashboard) P.dashboard.load();
    } catch (e) { P.toast(e.message, 'error', 7000); }
  }

  async function openTree() {
    var selected = el('source_path').value || '/quark';
    P.showModal({
      title: '选择网盘备份目录',
      bodyHtml: '<p class="card-desc">点目录名展开下级，选中后点「使用此目录」。</p>' +
                '<div class="tree-root" id="tree-root"><div class="tree-empty">加载中…</div></div>' +
                '<p class="card-desc">当前选中：<code id="tree-selected">' + selected + '</code></p>',
      buttons: [
        { label: '取消', cls: 'btn-ghost', onClick: P.closeModal },
        { label: '使用此目录', cls: 'btn-primary', onClick: function () {
            el('source_path').value = selected;
            P.closeModal();
            P.toast('已填入源目录，记得点「保存设置」', 'success');
          } }
      ],
      onOpen: function () { renderTree('/quark'); }
    });

    async function renderTree(path) {
      var root = P.$('#tree-root');
      root.innerHTML = '<div class="tree-empty">加载中…</div>';
      var data;
      try { data = await P.get('/quark/dirs?path=' + encodeURIComponent(path)); }
      catch (e) { root.innerHTML = '<div class="tree-empty">' + e.message + '</div>'; return; }
      root.innerHTML = '';
      if (!data.dirs.length) { root.innerHTML = '<div class="tree-empty">此目录下没有子文件夹（文件 ' + data.file_count + ' 个）</div>'; return; }
      data.dirs.forEach(function (d) {
        var full = (path === '/' ? '' : path) + '/' + d.name;
        var node = document.createElement('div');
        node.className = 'tree-node' + (full === selected ? ' selected' : '');
        node.innerHTML = '<span class="tree-caret">▶</span><span>📁</span><span class="tree-name">' + d.name + '</span>';
        var children = document.createElement('div');
        children.className = 'tree-children';
        children.hidden = true;
        var opened = false;
        node.onclick = function () {
          P.$$('.tree-node', root).forEach(function (n) { n.classList.remove('selected'); });
          node.classList.add('selected');
          selected = full;
          P.$('#tree-selected').textContent = full;
          if (!opened) {
            opened = true;
            children.hidden = false;
            renderChild(full, children);
            node.querySelector('.tree-caret').textContent = '▼';
          } else {
            children.hidden = !children.hidden;
            node.querySelector('.tree-caret').textContent = children.hidden ? '▶' : '▼';
          }
        };
        root.appendChild(node);
        root.appendChild(children);
      });
    }

    async function renderChild(path, container) {
      container.innerHTML = '<div class="tree-empty">加载中…</div>';
      var data;
      try { data = await P.get('/quark/dirs?path=' + encodeURIComponent(path)); }
      catch (e) { container.innerHTML = '<div class="tree-empty">' + e.message + '</div>'; return; }
      container.innerHTML = '';
      if (!data.dirs.length) { container.innerHTML = '<div class="tree-empty">无子目录</div>'; return; }
      data.dirs.forEach(function (d) {
        var full = path + '/' + d.name;
        var node = document.createElement('div');
        node.className = 'tree-node';
        node.innerHTML = '<span class="tree-caret">·</span><span>📁</span><span>' + d.name + '</span>';
        node.onclick = function (e) {
          e.stopPropagation();
          P.$$('.tree-node', P.$('#tree-root')).forEach(function (n) { n.classList.remove('selected'); });
          node.classList.add('selected');
          selected = full;
          P.$('#tree-selected').textContent = full;
        };
        container.appendChild(node);
      });
    }
  }

  document.addEventListener('DOMContentLoaded', function () {
    P.$('#btn-qr-login').onclick = function () { P.qrLogin.open(); };

    P.$('#btn-save-settings').onclick = function () {
      var mode = P.$('input[name=sync_mode]:checked');
      if (mode && mode.value === 'mirror') {
        P.confirm('镜像同步是危险选项',
          '镜像同步会删除 NAS 上那些网盘里已经不存在的文件。<br>确认要把定时任务的同步模式改成镜像模式吗？',
          function () { saveAll(true); }, true);
      } else { saveAll(false); }
    };

    P.$('#btn-save-cookie').onclick = async function () {
      var cookie = el('quark_cookie').value.trim();
      if (!cookie || cookie.indexOf('******') === 0) { P.toast('请粘贴完整 Cookie', 'error'); return; }
      try {
        var res = await P.post('/quark/cookie', { cookie: cookie });
        P.toast(res.warning ? res.warning : 'Cookie 已保存，登录态正常',
                res.warning ? 'warning' : 'success', 8000);
        await S.load();
        if (P.dashboard) P.dashboard.load();
      } catch (e) { P.toast(e.message, 'error', 7000); }
    };

    P.$('#btn-check-cookie').onclick = async function () {
      try {
        var r = await P.get('/quark/status');
        var ok = r.health === 'ok';
        P.toast(ok ? '夸克登录态正常' : ('登录态异常：' + (r.detail || '未知原因')), ok ? 'success' : 'error', 8000);
        S.refreshLoginStatus();
      } catch (e) { P.toast(e.message, 'error'); }
    };

    P.$('#btn-cookie-help').onclick = function () {
      var box = P.$('#cookie-help'); box.hidden = !box.hidden;
    };
    P.$('#btn-browse').onclick = openTree;
    el('schedule_kind').onchange = toggleWeekdays;
  });
})(window.Panel);
