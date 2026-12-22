"""Opt-in player recruitment. Recruitment becomes an order only when a host reserves a table."""

import hashlib
import secrets

import store


GROUP_QUERY = """SELECT g.*, COALESCE((SELECT SUM(m.people) FROM match_members m
    WHERE m.group_id=g.id AND m.active=1),0) AS headcount FROM match_groups g"""


def public_text(values, key, maximum, label, required=True):
    text = values.get(key, "").strip()
    if len(text) > maximum or (required and not text):
        raise ValueError(f"請填寫{label}，最多 {maximum} 字")
    return text


def token_hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def add_member(db, group_id, nickname, people, role, now):
    token = secrets.token_urlsafe(24)
    db.execute("""INSERT INTO match_members(group_id,token_hash,nickname,people,role,joined)
        VALUES (?,?,?,?,?,?)""", (group_id, token_hash(token), nickname, people, role, now))
    return token


def create_group(db, values, now):
    mode = store.settings(db)["mode"]
    kind = values.get("kind")
    if kind not in ("scheduled", "now"):
        raise ValueError("請選擇提前揪團或現在揪人")
    game = public_text(values, "game", 80, "想玩的遊戲")
    nickname = public_text(values, "nickname", 20, "暱稱")
    note = public_text(values, "note", 160, "揪團備註", required=False)
    target = store.number(values.get("target"), 2, max(store.TABLES.values()), "請選擇有效的目標人數")
    people = store.number(values.get("people"), 1, target - 1, "目前人數需少於目標人數")
    if kind == "scheduled":
        starts = store.parse_time(values.get("starts", ""))
        if not now < starts <= now + 90 * 86400:
            raise ValueError("請選擇未來 90 天內的時間")
        expires = starts
    else:
        starts = now
        expires = now + 2 * 3600
    group_id = secrets.token_hex(12)
    db.execute("""INSERT INTO match_groups(id,mode,kind,game,note,target,starts,expires,created)
        VALUES (?,?,?,?,?,?,?,?,?)""", (group_id, mode, kind, game, note, target, starts, expires, now))
    return group_id, add_member(db, group_id, nickname, people, "host", now)


def get_group(db, group_id):
    group = db.execute(GROUP_QUERY + " WHERE g.id=? AND g.mode=?",
                       (group_id, store.settings(db)["mode"])).fetchone()
    if not group:
        raise ValueError("查無此揪團")
    return group


def list_groups(db, now, kind=None):
    mode = store.settings(db)["mode"]
    query = GROUP_QUERY + " WHERE g.mode=? AND g.closed=0 AND g.booking_id IS NULL AND g.expires>?"
    params = [mode, now]
    if kind in ("scheduled", "now"):
        query += " AND g.kind=?"
        params.append(kind)
    return db.execute(query + " ORDER BY g.kind='now' DESC,g.starts,g.created", params).fetchall()


def group_open(db, group, now):
    return (group["mode"] == store.settings(db)["mode"] and not group["closed"]
            and group["booking_id"] is None and group["expires"] > now)


def public_members(db, group_id):
    return db.execute("SELECT nickname,people,role FROM match_members WHERE group_id=? AND active=1 "
                      "ORDER BY role='host' DESC,joined,token_hash", (group_id,)).fetchall()


def member_by_token(db, group_id, token):
    member = db.execute("SELECT token_hash,nickname,people,role,active FROM match_members WHERE group_id=? AND token_hash=?",
                        (group_id, token_hash(token))).fetchone()
    if not member:
        raise ValueError("管理連結無效，請使用所保存的揪團連結")
    return member


def join_group(db, group_id, values, now):
    group = get_group(db, group_id)
    if not group_open(db, group, now):
        raise ValueError("這個揪團已停止招募")
    nickname = public_text(values, "nickname", 20, "暱稱")
    left = group["target"] - group["headcount"]
    if left <= 0:
        raise ValueError("這個揪團已經湊滿")
    people = store.number(values.get("people"), 1, left, f"目前只剩 {left} 位名額")
    return add_member(db, group_id, nickname, people, "guest", now)


