// Run on the shared integration preview, which contains all reviewed feature branches.
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const { withBrowserServer, submit, setupAdmin, chooseSlot, completeReservation, reportTransfer } = require('./browser_harness.cjs');

const mobile = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true };
const ownerMobile = { viewport: { width: 360, height: 800 }, isMobile: true, hasTouch: true };

async function bookingFlow({ browser, base, day, starts, setClock }) {
    const customer = await browser.newPage(mobile);
    const second = await browser.newPage(mobile);
    const owner = await browser.newPage();
    await chooseSlot(second, base, day);
    await chooseSlot(customer, base, day);
    assert.equal(await customer.locator('#quote-amount').textContent(), 'NT$ 200');
    const orderUrl = await completeReservation(customer);
    assert.match(orderUrl, /\/booking\//);
    const nextStep = customer.locator('.order-next-step');
    assert.equal(await nextStep.locator('h2').textContent(), '回報測試付款');
    await nextStep.getByRole('link', { name: '查看付款單' }).click();
    assert.equal(new URL(customer.url()).hash, '#order-payments');
    assert.equal(await customer.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), true);
    assert.equal(await customer.locator('.access-number').count(), 0);
    await second.bringToFront();
    await second.waitForFunction(() => document.querySelector('label[data-desk="1"] input').disabled);
    assert.equal(await second.locator('label[data-desk="1"] input').isChecked(), false);
    await reportTransfer(customer, 200);
    assert.equal(await nextStep.locator('h2').textContent(), '等待店方核對入帳');
    assert.match(await customer.locator('body').textContent(), /店方核對中/);
    assert.equal(await customer.locator('.access-number').count(), 0);
    await setupAdmin(owner, base);
    await owner.goto(base + '/admin' + new URL(orderUrl).pathname);
    const approve = owner.locator('form[action*="/approve/"]');
    await approve.locator('[name="bank_ref"]').fill('SYNTHETIC-BANK-REFERENCE');
    await approve.locator('[name="checked"]').check();
    await submit(owner, approve.getByRole('button', { name: '確認入帳並增加入場權限' }));
    await customer.bringToFront();
    await customer.locator('.access-number').waitFor({ timeout: 30000 });
    assert.equal(await nextStep.locator('h2').textContent(), '入場資訊已開放');
    assert.match(await customer.locator('body').textContent(), /付款已確認/);
    setClock(starts);
    await second.goto(orderUrl);
    await customer.reload();
    await submit(customer, customer.getByRole('button', { name: '報到', exact: true }).first());
    await second.bringToFront();
    await second.getByText('已報到', { exact: true }).first().waitFor({ timeout: 30000 });
    await customer.locator('[name="cleaned"]').check();
    await submit(customer, customer.getByRole('button', { name: '回報離場', exact: true }));
    assert.equal(await customer.locator('.access-number').count(), 0);
    assert.equal(await nextStep.count(), 0);
    await owner.goto(base + '/admin?mode=test');
    assert.equal(await owner.locator('.stat').filter({ hasText: '有效已付款預約' }).locator('strong').textContent(), '0');
}

