/* 发布程序主逻辑：连接测试、打包、上传升级、远端运维 */
window.Pub = window.Pub || {};
(function (P) {
  var busy = false;
  var BUTTONS = ['btn-verify', 'btn-save', 'btn-pack', 'btn-publish',
                 'btn-local-check', 'btn-remote-info', 'btn-remote-logs',
                 'btn-restart', 'btn-rollback'];

  function setBusy(v) {
    busy = v;
    BUTTONS.forEach(function (id) {
      var el = P.$('#' + id);
      if (el) el.disabled = v;
    });
  }

  function out(text) { P.$('#remote-out').textContent = text; }

  async function init() {
    var suggested = '';
    try {
      var d = await P.get('/api/defaults');
      suggested = d.suggested_local_dir || '';
    } catch (e) { P.log('读取默认目录失败：' + e.message); }
    try {
      var c = await P.get('/api/config');
      P.fill(c.config);
      if (!P.$('#local_dir').value && suggested) P.$('#local_dir').value = suggested;
      P.result('verify-result', '已载入本机保存的配置。');
    } catch (e) { P.result('verify-result', '读取配置失败：' + e.message, 'bad'); }
  }

  async function simplePost(path, title, target) {
    if (busy) return;
    setBusy(true);
    try {
      var r = await P.post(path, P.collect());
      if (target === 'remote') {
        var payload = r.result || {};
        var text = payload.lines ? payload.lines.join('\n')
                                 : JSON.stringify(payload, null, 2);
        out(title + '：\n' + text);
      } else {
        P.result('verify-result', title + '成功', 'ok');
      }
    } catch (e) {
      if (target === 'remote') out(title + '失败：' + e.message);
      else P.result('verify-result', title + '失败：' + e.message, 'bad');
    } finally { setBusy(false); }
  }

  async function verify() {
    if (busy) return;
    setBusy(true);
    P.result('verify-result', '正在连接远端…');
    try {
      var r = await P.post('/api/verify', P.collect());
      var v = r.result;
      P.badge('conn-badge', '已连接 v' + v.version, 'ok');
      P.result('verify-result',
        '连接成功：远端版本 v' + v.version + '，代码目录 ' + v.code_dir +
        '，' + (v.code_writable ? '可写' : '不可写（升级会失败）') +
        '，' + (v.runtime_available ? '可自动重启' : '需手工重启'), 'ok');
    } catch (e) {
      P.badge('conn-badge', '连接失败', 'bad');
      P.result('verify-result', '连接失败：' + e.message, 'bad');
    } finally { setBusy(false); }
  }

  async function localCheck() {
    if (busy) return;
    setBusy(true);
    try {
      var r = await P.post('/api/local-check', P.collect());
      P.result('local-result',
        r.exists ? ('目录可用 · app/ ' + (r.has_app ? '✓' : '✗') +
                    ' · static/ ' + (r.has_static ? '✓' : '✗') +
                    ' · 代码版本 v' + r.version)
                 : '目录不存在：' + r.root,
        (r.exists && r.has_app) ? 'ok' : 'bad');
    } catch (e) { P.result('local-result', e.message, 'bad'); }
    finally { setBusy(false); }
  }

  async function packOnly() {
    if (busy) return;
    setBusy(true); P.clearLog(); P.badge('run-badge', '打包中', 'run');
    try {
      var cfg = P.collect();
      await P.post('/api/config', cfg);
      P.log('打包本机代码：' + cfg.local_dir);
      P.progress(25);
      var r = await P.post('/api/pack', cfg);
      P.progress(100);
      P.showPkg(r.package);
      P.log('仅打包完成：' + r.package.name + '（' + P.fmtBytes(r.package.size) + '）');
      P.log('可以直接在 NAS 面板「远程升级」页手动上传这个文件。');
      P.badge('run-badge', '仅打包完成（未上传）', 'ok');
    } catch (e) {
      P.log('打包失败：' + e.message);
      P.badge('run-badge', '打包失败', 'bad');
    } finally { setBusy(false); }
  }

  async function publish() {
    if (busy) return;
    setBusy(true); P.clearLog(); P.badge('run-badge', '执行中', 'run');
    try {
      var cfg = P.collect();
      if (!cfg.server_url) throw new Error('请先填服务器端程序地址');
      if (cfg.auth_mode === 'token' && !cfg.token) throw new Error('请先填升级令牌');
      P.log('1/4 保存配置');
      await P.post('/api/config', cfg);
      P.progress(10);
      P.log('2/4 打包本机代码：' + cfg.local_dir);
      var packed = await P.post('/api/pack', cfg);
      var pkg = packed.package;
      P.showPkg(pkg);
      P.log('    打包完成：' + pkg.name + '，' + pkg.files + ' 个文件，' +
            P.fmtBytes(pkg.size) + '，版本 v' + pkg.version);
      P.progress(40);
      P.log('3/4 上传到 ' + cfg.server_url + '（带 SHA256 校验）');
      var body = P.collect();
      body.name = pkg.name;
      var up = await P.post('/api/upload', body);
      P.progress(90);
      var r = up.result;
      P.log('4/4 远端安装完成：替换 ' + r.files + ' 个文件，备份 ' + r.backup_id);
      P.log('    重启：' + (r.restart_message || '—'));
      P.progress(100);
      P.badge('run-badge', '发布成功', 'ok');
      P.badge('conn-badge', '已连接', 'ok');
      P.result('verify-result', '发布完成，NAS 面板约 3 秒后重启生效。', 'ok');
    } catch (e) {
      P.log('发布失败：' + e.message);
      P.badge('run-badge', '发布失败', 'bad');
      P.result('verify-result', '发布失败：' + e.message, 'bad');
    } finally { setBusy(false); }
  }

  function bind() {
    P.$('#auth_mode').onchange = P.toggleAuth;
    P.$('#btn-verify').onclick = verify;
    P.$('#btn-local-check').onclick = localCheck;
    P.$('#btn-pack').onclick = packOnly;
    P.$('#btn-publish').onclick = publish;
    P.$('#btn-save').onclick = function () { simplePost('/api/config', '保存配置'); };
    P.$('#btn-remote-info').onclick = function () { simplePost('/api/remote/info', '远端信息', 'remote'); };
    P.$('#btn-remote-logs').onclick = function () { simplePost('/api/remote/logs', '升级日志', 'remote'); };
    P.$('#btn-restart').onclick = function () {
      if (!window.confirm('重启 NAS 上的面板？会短暂断连几秒。')) return;
      simplePost('/api/remote/restart', '重启结果', 'remote');
    };
    P.$('#btn-rollback').onclick = function () {
      if (!window.confirm('回滚到最近一次升级前的备份？会重启面板。')) return;
      simplePost('/api/remote/rollback', '回滚结果', 'remote');
    };
  }

  document.addEventListener('DOMContentLoaded', function () {
    bind();
    init();
  });
})(window.Pub);
