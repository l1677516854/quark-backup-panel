/* 通用 UI：提示条、弹窗、格式化 */
window.Panel = window.Panel || {};
(function (P) {
  P.$ = function (sel, root) { return (root || document).querySelector(sel); };
  P.$$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };

  P.toast = function (message, type, ms) {
    var root = P.$('#toast-root');
    var el = document.createElement('div');
    el.className = 'toast ' + (type || 'info');
    el.textContent = message;
    root.appendChild(el);
    setTimeout(function () { el.remove(); }, ms || 3800);
  };

  P.formatBytes = function (n) {
    n = Number(n || 0);
    if (n < 1024) return n + ' B';
    var units = ['KB', 'MB', 'GB', 'TB'];
    var i = -1;
    do { n /= 1024; i++; } while (n >= 1024 && i < units.length - 1);
    return n.toFixed(1) + ' ' + units[i];
  };

  /* 挂载根前缀：Linux /nas → /nas/；UNC \\server\share → \\server\share\ */
  P.fmtRoot = function (root) {
    root = String(root || '/nas');
    var sep = (root.indexOf('\\') >= 0 && root.indexOf('/') < 0) ? '\\' : '/';
    return root.replace(/[/\\]+$/, '') + sep;
  };

  P.setBadge = function (el, text, kind) {
    if (!el) return;
    el.textContent = text;
    el.className = 'badge' + (kind ? ' ' + kind : '');
  };

  /* 通用弹窗：{ title, bodyHtml, buttons: [{label, cls, onClick}], wide } */
  P.showModal = function (opt) {
    P.$('#modal-title').textContent = opt.title || '';
    P.$('#modal-body').innerHTML = opt.bodyHtml || '';
    var foot = P.$('#modal-foot');
    foot.innerHTML = '';
    (opt.buttons || [{ label: '关闭', cls: 'btn-ghost' }]).forEach(function (b) {
      var btn = document.createElement('button');
      btn.className = 'btn ' + (b.cls || 'btn-ghost');
      btn.textContent = b.label;
      btn.onclick = function () { if (b.onClick) b.onClick(); else P.closeModal(); };
      foot.appendChild(btn);
    });
    P.$('#modal-box').style.width = opt.wide ? 'min(860px,100%)' : 'min(680px,100%)';
    P.$('#modal-mask').hidden = false;
    if (opt.onOpen) opt.onOpen(P.$('#modal-body'));
  };

  P.onModalClose = null;   // 弹窗关闭时的清理钩子（扫码轮询用它停定时器）
  P.closeModal = function () {
    P.$('#modal-mask').hidden = true;
    if (P.onModalClose) {
      var fn = P.onModalClose;
      P.onModalClose = null;
      try { fn(); } catch (e) { /* 清理失败不影响关窗 */ }
    }
  };

  P.confirm = function (title, text, onYes, danger) {
    P.showModal({
      title: title,
      bodyHtml: '<div style="font-size:14px;line-height:1.7">' + text + '</div>',
      buttons: [
        { label: '取消', cls: 'btn-ghost', onClick: P.closeModal },
        { label: '确认', cls: danger ? 'btn-danger-ghost' : 'btn-primary', onClick: function () { P.closeModal(); onYes(); } }
      ]
    });
  };

  document.addEventListener('DOMContentLoaded', function () {
    P.$('#modal-close').onclick = P.closeModal;
    P.$('#modal-mask').addEventListener('click', function (e) {
      if (e.target === P.$('#modal-mask')) P.closeModal();
    });
  });
})(window.Panel);
