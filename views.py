"""Server-rendered customer and owner experiences."""

from html import escape
import csv
from io import StringIO
import re
import secrets
from urllib.parse import urlencode
import store


def e(value):
    return escape(str(value if value is not None else ""), quote=True)


def money(value):
    return f"NT$ {value:,}"


def layout(content, title="一起開桌", admin=False):
    schedule_link = '<a href="/admin/schedule">桌位時段</a>' if admin else ""
    brand = '<a class="brand" href="/"><span class="brand-mark">桌</span><span>桌由<small>ZHUOYOU</small></span></a>'
    navigation = ('<a href="/admin">營運總覽</a><a href="/admin/settings">營運設定</a><a href="/admin/codes">每日密碼</a><a href="/admin/password">變更管理密碼</a><a href="/">顧客網站</a>'
                  if admin else '<a href="/#booking">預約桌位</a><a href="/info">收費與店內資訊</a><a href="/lookup">查詢預約</a><a class="nav-cta" href="/#booking">立即開桌 <span>↗</span></a>')
    if not admin:
        navigation = '<a href="/match">找玩家</a>' + navigation
    return f"""<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>{e(title)}｜桌由 ZHUOYOU</title>
    <link rel="stylesheet" href="/assets/style.css"><script src="/assets/booking.js" defer></script>
    </head><body><header class="site-header"><div class="shell header-inner">{brand}
    <nav aria-label="網站導覽">{schedule_link}{navigation}</nav></div></header>
    <main>{content}</main><footer><div class="shell footer-inner">{brand}<p>新竹 · 24 小時自助桌遊空間</p>
    <div><a href="/info">店內資訊</a><a href="/lookup">查詢預約</a><a href="/admin">店主管理</a></div></div></footer></body></html>"""


def alert(message, kind="info"):
    return f'<div class="notice {kind}" role="status">{e(message)}</div>'


def mode_notice(mode):
    return alert("店面籌備測試中｜請勿實際匯款。", "test") if mode == "test" else ""


def field(label, name, value="", kind="text", attrs=""):
    return f'<label class="field"><span>{e(label)}</span><input type="{kind}" name="{name}" value="{e(value)}" {attrs}></label>'


def textarea(label, name, value="", attrs=""):
    return f'<label class="field"><span>{e(label)}</span><textarea name="{name}" {attrs}>{e(value)}</textarea></label>'


def csrf(token):
    return f'<input type="hidden" name="csrf" value="{e(token)}">'


def home(cfg, match=None):
    rate = int(cfg["rate"])
    guests = match["guests"] if match else 2
    match_attrs = f' data-match-start="{e(match["starts"])}" data-match-guests="{guests}"' if match else ""
    match_fields = f'<input type="hidden" name="match_id" value="{e(match["id"])}"><input type="hidden" name="match_token" value="{e(match["token"])}">' if match else ""
    match_notice = alert(f'正在為「{match["game"]}」已湊齊的 {guests} 位玩家預約桌位。請確認時間、桌位和金額。') if match else ""
    hours = "".join(f'<option value="{number}" {"selected" if number == 2 else ""}>{number} 小時</option>' for number in range(1, int(cfg["max_hours"]) + 1))
    tables = ""
    for table, capacity in store.TABLES.items():
        seats = '<span></span>' * capacity
        tables += f"""<label class="table-option" data-desk="{table}" data-capacity="{capacity}">
          <input type="radio" name="desk" value="{table}" required>
          <span class="table-art {'large' if capacity == 4 else 'small'}"><i></i>{seats}</span>
          <span class="table-text"><strong>第 {table} 桌</strong><small>{capacity} 人桌</small></span>
          <span class="table-status">查詢時段</span></label>"""
    return layout(f"""<section class="hero"><div class="hero-photo"></div><div class="shell hero-inner">
    <div class="hero-copy"><div class="pill"><span class="status-dot"></span> 新竹 · 24 小時自助桌遊空間</div>
    <h1>好朋友，<br>好時光<span>。</span></h1>
    <p>找個時間，揪上朋友，自在開桌。從桌遊到麻將，一張桌子就是你們的相聚空間。</p>
    <div class="hero-actions"><a class="btn primary" href="#booking">立即預約 <span>↗</span></a><a class="btn glass" href="/match">找玩家一起玩</a><a class="btn glass" href="/info">了解收費與入場</a></div>
    </div><aside class="hero-aside"><span>每人每小時</span><strong><small>NT$</small> {rate}</strong><span>8 張桌位 · 自由安排聚會</span></aside>
    </div><div class="photo-note">空間風格示意</div></section>
    <section class="shell process">
      <div><span class="process-icon">01</span><div><strong>選擇桌位</strong><p>時間、人數與空桌即時查詢</p></div></div>
      <div><span class="process-icon">02</span><div><strong>匯款並回報</strong><p>預約金額與匯款資料一次確認</p></div></div>
      <div><span class="process-icon">03</span><div><strong>核對後自助入場</strong><p>付款核對完成，當日取得入場資訊</p></div></div>
    </section>
    <section class="shell booking-section" id="booking">
      {mode_notice(cfg["mode"])}
      <div class="section-title"><div><div class="kicker">RESERVATIONS</div><h2>預約你的桌位</h2></div><p>依人數計費，每筆預約一張桌，五人以上請分桌預約。</p></div>
      {match_notice}<form id="reservation" method="post" action="/reserve" data-rate="{rate}" data-max-hours="{e(cfg["max_hours"])}"{match_attrs}>
        <input type="hidden" name="quote" id="quote-value" value="">{match_fields}
        <input type="hidden" name="request_key" value="{secrets.token_urlsafe(24)}">
        <input type="hidden" name="expected_mode" value="{e(cfg["mode"])}">
        <div class="booking-layout"><div class="panel booking-panel">
          <div class="panel-title"><span class="step-index">1</span><div><h3>選擇日期與時段</h3><p>所有時間以台灣時間為準</p></div></div>
          <div class="form-grid date-fields">
            {field("日期", "date", "", "date", 'id="date" required')}
            {field("開始時間", "time", "", "time", 'id="time" required')}
            <label class="field"><span>遊玩時數</span><select name="hours" id="hours">{hours}</select></label>
            <label class="field"><span>入場人數</span><div class="quantity"><button type="button" id="minus" aria-label="減少人數">−</button>
            <input name="guests" id="guests" type="number" value="{guests}" min="1" max="4" required><button type="button" id="plus" aria-label="增加人數">+</button></div></label>
          </div><input type="hidden" name="start" id="start">
          <details class="day-slot-panel" id="day-slot-panel"><summary>查看當天每半小時的空檔</summary>
            <div class="day-slot-header"><p id="day-slot-note" class="caption" role="status">展開查詢當天空桌。</p>
            <button type="button" id="refresh-day-slots" class="btn outline mini">重查空檔</button></div>
            <div id="day-slots" class="day-slots" role="group" aria-label="可選預約開始時間"></div>
          </details>
          <div class="divider"></div><div class="panel-title"><span class="step-index">2</span><div><h3>選擇空桌</h3><p id="availability-note">依預約時段即時更新</p></div></div>
          <div class="table-grid">{tables}</div>
          <div class="divider"></div><div class="panel-title"><span class="step-index">3</span><div><h3>留下聯絡資料</h3><p>店方用於訂單確認及入場聯繫</p></div></div>
          <div class="form-grid">{field("預約人姓名", "name", "", "text", 'required maxlength="40" autocomplete="name" placeholder="例如 王小明"')}
          {field("手機號碼", "phone", "", "tel", 'required maxlength="16" autocomplete="tel" placeholder="0912 345 678"')}
          {field("LINE 名稱或 ID（選填）", "contact", "", "text", 'maxlength="80" placeholder="方便有問題時聯繫"')}
          {field("需求備註（選填）", "notes", "", "text", 'maxlength="500" placeholder="例如 想玩麻將、桌遊"')}</div>
          <div class="divider"></div><h3>預約及入場須知</h3>
          <ul class="rules"><li>所有入場者均需付費。追加人數請於入場或加入遊戲前補款並經核對。</li>
          <li>完成匯款回報後，須待店方確認入帳；預約開始前 15 分鐘開放當日入口密碼。</li>
          <li>入店後請回報實到人數及遵守時段。店方可核對付費與實到人數。</li>
          <li>請勿轉傳入場密碼、深夜保持安靜、禁止吸菸並於離店前整理桌面。</li>
          <li>{e(cfg["cancellation"])}</li></ul>
          <input type="hidden" name="rules_revision" value="{store.cancellation_revision(cfg)}">
          <label class="checkbox"><input type="checkbox" name="agree" value="yes" required><span>我已閱讀並同意預約須知，並同意店方為預約、付款核對與入場管理使用所提供的資料。</span></label>
        </div><aside class="panel summary" aria-live="polite">
          <h3>預約摘要</h3><div class="summary-date"><span id="summary-date">請選擇日期</span><strong id="summary-time">—</strong></div>
          <dl class="summary-list"><div><dt>桌位</dt><dd id="summary-desk">請選擇</dd></div><div><dt>入場人數</dt><dd id="summary-guests">{guests} 位</dd></div><div><dt>遊玩時數</dt><dd id="summary-hours">2 小時</dd></div>
          <div><dt>每人每小時</dt><dd id="summary-rate">{money(rate)}</dd></div></dl><div class="total-box"><span>應付總金額</span><strong id="quote-amount">NT$ —</strong><small id="quote-breakdown">選擇時段以試算</small></div>
          <div id="reservation-feedback" class="notice" role="status" hidden></div>
          <button class="btn primary full" type="submit" id="reserve-button" disabled>建立預約・取得匯款資訊 <span>→</span></button>
          <p class="caption">桌位保留最多 {e(cfg["hold_minutes"])} 分鐘。送出後可使用訂單編號和手機查詢。</p>
          <div class="secure-note">付款核對完成後才會提供入場權限。</div>
        </aside></div>
      </form>
    </section>
    <section class="shell info-preview"><div><div class="kicker">BEFORE YOU PLAY</div><h2>第一次來桌由？</h2><p>了解收費、入場、遊戲租借、外食、會員及離場須知。</p></div><a class="btn outline" href="/info">查看完整店內資訊 →</a></section>""")


