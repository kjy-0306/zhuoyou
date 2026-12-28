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
    const feedback = document.getElementById("reservation-feedback");
    let rate = Number(reservation.dataset.rate);
    let revision = 0;
    let available = false;
    let checkingAvailability = false;
    let dayRevision = 0;
    let submitting = false;
    let pendingSubmission = null;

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
    if (reservation.dataset.matchGuests) {
        guests.value = reservation.dataset.matchGuests;
        guests.readOnly = true;
        document.getElementById("minus").disabled = true;
        document.getElementById("plus").disabled = true;
        if (reservation.dataset.matchStart) {
            [date.value, time.value] = reservation.dataset.matchStart.split("T");
            date.readOnly = true;
            time.readOnly = true;
        }
    }

    // A paid order may suggest an adjacent slot; availability and quote checks still apply.
    const suggestion = new URLSearchParams(location.search);
    const suggestedStart = suggestion.get("next_start");
    if (!reservation.dataset.matchGuests && suggestedStart && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(suggestedStart) &&
        Date.parse(suggestedStart + ":00+08:00") > Date.now()) {
        date.value = suggestedStart.slice(0, 10);
        time.value = suggestedStart.slice(11);
        const people = Number(suggestion.get("next_guests"));
        if (Number.isInteger(people) && people >= 1 && people <= Number(guests.max)) {
            guests.value = String(people);
        }
        hours.value = "1";
        const preferred = optionCards.find(card => card.dataset.desk === suggestion.get("next_desk"));
        if (preferred) preferred.querySelector("input").checked = true;
    }

    function updateSummary() {
        const startTime = new Date(date.value + "T" + time.value + ":00+08:00");
        const selected = reservation.querySelector('input[name="desk"]:checked');
        const people = guests.valueAsNumber;
        const duration = Number(hours.value);
        document.getElementById("summary-date").textContent = date.value || "請選擇日期";
        let timeRange = "—";
        if (Number.isFinite(startTime.getTime()) && Number.isFinite(duration)) {
            const end = taipeiParts(startTime.getTime() + duration * 3600000);
            const endDate = end.year + "-" + end.month + "-" + end.day;
            const endLabel = (endDate === date.value ? "" : endDate + " ") + end.hour + ":" + end.minute;
            timeRange = time.value + " — " + endLabel;
        }
        document.getElementById("summary-time").textContent = timeRange;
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
        submit.disabled = submitting || pendingSubmission !== null || !available || !selected || !quote.value;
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
            if (result.mode !== reservation.elements.expected_mode.value) {
                throw new Error("營運模式已更新，請重新整理預約頁。");
            }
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
            if (result.mode !== reservation.elements.expected_mode.value) {
                throw new Error("營運模式已更新，請重新整理預約頁並確認付款方式。");
            }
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

    async function sendReservation(payload) {
        submitting = true;
        pendingSubmission = payload;
        feedback.hidden = false;
        feedback.classList.remove("error");
        feedback.textContent = "正在確認預約…";
        updateSummary();
        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 20000);
        try {
            const response = await fetch(reservation.action, {
                method: "POST", body: payload, cache: "no-store", signal: controller.signal,
            });
            const target = new URL(response.url);
            if (response.ok && response.redirected && target.origin === location.origin &&
                /^\/booking\/[A-Za-z0-9_-]+$/.test(target.pathname)) {
                location.assign(target.href);
                return;
            }
            if (!response.redirected && response.status >= 400 && response.status < 500) {
                const page = new DOMParser().parseFromString(await response.text(), "text/html");
                const message = page.querySelector(".notice.error");
                pendingSubmission = null;
                feedback.classList.add("error");
                feedback.textContent = message ? message.textContent : "請確認預約資料後再送出。";
                checkAvailability();
                return;
            }
            throw new Error("Reservation result unavailable");
        } catch {
            feedback.classList.add("error");
            feedback.textContent = "暫時無法確認結果。請重試同一筆預約，系統會找回先前已建立的訂單。";
            const retry = document.createElement("button");
            retry.type = "button";
            retry.className = "btn outline full";
            retry.textContent = "重新確認同一筆預約";
            retry.addEventListener("click", () => sendReservation(pendingSubmission));
            feedback.append(retry);
        } finally {
            clearTimeout(timeout);
            submitting = false;
            updateSummary();
        }
    }

    reservation.addEventListener("submit", event => {
        event.preventDefault();
        if (submitting || pendingSubmission !== null) return;
        sendReservation(new URLSearchParams(new FormData(reservation)));
    });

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

document.querySelectorAll('input[type="file"][data-max-proof]').forEach(input => {
    const error = input.closest("form").querySelector("[data-proof-error]");
    input.addEventListener("change", () => {
        const file = input.files[0];
        let message = "";
        if (file && file.size > Number(input.dataset.maxProof)) {
            message = "截圖超過 5 MB，請縮小圖片後重新選擇。";
        } else if (file && file.size === 0) {
            message = "截圖檔案是空的，請重新選擇。";
        }
        input.setCustomValidity(message);
        error.textContent = message;
        error.hidden = !message;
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
    const nextStep = orderPage.querySelector(".order-next-step");

    orderPage.addEventListener("input", () => { editing = true; });

    function hideEntryInfo() {
        const access = orderPage.querySelector(".access-code");
        if (access && access.querySelector(".access-number")) {
            access.textContent = "入口資訊已更新，請重新整理確認目前可用資訊。";
            if (nextStep?.hasAttribute("data-next-entry")) nextStep.hidden = true;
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
            if (expired && nextStep?.dataset.nextPayment === countdown.element.dataset.paymentId) {
                nextStep.hidden = true;
            }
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
            if (nextStep) nextStep.hidden = true;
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