async function groupFlow({ browser, base, day, starts, setClock }) {
    const host = await browser.newPage(mobile);
    const guest = await browser.newPage(mobile);
    const owner = await browser.newPage();
    await host.goto(base + '/match');
    const scheduled = host.locator('form').filter({ has: host.locator('input[name="kind"][value="scheduled"]') });
    await scheduled.locator('[name="game"]').fill('合成桌遊');
    await scheduled.locator('[name="nickname"]').fill('合成團主');
    await scheduled.locator('[name="starts"]').fill(`${day}T12:00`);
    await scheduled.locator('[name="people"]').fill('2');
    await submit(host, scheduled.getByRole('button', { name: '建立揪團' }));
    const hostUrl = host.url();
    const publicUrl = hostUrl.split('/manage/')[0];
    await guest.goto(publicUrl);
    await guest.locator('[name="nickname"]').fill('合成玩家');
    await guest.locator('[name="people"]').fill('2');
    await submit(guest, guest.getByRole('button', { name: '加入揪團' }));
    assert.equal(await guest.locator('.access-number').count(), 0);
    await host.bringToFront();
    await host.getByRole('link', { name: /為揪團預約桌位/ }).click({ timeout: 15000 });
    assert.equal(await host.locator('#guests').inputValue(), '4');
    assert.equal(await host.locator('#date').inputValue(), day);
    await host.waitForFunction(() => document.querySelector('#availability-note').textContent.includes('張符合人數的空桌'));
    await host.locator('label[data-desk="1"]').click();
    assert.equal(await host.locator('#quote-amount').textContent(), 'NT$ 400');
    const orderUrl = await completeReservation(host);
    await setupAdmin(owner, base);
    await owner.goto(base + '/admin' + new URL(orderUrl).pathname);
    await submit(owner, owner.getByRole('button', { name: '模擬金流成功通知' }));
    await guest.bringToFront();
    await guest.locator('.access-number').waitFor({ timeout: 20000 });
    const guestPins = await guest.locator('#match-actions .ticket strong').allTextContents();
    assert.equal(guestPins.length, 2);
    assert.equal((await guest.content()).includes(new URL(orderUrl).pathname.split('/').pop()), false);
    await host.goto(hostUrl);
    const hostPins = await host.locator('#match-actions .ticket strong').allTextContents();
    assert.equal(hostPins.length, 2);
    assert.equal(hostPins.some(pin => guestPins.includes(pin)), false);
    await owner.goto(publicUrl);
    assert.equal(await owner.locator('.access-number').count(), 0);
    for (const pin of [...guestPins, ...hostPins]) assert.equal((await owner.content()).includes(pin), false);
    setClock(starts);
    await host.goto(orderUrl);
    await guest.bringToFront();
    await guest.getByRole('button', { name: '報到', exact: true }).first().waitFor({ timeout: 15000 });
    await submit(guest, guest.getByRole('button', { name: '報到', exact: true }).first());
    await host.bringToFront();
    await host.getByText('已報到', { exact: true }).first().waitFor({ timeout: 20000 });
}

async function exceptionFlow({ browser, base, day }) {
    const guest = await browser.newPage(mobile);
    const owner = await browser.newPage();
    await chooseSlot(guest, base, day);
    const orderUrl = await completeReservation(guest);
    await reportTransfer(guest, 150);
    await setupAdmin(owner, base);
    await owner.goto(base + '/admin' + new URL(orderUrl).pathname);
    await owner.locator('summary').filter({ hasText: '記錄異常入帳' }).click();
    const incoming = owner.locator('form[action*="/exception/"]');
    assert.equal(await incoming.locator('[name="amount"]').inputValue(), '150');
    await incoming.locator('[name="bank_ref"]').fill('SYNTHETIC-UNDERPAYMENT');
    await incoming.locator('[name="reason"]').fill('合成少匯測試');
    await incoming.locator('[name="checked"]').check();
    await submit(owner, incoming.getByRole('button', { name: '記錄異常入帳' }));
    await guest.bringToFront();
    await guest.getByRole('heading', { name: '異常款項處理紀錄' }).waitFor({ timeout: 25000 });
    assert.equal(await guest.locator('.bank-card,.access-number').count(), 0);
    const refund = owner.locator('form[action*="/exception-refund/"]');
    await refund.locator('[name="amount"]').fill('100');
    await refund.locator('[name="bank_ref"]').fill('SYNTHETIC-RETURN');
    await refund.locator('[name="reason"]').fill('合成退款測試');
    await refund.locator('[name="checked"]').check();
    await submit(owner, refund.getByRole('button', { name: '記錄異常退款' }));
    await guest.bringToFront();
    await guest.waitForFunction(() => document.body.textContent.includes('尚待處理的異常款項NT$ 50'), undefined, { timeout: 25000 });
    assert.equal((await guest.content()).includes('SYNTHETIC-UNDERPAYMENT'), false);
    assert.equal(await guest.locator('.access-number').count(), 0);
    await owner.goto(base + `/admin/reconciliation?day=${day}`);
    assert.deepEqual(await owner.locator('.stat strong').allTextContents(), ['NT$ 0', 'NT$ 150', 'NT$ 100', 'NT$ 50']);
    const [download] = await Promise.all([
        owner.waitForEvent('download'),
        owner.getByRole('link', { name: '下載當日 CSV' }).click(),
    ]);
    assert.equal(download.suggestedFilename(), `zhuoyou-reconciliation-test-${day}.csv`);
    const exported = await fs.readFile(await download.path(), 'utf8');
    assert.match(exported, /SYNTHETIC-UNDERPAYMENT/);
    assert.match(exported, /"-100"/);
    assert.equal(exported.includes('0900000000'), false);
}

