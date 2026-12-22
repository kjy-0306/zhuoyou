// Refresh recruitment information without disturbing the create and join forms.
let refreshing = false;
let joinDraft = null;

async function refreshRecruitment() {
    if (document.hidden || refreshing) return;
    refreshing = true;
    try {
        const response = await fetch(location.href, { cache: "no-store" });
        if (!response.ok) return;
        const updated = new DOMParser().parseFromString(await response.text(), "text/html");
        for (const id of ["match-list-live", "match-summary"]) {
            const current = document.getElementById(id);
            const next = updated.getElementById(id);
            if (current && next && current.innerHTML !== next.innerHTML) {
                current.innerHTML = next.innerHTML;
            }
        }
        const actions = document.getElementById("match-actions");
        const nextActions = updated.getElementById("match-actions");
        if (!actions || !nextActions) return;
        const join = actions.querySelector("[data-join-form]");
        const nextJoin = nextActions.querySelector("[data-join-form]");
        if (join) {
            joinDraft = { nickname: join.elements.nickname.value, people: join.elements.people.value };
            if (nextJoin) {
                join.elements.people.max = nextJoin.elements.people.max;
                return;
            }
        }
        if (actions.outerHTML !== nextActions.outerHTML) {
            if (nextJoin && joinDraft) {
                nextJoin.elements.nickname.value = joinDraft.nickname;
                nextJoin.elements.people.value = joinDraft.people;
            }
            actions.replaceWith(nextActions);
        }
    } catch {
        // Keep the current page usable if a refresh temporarily fails.
    } finally {
        refreshing = false;
    }
}

setInterval(refreshRecruitment, 5000);
document.addEventListener("visibilitychange", refreshRecruitment);
