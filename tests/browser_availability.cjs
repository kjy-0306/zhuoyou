// Optional local browser test: install playwright-core and use a local Chromium browser.
const { chromium } = require('playwright-core');
const { spawn } = require('node:child_process');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const root = path.resolve(__dirname, '..');
const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'zhuoyou-availability-'));
const database = path.join(directory, 'test.sqlite3');
const serverCode = `from pathlib import Path\nfrom http.server import ThreadingHTTPServer\nimport sys, demo\ndemo.DATABASE=Path(sys.argv[1])\ndemo.setup()\nserver=ThreadingHTTPServer(('127.0.0.1', 0), demo.Handler)\nprint(server.server_port, flush=True)\nserver.serve_forever()`;

async function chooseSlot(page, base, date) {
    await page.goto(base + '/#booking');
    await page.locator('#date').fill(date);
    await page.locator('#time').fill('12:00');
    await page.locator('#hours').selectOption('2');
    await page.waitForFunction(() => document.querySelector('#availability-note').textContent.includes('張符合人數的空桌'));
    await page.locator('label[data-desk="1"]').click();
}

async function main() {
    const python = process.platform === 'win32' ? 'py' : 'python3';
    const server = spawn(python, ['-c', serverCode, database], {
        cwd: root, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
        env: { ...process.env, PYTHONDONTWRITEBYTECODE: '1' },
    });
    let browser;
    try {
        const port = await new Promise((resolve, reject) => {
            const timer = setTimeout(() => reject(new Error('Test server startup timeout')), 10000);
            server.stdout.once('data', chunk => { clearTimeout(timer); resolve(Number(String(chunk).trim())); });
            server.once('error', error => { clearTimeout(timer); reject(error); });
            server.once('exit', code => { clearTimeout(timer); reject(new Error(`Test server exited: ${code}`)); });
        });
        const base = `http://127.0.0.1:${port}`;
        const executablePath = process.env.ZHUOYOU_CHROME_PATH || (process.platform === 'win32' ? 'C:/Program Files/Google/Chrome/Application/chrome.exe' : undefined);
        browser = await chromium.launch({ executablePath, headless: true });
        const first = await browser.newPage();
        const second = await browser.newPage({ viewport: { width: 430, height: 932 }, isMobile: true, hasTouch: true });
        const parts = Object.fromEntries(new Intl.DateTimeFormat('en-CA', {
            timeZone: 'Asia/Taipei', year: 'numeric', month: '2-digit', day: '2-digit'
        }).formatToParts(new Date(Date.now() + 24 * 3600000)).map(part => [part.type, part.value]));
        const date = `${parts.year}-${parts.month}-${parts.day}`;
        await chooseSlot(second, base, date);
        await chooseSlot(first, base, date);
        await first.locator('input[name="name"]').fill('合成測試顧客');
        await first.locator('input[name="phone"]').fill('0900000000');
        await first.locator('input[name="agree"]').check();
        await Promise.all([first.waitForNavigation(), first.locator('#reserve-button').click()]);
        assert.match(first.url(), /\/booking\//);

        await second.bringToFront();
        await second.waitForFunction(() => document.querySelector('label[data-desk="1"] input').disabled, undefined, { timeout: 12000 });
        assert.equal(await second.locator('label[data-desk="1"] input').isChecked(), false);
        assert.equal(await second.locator('#reserve-button').isDisabled(), true);
        assert.equal(await second.locator('label[data-desk="1"] .table-status').textContent(), '已預約');
        await second.waitForFunction(() => Number(getComputedStyle(document.querySelector('label[data-desk="1"]')).opacity) < 1);
        console.log('PASS: another customer’s reservation automatically dims, disables and clears the selected table');

        await first.bringToFront();
        await Promise.all([first.waitForNavigation(), first.getByRole('button', { name: '取消尚未匯款的預約' }).click()]);
        await second.bringToFront();
        await second.waitForFunction(() => !document.querySelector('label[data-desk="1"] input').disabled, undefined, { timeout: 12000 });
        assert.equal(await second.locator('label[data-desk="1"] .table-status').textContent(), '可預約');
        console.log('PASS: cancellation automatically makes the table selectable again');
    } finally {
        if (browser) await browser.close();
        if (server.exitCode === null) {
            const exited = new Promise(resolve => server.once('exit', resolve));
            server.kill();
            await exited;
        }
        for (const file of [database, `${database}-journal`, `${database}-wal`, `${database}-shm`]) {
            if (fs.existsSync(file)) fs.unlinkSync(file);
        }
        fs.rmdirSync(directory);
    }
}

main().catch(error => { console.error(error.message); process.exitCode = 1; });
