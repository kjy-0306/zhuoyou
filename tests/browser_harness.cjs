const { chromium } = require('playwright-core');
const { spawn, spawnSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const readline = require('node:readline');

const root = path.resolve(__dirname, '..');
const serverCode = `from datetime import datetime
from pathlib import Path
from http.server import ThreadingHTTPServer
import sys, demo
class TestClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime.fromtimestamp(int(Path(sys.argv[2]).read_text()), tz)
demo.datetime=TestClock
demo.DATABASE=Path(sys.argv[1])
demo.setup()
server=ThreadingHTTPServer(('127.0.0.1', 0), demo.Handler)
print(server.server_port, flush=True)
server.serve_forever()`;

function taipeiDate(timestamp) {
    const parts = Object.fromEntries(new Intl.DateTimeFormat('en-CA', {
        timeZone: 'Asia/Taipei', year: 'numeric', month: '2-digit', day: '2-digit',
    }).formatToParts(new Date(timestamp)).map(part => [part.type, part.value]));
    return `${parts.year}-${parts.month}-${parts.day}`;
}

async function submit(page, button) {
    await Promise.all([page.waitForNavigation({ waitUntil: 'domcontentloaded' }), button.click()]);
}

async function setupAdmin(owner, base) {
    await owner.goto(base + '/admin');
    await owner.locator('[name="password"]').fill('abc123');
    await owner.locator('[name="confirm"]').fill('abc123');
    await submit(owner, owner.getByRole('button', { name: /建立管理帳號/ }));
}

async function chooseSlot(page, base, day, time = '12:00', desk = 1) {
    await page.goto(base + '/#booking');
    await page.locator('#date').fill(day);
    await page.locator('#time').fill(time);
    await page.locator('#hours').selectOption('2');
    await page.waitForFunction(() => document.querySelector('#availability-note').textContent.includes('張符合人數的空桌'));
    await page.locator(`label[data-desk="${desk}"]`).click();
}

async function completeReservation(page) {
    await page.locator('[name="name"]').fill('合成測試顧客');
    await page.locator('[name="phone"]').fill('0900000000');
    await page.locator('[name="agree"]').check();
    await submit(page, page.locator('#reserve-button'));
    return page.url();
}

async function reportTransfer(page, amount) {
    await page.locator('[name="reported_amount"]').fill(String(amount));
    await page.locator('[name="last_five"]').fill('12345');
    await page.locator('input[name="proof"]').setInputFiles({
        name: 'synthetic.png', mimeType: 'image/png',
        buffer: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR3sAAAAASUVORK5CYII=', 'base64'),
    });
    await submit(page, page.locator('form.transfer-form button'));
}

function pythonExecutable() {
    if (process.env.ZHUOYOU_PYTHON) return process.env.ZHUOYOU_PYTHON;
    if (process.platform !== 'win32') return 'python3';
    const result = spawnSync('py', ['-c', 'import sys; print(sys.executable)'], { encoding: 'utf8' });
    if (result.status !== 0) throw new Error('Python is required for the browser tests');
    return result.stdout.trim();
}

async function withBrowserServer(name, test) {
    const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'zhuoyou-browser-'));
    const database = path.join(directory, 'test.sqlite3');
    const clock = path.join(directory, 'clock');
    const day = taipeiDate(Date.now() + 24 * 3600000);
    const starts = Date.parse(`${day}T12:00:00+08:00`) / 1000;
    const setClock = value => fs.writeFileSync(clock, String(value));
    setClock(starts - 300);
    const server = spawn(pythonExecutable(), ['-c', serverCode, database, clock], {
        cwd: root, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
        env: { ...process.env, PYTHONDONTWRITEBYTECODE: '1' },
    });
    let browser;
    let logs = '';
    server.stderr.on('data', data => { logs = (logs + String(data)).slice(-4000); });
    try {
        const port = await new Promise((resolve, reject) => {
            const lines = readline.createInterface({ input: server.stdout });
            const timer = setTimeout(() => reject(new Error('Test server startup timed out')), 10000);
            lines.once('line', line => { clearTimeout(timer); resolve(Number(line)); });
            server.once('error', error => { clearTimeout(timer); reject(error); });
            server.once('exit', code => { clearTimeout(timer); reject(new Error(`Test server exited: ${code}`)); });
        });
        if (!Number.isInteger(port) || port <= 0) throw new Error('Invalid test server port');
        const localChrome = 'C:/Program Files/Google/Chrome/Application/chrome.exe';
        const executablePath = process.env.ZHUOYOU_CHROME_PATH || (process.platform === 'win32' && fs.existsSync(localChrome) ? localChrome : undefined);
        browser = await chromium.launch({ executablePath, headless: true });
        await test({ browser, base: `http://127.0.0.1:${port}`, day, starts, setClock });
        console.log(`PASS: ${name}`);
    } catch (error) {
        console.error(`FAIL: ${name}\n${logs}`);
        throw error;
    } finally {
        if (browser) await browser.close();
        if (server.exitCode === null && server.signalCode === null && server.pid) {
            const exited = new Promise(resolve => server.once('exit', resolve));
            server.kill();
            await exited;
        }
        // This directory was created exclusively for the isolated synthetic test.
        for (const file of fs.readdirSync(directory)) fs.unlinkSync(path.join(directory, file));
        fs.rmdirSync(directory);
    }
}

module.exports = { withBrowserServer, submit, setupAdmin, chooseSlot, completeReservation, reportTransfer };
