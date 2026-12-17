/* 仪表盘：状态、自检、立即运行、实时进度 */
window.Panel = window.Panel || {};
(function (P) {
  var D = P.dashboard = {};
  var statusData = null;

  function dot(kind) { return '<i class="dot ' + (kind || '') + '"></i>'; }

  function checkRow(k, v, ok, warn) {
    return '<div class="check-item">' + dot(ok === true ? 'ok' : (warn ? 'warn' : 'bad')) +
           '<span class="k">' + k + '</span><span class="v">' + v + '</span></div>';
  }

  D.load = async function () {
    var st, qs;
    try { st = await P.get('/system/status'); statusData = st; }
    catch (e) { P.toast('读取系统状态失败：' + e.message, 'error'); return; }
    try { qs = await P.get('/quark/status'); } catch (e) { qs = { health: 'unknown' }; }

    P.$('#sys-version').textContent = 'v' + st.version;
    P.$('#side-backup-root').textContent = st.backup_root;
    P.$('#backup-root-prefix').textContent = P.fmtRoot(st.backup_root);
    P.$('#desc-backup-root').textContent = st.backup_root;

    var health = qs.health;
    var connText = !qs.cookie_configured ? '未配置 Cookie' :
                   (health === 'ok' ? '登录态正常' : '登录态异常');
    var connKind = health === 'ok' ? 'ok' : (qs.cookie_configured ? 'bad' : 'warn');
    P.$('#stat-connection').textContent = connText;
    P.$('#stat-connection-sub').textContent = qs.detail ||
      ((qs.cookie_source ? '来源：' + qs.cookie_source + ' · ' : '') + '每天 04:45 自动检测');
    P.$('#conn-dot').className = 'dot ' + connKind;
    P.$('#conn-text').textContent = connText;

    P.$('#stat-next').textContent = st.schedule_enabled ? (st.next_run_time || '未排期') : '已停用';
    P.$('#stat-next-sub').textContent = st.schedule_enabled
      ? ('北京时间 ' + (st.now_beijing || '') + ' · 今日定时 ' +
         (st.today_scheduled_runs || 0) + ' 次')
      : '在备份设置里可重新启用';

    var last = st.last_run;
    P.$('#stat-last').textContent = last ? (last.status === 'success' ? '成功' : '失败') : '尚无记录';
    P.$('#stat-last-sub').textContent = last
      ? ('#' + last.id + ' ' + last.mode + ' · 新增 ' + last.files_new + ' / 失败 ' + last.files_failed)
      : '点「立即运行」可先验证链路';

    var disk = st.disk || {};
    P.$('#stat-disk').textContent = disk.free != null ? P.formatBytes(disk.free) : '—';
    P.$('#stat-disk-sub').textContent = disk.percent != null ? ('已用 ' + disk.percent + '%') : (disk.error || '');

    var rows = [
      checkRow('OpenList 服务', st.openlist_url + (st.openlist_reachable ? ' · 可达' : ' · 不可达'), st.openlist_reachable),
      checkRow('rclone 传输引擎', st.rclone_available ? '已安装' : '未安装（容器内应有）', st.rclone_available),
      checkRow('NAS 目标目录', st.target_hint || st.mount_hint || '未检查',
               st.target_writable === true, !st.target_writable),
      checkRow('夸克登录态', qs.cookie_configured ? (health === 'ok' ? '正常' : '异常') : '未配置', health === 'ok'),
      checkRow('定时任务', st.schedule_enabled
        ? ((st.next_run_time || '未排期') + ' · 今日 ' + (st.today_scheduled_runs || 0) + ' 次')
        : '已停用', st.schedule_enabled, !st.schedule_enabled),
      checkRow('服务版本', 'v' + st.version, true)
    ];
    P.$('#system-check').innerHTML = rows.join('');
    D.tick();
  };

  D.tick = async function () {
    var p;
    try { p = await P.get('/backup/progress'); } catch (e) { return; }
    var running = !!p.running;
    var badge = P.$('#run-state-badge');
    P.setBadge(badge, running ? '运行中' : '空闲', running ? 'info' : '');
    P.$('#btn-run').disabled = running;
    P.$('#btn-stop').disabled = !running;
    var pct = Number(p.percent || 0);
    P.$('#progress-fill').style.width = pct + '%';
    P.$('#progress-percent').textContent = pct + '%';
    P.$('#progress-text').textContent = running
      ? ('正在运行 #' + p.run_id + ' · ' + (p.mode || ''))
      : (p.current_line || '等待运行');
    P.$('#progress-detail').textContent = running
      ? ('已传 ' + P.formatBytes(p.total_bytes) + ' · 新增 ' + p.files_new +
         ' · 失败 ' + p.files_failed + (p.eta ? ' · 预计剩余 ' + p.eta : '') +
         (p.current_line ? ' · ' + p.current_line : ''))
      : '';
  };

  document.addEventListener('DOMContentLoaded', function () {
    P.$('#btn-refresh-status').onclick = function () { D.load(); P.toast('状态已刷新'); };

    P.$('#btn-run').onclick = function () {
      var mode = P.$('#run-mode').value;
      var go = async function (confirmMirror) {
        try {
          await P.post('/backup/run', { mode: mode, confirm_mirror: confirmMirror });
          P.toast('任务已启动：' + mode, 'success');
          D.tick();
        } catch (e) { P.toast(e.message, 'error'); }
      };
      if (mode === 'mirror') {
        P.confirm('镜像同步会删除文件',
          '镜像模式会把 <b>NAS 目标目录中、网盘里已不存在的文件删掉</b>。<br>这些 .bak 是数据库备份，删除不可恢复。<br><br>确认要执行吗？',
          function () { go(true); }, true);
      } else if (mode === 'full') {
        P.confirm('全量重下',
          '本次会重新下载源目录下的全部文件（约 16.5GB），耗时较长。确认执行？',
          function () { go(false); }, true);
      } else { go(false); }
    };

    P.$('#btn-stop').onclick = function () {
      P.confirm('停止当前任务', '会终止正在运行的传输进程，已下载完成的文件保留。确认停止？', async function () {
        try { await P.post('/backup/stop', {}); P.toast('已发送停止信号', 'warning'); }
        catch (e) { P.toast(e.message, 'error'); }
      }, true);
    };
  });
})(window.Panel);
