const reservation = document.getElementById("reservation");

if (reservation) {
    const date = document.getElementById("date");
    const time = document.getElementById("time");
    const start = document.getElementById("start");
    const guests = document.getElementById("guests");
    const hours = document.getElementById("hours");
    const quote = document.getElementById("quote-value");
    const optionCards = [...document.querySelectorAll(".table-option")];
    const submit = document.getElementById("reserve-button");
    const availabilityNote = document.getElementById("availability-note");
    const amountLabel = document.getElementById("quote-amount");
    const breakdown = document.getElementById("quote-breakdown");
    let rate = Number(reservation.dataset.rate);
    let revision = 0;
    let available = false;

    function taipeiParts(timestamp) {
        return Object.fromEntries(new Intl.DateTimeFormat("en-CA", {
            timeZone: "Asia/Taipei", year: "numeric", month: "2-digit", day: "2-digit",
            hour: "2-digit", minute: "2-digit", hourCycle: "h23",
        }).formatToParts(new Date(timestamp)).map(part => [part.type, part.value]));
    }

    const nextSlot = taipeiParts(Math.ceil((Date.now() + 10 * 60000) / 1800000) * 1800000);
    const today = taipeiParts(Date.now());
    date.min = today.year + "-" + today.month + "-" + today.day;
    date.value = nextSlot.year + "-" + nextSlot.month + "-" + nextSlot.day;
    time.value = nextSlot.hour + ":" + nextSlot.minute;

    function updateSummary() {
        const startTime = new Date(date.value + "T" + time.value + ":00+08:00");
        const selected = reservation.querySelector('input[name="desk"]:checked');
        const people = guests.valueAsNumber;
        const duration = Number(hours.value);
        document.getElementById("summary-date").textContent = date.value || "請選擇日期";
        document.getElementById("summary-time").textContent = Number.isFinite(startTime.getTime())
            ? time.value + " — " + new Intl.DateTimeFormat("zh-TW", {
                timeZone: "Asia/Taipei", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
            }).format(new Date(startTime.getTime() + duration * 3600000))
            : "—";
        document.getElementById("summary-desk").textContent = selected ? "第 " + selected.value + " 桌" : "請選擇";
        document.getElementById("summary-guests").textContent = Number.isFinite(people) ? people + " 位" : "—";
        document.getElementById("summary-hours").textContent = duration + " 小時";
        document.getElementById("summary-rate").textContent = "NT$ " + rate.toLocaleString("zh-TW");
        if (guests.validity.valid && Number.isFinite(people)) {
            quote.value = String(rate * people * duration);
            amountLabel.textContent = "NT$ " + Number(quote.value).toLocaleString("zh-TW");
            breakdown.textContent = rate + " 元 × " + people + " 人 × " + duration + " 小時";
        } else {
            quote.value = "";
            amountLabel.textContent = "NT$ —";
            breakdown.textContent = "請選擇有效人數";
        }
        submit.disabled = !available || !selected || !quote.value;
    }

    async function checkAvailability() {
        const requestId = ++revision;
        available = false;
        start.value = date.value && time.value ? date.value + "T" + time.value : "";
        updateSummary();
        if (!start.value || !guests.validity.valid) {
            availabilityNote.textContent = "請先填寫有效日期、時間和人數。";
            return;
        }
        availabilityNote.textContent = "正在確認空桌…";
        try {
            const query = new URLSearchParams({start: start.value, hours: hours.value, guests: guests.value});
            const response = await fetch("/api/availability?" + query.toString(), {cache: "no-store"});
            const result = await response.json();
            if (requestId !== revision) return;
            if (!response.ok) throw new Error(result.error || "查詢失敗");
            rate = result.rate;
            for (const table of result.tables) {
                const card = optionCards.find(item => Number(item.dataset.desk) === table.desk);
                const input = card.querySelector("input");
                input.disabled = !table.available;
                if (input.disabled) input.checked = false;
                card.querySelector(".table-status").textContent = table.reason;
            }
            const count = result.tables.filter(table => table.available).length;
            availabilityNote.textContent = count > 0 ? "此時段有 " + count + " 張符合人數的空桌" : "此時段沒有符合人數的空桌，請更換時間。";
            available = count > 0;
        } catch (error) {
            if (requestId !== revision) return;
            availabilityNote.textContent = error.message || "暫時無法查詢空桌。";
            optionCards.forEach(card => {
                card.querySelector("input").disabled = true;
                card.querySelector("input").checked = false;
                card.querySelector(".table-status").textContent = "請重查";
            });
        }
        updateSummary();
    }

    [date, time, hours, guests].forEach(control => control.addEventListener("change", checkAvailability));
    guests.addEventListener("input", checkAvailability);
    for (const [button, change] of [["minus", -1], ["plus", 1]]) {
        document.getElementById(button).addEventListener("click", () => {
            guests.value = String(Math.max(1, Math.min(4, Number(guests.value || 1) + change)));
            checkAvailability();
        });
    }
    optionCards.forEach(card => card.querySelector("input").addEventListener("change", updateSummary));
    checkAvailability();
}

