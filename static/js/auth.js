// 身份同步：后端 Flask session 是唯一身份来源，前端 localStorage.wuhanId 只做镜像。
// 浏览器关闭后 session Cookie 自动失效，下次打开任意页面时这里会清掉残留的 wuhanId 并跳转登录。
(function () {
    async function syncIdentity() {
        try {
            const r = await fetch('/api/current_user', { credentials: 'same-origin' });
            const data = await r.json();
            const uid = data && data.user_id ? String(data.user_id) : '';
            const path = location.pathname;
            const isPublicPage = path === '/login' || path === '/register' || path === '/';

            if (!uid) {
                localStorage.removeItem('wuhanId');
                sessionStorage.removeItem('wuhanId');
                localStorage.removeItem('canteen_roles');
                if (!isPublicPage) location.href = '/login';
                return;
            }

            // 与后端保持同一个 id
            localStorage.setItem('wuhanId', uid);
            sessionStorage.setItem('wuhanId', uid);
            // 镜像多角色信息，供「我的」页显示可切换身份入口
            var mirrorRoles = Array.isArray(data.all_roles) && data.all_roles.length
                ? data.all_roles
                : data.roles;
            if (Array.isArray(mirrorRoles)) {
                localStorage.setItem('canteen_roles', JSON.stringify(mirrorRoles));
            }
        } catch (e) {
            // 离线/静态打开模板时忽略
        }
    }

    window.syncIdentity = syncIdentity;
    syncIdentity();
})();