def info(cfg):
    return layout(f"""<div class="shell inner-page"><div class="section-title"><div><div class="kicker">VISIT ZHUOYOU</div><h1>收費與店內資訊</h1></div><a class="btn primary" href="/#booking">預約桌位 →</a></div>
      {mode_notice(cfg["mode"])}
      <div class="info-grid"><section class="panel"><h2>收費方式</h2><div class="rate-big">{money(int(cfg["rate"]))}<small>／人／小時</small></div>
      <p>費用依實際預約人數與時數計算。例如 3 人、2 小時為 {money(int(cfg["rate"])*6)}。</p><p>最多可預約 {e(cfg["max_hours"])} 小時。原訂單金額於建立預約時確認。</p></section>
      <section class="panel"><h2>店面與交通</h2><h3>{e(cfg["address"])}</h3><p class="preline">{e(cfg["directions"])}</p><h3>聯繫客服</h3><p class="preline">{e(cfg["contact"])}</p></section>
      <section class="panel"><h2>自助入場流程</h2><ol class="ordered"><li>預約桌位，提供姓名、手機、人數與時數。</li><li>依訂單金額匯款，回報時間、末五碼、截圖。</li><li>等待核對，預約當日開始前 15 分鐘取得入口密碼。</li><li>入座後回報實到人數。新增玩家須先完成補款。</li><li>離開前整理桌面、依店內指示關閉燈與空調，並回報離場。</li></ol></section>
      <section class="panel"><h2>常見問題</h2><details open><summary>可以租借桌遊嗎？</summary><p class="preline">{e(cfg["rental"])}</p></details><details><summary>可以攜帶外食嗎？</summary><p class="preline">{e(cfg["food"])}</p></details><details><summary>如何成為會員？</summary><p class="preline">{e(cfg["membership"])}</p></details><details><summary>取消或退款怎麼辦？</summary><p class="preline">{e(cfg["cancellation"])}</p></details></section>
      </div><section class="panel rules-panel"><h2>共同維護遊玩環境</h2><ul class="rules"><li>每位入場者皆須付費，未完成付款或未經店方核對不可使用入口密碼。</li><li>請勿攜帶未付費的人員、轉傳入口密碼或超時占用桌位。</li><li>深夜保持安靜、禁止吸菸，遊戲道具及桌面保持完整乾淨。</li><li>店方可依現場情況核對入座人數與付款資料。</li></ul></section></div>""", "收費與入場規則")


def lookup(message=""):
    return layout(f"""<section class="shell narrow inner-page"><div class="panel"><h1>查詢預約</h1><p>輸入訂單編號與預約時填寫的手機，即可查看付款及入場進度。</p>
    {alert(message, "error") if message else ""}<form class="stack" method="post" action="/lookup">
    {field("訂單編號", "order_no", "", "text", 'required maxlength="12" autocomplete="off" placeholder="例如 ABC123456789"')}
    {field("預約手機", "phone", "", "tel", 'required maxlength="16" placeholder="0912 345 678"')}
    <button class="btn primary full">查詢我的預約 →</button></form></div></section>""", "查詢預約")


def status(booking, now):
    if booking["mode"] == "legacy":
        return "舊版模擬訂單", "neutral"
    if booking["state"] == "held":
        return ("匯款逾期", "neutral") if now >= booking["expires"] else ("等待匯款", "amber")
    if booking["state"] == "review":
        return "待店方核對入帳", "amber"
    if booking["state"] == "paid":
        return ("預約已結束", "neutral") if now >= booking["ends"] or booking["checked_out"] else ("付款已確認", "green")
    return "已取消", "neutral"


def badge(label, tone):
    return f'<span class="badge {tone}">{e(label)}</span>'


def payment_form(payment, booking, now, *, late=False):
    amount = payment["amount"]
    route = "late-report" if late else "report"
    action = f'/booking/{booking["id"]}/{route}/{payment["id"]}'
    latest_transfer = store.taipei_time(booking["checked_out"] or now, "%Y-%m-%dT%H:%M")
    transfer_time = "" if late else latest_transfer
    transfer_attrs = f'required max="{latest_transfer}"' if booking["checked_out"] and not late else "required"
    submit_label = "補登逾期匯款憑證" if late else "送出匯款資料，等待核對 →"
    late_action = "" if late else f' data-late-action="/booking/{booking["id"]}/late-report/{payment["id"]}"'
    return f"""<form method="post" action="{action}" enctype="multipart/form-data" class="stack transfer-form"{late_action}>
      <div class="form-grid">
      {field("實際匯款金額（元）", "reported_amount", amount, "number", 'required min="1" max="10000000"')}
      {field("轉出帳號末五碼", "last_five", "", "text", 'required inputmode="numeric" pattern="[0-9]{5}" maxlength="5" placeholder="例如 12345"')}
      {field("匯款日期與時間（台灣）", "transferred_at", transfer_time, "datetime-local", transfer_attrs)}
      </div><label class="upload"><strong>上傳匯款成功畫面</strong><span>PNG、JPG、WebP，5 MB 以下。請遮蔽與本筆交易無關的帳戶資料。</span><input name="proof" type="file" accept="image/png,image/jpeg,image/webp" data-max-proof="{store.MAX_PROOF}" required></label>
      <p class="notice error" data-proof-error role="alert" hidden></p>
      <button class="btn primary full">{submit_label}</button></form>"""


def payment_card(payment, booking, now):
    virtual_account = ""
    if booking["mode"] == "test" and store.test_payment_open(booking, payment, now):
        virtual_account = f'<div class="notice test" data-payment-instructions><strong>測試虛擬帳號</strong><p class="preline">{e(store.test_virtual_account(payment["id"]))}</p><p>模擬金流用識別碼，無法實際匯款。系統收到經驗證的模擬付款通知後會自動更新訂單。</p></div>'
    labels = {"awaiting": "等待匯款", "review": "店方核對中", "confirmed": "已確認入帳", "rejected": "核對未通過", "cancelled": "已取消"}
    labels["exception"] = "異常入帳待處理"
    labels["late_review"] = "逾期匯款待核對"
    kind = "預約費用" if payment["kind"] == "initial" else f'追加 {payment["guests"]} 人'
    state = payment["status"]
    shown_state = "付款單已逾期" if state in ("awaiting", "rejected") and payment["expires"] <= now else labels[state]
    if booking["checked_out"] and state in ("awaiting", "rejected"):
        shown_state = "已離場，停止收款"
    content = f'<div class="payment-head"><div><h3>{kind}</h3><p>{badge(shown_state, "green" if state == "confirmed" else "amber")}</p></div><strong>{money(payment["amount"])}</strong></div>'
    seconds = store.payment_seconds_remaining(booking, payment, now)
    if store.can_report_payment(booking, payment, now):
        if booking["checked_out"]:
            content += alert("已回報離場。若離場前已完成轉帳，請補充原匯款憑證，請勿再次匯款。")
        else:
            content += f'<p class="caption">請於 {store.taipei_time(payment["expires"])} 前完成回報。</p>'
        if seconds:
            content += payment_countdown(payment, seconds)
        if payment["review_note"]:
            content += alert(payment["review_note"], "error")
        content += payment_form(payment, booking, now)
    elif store.can_report_late(booking, payment, now):
        content += alert("付款期限已過，請停止匯款。若先前已轉帳，可補登原始憑證，店方將另行核對款項並安排後續處理。")
        if payment["review_note"]:
            content += alert(payment["review_note"], "error")
        content += payment_form(payment, booking, now, late=True)
    elif state == "late_review":
        content += alert(f'已補登 NT$ {payment["reported_amount"]:,} 的逾期匯款資料。店方將核對款項及後續安排。')
    elif state == "review":
        content += alert(f'已收到 NT$ {payment["reported_amount"]:,} 的匯款回報，末五碼 {payment["last_five"]}。店方確認實際入帳後會更新此頁。')
    elif state == "exception":
        content += alert("店方已記錄需另外處理的入帳款項，請聯絡客服確認後續安排。", "error")
    elif state == "confirmed":
        content += f'<p class="caption">核對時間 {store.taipei_time(payment["verified_at"])}</p>'
        if booking["mode"] == "test" and (payment["bank_ref"] or "").startswith("test:SIMULATED:"):
            content += alert("模擬付款通知已確認，未發生實際匯款。", "test")
    elif state in ("awaiting", "rejected") and payment["expires"] <= now:
        content += alert("付款期限已過，請勿再次匯款。如已匯款，請保留憑證及訂單編號並聯絡客服。", "error")
    elif payment["review_note"]:
        content += alert(payment["review_note"], "error")
    return f'<section class="payment-card">{virtual_account}{content}</section>'


