"""Public player recruitment and private participation management pages."""

import matching
import store
from views import alert, badge, e, field, layout, mode_notice, status


def group_status(db, group, now):
    if group["booking_id"]:
        label, tone = status(store.get_booking(db, group["booking_id"]), now)
        return "桌位訂單：" + label, tone
    if group["closed"]:
        return "團主已取消", "neutral"
    if not matching.group_open(db, group, now):
        return "招募已結束", "neutral"
    if group["headcount"] == group["target"]:
        return "已湊齊，待團主預約", "green"
    return f'尚缺 {group["target"] - group["headcount"]} 人', "amber"


def group_time(group):
    if group["kind"] == "now":
        return "現在招募 · 至 " + store.taipei_time(group["expires"])
    return "提前約 · " + store.taipei_time(group["starts"])


def create_form(kind, now):
    immediate = kind == "now"
    maximum = max(store.TABLES.values())
    title = "現在找玩家" if immediate else "提前揪團"
    explanation = "限時兩小時，想玩就開始招募。" if immediate else "約好日期與時間，再一起找齊玩家。"
    starts = "" if immediate else field("預計開桌日期與時間", "starts", "", "datetime-local",
                                      f'required min="{store.taipei_time(now, "%Y-%m-%dT%H:%M")}"')
    return f'''<section class="panel"><h2>{title}</h2><p>{explanation}</p>
      <form method="post" action="/match/create" class="stack">
      <input type="hidden" name="kind" value="{kind}">
      {field("想玩的遊戲", "game", "", "text", 'required maxlength="80" placeholder="例如 麻將、阿瓦隆"')}
      {field("公開暱稱", "nickname", "", "text", 'required maxlength="20" placeholder="例如 晚上想玩的人"')}
      {starts}<div class="form-grid">
      {field("目前已有幾人", "people", 1, "number", f'required min="1" max="{maximum - 1}"')}
      {field("希望湊齊幾人", "target", maximum, "number", f'required min="2" max="{maximum}"')}
      </div>{field("公開揪團備註（選填）", "note", "", "text", 'maxlength="160" placeholder="例如 新手也歡迎、預計玩兩小時"')}
      <p class="caption">暱稱、遊戲及備註會公開顯示，請勿填寫電話、LINE ID 等聯絡資訊。</p>
      <button class="btn primary full">建立揪團</button></form></section>'''


def match_list(db, now, kind=None):
    cfg = store.settings(db)
    groups = matching.list_groups(db, now, kind)
    cards = []
    for group in groups:
        label, tone = group_status(db, group, now)
        cards.append(f'''<section class="panel"><div class="payment-head"><div><h3>{e(group["game"])}</h3>
        <p class="caption">{e(group_time(group))}</p></div>{badge(label, tone)}</div>
        <div class="attendance-stats"><div><span>目前人數</span><strong>{group["headcount"]}</strong></div>
        <div><span>目標人數</span><strong>{group["target"]}</strong></div></div>
        <p>{e(group["note"]) or "一起來玩！"}</p><a class="btn outline full" href="/match/{group["id"]}">查看揪團 →</a></section>''')
    filters = {"all": "全部", "now": "現在找人", "scheduled": "提前揪團"}
    chosen = kind if kind in filters else "all"
    tabs = "".join(f'<a class="{"selected" if key == chosen else ""}" href="/match?kind={key}">{title}</a>'
                   for key, title in filters.items())
    listing = "".join(cards) or alert("目前沒有符合條件的揪團，你可以先開一團。")
    return layout(f'''<section class="shell inner-page"><div class="section-title"><div><h1>一起找玩家</h1>
    <p>一個人或兩個人也可以先找隊友，湊滿再由團主預約。</p></div><a class="btn outline" href="/#booking">直接預約</a></div>
    {mode_notice(cfg["mode"])}<section class="panel"><div class="section-title compact"><h2>正在招募的揪團</h2>
    <div class="tabs" role="group" aria-label="揪團類型">{tabs}</div></div><div id="match-list-live" class="info-grid" aria-live="polite">{listing}</div></section>
    <div class="info-grid">{create_form("now", now)}{create_form("scheduled", now)}</div>
    <p class="caption">揪團期間先不保留桌位、也不收費。湊齊後由團主依實際人數建立預約並完成付款。</p></section>
    <script src="/assets/matching.js" defer></script>''', "找玩家")


