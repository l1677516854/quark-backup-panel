/* 运行历史与日志查看 */
window.Panel = window.Panel || {};
(function (P) {
  var H = P.history = {};
  var MODE = { incremental: '增量备份', full: '全量重下', compare: '仅比对', mirror: '镜像同步', recent: '最新日期补齐' };
  var TRIGGER = { manual: '手动', scheduled: '定时' };

  function statCard(label, value, sub) {
    return '<div class="stat-card"><div class="stat-label">' + label + '</div>' +
           '<div class="stat-value">' + value + '</div>' +
           '<div class="stat-sub">' + (sub || '') + '</div></div>';
  }

  H.load = async function () {
    var data, stats;
    try {
      data = await P.get('/history?limit=100');
      stats = await P.get('/history/stats');
    } catch (e) { P.toast('读取运行历史失败：' + e.message, 'error'); return; }

    P.$('#history-stats').innerHTML =
      statCard('总运行次数', stats.total, '') +
      statCard('成功 / 失败', stats.success + ' / ' + stats.failed, '') +
      statCard('累计传输', P.formatBytes(stats.bytes_transferred), '') +
      statCard('最近一次', stats.last ? (stats.last.status === 'success' ? '成功' : '失败') : '—',
               stats.last ? stats.last.finished_at : '');

    var body = P.$('#history-body');
    var items = data.items || [];
    if (!items.length) {
      body.innerHTML = '<tr><td colspan="9" class="empty">还没有运行记录，去仪表盘点「立即运行」</td></tr>';
      return;
    }
    body.innerHTML = items.map(function (r) {
      var pill = '<span class="pill ' + (r.status === 'running' ? 'running' : r.status) + '">' +
                 (r.status === 'success' ? '成功' : r.status === 'failed' ? '失败' : '运行中') + '</span>';
      return '<tr><td>' + r.id + '</td><td>' + r.started_at + '</td>' +
             '<td>' + (TRIGGER[r.trigger_type] || r.trigger_type) + '</td>' +
             '<td>' + (MODE[r.mode] || r.mode) + '</td><td>' + pill +
             (r.error ? ' <span title="' + r.error.replace(/"/g, '') + '" style="color:var(--red)">⚠</span>' : '') + '</td>' +
             '<td>' + r.files_new + '</td><td>' + r.files_failed + '</td>' +
             '<td>' + P.formatBytes(r.bytes_transferred) + '</td>' +
             '<td><button class="link-btn" data-log="' + r.id + '">查看日志</button></td></tr>';
    }).join('');

    P.$$('[data-log]', body).forEach(function (btn) {
      btn.onclick = async function () {
        try {
          var r = await P.get('/history/' + btn.dataset.log + '/log');
          P.showModal({
            title: '运行 #' + btn.dataset.log + ' 日志',
            bodyHtml: '<pre>' + (r.content || '（空）').replace(/</g, '&lt;') + '</pre>' +
                      '<p class="card-desc">路径：' + (r.path || '') + '</p>',
            wide: true
          });
        } catch (e) { P.toast(e.message, 'error'); }
      };
    });
  };

  document.addEventListener('DOMContentLoaded', function () {
    P.$('#btn-refresh-history').onclick = function () { H.load(); P.toast('历史已刷新'); };
  });
})(window.Panel);