def customer_refunds(db, booking, paid):
    if booking["state"] != "cancelled" or not paid:
        return ""
    total = store.refund_total(db, booking["id"])
    label = "測試退款紀錄" if booking["mode"] == "test" else "退款紀錄"
    return f'''<section class="panel"><h3>{label}</h3><dl class="summary-list">
      <div><dt>已核對入帳</dt><dd>{money(paid)}</dd></div>
      <div><dt>店方已記錄退款</dt><dd>{money(total)}</dd></div>
      <div><dt>入帳扣除已記錄退款</dt><dd>{money(paid-total)}</dd></div></dl>
      <p class="caption">退款金額依店方確認的取消規則與實際退回款項為準。若有任何疑問，請聯絡客服。</p></section>'''


def customer_exceptions(db, booking):
    received, refunded = store.exception_totals(db, booking["id"])
    if not received:
        return ""
    return f'''<section class="panel"><h3>異常款項處理紀錄</h3><dl class="summary-list">
      <div><dt>店方已記錄異常入帳</dt><dd>{money(received)}</dd></div>
      <div><dt>已記錄退回款項</dt><dd>{money(refunded)}</dd></div>
      <div><dt>尚待處理的異常款項</dt><dd>{money(received-refunded)}</dd></div></dl>
      <p class="caption">請聯絡客服確認退款或重新預約的安排。</p></section>'''


def payment_countdown(payment, seconds):
    minutes, remainder = divmod(seconds, 60)
    return (f'<p class="notice payment-countdown" data-payment-id="{e(payment["id"])}" '
            f'data-seconds="{seconds}">付款回報剩餘時間 <strong>{minutes:02d}:{remainder:02d}</strong>'
            '<span class="payment-expired" hidden> · 請停止匯款。若已匯款，請保留憑證並聯絡客服或重新整理確認。</span></p>')


def order_next_step(booking, records, now, code, access_message):
    payment = next((item for item in records if item["kind"] == "initial"), None)
    watch_payment = ""
    if booking["mode"] == "legacy" or booking["state"] == "cancelled":
        return ""
    if payment and payment["status"] in ("review", "late_review"):
        title = "等待店方核對入帳"
        detail = "已收到你的回報。訂單會自動更新，請保留原匯款憑證。"
        target, link = "order-payments", "查看付款進度"
    elif payment and payment["status"] == "exception":
        title = "請聯絡客服確認款項"
        detail = "準備訂單編號及原匯款憑證，方便店方查詢。"
        target, link = "order-entry", "查看聯絡方式"
    elif payment and store.payment_seconds_remaining(booking, payment, now):
        if payment["status"] == "rejected":
            title, detail = "請查看核對結果", "依店方說明更新原匯款資料，再送出回報。"
        elif booking["mode"] == "test":
            title, detail = "回報測試付款", f"測試金額 {money(payment['amount'])}。可用一般圖片測試回報流程。"
        else:
            title, detail = "完成匯款並回報", f"請依付款單轉帳 {money(payment['amount'])}，再填寫末五碼及上傳截圖。"
        target, link = "order-payments", "查看付款單"
        watch_payment = f' data-next-payment="{e(payment["id"])}"'
    elif payment and store.can_report_late(booking, payment, now):
        title = "匯款期限已過"
        detail = "請勿再匯款。若已轉帳，可在付款單補登原匯款憑證。"
        target, link = "order-payments", "查看補登方式"
    elif booking["state"] == "paid" and not booking["checked_out"]:
        if now >= booking["ends"]:
            title, detail = "完成離場回報", "整理桌面並離店後，請回報離場。"
            target, link = "order-checkout", "前往離場回報"
        else:
            title = "入場資訊已開放" if code else "入帳已確認"
            detail = "請在預約時段使用本單的入場資訊，入座後回報實到人數。" if code else access_message
            target, link = "order-entry", "查看入場資訊"
            if code:
                watch_payment = " data-next-entry"
    else:
        return ""
    return f'''<section class="order-next-step"{watch_payment} aria-label="下一步">
      <div><h2>{e(title)}</h2><p>{e(detail)}</p></div>
      <a class="btn outline" href="#{target}">{e(link)} <span aria-hidden="true">↓</span></a></section>'''