def leave_group(db, group_id, token):
    group = get_group(db, group_id)
    member = member_by_token(db, group_id, token)
    if not member["active"] or group["closed"]:
        return
    if group["booking_id"] is not None:
        raise ValueError("團主已建立桌位訂單，請聯繫團主處理離團")
    if member["role"] == "host":
        db.execute("UPDATE match_groups SET closed=1 WHERE id=?", (group_id,))
    else:
        db.execute("UPDATE match_members SET active=0 WHERE group_id=? AND token_hash=?",
                   (group_id, token_hash(token)))


def booking_context(db, group_id, token, now):
    group = get_group(db, group_id)
    member = member_by_token(db, group_id, token)
    if member["role"] != "host" or not member["active"]:
        raise ValueError("請由團主建立預約")
    if not group_open(db, group, now) or group["headcount"] != group["target"]:
        raise ValueError("揪團人數尚未湊齊或已停止招募")
    return {"id": group_id, "token": token, "guests": group["target"],
            "starts": store.taipei_time(group["starts"], "%Y-%m-%dT%H:%M") if group["kind"] == "scheduled" else "",
            "game": group["game"]}


def reserve_group(db, values, now):
    group_id = values.get("match_id", "")
    context = booking_context(db, group_id, values.get("match_token", ""), now)
    group = get_group(db, group_id)
    guests = store.number(values.get("guests"), 1, max(store.TABLES.values()), "請選擇有效的人數")
    starts = store.parse_time(values.get("start", ""))
    if guests != context["guests"]:
        raise ValueError("預約人數須與已湊齊的揪團人數一致")
    if group["kind"] == "scheduled" and starts != group["starts"]:
        raise ValueError("預約時間須與揪團約定的時間一致")
    if group["kind"] == "now" and not now < starts <= group["expires"]:
        raise ValueError("即時揪團請選擇招募有效期間內的預約時間")
    identifier = store.reserve(db, values, now)
    db.execute("UPDATE match_groups SET booking_id=? WHERE id=?", (identifier, group_id))
    return identifier


def allocate_group_tickets(db, group):
    members = db.execute("""SELECT token_hash,people FROM match_members WHERE group_id=? AND active=1
        ORDER BY role='host' DESC,joined,token_hash""", (group["id"],)).fetchall()
    existing = db.execute("""SELECT count(*) FROM match_ticket_allocations a JOIN match_members m
        ON m.token_hash=a.member_token_hash WHERE m.group_id=?""", (group["id"],)).fetchone()[0]
    if existing:
        return existing == group["target"]
    pins = db.execute("SELECT pin FROM admission WHERE booking_id=? ORDER BY rowid LIMIT ?",
                      (group["booking_id"], group["target"])).fetchall()
    if len(pins) != group["target"] or sum(member["people"] for member in members) != group["target"]:
        return False
    offset = 0
    for member in members:
        member_pins = pins[offset:offset + member["people"]]
        db.executemany("INSERT INTO match_ticket_allocations(member_token_hash,pin) VALUES (?,?)",
                       ((member["token_hash"], row["pin"]) for row in member_pins))
        offset += member["people"]
    return True


def member_admission(db, group, member, now):
    if not group["booking_id"] or not member["active"]:
        return None, "揪團尚無可使用的入場資訊。", [], False
    booking = store.get_booking(db, group["booking_id"])
    code, message = store.access_code(db, booking, now)
    if not code:
        return None, message, [], False
    if not allocate_group_tickets(db, group):
        return None, "揪團票券待店方確認，請聯絡客服。", [], False
    tickets = db.execute("""SELECT a.pin,a.used FROM admission a JOIN match_ticket_allocations t ON t.pin=a.pin
        WHERE t.member_token_hash=? AND a.booking_id=? ORDER BY a.rowid""",
        (member["token_hash"], booking["id"])).fetchall()
    if len(tickets) != member["people"]:
        return None, "揪團票券待店方確認，請聯絡客服。", [], False
    return code, message, tickets, now >= booking["starts"]


def check_in_member(db, group_id, token, pin, now):
    group = get_group(db, group_id)
    member = member_by_token(db, group_id, token)
    code, _, tickets, can_check_in = member_admission(db, group, member, now)
    if not code or not can_check_in or not any(ticket["pin"] == pin for ticket in tickets):
        raise ValueError("此報到憑證不屬於你的有效揪團報到名額")
    store.check_in_ticket(db, group["booking_id"], pin, now)
