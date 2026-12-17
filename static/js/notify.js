/* 通知设置：保存 + 机器人联调测试 */
window.Panel = window.Panel || {};
(function (P) {
  var N = P.notify = {};
  var KEYS = {
    text: ['notify_keyword', 'feishu_webhook', 'feishu_secret', 'dingtalk_webhook', 'dingtalk_secret'],
    check: ['notify_enabled', 'notify_on_success', 'notify_on_failure']
  };

  N.collect = function () {
    var out = {};
    KEYS.text.forEach(function (k) { out[k] = P.$('#cfg-' + k).value; });
    KEYS.check.forEach(function (k) { out[k] = P.$('#cfg-' + k).checked ? '1' : '0'; });
    return out;
  };

  N.save = async function () {
    var res = await P.post('/config', { config: N.collect() });
    if (res.warning) P.toast(res.warning, 'warning', 8000);
    return res;
  };

  document.addEventListener('DOMContentLoaded', function () {
    P.$('#btn-save-notify').onclick = async function () {
      try { await N.save(); P.toast('通知设置已保存', 'success'); }
      catch (e) { P.toast(e.message, 'error'); }
    };

    P.$$('[data-test-channel]').forEach(function (btn) {
      btn.onclick = async function () {
        var channel = btn.dataset.testChannel;
        btn.disabled = true;
        try {
          await N.save();  // 测试前先落库，保证用的是输入框里的最新 webhook
          var r = await P.post('/notify/test', { channel: channel });
          P.toast(r.ok ? (channel === 'feishu' ? '飞书' : '钉钉') + '测试消息发送成功'
                       : '发送失败：' + r.detail,
                  r.ok ? 'success' : 'error', 7000);
        } catch (e) { P.toast(e.message, 'error', 7000); }
        finally { btn.disabled = false; }
      };
    });

    P.$('#btn-test-all').onclick = async function () {
      try {
        await N.save();
        var r = await P.post('/notify/broadcast-test', {});
        var names = Object.keys(r.result || {});
        if (!names.length) { P.toast('没有任何已启用的渠道（或通知总开关关闭）', 'warning'); return; }
        var lines = names.map(function (k) {
          return k + '：' + (r.result[k].ok ? '成功' : '失败 ' + r.result[k].detail);
        });
        P.showModal({ title: '群机器人联调结果', bodyHtml: '<p>' + lines.join('<br>') + '</p>' });
      } catch (e) { P.toast(e.message, 'error'); }
    };
  });
})(window.Panel);