def booking_page(db, booking, now):
    cfg = store.settings(db)
    identifier = booking["id"]
    path = f"/booking/{identifier}"
    label, color = status(booking, now)
    records = store.payments(db, identifier)
    if booking["state"] in ("held", "review") and any(payment["status"] == "exception" for payment in records):
        label, color = "款項待處理", "amber"
    elif any(payment["status"] == "late_review" for payment in records):
        label, color = "逾期匯款待核對", "amber"
    code, message = store.access_code(db, booking, now)
    paid = sum(p["verified_amount"] or 0 for p in records if p["status"] == "confirmed")
    order_number = booking["order_no"] or "舊版訂單"
    duration = (booking["ends"] - booking["starts"]) // 3600
    payment_hint = "查閱本次付款紀錄。若先前款項待核對，請聯絡客服。" if booking["checked_out"] or booking["ends"] <= now else "依付款單金額匯款並回報，等待實際入帳確認。"
    steps = "".join(f'<div class="timeline-step {"done" if done else ""}"><span>{i}</span>{title}</div>'
                    for i, title, done in ((1, "預約建立", True), (2, "匯款回報", booking["state"] in ("review", "paid")), (3, "入帳核對", booking["state"] == "paid"), (4, "當日入場", bool(code))))
    bank = ""
    if any(store.payment_seconds_remaining(booking, payment, now) for payment in records):
        if booking["mode"] == "test":
            bank = f"""<section class="bank-card"><div class="kicker">BANK TRANSFER</div><h3>匯款資訊（測試）</h3>
            <dl class="summary-list"><div><dt>銀行／代碼</dt><dd>待店主設定</dd></div><div><dt>收款戶名</dt><dd>待店主設定</dd></div><div><dt>收款帳號</dt><dd>測試模式，無實際帳號</dd></div></dl>
            {alert("此訂單僅為測試。請勿實際匯款，可上傳一般測試圖片練習核對流程。", "test")}</section>"""
        elif booking["mode"] == "live":
            bank = f"""<section class="bank-card"><div><div class="kicker">BANK TRANSFER</div><h3>匯款資訊</h3></div>
            <dl class="summary-list"><div><dt>銀行</dt><dd>{e(booking["bank_name"])}（{e(booking["bank_code"])}）</dd></div>
            <div><dt>戶名</dt><dd>{e(booking["bank_holder"])}</dd></div><div><dt>帳號</dt><dd class="bank-number">{e(booking["bank_account"])}</dd></div></dl>
            <button class="btn outline copy" type="button" data-copy="{e(booking["bank_account"])}">複製匯款帳號</button></section>"""
    cards = "".join(payment_card(p, booking, now) for p in records)
    checkin = ""
    extra = ""
    next_slot = ""
    if booking["state"] == "paid" and booking["mode"] != "legacy":
        if not booking["checked_out"] and now < booking["ends"]:
            if booking["mode"] == cfg["mode"] and booking["ends"] <= now + 90 * 86400:
                query = urlencode({"next_start": store.taipei_time(booking["ends"], "%Y-%m-%dT%H:%M"),
                                   "next_guests": booking["guests"], "next_desk": booking["desk"]})
                next_slot = f"""<section class="panel"><h3>想繼續玩？</h3><p>查看同一桌下一時段的空位。若要續玩，請另外建立預約並完成新訂單的付款。</p>
                <a class="btn outline full" href="{e('/?' + query + '#booking')}">查看下一時段 →</a></section>"""
            remaining = store.TABLES[booking["desk"]] - booking["guests"]
            if store.has_pending_extra_payment(records, now):
                extra = '<section class="panel"><h3>增加入場人數</h3><p>已有追加付款單待處理，請先查看上方匯款與核對區。</p></section>'
            elif remaining:
                extra = f"""<section class="panel"><h3>增加入場人數</h3><p>原時段依每位完整預約時數計價，追加付款核對後才增加已付人數。</p>
                <form class="inline-form" method="post" action="{path}/extra">{field("追加人數", "count", 1, "number", f'required min="1" max="{remaining}"')}<button class="btn outline">建立追加付款單</button></form></section>"""
            if store.can_report_attendance(booking, now):
                started = now >= booking["starts"]
                tickets = db.execute("SELECT pin,used FROM admission WHERE booking_id=? ORDER BY rowid", (identifier,)).fetchall()
                ticket_list = ""
                if code:
                    for index, ticket in enumerate(tickets, 1):
                        if ticket["used"]:
                            action = '<span class="badge green">已報到</span>'
                        elif started:
                            action = f'<form method="post" action="{path}/ticket"><input type="hidden" name="pin" value="{e(ticket["pin"])}"><button class="btn mini outline">報到</button></form>'
                        else:
                            action = '<span class="badge neutral">等待開始</span>'
                        ticket_list += f'<div class="ticket"><span>第 {index} 位</span><strong>{e(ticket["pin"])}</strong>{action}</div>'
                checkout_form = f'<form method="post" action="{path}/checkout"><label class="checkbox"><input type="checkbox" name="cleaned" value="yes" required>我已整理桌面，依店內指示處理燈光、冷氣與物品。</label><button class="btn outline">回報離場</button></form>' if started else '<p class="caption">個別報到與離場回報將於預約開始時開放。</p>'
                checkin = f"""<section class="panel"><h3>入座與離場回報</h3><p>已付費人數 {booking["guests"]} 位。請依實際人數回報，每位玩家保有各自的報到憑證。</p>
                <form class="inline-form" method="post" action="{path}/attendance">{field("實到人數", "count", booking["reported_guests"] if booking["reported_guests"] is not None else booking["guests"], "number", 'required min="0" max="99"')}<button class="btn outline">回報入座</button></form>
                {ticket_list}{checkout_form}</section>"""
            if booking["observed_guests"] is not None and booking["observed_guests"] > booking["guests"]:
                checkin = alert(f'店方核對實到 {booking["observed_guests"]} 人，已付 {booking["guests"]} 人。請先為差額人數補款。', "error") + checkin
        elif booking["checked_out"]:
            checkin = f'<section class="panel"><h3>已回報離場</h3><p>回報時間 {store.taipei_time(booking["checked_out"])}</p></section>'
        elif now >= booking["ends"]:
            checkin = f"""<section class="panel" id="order-checkout"><h3>離場回報</h3><p>預約時段已結束。離開店面後，請完成離場回報。</p>
              <form method="post" action="{path}/checkout" class="stack"><label class="checkbox"><input type="checkbox" name="cleaned" value="yes" required>我已整理桌面，依店內指示處理燈光、冷氣與物品。</label>
              <button class="btn outline">回報離場</button></form></section>"""
    access = f'<div class="access-number">{e(code)}</div><p>{e(message)} · 請勿轉傳</p>' if code else f'<div class="lock-symbol">▣</div><h3>入場資訊尚未開放</h3><p>{e(message)}</p>'
    cancel_form = (f'<form method="post" action="{path}/cancel"><button class="btn outline full">取消尚未匯款的預約</button></form>'
                   if booking["state"] == "held" and all(p["status"] == "awaiting" for p in records) and booking["expires"] > now else "")
    return layout(f"""<section class="shell inner-page" id="order-page" data-watch-url="{path}/status" data-order-version="{store.order_version(db, booking, now)}" data-access-seconds="{max(0, booking["ends"] - now) if code else 0}"><div class="section-title"><div><div class="kicker">YOUR RESERVATION</div><h1>我的預約</h1><p>訂單編號 <strong>{e(order_number)}</strong> {badge(label,color)}</p></div><a class="btn outline" href="/lookup">重新查詢</a></div>
    <div id="order-update" aria-live="polite"></div>
    {mode_notice(booking["mode"])}{order_next_step(booking, records, now, code, message)}<div class="timeline">{steps}</div>
    <div class="booking-layout"><div class="stack">
      <section class="panel" id="order-payments"><div class="panel-title"><span class="step-index">1</span><div><h3>匯款與核對</h3><p>{payment_hint}</p></div></div>{bank}{cards or alert("此為舊版測試紀錄。")}</section>
      <section class="panel access-panel" id="order-entry"><div class="panel-title"><span class="step-index">2</span><div><h3>當日入口資訊</h3><p>入場資訊開放時間為預約開始前 15 分鐘至預約結束。</p></div></div><div class="access-code">{access}</div><p class="preline">{e(cfg["address"])} · {e(cfg["directions"])}</p><p class="preline">{e(cfg["contact"])}</p></section>
      {extra}{next_slot}{checkin}{customer_refunds(db, booking, paid)}{customer_exceptions(db, booking)}</div><aside class="panel summary"><h3>訂單摘要</h3><div class="summary-date"><span>{store.taipei_time(booking["starts"], "%Y/%m/%d")}</span><strong>{store.taipei_time(booking["starts"], "%H:%M")} — {store.taipei_time(booking["ends"], "%m/%d %H:%M")}</strong></div>
      <dl class="summary-list"><div><dt>桌位</dt><dd>第 {booking["desk"]} 桌</dd></div><div><dt>預約人</dt><dd>{e(booking["customer_name"] or "舊版")}</dd></div><div><dt>人數</dt><dd>{booking["guests"]} 位</dd></div><div><dt>時數</dt><dd>{duration} 小時</dd></div><div><dt>已確認入帳</dt><dd>{money(paid)}</dd></div></dl>
      <div class="total-box"><span>目前訂單總額</span><strong>{money(booking["amount"])}</strong></div>
      <button class="btn outline full copy" type="button" data-copy="{e(order_number)}">複製訂單編號</button>
      <a class="btn outline full" href="{path}">重新整理訂單狀態</a>{cancel_form}<p class="caption">請保留訂單編號與手機以便查詢。{e(booking["rules_snapshot"] if booking["mode"] != "legacy" else cfg["cancellation"])}</p>
      </aside></div></section>""", "我的預約")


def admin_password(token, minimum):
    attrs = f'required minlength="{minimum}" maxlength="200" autocomplete="new-password"'
    return layout(f'''<section class="shell inner-page narrow"><div class="panel"><h1>變更管理密碼</h1>
      <p>目前模式最低 {minimum} 個字元。啟用正式匯款前須使用至少 12 個字元的密碼。變更後請重新登入。</p>
      <form method="post" action="/admin/password" class="stack">{csrf(token)}
      {field("目前管理密碼", "current_password", "", "password", 'required maxlength="200" autocomplete="current-password"')}
      {field("新管理密碼", "password", "", "password", attrs)}
      {field("再次輸入新密碼", "confirm", "", "password", attrs)}
      <button class="btn primary">儲存新密碼</button><a class="btn outline" href="/admin/settings">返回設定</a></form></div></section>''', "變更管理密碼", True)


def admin_login(setup=False, message="", minimum=6):
    title = "首次設定管理員" if setup else "店主管理登入"
    hint = f"請設定至少 {minimum} 個字元的管理密碼，密碼將以雜湊保存。" if setup else "管理預約、核對入帳、人數與每日入口密碼。"
    password_attrs = f'required minlength="{minimum}" maxlength="200" autocomplete="new-password"'
    return layout(f"""<section class="shell inner-page narrow"><div class="panel"><div class="kicker">OWNER PORTAL</div><h1>{title}</h1><p>{hint}</p>
    {alert(message, "error") if message else ""}<form method="post" action="/admin/{'setup' if setup else 'login'}" class="stack">
    {field("管理密碼", "password", "", "password", password_attrs if setup else 'required maxlength="200" autocomplete="current-password"')}
    {field("再次輸入密碼", "confirm", "", "password", password_attrs) if setup else ""}
    <button class="btn primary full">{'建立管理帳號' if setup else '登入管理後台'} →</button></form></div></section>""", title)


def dashboard_tab(href, label, selected):
    active = ' class="selected" aria-current="page"' if selected else ""
    return f'<a href="{e(href)}"{active}>{e(label)}</a>'