def participant_admission(db, group, member, manage_url, now):
    code, message, tickets, can_check_in = matching.member_admission(db, group, member, now)
    result = '<div class="divider"></div><h3>我的入場資訊</h3>'
    if not code:
        return result + alert(message)
    result += f'<div class="access-code"><div class="access-number">{e(code)}</div><p>{e(message)} · 請勿轉傳</p></div>'
    result += '<p class="caption">以下報到憑證只屬於你本次加入的人數。開始時間到達後即可報到。</p>'
    for index, ticket in enumerate(tickets, 1):
        if ticket["used"]:
            action = badge("已報到", "green")
        elif can_check_in:
            action = f'<form method="post" action="{manage_url}/ticket"><input type="hidden" name="pin" value="{e(ticket["pin"])}"><button class="btn mini outline">報到</button></form>'
        else:
            action = badge("待開桌", "neutral")
        result += f'<div class="ticket"><span>第 {index} 位</span><strong>{e(ticket["pin"])}</strong>{action}</div>'
    return result


def group_page(db, group, now, member=None, token=None):
    label, tone = group_status(db, group, now)
    members = matching.public_members(db, group["id"])
    roster = "".join(f'<div class="ticket"><span>{e(row["nickname"])}{"（團主）" if row["role"] == "host" else ""}</span><strong>{row["people"]} 位</strong></div>' for row in members)
    left = group["target"] - group["headcount"]
    public_url = f'/match/{group["id"]}'
    actions = '<section id="match-actions" hidden></section>'
    if member is None and matching.group_open(db, group, now) and left:
        actions = f'''<section id="match-actions" class="panel"><h2>加入這個揪團</h2><form method="post" action="{public_url}/join" class="stack" data-join-form>
          {field("公開暱稱", "nickname", "", "text", 'required maxlength="20"')}
          {field("想加入幾位", "people", 1, "number", f'required min="1" max="{left}"')}
          <button class="btn primary full">加入揪團</button><p class="caption">暱稱會公開顯示，加入後請保存自己的私人管理連結。</p></form></section>'''
    elif member is not None:
        manage_url = f'{public_url}/manage/{e(token)}'
        actions = f'''<section id="match-actions" class="panel"><h2>我的揪團管理</h2><p>{e(member["nickname"])} · {member["people"]} 位 · {"團主" if member["role"] == "host" else "參加者"}</p>
          {alert("請保存此私人管理頁面。邀請其他玩家時，請分享公開揪團頁面。")}
          <a class="btn outline full" href="{public_url}">開啟公開揪團頁</a>'''
        if not member["active"]:
            actions += alert("你已退出這個揪團。")
        if member["active"] and matching.group_open(db, group, now):
            if member["role"] == "host" and left == 0:
                actions += f'<p>已湊齊 {group["target"]} 人。請團主建立正式桌位訂單。</p><a class="btn primary full" href="{manage_url}/reserve#booking">為揪團預約桌位 →</a>'
            actions += f'<form method="post" action="{manage_url}/leave"><button class="btn outline full">{"取消整團" if member["role"] == "host" else "退出揪團"}</button></form>'
        if group["booking_id"] and member["active"]:
            if member["role"] == "host":
                actions += f'<a class="btn primary full" href="/booking/{group["booking_id"]}">管理桌位訂單 →</a>'
            actions += participant_admission(db, group, member, manage_url, now)
        actions += "</section>"
    return layout(f'''<section class="shell inner-page"><div class="section-title"><div><h1>{e(group["game"])}</h1>
      <p>{e(group_time(group))}</p></div><a class="btn outline" href="/match">所有揪團</a></div>
      {mode_notice(group["mode"])}<div class="info-grid"><section id="match-summary" class="panel" aria-live="polite"><div class="payment-head"><h2>揪團資訊</h2>{badge(label, tone)}</div>
      <div class="attendance-stats"><div><span>已加入</span><strong>{group["headcount"]}</strong></div><div><span>目標人數</span><strong>{group["target"]}</strong></div></div>
      <p>{e(group["note"]) or "一起來玩！"}</p><h3>目前玩家</h3>{roster}
      <p class="caption">桌位及費用以團主建立的預約訂單為準。</p></section>{actions}</div></section>
      <script src="/assets/matching.js" defer></script>''', "揪團資訊")
