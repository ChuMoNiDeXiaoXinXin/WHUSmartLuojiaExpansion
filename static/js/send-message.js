// 订单消息发送页：学生 / 商家 / 闲置商家 / 配送员共用
(function () {
    var config = window.SEND_MESSAGE_CONFIG || {};
    var role = config.role || 'student';
    var scope = config.scope || '';

    var selectEl = document.getElementById('orderSelect');
    var chatList = document.getElementById('chatList');
    var chatTitle = document.getElementById('chatTitle');
    var inputEl = document.getElementById('msgInput');
    var sendBtn = document.getElementById('sendBtn');
    var toastEl = document.getElementById('toast');

    var orders = [];
    var currentOrderId = '';
    var pollTimer = null;

    var ROLE_LABEL = {
        student: '学生',
        merchant: '商家',
        delivery: '配送员'
    };

    function showToast(msg) {
        if (!toastEl) return;
        toastEl.textContent = msg;
        toastEl.style.display = 'block';
        clearTimeout(showToast._timer);
        showToast._timer = setTimeout(function () {
            toastEl.style.display = 'none';
        }, 1600);
    }

    function esc(text) {
        return String(text == null ? '' : text)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function setInputEnabled(enabled) {
        inputEl.disabled = !enabled;
        sendBtn.disabled = !enabled;
    }

    function loadContext() {
        setInputEnabled(false);
        fetch('/api/messages/order-context?role=' + encodeURIComponent(role) +
            '&scope=' + encodeURIComponent(scope), { credentials: 'same-origin' })
            .then(function (r) { return r.json(); })
            .then(function (res) {
                if (!res || res.code !== 200) {
                    showToast((res && res.msg) || '订单加载失败');
                    return;
                }
                orders = Array.isArray(res.data) ? res.data : [];
                if (!orders.length) {
                    selectEl.innerHTML = '<option value="">暂无相关订单</option>';
                    chatTitle.textContent = '暂无订单';
                    chatList.innerHTML = '<div class="chat-empty">当前没有可以发送消息的订单</div>';
                    setInputEnabled(false);
                    return;
                }

                selectEl.innerHTML = orders.map(function (o, index) {
                    var label = o.orderId + ' · ' + (o.title || '订单');
                    if (o.subtitle) label += ' · ' + o.subtitle;
                    return '<option value="' + esc(o.orderId) + '">' + esc(label) + '</option>';
                }).join('');

                currentOrderId = orders[0].orderId;
                selectEl.value = currentOrderId;
                setInputEnabled(true);
                loadThread();
            })
            .catch(function () { showToast('网络错误，订单加载失败'); });
    }

    function loadThread() {
        if (!currentOrderId) return;
        fetch('/api/messages/order-thread?role=' + encodeURIComponent(role) +
            '&orderId=' + encodeURIComponent(currentOrderId), { credentials: 'same-origin' })
            .then(function (r) { return r.json(); })
            .then(function (res) {
                if (!res || res.code !== 200) return;
                var list = Array.isArray(res.data) ? res.data : [];
                var order = orders.find(function (o) {
                    return String(o.orderId) === String(currentOrderId);
                }) || {};
                chatTitle.textContent = '订单 ' + currentOrderId + (order.title ? ' · ' + order.title : '');

                if (!list.length) {
                    chatList.innerHTML = '<div class="chat-empty">还没有订单消息，发一条吧</div>';
                    return;
                }

                chatList.innerHTML = list.map(function (m) {
                    var fromLabel = m.mine
                        ? '我'
                        : (ROLE_LABEL[m.fromRole] || m.fromRole || '对方');
                    return '' +
                        '<div class="msg-bubble' + (m.mine ? ' mine' : '') + '">' +
                        '<div class="role">' + esc(fromLabel) + '</div>' +
                        '<div class="text">' + esc(m.content) + '</div>' +
                        '<div class="time">' + esc(m.time || '') + '</div>' +
                        '</div>';
                }).join('');
                chatList.scrollTop = chatList.scrollHeight;
            })
            .catch(function () { });
    }

    function sendMessage() {
        var content = inputEl.value.trim();
        if (!content) {
            showToast('请输入消息内容');
            return;
        }
        if (!currentOrderId) {
            showToast('请先选择订单');
            return;
        }

        sendBtn.disabled = true;
        fetch('/api/messages/send-order', {
            method: 'POST',
            credentials: 'same-origin',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                orderId: currentOrderId,
                role: role,
                content: content
            })
        })
            .then(function (r) { return r.json(); })
            .then(function (res) {
                sendBtn.disabled = false;
                if (!res || res.code !== 200) {
                    showToast((res && res.msg) || '发送失败');
                    return;
                }
                inputEl.value = '';
                showToast('消息已发送');
                loadThread();
            })
            .catch(function () {
                sendBtn.disabled = false;
                showToast('网络错误，发送失败');
            });
    }

    selectEl.addEventListener('change', function () {
        currentOrderId = this.value;
        loadThread();
    });
    sendBtn.addEventListener('click', sendMessage);

    loadContext();
    pollTimer = setInterval(loadThread, 5000);
})();