async function maintenanceFlow({ browser, base, day }) {
    const guest = await browser.newPage(mobile);
    const owner = await browser.newPage(ownerMobile);
    await chooseSlot(guest, base, day);
    await setupAdmin(owner, base);
    await owner.getByRole('link', { name: '桌位時段', exact: true }).click();
    const form = owner.locator('form[method="post"][action="/admin/schedule"]');
    await form.locator('[name="desk"]').selectOption('1');
    await form.locator('[name="starts"]').fill(`${day}T12:00`);
    await form.locator('[name="ends"]').fill(`${day}T14:00`);
    await form.locator('[name="reason"]').fill('合成清潔備註');
    assert.equal(await owner.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), true);
    await submit(owner, form.getByRole('button', { name: '暫停桌位' }));
    await guest.bringToFront();
    await guest.waitForFunction(() => document.querySelector('label[data-desk="1"] .table-status').textContent === '店方暫停開放', undefined, { timeout: 15000 });
    assert.equal(await guest.locator('label[data-desk="1"] input').isDisabled(), true);
    assert.equal(await guest.locator('label[data-desk="1"] input').isChecked(), false);
    assert.equal((await guest.content()).includes('合成清潔備註'), false);
    await submit(owner, owner.getByRole('button', { name: '解除暫停' }));
    await guest.bringToFront();
    await guest.waitForFunction(() => document.querySelector('label[data-desk="1"] .table-status').textContent === '可預約', undefined, { timeout: 15000 });
    assert.equal(await guest.locator('label[data-desk="1"] input').isDisabled(), false);
}

async function paymentDeadlineFlow({ browser, base, day, starts, setClock }) {
    const guest = await browser.newPage(mobile);
    const second = await browser.newPage(mobile);
    const owner = await browser.newPage();
    await chooseSlot(guest, base, day, '13:00');
    const orderUrl = await completeReservation(guest);
    const countdown = guest.locator('.payment-countdown');
    const seconds = Number(await countdown.getAttribute('data-seconds'));
    assert.equal(seconds, 1800);
    const initialText = await countdown.locator('strong').textContent();
    await guest.waitForFunction(previous => document.querySelector('.payment-countdown strong').textContent !== previous, initialText);

    await guest.locator('[name="last_five"]').fill('12345');
    await guest.locator('[name="proof"]').setInputFiles({
        name: 'synthetic.png',
        mimeType: 'image/png',
        buffer: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR3sAAAAASUVORK5CYII=', 'base64'),
    });
    setClock(starts - 300 + seconds);
    await guest.bringToFront();
    await guest.locator('.payment-expired').waitFor({ timeout: 20000 });
    assert.equal(await guest.url(), orderUrl);
    assert.equal(await guest.locator('[name="last_five"]').inputValue(), '12345');
    assert.equal(await guest.locator('[name="proof"]').evaluate(input => input.files.length), 1);
    assert.equal(await guest.locator('.transfer-form button').first().isDisabled(), true);
    assert.equal(await guest.locator('.bank-card').isVisible(), false);
    assert.equal(await guest.locator('[data-payment-instructions]').isVisible(), false);
    assert.equal(await guest.locator('.order-next-step').isVisible(), false);
    await chooseSlot(second, base, day, '13:00');
    assert.equal(await second.locator('label[data-desk="1"] input').isDisabled(), false);
    const nextOrder = await completeReservation(second);
    assert.notEqual(nextOrder, orderUrl);
    await guest.bringToFront();
    await submit(guest, guest.getByRole('button', { name: '補登逾期匯款憑證' }));
    assert.equal(await guest.locator('.payment-countdown').count(), 0);
    assert.equal(await guest.locator('.bank-card').count(), 0);
    assert.equal(await guest.locator('.access-number').count(), 0);
    assert.match(await guest.locator('h1 + p').textContent(), /逾期匯款待核對/);

    await setupAdmin(owner, base);
    await owner.goto(base + '/admin?mode=test&filter=review');
    assert.equal(await owner.locator('#dashboard-stats .stat').filter({ hasText: '待核對付款' }).locator('strong').textContent(), '1');
    await owner.goto(base + '/admin' + new URL(orderUrl).pathname);
    assert.equal(await owner.locator('form[action*="/approve/"]').count(), 0);
    assert.equal(await owner.getByRole('button', { name: '辨識匯款截圖' }).count(), 1);
    await owner.locator('summary').filter({ hasText: '記錄異常入帳' }).click();
    const incoming = owner.locator('form[action*="/exception/"]');
    await incoming.locator('[name="bank_ref"]').fill('SYNTHETIC-LATE-TRANSFER');
    await incoming.locator('[name="reason"]').fill('合成逾期入帳測試');
    await incoming.locator('[name="checked"]').check();
    await submit(owner, incoming.getByRole('button', { name: '記錄異常入帳' }));
    await guest.bringToFront();
    await guest.getByRole('heading', { name: '異常款項處理紀錄' }).waitFor({ timeout: 25000 });
    assert.equal(await guest.locator('.access-number').count(), 0);
}

