const dashboard = document.getElementById("admin-dashboard");

if (dashboard) {
    const connection = document.getElementById("dashboard-connection");
    const regions = ["dashboard-mode", "dashboard-mode-notice", "dashboard-stats",
        "dashboard-pagination", "dashboard-orders"];
    let refreshing = false;

    async function refreshDashboard() {
        if (document.hidden || refreshing) return;
        refreshing = true;
        try {
            const response = await fetch(dashboard.dataset.refreshUrl, {cache: "no-store"});
            if (!response.ok) throw new Error("Dashboard refresh failed");
            const next = new DOMParser().parseFromString(await response.text(), "text/html");
            const nextDashboard = next.getElementById("admin-dashboard");
            if (!nextDashboard) {
                if (next.querySelector('form[action="/admin/login"], form[action="/admin/setup"]')) {
                    location.replace("/admin");
                    return;
                }
                throw new Error("Dashboard unavailable");
            }
            for (const id of regions) {
                const current = document.getElementById(id);
                const updated = next.getElementById(id);
                if (updated && !current.contains(document.activeElement) &&
                    current.innerHTML !== updated.innerHTML) {
                    current.innerHTML = updated.innerHTML;
                }
            }
            dashboard.dataset.refreshUrl = nextDashboard.dataset.refreshUrl;
            connection.textContent = "待核對款項及訂單會自動更新。";
        } catch {
            connection.textContent = "暫時無法更新。畫面保留上次確認的資料，稍後將自動重試。";
        } finally {
            refreshing = false;
        }
    }

    setInterval(refreshDashboard, 5000);
    document.addEventListener("visibilitychange", refreshDashboard);
}
