"""Кто давно не открывает письма на почту → raw/inactive.json (только количества, без личных данных).

GetCourse не отдаёт это по API, но считает в кабинете: список пользователей с фильтром
«Отправлялось письмо» (рассылка, дата отправки за N дней, просмотрен да/нет). Берём из него число записей:
получали письма за N дней − открыли хотя бы одно за N дней = получали, но не открыли ни одного.

Считаем только почту: в Telegram и MAX GetCourse засчитывает «открытие» лишь по клику. Отдельного
фильтра «канал» у GetCourse нет, поэтому перечисляем почтовые рассылки периода (raw/mailings.json)
в поле «Рассылка». В одно поле влезает не больше 500 рассылок — делим на части и объединяем через «ИЛИ».
Ссылка на фильтр не должна быть длиннее ~8000 символов, поэтому периоды короткие (30/60/90 дней).
История копится по дням, чтобы видеть, растёт ли «мёртвая» часть базы.
"""
import json
import os
import re
import urllib.error
import urllib.parse
from datetime import datetime, timedelta

import mail_export as gc

PERIODS = (30, 60, 90)
PATH = os.path.join(gc.RAW, "inactive.json")
MESSAGE_RULE = "notifications_messagefieldsrule"
CHUNK = 500       # больше рассылок в одном поле GetCourse не принимает
MAX_URL = 7800    # длиннее GetCourse отвечает ошибкой 414/500


def email_mailings(n):
    """id почтовых рассылок, отправленных за последние n дней (+ автописьма на почту)."""
    with open(os.path.join(gc.RAW, "mailings.json"), encoding="utf-8") as f:
        items = json.load(f)["items"]
    since = (datetime.now() - timedelta(days=n)).strftime("%Y-%m-%d")
    return [m["id"] for m in items if m["transport"] == "Эл. адрес" and m["sent"]
            and (m["state"] == "Ожидание подписчиков" or (m.get("send_at") or m["created"])[:10] >= since)]


def has_message(ids, n, viewed=None):
    fields = [{"field": "mailing_id", "value": {"selected_id": ids}},
              {"field": "sent_at", "value": {"from": None, "to": None, "toNDays": str(n), "fromNDays": "0",
                                             "dateType": "last_n_days", "withTime": False}}]
    if viewed is not None:
        fields.append({"field": "is_viewed", "value": {"checked": viewed}})
    return {"type": "user_hasmessagerule", "inverted": 0,
            "params": {"messageRule": {"type": MESSAGE_RULE, "inverted": 0, "params": {"fieldValues": fields}}},
            "maxSize": ""}


def combine(children, mode="or", inverted=0):
    if len(children) == 1 and mode == "or":
        return {**children[0], "inverted": inverted}
    return {"type": "andrule", "inverted": inverted, "params": {"mode": mode, "children": children}}


def got_mail(ids, n, viewed=None, inverted=0):
    """Получал (viewed=None) / открыл (viewed=1) хотя бы одно письмо из ids за n дней."""
    return combine([has_message(ids[i:i + CHUNK], n, viewed) for i in range(0, len(ids), CHUNK)], inverted=inverted)


def list_url(r):
    return "/pl/user/user/index?" + urllib.parse.urlencode(
        {"uc[segment_id]": "0", "uc[rule_string]": json.dumps(r, separators=(",", ":"))})


def count(r):
    page = gc.text(gc.get(list_url(r)))
    m = re.search(r"Показаны\s+[\d\s–-]+из\s+([\d\s]+?)\s+запис", page)
    if m:
        return int(re.sub(r"\D", "", m.group(1)))
    if "Ничего не найдено" in page:
        return 0
    raise RuntimeError("GetCourse не показал число пользователей")


def main():
    gc.login()
    rows = []
    for n in PERIODS:
        ids = email_mailings(n)
        if not ids:
            continue
        received_rule, opened_rule = got_mail(ids, n), got_mail(ids, n, viewed=1)
        if len(list_url(opened_rule)) > MAX_URL:
            print(f"{n} дней: {len(ids)} почтовых рассылок — слишком много для фильтра GetCourse, пропуск")
            continue
        try:
            received, opened = count(received_rule), count(opened_rule)
        except urllib.error.HTTPError as e:
            print(f"{n} дней: GetCourse не принял фильтр ({e.code}), пропуск")
            continue
        # точный список: получал письма И НЕ открыл ни одного; если ссылка слишком длинная —
        # просто «не открыл ни одного» (туда попадут и те, кому письма не отправлялись)
        exact = combine([received_rule, got_mail(ids, n, viewed=1, inverted=1)], mode="and")
        exact_ok = len(list_url(exact)) <= MAX_URL
        link = exact if exact_ok else got_mail(ids, n, viewed=1, inverted=1)
        rows.append({"days": n, "mailings": len(ids), "received": received, "opened": opened,
                     "inactive": max(0, received - opened), "exact": exact_ok, "url": gc.BASE + list_url(link)})
        print(f"{n} дней ({len(ids)} рассылок): получали {received}, открыли {opened}, "
              f"не открыли ни одного {received - opened}", flush=True)

    data = json.load(open(PATH, encoding="utf-8")) if os.path.exists(PATH) else {}
    if data.get("channel") != "mail":  # раньше считали все каналы — та история несравнима
        data = {"history": [], "channel": "mail"}
    today = datetime.now().strftime("%Y-%m-%d")
    data["history"] = [h for h in data["history"] if h["date"] != today]
    data["history"].append({"date": today, **{str(r["days"]): [r["received"], r["inactive"]] for r in rows}})
    data.update(updated=datetime.now().strftime("%Y-%m-%d %H:%M"), rows=rows)
    with open(PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    print("Готово → raw/inactive.json")


if __name__ == "__main__":
    main()