async function dashboardFlow({ browser, base, day }) {
    const ownerContext = await browser.newContext(ownerMobile);
    const owner = await ownerContext.newPage();
    const guest = await browser.newPage(mobile);
    await setupAdmin(owner, base);
    await owner.goto(base + '/admin?mode=test&filter=review');
    const pending = owner.locator('#dashboard-stats .stat').filter({ hasText: '待核對付款' }).locator('strong');
    assert.equal(await pending.textContent(), '0');
    await owner.locator('input[name="q"]').fill('尚未送出的搜尋');
    await chooseSlot(guest, base, day);
    await completeReservation(guest);
    await reportTransfer(guest, 200);
    await owner.bringToFront();
    await owner.waitForFunction(() => document.querySelector('#dashboard-orders').textContent.includes('待店方核對入帳'), undefined, { timeout: 15000 });
    assert.equal(await pending.textContent(), '1');
    assert.equal(await owner.locator('input[name="q"]').inputValue(), '尚未送出的搜尋');
    assert.equal(new URL(owner.url()).searchParams.get('filter'), 'review');
    const otherOwner = await owner.context().newPage();
    await otherOwner.goto(base + '/admin');
    await submit(otherOwner, otherOwner.getByRole('button', { name: '登出' }));
    await owner.bringToFront();
    await owner.locator('form[action="/admin/login"]').waitFor({ timeout: 15000 });
    assert.equal(await owner.locator('#dashboard-orders').count(), 0);
}

async function nextSlotFlow({ browser, base, day }) {
    const guest = await browser.newPage(mobile);
    const otherGuest = await browser.newPage(mobile);
    const owner = await browser.newPage();
    await chooseSlot(guest, base, day);
    const original = await completeReservation(guest);
    await setupAdmin(owner, base);
    await owner.goto(base + '/admin' + new URL(original).pathname);
    await submit(owner, owner.getByRole('button', { name: '模擬金流成功通知' }));
    await guest.goto(original);
    await guest.getByRole('link', { name: '查看下一時段' }).click();
    assert.equal(await guest.locator('#date').inputValue(), day);
    assert.equal(await guest.locator('#time').inputValue(), '14:00');
    assert.equal(await guest.locator('#hours').inputValue(), '1');
    await guest.waitForFunction(() => document.querySelector('#availability-note').textContent.includes('張符合人數的空桌'));
    assert.equal(await guest.locator('label[data-desk="1"] input').isChecked(), true);
    assert.equal(await guest.locator('#quote-amount').textContent(), 'NT$ 100');

    await chooseSlot(otherGuest, base, day, '14:00');
    await completeReservation(otherGuest);
    await guest.bringToFront();
    await guest.waitForFunction(() => document.querySelector('label[data-desk="1"] input').disabled, undefined, { timeout: 15000 });
    assert.equal(await guest.locator('#reserve-button').isDisabled(), true);
    await guest.locator('label[data-desk="2"]').click();
    const adjacent = await completeReservation(guest);
    assert.notEqual(adjacent, original);
    assert.equal(await guest.locator('.access-number').count(), 0);
    assert.equal(await guest.locator('.total-box strong').textContent(), 'NT$ 100');
}

