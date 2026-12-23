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
    const dayPanel = document.getElementById("day-slot-panel");
    const daySlots = document.getElementById("day-slots");
    const dayNote = document.getElementById("day-slot-note");
    let rate = Number(reservation.dataset.rate);
    let revision = 0;
    let available = false;
    let checkingAvailability = false;
    let dayRevision = 0;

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
        for (const button of daySlots.querySelectorAll("button[data-time]")) {
            button.setAttribute("aria-pressed", String(button.dataset.time === time.value));
        }
    }

    async function refreshDaySlots() {
        if (!dayPanel.open || dayPanel.hidden) return;
        const requestId = ++dayRevision;
        daySlots.replaceChildren();
        if (!date.value || !guests.validity.valid) {
            dayNote.textContent = "請先選擇有效日期及人數。";
            return;
        }
        dayNote.textContent = "正在確認當天空檔…";
        try {
            const query = new URLSearchParams({day: date.value, hours: hours.value, guests: guests.value});
            const response = await fetch("/api/day-availability?" + query.toString(), {cache: "no-store"});
            const result = await response.json();
            if (requestId !== dayRevision) return;
            if (!response.ok) throw new Error(result.error || "查詢失敗");
            for (const slot of result.slots) {
                const button = document.createElement("button");
                button.type = "button";
                button.className = "day-slot";
                button.dataset.time = slot.time;
                button.disabled = !slot.available;
                button.setAttribute("aria-pressed", String(slot.time === time.value));
                const label = document.createElement("strong");
                label.textContent = slot.time;
                const count = document.createElement("small");
                count.textContent = slot.available ? slot.available + " 張空桌" : slot.reason;
                button.append(label, count);
                button.addEventListener("click", () => {
                    time.value = slot.time;
                    checkAvailability();
                });
                daySlots.append(button);
            }
            const availableSlots = result.slots.filter(slot => slot.available).length;
            dayNote.textContent = availableSlots ? availableSlots + " 個時段可選，選取時會再次確認。" : "當天沒有符合條件的空檔。";
        } catch (error) {
            if (requestId === dayRevision) dayNote.textContent = error.message || "暫時無法查詢，請稍後重試。";
        }
    }

    async function checkAvailability(background = false) {
        const requestId = ++revision;
        start.value = date.value && time.value ? date.value + "T" + time.value : "";
        if (!background) {
            available = false;
            updateSummary();
        }
        if (!start.value || !guests.validity.valid) {
            available = false;
            checkingAvailability = false;
            availabilityNote.textContent = "請先填寫有效日期、時間和人數。";
            updateSummary();
            return;
        }
        checkingAvailability = true;
        if (!background) availabilityNote.textContent = "正在確認空桌…";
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
            available = false;
            availabilityNote.textContent = error.message || "暫時無法查詢空桌。";
            optionCards.forEach(card => {
                card.querySelector("input").disabled = true;
                card.querySelector("input").checked = false;
                card.querySelector(".table-status").textContent = "請重查";
            });
        } finally {
            if (requestId === revision) checkingAvailability = false;
        }
        updateSummary();
    }

    [date, time, hours, guests].forEach(control => control.addEventListener("change", () => checkAvailability()));
    [date, hours, guests].forEach(control => control.addEventListener("change", refreshDaySlots));
    dayPanel.addEventListener("toggle", refreshDaySlots);
    document.getElementById("refresh-day-slots").addEventListener("click", refreshDaySlots);
    if (time.readOnly) dayPanel.hidden = true;
    guests.addEventListener("input", () => checkAvailability());
    guests.addEventListener("input", refreshDaySlots);
    for (const [button, change] of [["minus", -1], ["plus", 1]]) {
        document.getElementById(button).addEventListener("click", () => {
            guests.value = String(Math.max(1, Math.min(4, Number(guests.value || 1) + change)));
            checkAvailability();
            refreshDaySlots();
        });
    }
    optionCards.forEach(card => card.querySelector("input").addEventListener("change", updateSummary));
    function refreshTables() {
        if (!document.hidden && !checkingAvailability && start.value && guests.validity.valid) {
            checkAvailability(true);
        }
    }
    setInterval(refreshTables, 5000);
    document.addEventListener("visibilitychange", refreshTables);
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
    orderPage.addEventListener("input", () => { editing = true; });
    const watch = setInterval(async () => {
        if (document.hidden) return;
        try {
            const response = await fetch(orderPage.dataset.watchUrl, {cache: "no-store"});
            if (!response.ok) return;
            const result = await response.json();
            if (result.version === orderPage.dataset.orderVersion) return;
            clearInterval(watch);
            if (!editing) {
                location.reload();
                return;
            }
            const notice = document.createElement("a");
            notice.className = "notice";
            notice.href = location.pathname;
            notice.textContent = "訂單狀態已更新。完成正在填寫的資料後可重新整理。";
            document.getElementById("order-update").append(notice);
        } catch {
            // A temporary connection issue is retried on the next interval.
        }
    }, 10000);
}
