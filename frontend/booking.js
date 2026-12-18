const reservation = document.getElementById("reservation");

if (reservation) {
    const desk = document.getElementById("desk");
    const guests = document.getElementById("guests");
    const hours = document.getElementById("hours");
    const start = document.getElementById("start");
    const capacityHint = document.getElementById("capacity");
    const quoteAmount = document.getElementById("quote-amount");
    const quoteBreakdown = document.getElementById("quote-breakdown");
    const rate = Number(reservation.querySelector(".quote").dataset.rate);

    function taipeiDateTime(date) {
        const parts = new Intl.DateTimeFormat("en-CA", {
            timeZone: "Asia/Taipei",
            year: "numeric",
            month: "2-digit",
            day: "2-digit",
            hour: "2-digit",
            minute: "2-digit",
            hourCycle: "h23",
        }).formatToParts(date);
        const values = Object.fromEntries(parts.map(part => [part.type, part.value]));
        return values.year + "-" + values.month + "-" + values.day + "T" + values.hour + ":" + values.minute;
    }

    const nextHour = new Date((Math.floor((Date.now() + 60000) / 3600000) + 1) * 3600000);
    start.min = taipeiDateTime(new Date(Date.now() + 60000));
    start.value = taipeiDateTime(nextHour);

    function updateQuote() {
        const capacity = Number(desk.selectedOptions[0].dataset.capacity);
        guests.max = String(capacity);
        if (Number(guests.value) > capacity) {
            guests.value = String(capacity);
        }
        capacityHint.textContent = "這張桌位最多 " + capacity + " 人，預約保留最多 10 分鐘。";
        const guestCount = guests.valueAsNumber;
        const duration = hours.valueAsNumber;
        if (!guests.validity.valid || !hours.validity.valid) {
            quoteAmount.textContent = "—";
            quoteBreakdown.textContent = "請輸入有效人數與時數。";
            return;
        }
        quoteAmount.textContent = "NT$ " + (guestCount * duration * rate).toLocaleString("zh-TW");
        quoteBreakdown.textContent = rate + " 元 × " + guestCount + " 人 × " + duration + " 小時";
    }

    reservation.addEventListener("input", updateQuote);
    desk.addEventListener("change", updateQuote);
    updateQuote();
}
