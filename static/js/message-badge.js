// 站内消息角标：学生显示在「我的」，商家显示在「消息」
// 依赖后端 /api/messages/unread?role=student|merchant
(function () {
    var path = location.pathname;

    // 消息页面由页面自身处理（取消角标，改为未读消息红点）
    if (path === '/Messages' || path === '/MerchantMessage' || path === '/DeliveryMessage' || path === '/Messege2') {
        return;
    }

    function isMerchantPage() {
        if (path.indexOf('/Merchant') === 0) return true;
        return ['/TakeOrders', '/Makeorders', '/WithdrawFundsforMerchant', '/Messege2'].indexOf(path) >= 0;
    }

    function isDeliveryPage() {
        if (path.indexOf('/delivery') === 0) return true;
        return ['/Delivery', '/Revenue', '/Changes'].indexOf(path) >= 0;
    }

    function role() {
        if (isMerchantPage()) return 'merchant';
        if (isDeliveryPage()) return 'delivery';
        return 'student';
    }

    function findNavItem(label) {
        var nodes = document.querySelectorAll('.nav-item, .bn-item');
        for (var i = 0; i < nodes.length; i++) {
            if ((nodes[i].textContent || '').indexOf(label) >= 0) {
                return nodes[i];
            }
        }
        return null;
    }

    function ensureAutoBadge(item) {
        var badge = item.querySelector('.msg-badge-auto');
        if (badge) return badge;

        var host = item.querySelector('.nicon') || item.querySelector('.bn-icon') || item;
        host.style.position = 'relative';
        badge = document.createElement('span');
        badge.className = 'msg-badge-auto';
        badge.style.cssText = [
            'position:absolute',
            'top:-5px',
            'right:-10px',
            'min-width:16px',
            'height:16px',
            'line-height:16px',
            'padding:0 4px',
            'background:#e4393c',
            'color:#fff',
            'border-radius:9px',
            'font-size:10px',
            'font-weight:700',
            'text-align:center',
            'display:none'
        ].join(';');
        host.appendChild(badge);
        return badge;
    }

    function badgeTarget() {
        var r = role();
        if (r === 'merchant') {
            var existing = document.getElementById('msgBadge');
            if (existing) return existing;
            var item = findNavItem('消息');
            return item ? ensureAutoBadge(item) : null;
        }

        if (r === 'delivery') {
            var deliveryBadge = document.getElementById('deliveryMsgBadge');
            if (deliveryBadge) return deliveryBadge;
            var msgItem = findNavItem('消息');
            return msgItem ? ensureAutoBadge(msgItem) : null;
        }

        var top = document.getElementById('studentMsgBadge');
        if (top) return top;
        var mine = findNavItem('我的');
        return mine ? ensureAutoBadge(mine) : null;
    }

    function paint(count) {
        var badge = badgeTarget();
        if (!badge) return;
        if (count > 0) {
            badge.textContent = count > 99 ? '99+' : String(count);
            badge.style.display = 'inline-block';
        } else {
            badge.textContent = '';
            badge.style.display = 'none';
        }
    }

    function update() {
        fetch('/api/messages/unread?role=' + role(), { credentials: 'same-origin' })
            .then(function (r) { return r.json(); })
            .then(function (res) {
                if (!res || res.code !== 200) return;
                paint(Number(res.count || 0));
            })
            .catch(function () { /* 离线或静态打开时忽略 */ });
    }

    window.updateMessageBadges = update;

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', update);
    } else {
        update();
    }
    setInterval(update, 15000);
})();