document.querySelectorAll("[data-copy]").forEach(button => {
    button.addEventListener("click", async () => {
        try {
            await navigator.clipboard.writeText(button.dataset.copy);
            const previous = button.textContent;
            button.textContent = "已複製";
            setTimeout(() => { button.textContent = previous; }, 1600);
        } catch {
            window.prompt("請複製以下資料", button.dataset.copy);
        }
    });
});

const orderPage = document.getElementById("order-page");
if (orderPage) {
    let editing = false;
    let refreshing = false;
    const initialTime = performance.now();
    const accessDeadline = initialTime + Number(orderPage.dataset.accessSeconds) * 1000;
    const countdowns = [...orderPage.querySelectorAll(".payment-countdown")].map(element => ({
        element,
        deadline: initialTime + Number(element.dataset.seconds) * 1000,
        card: element.closest(".payment-card"),
        lateAllowed: false,
    }));
    const bankCard = orderPage.querySelector(".bank-card");
    const updateArea = document.getElementById("order-update");

    orderPage.addEventListener("input", () => { editing = true; });

    function hideEntryInfo() {
        const access = orderPage.querySelector(".access-code");
        if (access && access.querySelector(".access-number")) {
            access.textContent = "入口資訊已更新，請重新整理確認目前可用資訊。";
        }
    }

    function updateCountdowns() {
        const now = performance.now();
        let hasActivePayment = false;
        for (const countdown of countdowns) {
            const remaining = Math.max(0, Math.ceil((countdown.deadline - now) / 1000));
            const minutes = String(Math.floor(remaining / 60)).padStart(2, "0");
            const seconds = String(remaining % 60).padStart(2, "0");
            const expired = remaining === 0;
            countdown.element.querySelector("strong").textContent = minutes + ":" + seconds;
            countdown.element.classList.toggle("error", expired);
            countdown.element.querySelector(".payment-expired").hidden = !expired;
            const form = countdown.card.querySelector(".transfer-form");
            form.querySelector("button").disabled = expired;
            let lateSubmit = form.querySelector("[data-late-submit]");
            if (expired && countdown.lateAllowed && form.dataset.lateAction && !lateSubmit) {
                lateSubmit = document.createElement("button");
                lateSubmit.type = "submit";
                lateSubmit.className = "btn outline full";
                lateSubmit.dataset.lateSubmit = "";
                lateSubmit.formAction = form.dataset.lateAction;
                lateSubmit.textContent = "補登逾期匯款憑證";
                form.append(lateSubmit);
            }
            if (lateSubmit && (!expired || !countdown.lateAllowed)) lateSubmit.remove();
            const instructions = countdown.card.querySelector("[data-payment-instructions]");
            if (instructions) instructions.hidden = expired;
            hasActivePayment ||= !expired;
        }
        if (bankCard && countdowns.length) bankCard.hidden = !hasActivePayment;
        if (now >= accessDeadline) hideEntryInfo();
    }

    async function refreshOrder() {
        if (document.hidden || refreshing) return;
        refreshing = true;
        try {
            const response = await fetch(orderPage.dataset.watchUrl, {cache: "no-store"});
            if (!response.ok) return;
            const result = await response.json();
            const observedAt = performance.now();
            for (const countdown of countdowns) {
                countdown.deadline = observedAt + (result.payment_countdowns[countdown.element.dataset.paymentId] || 0) * 1000;
                countdown.lateAllowed = (result.late_reportable || []).includes(countdown.element.dataset.paymentId);
            }
            updateCountdowns();
            if (result.version === orderPage.dataset.orderVersion) return;
            if (!editing) {
                location.reload();
                return;
            }
            hideEntryInfo();
            if (updateArea.firstElementChild) return;
            const notice = document.createElement("a");
            notice.className = "notice";
            notice.href = location.pathname;
            notice.textContent = "訂單狀態已更新。請確認最新付款及入場資訊；重新整理前可保留正在填寫的資料。";
            updateArea.append(notice);
        } catch {
            // A temporary connection issue is retried on the next interval.
        } finally {
            refreshing = false;
        }
    }

    updateCountdowns();
    setInterval(updateCountdowns, 1000);
    setInterval(refreshOrder, 10000);
    document.addEventListener("visibilitychange", () => {
        if (!document.hidden) {
            updateCountdowns();
            refreshOrder();
        }
    });
}