def admin_dashboard(db, token, now, selected="all", mode=None, query="", day="", page="1"):
    cfg = store.settings(db)
    mode_labels = {"test": "測試訂單", "live": "正式訂單", "legacy": "舊版訂單"}
    mode = mode if mode in mode_labels else cfg["mode"]
    filters = {"all": "全部", "review": "待核對", "exception": "付款異常", "paid": "有效已付款", "mismatch": "人數異常",
               "expired": "匯款逾期", "cancelled": "已取消"}
    selected = selected if selected in filters else "all"
    review_sql = "EXISTS(SELECT 1 FROM payments p WHERE p.booking_id=b.id AND p.status IN ('review','late_review'))"
    exception_sql = "EXISTS(SELECT 1 FROM payments p WHERE p.booking_id=b.id AND p.status='exception')"
    paid_sql = "b.mode!='legacy' AND b.state='paid' AND b.ends>? AND COALESCE(b.checked_out,0)=0"
    mismatch_sql = "b.mode!='legacy' AND b.state='paid' AND (b.observed_guests!=b.guests OR b.reported_guests!=b.guests)"
    booking_counts = db.execute(f"""SELECT
        COALESCE(sum(CASE WHEN {paid_sql} THEN 1 ELSE 0 END),0) AS paid,
        COALESCE(sum(CASE WHEN {mismatch_sql} THEN 1 ELSE 0 END),0) AS mismatch
        FROM bookings b WHERE b.mode=?""", (now, mode)).fetchone()
    counters = {
        "review": db.execute("""SELECT count(*) FROM payments p JOIN bookings b ON b.id=p.booking_id
            WHERE p.status IN ('review','late_review') AND b.mode=?""", (mode,)).fetchone()[0],
        "paid": booking_counts["paid"],
        "mismatch": booking_counts["mismatch"],
    }
    total = db.execute("""SELECT COALESCE(sum(p.verified_amount),0) FROM payments p JOIN bookings b ON b.id=p.booking_id
         WHERE p.status='confirmed' AND b.mode=?""", (mode,)).fetchone()[0]
    query = query.strip()
    if len(query) > 100:
        raise ValueError("搜尋內容最多 100 個字元")
    condition = ["b.mode=?"]
    parameters = [mode]
    status_conditions = {"review": review_sql, "exception": exception_sql, "paid": paid_sql, "mismatch": mismatch_sql,
                         "expired": "b.state='held' AND b.expires<=?", "cancelled": "b.state='cancelled'"}
    if selected in status_conditions:
        condition.append(status_conditions[selected])
        if selected in ("paid", "expired"):
            parameters.append(now)
    if query:
        phone_query = re.sub(r"[\s-]", "", query) or query
        condition.append("(instr(lower(COALESCE(b.order_no,'')),lower(?))>0 OR instr(lower(b.customer_name),lower(?))>0 OR instr(b.phone,?)>0)")
        parameters.extend((query, query, phone_query))
    if day:
        start = store.parse_time(day + "T00:00")
        day = store.taipei_time(start, "%Y-%m-%d")
        condition.extend(("b.starts<?", "b.ends>?"))
        parameters.extend((start + 86400, start))
    where = " AND ".join(condition)
    count = db.execute(f"SELECT count(*) FROM bookings b WHERE {where}", parameters).fetchone()[0]
    page_size = 30
    last_page = max(1, (count + page_size - 1) // page_size)
    try:
        current_page = min(last_page, max(1, int(page)))
    except (TypeError, ValueError):
        current_page = 1
    rows = db.execute(f"""SELECT b.*, {review_sql} AS has_review, {exception_sql} AS has_exception FROM bookings b WHERE {where}
        ORDER BY b.created DESC,b.starts DESC,b.id DESC LIMIT ? OFFSET ?""",
        (*parameters, page_size, (current_page - 1) * page_size)).fetchall()

    def dashboard_url(view_mode=mode, view_filter=selected, view_page=1, clear=False):
        params = {"mode": view_mode, "filter": view_filter}
        if not clear and query:
            params["q"] = query
        if not clear and day:
            params["day"] = day
        if view_page > 1:
            params["page"] = view_page
        return "/admin?" + urlencode(params)

    mode_tabs = "".join(dashboard_tab(dashboard_url(view_mode=key), label, key == mode) for key, label in mode_labels.items())
    status_tabs = "".join(dashboard_tab(dashboard_url(view_filter=key), label, key == selected) for key, label in filters.items())
    previous = f'<a class="btn outline mini" href="{e(dashboard_url(view_page=current_page - 1))}">← 上一頁</a>' if current_page > 1 else ""
    following = f'<a class="btn outline mini" href="{e(dashboard_url(view_page=current_page + 1))}">下一頁 →</a>' if current_page < last_page else ""
    items = ""
    for row in rows:
        title, tone = status(row, now)
        actual = "—" if row["observed_guests"] is None else str(row["observed_guests"])
        paid_guests = row["guests"] if row["state"] == "paid" and row["mode"] != "legacy" else 0
        mode_label = {"test": "測試", "live": "正式", "legacy": "舊版"}[row["mode"]]
        items += f'''<tr><td><strong>{e(row["order_no"] or "舊版")}</strong><small>{e(row["customer_name"] or "測試資料")} · {e(row["phone"])} · {mode_label}</small></td><td>{store.taipei_time(row["starts"])}<small>第 {row["desk"]} 桌</small></td><td>{row["guests"]}／{paid_guests}／{actual}</td><td>{money(row["amount"])}</td><td>{badge(title,tone)}{badge("待核對", "amber") if row["has_review"] and row["state"]!="review" else ""}{badge("款項待處理", "amber") if row["has_exception"] else ""}</td><td><a href="/admin/booking/{row["id"]}">查看 →</a></td></tr>'''
    return layout(f"""<div class="shell inner-page admin-page" id="admin-dashboard" data-refresh-url="{e(dashboard_url(view_page=current_page))}"><div class="section-title"><div><div class="kicker">OWNER PORTAL</div><h1>營運總覽</h1><p id="dashboard-mode">{'測試營運' if cfg["mode"] == "test" else "正式匯款模式"} · {store.taipei_time(now)}</p></div>
    <form method="post" action="/admin/logout">{csrf(token)}<button class="btn outline">登出</button></form></div>
    <div id="dashboard-mode-notice">{mode_notice(cfg["mode"])}</div><div class="section-title compact"><h2>目前檢視：{mode_labels[mode]}</h2><div class="tabs" role="group" aria-label="訂單資料模式">{mode_tabs}</div></div>
    <div class="stats" id="dashboard-stats"><a class="stat" href="{e(dashboard_url(view_filter='review', clear=True))}"><span>待核對付款</span><strong>{counters["review"]}</strong></a><a class="stat" href="{e(dashboard_url(view_filter='paid', clear=True))}"><span>有效已付款預約</span><strong>{counters["paid"]}</strong></a><a class="stat" href="{e(dashboard_url(view_filter='mismatch', clear=True))}"><span>人數不一致</span><strong>{counters["mismatch"]}</strong></a><div class="stat"><span>已核對入帳總額</span><strong>{money(total)}</strong></div></div>
    <p id="dashboard-connection" class="caption" role="status">待核對款項及訂單會自動更新。</p>
      <section class="panel"><div class="section-title compact"><h2>訂單管理</h2><div class="tabs" role="group" aria-label="訂單狀態">{status_tabs}</div></div>
      <form method="get" action="/admin" class="inline-form order-search"><input type="hidden" name="mode" value="{mode}"><input type="hidden" name="filter" value="{selected}">
      {field("搜尋訂單", "q", query, "search", 'maxlength="100" placeholder="訂單編號、姓名或手機"')}{field("預約日期", "day", day, "date")}
      <button class="btn primary">搜尋</button><a class="btn outline" href="{e(dashboard_url(clear=True))}">清除</a></form>
      <div class="inline-form order-pagination" id="dashboard-pagination"><span class="caption">共 {count} 筆 · 第 {current_page} / {last_page} 頁</span>{previous}{following}</div>
      <div class="table-scroll"><table><thead><tr><th>訂單／聯絡人</th><th>預約時段</th><th>預約／已付／實到</th><th>金額</th><th>狀態</th><th>操作</th></tr></thead><tbody id="dashboard-orders">{items or '<tr><td colspan="6" class="empty">目前沒有符合的訂單</td></tr>'}</tbody></table></div></section>
      <div class="info-grid"><section class="panel"><h3>營運設定</h3><p>設定費率、收款銀行及顧客須知。</p><a class="btn outline" href="/admin/settings">編輯營運資料 →</a></section><section class="panel"><h3>每日入口密碼</h3><p>設定門鎖當日有效密碼。付款核對及時段符合後，顧客才能取得。</p><a class="btn outline" href="/admin/codes">管理入口密碼 →</a></section><section class="panel"><h3>款項紀錄</h3><p>按核對或退款記錄日期查看入帳、退款及其差額。</p><a class="btn outline" href="/admin/reconciliation">查看款項紀錄 →</a></section></div></div><script src="/assets/dashboard.js" defer></script>""", "營運總覽", True)


def admin_schedule(db, now, day=None, mode=None, token=None):
    labels = {"test": "測試訂單", "live": "正式訂單", "legacy": "舊版訂單"}
    current_mode = store.settings(db)["mode"]
    mode = mode if mode in labels else current_mode
    day = day or store.taipei_time(now, "%Y-%m-%d")
    try:
        day_start = store.parse_time(day + "T00:00")
        previous = store.taipei_time(day_start - 86400, "%Y-%m-%d")
        following = store.taipei_time(day_start + 86400, "%Y-%m-%d")
    except (OverflowError, OSError, ValueError) as exc:
        raise ValueError("請選擇有效日期") from exc
    date = store.taipei_time(day_start, "%Y-%m-%d")
    rows = store.daily_reservations(db, day_start, mode, now)
    blocked_rows = store.daily_table_blocks(db, day_start, mode)
    can_edit = bool(token and mode == current_mode)
    options = "".join(f'<option value="{key}" {"selected" if key == mode else ""}>{label}</option>' for key, label in labels.items())
    tables = {desk: [] for desk in store.TABLES}
    for row in rows:
        tables.setdefault(row["desk"], []).append(row)
    blocked_tables = {}
    for row in blocked_rows:
        blocked_tables.setdefault(row["desk"], []).append(row)
    cards = ""
    for desk, bookings in tables.items():
        capacity = f'{store.TABLES[desk]} 人桌' if desk in store.TABLES else "舊版桌位"
        entries = []
        for row in bookings:
            label, tone = status(row, now)
            start = store.taipei_time(row["starts"], "%m/%d %H:%M")
            end = store.taipei_time(row["ends"], "%m/%d %H:%M")
            entry = f'''<div class="payment-card"><div class="payment-head"><strong>{start} — {end}</strong>{badge(label, tone)}</div>
              <p>{row["guests"]} 位 · {e(row["customer_name"] or "舊版訂單")} · {e(row["order_no"] or "—")}</p>
              <a class="btn outline mini" href="/admin/booking/{row["id"]}">查看訂單 →</a></div>'''
            entries.append((row["starts"], entry))
        for row in blocked_tables.get(desk, []):
            start = store.taipei_time(row["starts"], "%m/%d %H:%M")
            end = store.taipei_time(row["ends"], "%m/%d %H:%M")
            release = f'''<form method="post" action="/admin/schedule/release/{row["id"]}">{csrf(token)}
                <input type="hidden" name="day" value="{date}"><button class="btn outline mini">解除暫停</button></form>''' if can_edit and row["ends"] > now else ""
            entry = f'''<div class="payment-card"><div class="payment-head"><strong>{start} — {end}</strong>{badge("暫停開放", "neutral")}</div>
              <p>{e(row["reason"])}</p>{release}</div>'''
            entries.append((row["starts"], entry))
        blocks = "".join(entry for _, entry in sorted(entries, key=lambda item: item[0]))
        cards += f'''<section class="panel"><div class="payment-head"><h2>第 {desk} 桌</h2><span class="caption">{capacity} · {len(bookings)} 筆預約 · {len(blocked_tables.get(desk, []))} 段暫停</span></div>
          {blocks or '<p class="caption">此日無預約或暫停時段</p>'}</section>'''
    block_form = ""
    if can_edit and day_start + 86400 > now:
        default_start = max(day_start, (now // 60 + 1) * 60)
        desk_options = "".join(f'<option value="{desk}">第 {desk} 桌</option>' for desk in store.TABLES)
        block_form = f'''<section class="panel"><h2>設定桌位暫停</h2><p class="caption">可用於清潔、維修或店方活動。既有預約的時段須先完成訂單處理。</p>
          <form method="post" action="/admin/schedule" class="stack">{csrf(token)}<input type="hidden" name="mode" value="{mode}">
          <label class="field"><span>桌位</span><select name="desk">{desk_options}</select></label><div class="form-grid">
          {field("暫停開始", "starts", store.taipei_time(default_start, "%Y-%m-%dT%H:%M"), "datetime-local", "required")}
          {field("暫停結束", "ends", store.taipei_time(default_start+3600, "%Y-%m-%dT%H:%M"), "datetime-local", "required")}</div>
          {field("店方備註", "reason", "", "text", 'required maxlength="200" placeholder="例如 清潔或維修"')}
          <button class="btn primary">暫停桌位</button></form></section>'''
    return layout(f'''<section class="shell inner-page admin-page"><div class="section-title"><div><h1>每日桌位時段</h1>
      <p>{store.taipei_time(day_start, "%Y/%m/%d")} · {labels[mode]} · {len(rows)} 筆預約 · {len(blocked_rows)} 段暫停</p></div><a class="btn outline" href="/admin">返回營運總覽</a></div>
      {mode_notice(mode)}<section class="panel"><form method="get" action="/admin/schedule" class="inline-form">
      {field("日期", "day", date, "date", "required")}<label class="field"><span>訂單模式</span><select name="mode">{options}</select></label>
      <button class="btn primary">查看</button></form><div class="tabs"><a href="/admin/schedule?day={previous}&amp;mode={mode}">← 前一日</a>
      <a href="/admin/schedule?day={store.taipei_time(now, "%Y-%m-%d")}&amp;mode={mode}">今天</a><a href="/admin/schedule?day={following}&amp;mode={mode}">下一日 →</a></div></section>
      {block_form}<div class="info-grid">{cards}</div></section>''', "每日桌位時段", True)


def admin_settings(cfg, token):
    options = f'<label class="field"><span>營運模式</span><select name="mode"><option value="test" {"selected" if cfg["mode"]=="test" else ""}>本機測試（勿實際匯款）</option><option value="live" {"selected" if cfg["mode"]=="live" else ""}>正式匯款資訊</option></select></label>'
    return layout(f"""<section class="shell inner-page admin-page"><div class="section-title"><div><div class="kicker">STORE SETTINGS</div><h1>營運設定</h1><p>設定後會套用至新訂單。既有訂單保留建立當時的費率與匯款資料。</p></div></div><form method="post" action="/admin/settings" class="stack">{csrf(token)}
    <section class="panel"><h2>費率及收款</h2><div class="form-grid">{options}
    {field("每人每小時（元）","rate",cfg["rate"],"number",'required min="1" max="10000"')}
    {field("預約時數上限","max_hours",cfg["max_hours"],"number",'required min="1" max="24"')}
    {field("匯款保留分鐘","hold_minutes",cfg["hold_minutes"],"number",'required min="5" max="120"')}
    {field("銀行名稱","bank_name",cfg["bank_name"],"text",'maxlength="80"')}
    {field("銀行代碼","bank_code",cfg["bank_code"],"text",'inputmode="numeric" pattern="[0-9]{3}" maxlength="3" title="請輸入三位半形數字"')}
    {field("收款戶名","bank_holder",cfg["bank_holder"],"text",'maxlength="80"')}
    {field("收款帳號","bank_account",cfg["bank_account"],"text",'inputmode="numeric" pattern="[0-9]{8,20}" maxlength="20" title="請輸入 8 至 20 位半形數字"')}
    </div><p class="caption">正式模式需完整填寫銀行資料。每筆報帳仍需管理員確認銀行實際入帳，系統目前未連接銀行 API。</p></section>
    <section class="panel"><h2>顧客資訊與規則</h2><div class="form-grid">
    {field("店址","address",cfg["address"],"text",'maxlength="500"')}{textarea("交通與入場指南","directions",cfg["directions"],'maxlength="2000"')}
    {textarea("客服聯絡方式","contact",cfg["contact"],'maxlength="2000"')}{textarea("外食規則","food",cfg["food"],'maxlength="2000"')}
    {textarea("桌遊租借","rental",cfg["rental"],'maxlength="2000"')}{textarea("會員辦法","membership",cfg["membership"],'maxlength="2000"')}
    {textarea("預約取消與退款","cancellation",cfg["cancellation"],'maxlength="2000"')}</div></section><button class="btn primary">儲存營運設定</button></form></section>""", "營運設定", True)


def admin_codes(db, token, now):
    cfg = store.settings(db)
    mode_label = "正式" if cfg["mode"] == "live" else "測試"
    rows = db.execute("SELECT * FROM daily_codes WHERE mode=? ORDER BY day DESC", (cfg["mode"],)).fetchall()
    lines = "".join(f'<tr><td>{e(row["day"])}</td><td>{e("正式" if row["mode"]=="live" else "測試")}</td><td><strong>{e(row["code"])}</strong></td></tr>' for row in rows)
    return layout(f"""<div class="shell inner-page admin-page"><div class="section-title"><div><h1>每日入口密碼</h1><p>正式密碼應與實際電子鎖設定一致。測試密碼僅用於演示。</p></div></div>
    <div class="info-grid"><section class="panel"><h2>設定指定日期</h2><form method="post" action="/admin/codes" class="stack">{csrf(token)}
    {field("日期","day",store.taipei_time(now,"%Y-%m-%d"),"date","required")}
    <input type="hidden" name="mode" value="{e(cfg["mode"])}"><p>目前營運模式：{mode_label} · <a href="/admin/settings">營運設定</a></p>
    {field("入口密碼","code","","text",'required maxlength="13" autocomplete="off" placeholder="4 至 12 位數字，可加 #"')}
    <button class="btn primary">儲存當日密碼</button></form></section><section class="panel"><h2>已設定的日期</h2><div class="table-scroll"><table><thead><tr><th>日期</th><th>模式</th><th>密碼</th></tr></thead><tbody>{lines or '<tr><td colspan="3">尚未設定</td></tr>'}</tbody></table></div></section></div></div>""", "每日入口密碼", True)


RECONCILIATION_MODES = {"test": "測試訂單", "live": "正式訂單", "legacy": "舊版訂單"}
RECONCILIATION_KINDS = {"payment": "入帳核對", "refund": "退款紀錄", "exception": "異常入帳",
                        "exception_refund": "異常款項退款"}


def reconciliation_selection(db, now, day, mode):
    mode = mode if mode in RECONCILIATION_MODES else store.settings(db)["mode"]
    day = day or store.taipei_time(now, "%Y-%m-%d")
    start = store.parse_time(day + "T00:00")
    return mode, start, store.taipei_time(start, "%Y-%m-%d")


def reconciliation_csv(db, now, day=None, mode=None):
    mode, start, date = reconciliation_selection(db, now, day, mode)
    output = StringIO(newline="")
    writer = csv.writer(output, quoting=csv.QUOTE_ALL)
    writer.writerow(("記錄時間（台灣）", "模式", "款項種類", "金額（元）", "交易識別碼", "訂單編號"))
    for row in store.reconciliation_records(db, mode, start):
        # Fixed text prefixes preserve leading zeroes and prevent reference text from becoming a formula.
        writer.writerow((store.taipei_time(row["at"], "%Y-%m-%d %H:%M:%S"), RECONCILIATION_MODES[mode],
                         RECONCILIATION_KINDS[row["kind"]], row["amount"],
                         f'交易 {row["bank_ref"] or "—"}', f'訂單 {row["order_no"] or "舊版"}'))
    return output.getvalue().encode("utf-8-sig"), f"zhuoyou-reconciliation-{mode}-{date}.csv"


def admin_reconciliation(db, now, day=None, mode=None):
    labels = RECONCILIATION_MODES
    mode, start, date = reconciliation_selection(db, now, day, mode)
    export_url = "/admin/reconciliation.csv?" + urlencode({"day": date, "mode": mode})
    rows = store.reconciliation_records(db, mode, start)
    pending = store.pending_payment_exceptions(db, mode)
    pending_items = "".join(f'<div class="ticket"><span>{store.taipei_time(row["recorded_at"])} · {e(row["order_no"] or "—")}</span><strong>{money(row["remaining"])}</strong><a href="/admin/booking/{row["booking_id"]}">處理訂單 →</a></div>' for row in pending)
    received = sum(row["amount"] for row in rows if row["kind"] == "payment")
    exceptions = sum(row["amount"] for row in rows if row["kind"] == "exception")
    refunded = -sum(row["amount"] for row in rows if row["kind"] in ("refund", "exception_refund"))
    options = "".join(f'<option value="{key}" {"selected" if key == mode else ""}>{label}</option>' for key, label in labels.items())
    items = ""
    for row in rows:
        label = RECONCILIATION_KINDS[row["kind"]]
        items += f'''<tr><td>{store.taipei_time(row["at"])}</td><td>{label}</td><td>{money(row["amount"])}</td>
          <td>{e(row["bank_ref"])}</td><td><a href="/admin/booking/{row["booking_id"]}">{e(row["order_no"] or "舊版訂單")} →</a></td></tr>'''
    return layout(f'''<section class="shell inner-page admin-page"><div class="section-title"><div><h1>款項紀錄</h1>
      <p>{date} · {labels[mode]}</p></div><a class="btn outline" href="/admin">返回營運總覽</a></div>{mode_notice(mode)}
      <section class="panel"><form method="get" action="/admin/reconciliation" class="inline-form">
      {field("記錄日期", "day", date, "date", "required")}<label class="field"><span>訂單模式</span><select name="mode">{options}</select></label>
      <button class="btn primary">查看</button></form><p class="caption">按店方核對入帳或記錄退款的時間統計，可搭配銀行交易明細查核。</p></section>
      <div class="stats"><div class="stat"><span>已核對預約入帳</span><strong>{money(received)}</strong></div>
      <div class="stat"><span>異常入帳</span><strong>{money(exceptions)}</strong></div>
      <div class="stat"><span>已記錄退款</span><strong>{money(refunded)}</strong></div><div class="stat"><span>全部入帳扣除退款</span><strong>{money(received+exceptions-refunded)}</strong></div></div>
      <section class="panel"><div class="section-title compact"><h2>當日款項明細</h2><a class="btn outline mini" href="{e(export_url)}">下載當日 CSV</a></div><div class="table-scroll"><table><thead><tr><th>記錄時間</th><th>種類</th><th>金額</th>
      <th>交易識別碼</th><th>訂單</th></tr></thead><tbody>{items or '<tr><td colspan="5">當日無款項紀錄</td></tr>'}</tbody></table></div></section>
      <section class="panel"><h2>尚待處理的異常款項</h2><p class="caption">此營運模式所有未退回的異常入帳 · {money(sum(row["remaining"] for row in pending))}</p>
      {pending_items or '<p class="caption">目前無待處理異常款項</p>'}</section></section>''', "款項紀錄", True)


def exception_form(path, token, amount, maximum, refund=False):
    action = "退款" if refund else "入帳"
    return f'''<form method="post" action="{path}" class="stack">{csrf(token)}<div class="form-grid">
      {field(f"本次實際{action}金額", "amount", amount, "number", f'required min="1" max="{maximum}"')}
      {field(f"{action}交易識別碼（唯一）", "bank_ref", "", "text", 'required minlength="4" maxlength="100"')}</div>
      {textarea("款項處理備註", "reason", "", 'required maxlength="500"')}
      <label class="checkbox"><input type="checkbox" name="checked" value="yes" required>我已核對實際{action}紀錄、交易對象及金額。</label>
      <button class="btn outline">記錄異常{action}</button></form>'''


def admin_exceptions(db, booking, token):
    if booking["mode"] not in ("test", "live"):
        return ""
    payments = store.payments(db, booking["id"])
    if not payments:
        return ""
    records = store.exception_records(db, booking["id"])
    can_edit = booking["mode"] == store.settings(db)["mode"]
    base = f'/admin/booking/{booking["id"]}'
    cards = ""
    for record in records:
        remaining = record["amount"] - record["refunded"]
        refund_rows = db.execute("SELECT * FROM exception_refunds WHERE exception_id=? ORDER BY recorded_at,id", (record["id"],)).fetchall()
        history = "".join(f'<li>{store.taipei_time(row["recorded_at"])} · {money(row["amount"])} · {e(row["bank_ref"])} · {e(row["note"])}</li>' for row in refund_rows)
        refund_form = exception_form(f'{base}/exception-refund/{record["id"]}', token, remaining, remaining, refund=True) if can_edit and remaining else ""
        cards += f'''<div class="payment-card"><div class="payment-head"><h3>{money(record["amount"])}</h3>{badge("待處理" if remaining else "已退回", "amber" if remaining else "green")}</div>
          <p>{store.taipei_time(record["recorded_at"])} · {e(record["bank_ref"])} · {e(record["note"])}</p>
          <p>已記錄退款 {money(record["refunded"])} · 尚待處理 {money(remaining)}</p>{f'<ul>{history}</ul>' if history else ""}{refund_form}</div>'''
    forms = ""
    if can_edit:
        for payment in payments:
            kind = "預約費用" if payment["kind"] == "initial" else f'追加 {payment["guests"]} 人'
            form = exception_form(f'{base}/exception/{payment["id"]}', token, payment["reported_amount"] or payment["amount"], 10000000)
            forms += f'''<details class="panel"><summary>記錄異常入帳 · {kind} · 應收 {money(payment["amount"])} · {store.taipei_time(payment["created"])}</summary>{form}</details>'''
    mode_hint = alert("請切換至此訂單的營運模式再記錄款項。", "error") if not can_edit else ""
    return f'''<section class="panel"><h2>異常款項處理</h2>{mode_hint}
      {alert("少匯、溢匯、重複實際轉帳或逾期入帳可在核對銀行紀錄後登記。異常款項需由店方另外處理退款及重新預約。")}
      {cards}{forms}</section>'''


def admin_refunds(db, booking, token):
    if booking["state"] != "cancelled" or booking["mode"] == "legacy":
        return ""
    confirmed = [payment for payment in store.payments(db, booking["id"]) if payment["status"] == "confirmed"]
    if not confirmed:
        return ""
    refunds = store.refund_records(db, booking["id"])
    paid = sum(payment["verified_amount"] for payment in confirmed)
    total = sum(refund["amount"] for refund in refunds)
    current_mode = booking["mode"] == store.settings(db)["mode"]
    forms = ""
    for payment in confirmed:
        payment_refunds = [refund for refund in refunds if refund["payment_id"] == payment["id"]]
        remaining = payment["verified_amount"] - sum(refund["amount"] for refund in payment_refunds)
        kind = "預約費用" if payment["kind"] == "initial" else f'追加 {payment["guests"]} 人'
        history = "".join(f'<li>{store.taipei_time(refund["recorded_at"])} · {money(refund["amount"])} · {e(refund["bank_ref"])} · {e(refund["note"])}</li>' for refund in payment_refunds)
        form = ""
        if remaining and current_mode:
            form = f'''<form method="post" action="/admin/booking/{booking["id"]}/refund/{payment["id"]}" class="stack">
              {csrf(token)}<div class="form-grid">
              {field("本次已退款金額", "amount", remaining, "number", f'required min="1" max="{remaining}"')}
              {field("退款交易識別碼（唯一）", "bank_ref", "", "text", 'required minlength="4" maxlength="100"')}</div>
              {textarea("退款處理備註", "reason", "", 'required maxlength="500"')}
              <label class="checkbox"><input type="checkbox" name="checked" value="yes" required>我已核對退款對象、交易識別碼及實際退款金額。</label>
              <button class="btn outline">記錄退款</button></form>'''
        forms += f'''<section class="payment-card"><div class="payment-head"><h3>{kind}</h3><strong>{money(payment["verified_amount"])}</strong></div>
          <p>扣除已記錄退款後的入帳餘額 {money(remaining)}</p>{f'<ul>{history}</ul>' if history else ""}{form}</section>'''
    title = "測試退款紀錄" if booking["mode"] == "test" else "退款紀錄"
    mode_hint = alert("此訂單與當前營運模式不同。請切換模式後再記錄退款。", "error") if not current_mode else ""
    return f'''<section class="panel"><div class="payment-head"><h2>{title}</h2><a href="/admin/reconciliation?mode={booking["mode"]}">款項紀錄 →</a></div>{mode_hint}
      {alert("先由店方確認已完成退款，再記錄實際款項。測試時請使用虛構交易資訊。")}
      <dl class="summary-list"><div><dt>已核對入帳總額</dt><dd>{money(paid)}</dd></div>
      <div><dt>已記錄退款總額</dt><dd>{money(total)}</dd></div>
      <div><dt>入帳扣除已記錄退款</dt><dd>{money(paid-total)}</dd></div></dl>{forms}</section>'''


def admin_booking(db, booking, token, now):
    identifier = booking["id"]
    base = f"/admin/booking/{identifier}"
    label, tone = status(booking, now)
    current_mode = booking["mode"] in ("test", "live") and booking["mode"] == store.settings(db)["mode"]
    mode_hint = alert("目前為歷史或其他營運模式的訂單。請切換至對應營運模式再處理入帳、實到及取消。") if not current_mode else ""
    cards = ""
    simulation_enabled = store.settings(db)["mode"] == "test"
    for p in store.payments(db, identifier):
        kind = "預約費用" if p["kind"] == "initial" else f'追加 {p["guests"]} 人'
        card = f'<div class="payment-head"><h3>{kind} · {money(p["amount"])}</h3>{badge({"awaiting":"待匯款","review":"待核對","late_review":"逾期匯款待核對","confirmed":"已確認","rejected":"未通過","cancelled":"已取消","exception":"異常待處理"}[p["status"]],"amber")}</div>'
        if p["reported_amount"]:
            card += f'<dl class="summary-list"><div><dt>顧客回報金額</dt><dd>{money(p["reported_amount"])}</dd></div><div><dt>末五碼</dt><dd>{e(p["last_five"])}</dd></div><div><dt>匯款時間</dt><dd>{store.taipei_time(p["transferred_at"])}</dd></div></dl><a class="btn outline" href="{base}/proof/{p["id"]}" target="_blank" rel="noopener">查看匯款截圖 ↗</a>'
            if p["status"] in ("review", "late_review"):
                if p["reported_amount"] != p["amount"]:
                    card += alert("顧客回報金額與應收金額不同，請核對實際入帳。", "error")
                card += f'<form method="post" action="{base}/receipt-review/{p["id"]}" class="stack">{csrf(token)}<button class="btn outline">辨識匯款截圖</button></form>'
        if p["status"] == "review" and current_mode:
            approve_label = "確認已收款（預約已結束）" if booking["checked_out"] or booking["ends"] <= now else "確認入帳並增加入場權限"
            card += f"""<div class="divider"></div>{alert("請開啟銀行實際入帳紀錄，核對付款和金額。截圖僅供查核。", "test")}
            <form method="post" action="{base}/approve/{p["id"]}" class="stack">{csrf(token)}
            <div class="form-grid">{field("實際入帳金額","verified_amount",p["amount"],"number",'required min="1"')}{field("銀行交易識別碼（唯一）","bank_ref","","text",'required maxlength="100" placeholder="銀行明細交易序號"')}</div>
            <label class="checkbox"><input type="checkbox" name="checked" value="yes" required>我已核對實際入帳紀錄、收款帳號及金額。此交易尚未用於其他訂單。</label><button class="btn primary">{approve_label}</button></form>
            <form method="post" action="{base}/reject/{p["id"]}" class="stack">{csrf(token)}{field("核對未通過原因","reason","","text",'required maxlength="500"')}<button class="btn outline">拒絕並要求重新回報</button></form>"""
        elif p["status"] == "late_review" and current_mode:
            card += alert("此付款單已逾期。請核對銀行實際入帳，若確認款項已收到，請於下方異常款項處理區登記。", "test")
            card += f'<form method="post" action="{base}/reject/{p["id"]}" class="stack">{csrf(token)}{field("核對未通過原因","reason","","text", "required maxlength=500")}<button class="btn outline">拒絕逾期匯款補登</button></form>'
        elif p["status"] == "confirmed":
            card += f'<p>已確認 {money(p["verified_amount"])} · {e(p["bank_ref"])} · {store.taipei_time(p["verified_at"])}</p>'
        elif p["review_note"]:
            card += alert(p["review_note"], "error")
        if simulation_enabled and store.test_payment_open(booking, p, now):
            card += f'<form method="post" action="{base}/simulate-payment/{p["id"]}" class="stack">{csrf(token)}{alert("僅模擬金流成功回傳，不涉及實際匯款。", "test")}<button class="btn outline">模擬金流成功通知</button></form>'
        cards += f'<section class="payment-card">{card}</section>'
    actual = booking["observed_guests"]
    mismatch = any(count is not None and count != booking["guests"] for count in (actual, booking["reported_guests"]))
    audit_rows = db.execute("SELECT * FROM audit WHERE booking_id=? ORDER BY id DESC", (identifier,)).fetchall()
    records = "".join(f'<li><span>{store.taipei_time(item["at"])}</span><strong>{e(item["event"])}</strong><span>{e(item["note"])}</span></li>' for item in audit_rows)
    attendance_form = ""
    if booking["state"] == "paid" and current_mode and booking["starts"]-900 <= now:
        attendance_form = f'<form method="post" action="{base}/attendance" class="stack">{csrf(token)}{field("人工查核實到人數","count",actual if actual is not None else booking["guests"],"number", "required min=0 max=99")}{textarea("現場查核備註","note",booking["attendance_note"],"maxlength=500")}<button class="btn primary">儲存人工查核</button></form>'
    cancel_form = ""
    if booking["state"] != "cancelled" and current_mode:
        cancel_form = f'<section class="panel"><h3>取消與款項處理</h3><p>確認實際款項與已告知顧客的退款處理後，記錄理由取消。已看過的共用門鎖密碼可能需要在實體設備更換。</p><form method="post" action="{base}/cancel" class="stack">{csrf(token)}{textarea("取消及款項處理備註","reason","","required maxlength=500")}<button class="btn outline">取消預約</button></form></section>'
    return layout(f"""<section class="shell inner-page admin-page"><div class="section-title"><div><h1>訂單 {e(booking["order_no"] or "舊版")}</h1><p>{badge(label,tone)} · {e(booking["mode"])}</p></div><a class="btn outline" href="/admin">返回訂單管理</a></div>
    <div class="booking-layout"><div class="stack"><section class="panel"><h2>付款查核</h2>{mode_hint}{cards or alert("舊版模擬紀錄，未產生正式付款單。")}</section><section class="panel"><h2>付款與入場紀錄</h2><ul class="audit">{records or '<li>尚無紀錄</li>'}</ul></section>{cancel_form}{admin_refunds(db, booking, token)}{admin_exceptions(db, booking, token)}</div>
    <div class="stack"><section class="panel"><h3>預約資訊</h3><dl class="summary-list"><div><dt>聯絡人</dt><dd>{e(booking["customer_name"])}</dd></div><div><dt>手機</dt><dd>{e(booking["phone"])}</dd></div><div><dt>LINE</dt><dd>{e(booking["contact"]) or "—"}</dd></div><div><dt>桌位</dt><dd>第 {booking["desk"]} 桌</dd></div><div><dt>預約</dt><dd>{store.taipei_time(booking["starts"])} 至 {store.taipei_time(booking["ends"])}</dd></div><div><dt>備註</dt><dd>{e(booking["notes"]) or "—"}</dd></div></dl><a class="btn outline" href="/booking/{identifier}">顧客訂單頁 →</a></section>
    <section class="panel"><h3>實到人數查核</h3><div class="attendance-stats"><div><span>已付人數</span><strong>{booking["guests"] if booking["state"]=="paid" and booking["mode"]!="legacy" else 0}</strong></div><div><span>顧客回報</span><strong>{booking["reported_guests"] if booking["reported_guests"] is not None else "—"}</strong></div><div><span>店方查核</span><strong>{actual if actual is not None else "—"}</strong></div></div>
    {alert("人數不一致，請聯絡顧客確認並補收應付費用。", "error") if mismatch else ""}<p class="caption">目前使用人工查核。後續可將監視器計數結果接入此紀錄。</p>{attendance_form}</section></div></div></section>""", "訂單管理", True)


def receipt_review(receipt, lines, comparisons, error=""):
    status_labels = {"match": ("文字相符", "green"), "mismatch": ("文字不符", "amber"),
                     "unknown": ("需人工確認", "neutral")}
    results = "".join(f'<section class="panel"><div class="payment-head"><h3>{e(label)}</h3>{badge(*status_labels[state])}</div><p>{e(detail)}</p></section>'
                      for label, state, detail in comparisons)
    recognized_text = "\n".join(lines)
    text = f'<details class="panel"><summary>查看辨識文字</summary><p class="preline">{e(recognized_text)}</p></details>' if lines else ""
    return layout(f'''<section class="shell inner-page admin-page"><div class="section-title"><div><h1>匯款截圖輔助核對</h1>
      <p>本筆付款 {receipt.guests} 位 · 應收 {money(receipt.expected_amount)}</p></div>
      <a class="btn outline" href="/admin/booking/{e(receipt.booking_id)}">返回訂單核對</a></div>
      {alert("本機文字辨識僅協助比對截圖，實際入帳、交易對象與交易識別碼仍須由店方開啟銀行明細確認。", "test")}
      {alert(error, "error") if error else ""}<div class="info-grid">{results}</div>{text}</section>''', "匯款截圖輔助核對", True)