async function dayAvailabilityFlow({ browser, base, day }) {
    const first = await browser.newPage(mobile);
    const guest = await browser.newPage(mobile);
    const orders = [];
    for (const desk of [1, 2, 3]) {
        await chooseSlot(first, base, day, '12:00', desk);
        await first.locator('#guests').fill('4');
        await first.waitForFunction(() => document.querySelector('#availability-note').textContent.includes('張符合人數的空桌'));
        orders.push(await completeReservation(first));
    }
    await guest.goto(base + '/#booking');
    await guest.locator('#date').fill(day);
    await guest.locator('#guests').fill('4');
    await guest.locator('#hours').selectOption('1');
    await guest.locator('#day-slot-panel summary').click();
    const occupied = guest.locator('#day-slots [data-time="12:00"]');
    const available = guest.locator('#day-slots [data-time="14:00"]');
    await occupied.waitFor();
    assert.equal(await occupied.isDisabled(), true);
    assert.match(await occupied.textContent(), /無空桌/);
    assert.equal(await available.isDisabled(), false);
    assert.equal(await guest.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    await available.click();
    assert.equal(await guest.locator('#time').inputValue(), '14:00');
    await guest.waitForFunction(() => document.querySelector('#availability-note').textContent.includes('3 張符合人數的空桌'));
    await first.goto(orders[0]);
    await submit(first, first.getByRole('button', { name: '取消尚未匯款的預約' }));
    await guest.bringToFront();
    await guest.locator('#refresh-day-slots').click();
    await guest.waitForFunction(() => {
        const slot = document.querySelector('#day-slots [data-time="12:00"]');
        return slot && !slot.disabled && slot.textContent.includes('1 張空桌');
    });
}

async function reservationRetryFlow({ browser, base, day }) {
    const guest = await browser.newPage(mobile);
    const owner = await browser.newPage();
    await chooseSlot(guest, base, day);
    await guest.locator('[name="name"]').fill('合成重試顧客');
    await guest.locator('[name="phone"]').fill('0900000000');
    await guest.locator('[name="agree"]').check();

    await guest.route(base + '/reserve', async route => {
        const body = new URLSearchParams(route.request().postData());
        body.set('quote', '1');
        await route.continue({ postData: body.toString() });
    });
    await guest.locator('#reserve-button').click();
    await guest.waitForFunction(() => document.querySelector('#reservation-feedback').textContent.includes('重新試算確認金額'));
    await guest.unroute(base + '/reserve');
    assert.equal(await guest.locator('[name="name"]').inputValue(), '合成重試顧客');
    assert.equal(await guest.locator('[name="phone"]').inputValue(), '0900000000');

    let committedUrl;
    await guest.route(base + '/reserve', async route => {
        const response = await route.fetch();
        committedUrl = response.url();
        await route.abort('failed');
    });
    await guest.locator('#reserve-button').click();
    const retry = guest.getByRole('button', { name: '重新確認同一筆預約' });
    await retry.waitFor();
    await guest.unroute(base + '/reserve');
    assert.match(committedUrl, /\/booking\//);
    await submit(guest, retry);
    assert.equal(guest.url(), committedUrl);
    assert.equal(await guest.locator('.payment-card').count(), 1);
    await setupAdmin(owner, base);
    await owner.goto(base + '/admin?mode=test');
    assert.equal(await owner.locator('#dashboard-orders tr').count(), 1);
    assert.match(await owner.locator('#dashboard-orders').textContent(), /合成重試顧客/);
}

async function main() {
    await withBrowserServer('reservation, disabled table, bank review, admission and checkout', bookingFlow);
    await withBrowserServer('recruitment, host payment and private participant check-in', groupFlow);
    await withBrowserServer('anomalous incoming funds and partial refund', exceptionFlow);
    await withBrowserServer('owner table maintenance and live availability refresh', maintenanceFlow);
    await withBrowserServer('expired payment preserves drafts and records verified late funds without admission', paymentDeadlineFlow);
    await withBrowserServer('owner dashboard refreshes pending reviews and expires logged out sessions', dashboardFlow);
    await withBrowserServer('same-table next-slot suggestion respects a newly occupied desk', nextSlotFlow);
    await withBrowserServer('half-hour mobile availability shows fully booked and released slots', dayAvailabilityFlow);
    await withBrowserServer('reservation retry preserves inputs and recovers one committed order', reservationRetryFlow);
}

main().catch(error => { console.error(error); process.exitCode = 1; });
