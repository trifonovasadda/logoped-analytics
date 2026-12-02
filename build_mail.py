"""Аналитика рассылок kurs.mama-logoped.ru: raw/mailings.json (кабинет GetCourse) + raw/mail_deals.json (оплаты по меткам) → site/mail.enc.json."""
import json
import os
import re
import subprocess
from collections import defaultdict
from datetime import datetime

from build import HERE, classify, encrypt

TRANSPORT = {"Эл. адрес": "mail", "Telegram": "tg", "MAX": "max", "ВКонтакте": "vk", "Vkontakte": "vk"}
MAIL_DOMAIN = "vladimirosipov-online.ru"  # домен, с которого GetCourse отправляет письма
CLUB_RE = re.compile(r"(?!x)x")  # клуба нет


def mailing_channel(src, medium, content):
    """Канал рассылки по меткам заказа; None — заказ пришёл не из рассылки (посты в каналах, реклама, сайты)."""
    src, medium, content = src.lower(), medium.lower(), content.lower()
    if src.startswith(("tgkanal", "maxkanal")) or medium == "social" or src == "social":
        return None
    if re.match(r"(tg|bot)_(ao|vo)$", src) or re.match(r"(tg|bot)_(ao|vo)$", content) or src == "tg" or medium == "tg":
        return "tg"
    if re.match(r"max_(ao|vo)$", src) or re.match(r"max_(ao|vo)$", content) or medium == "max":
        return "max"
    if src.startswith("mail_") or src in ("mail", "email") or "email" in medium or medium == "letter" \
            or src in ("e.mail.ru", "mail.rambler.ru", "mail.yandex.ru", "e.mail.yandex.ru"):
        return "mail"
    return None


def txt_records(name):
    out = subprocess.run(["dig", "+short", "TXT", name], capture_output=True, text=True, timeout=20).stdout
    return [line.strip().strip('"').replace('" "', "") for line in out.splitlines() if line.strip()]


def dns_check(domain):
    """SPF, DKIM (селектор GetCourse) и DMARC домена рассылок."""
    try:
        spf = [r for r in txt_records(domain) if r.lower().startswith("v=spf1")]
        dkim = [r for r in txt_records(f"getcourse._domainkey.{domain}") if "p=" in r]
        dmarc = [r for r in txt_records(f"_dmarc.{domain}") if r.lower().startswith("v=dmarc1")]
    except (OSError, subprocess.SubprocessError):
        return None
    problems, notes = [], []
    if not spf:
        problems.append("нет SPF-записи — почтовики не знают, каким серверам разрешено слать письма от домена")
    elif len(spf) > 1:
        problems.append("несколько SPF-записей — должна быть одна")
    elif "gca.to" not in spf[0] and "getcourse" not in spf[0]:
        problems.append("в SPF нет серверов GetCourse")
    if not dkim:
        problems.append("нет DKIM-подписи GetCourse (getcourse._domainkey)")
    if not dmarc:
        problems.append("нет DMARC-записи")
    elif len(dmarc) > 1:
        problems.append(f"DMARC-записей {len(dmarc)}, а должна быть одна — при нескольких почтовики DMARC не учитывают")
    for r in dmarc:
        if "example.com" in r:
            problems.append("отчёты DMARC уходят на несуществующий адрес example.com")
        if re.search(r"mailto:[^;,]*\.fo=", r):
            problems.append("в DMARC пропущена «;» перед fo=")
    if dmarc and all(re.search(r"p=none", r) for r in dmarc):
        notes.append("политика DMARC p=none — почтовики только наблюдают; после месяца без проблем можно перейти на p=quarantine")
    return {"domain": domain, "spf": spf, "dkim": bool(dkim), "dmarc": dmarc, "problems": problems, "notes": notes}


def revenue(now):
    """Заказы и оплаты, пришедшие по ссылкам из рассылок, — по дню письма (utm_term), каналу и кампании."""
    path = os.path.join(HERE, "raw", "mail_deals.json")
    if not os.path.exists(path):
        return None  # нет выгрузки заказов — раздел работает без денег
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    ix = {k: i for i, k in enumerate(raw["fields"])}

    def val(r, *keys):
        return next((r[ix[k]] for k in keys if k in ix and r[ix[k]]), "")

    rows = defaultdict(lambda: [0, 0, 0.0, 0, 0.0])  # (день, канал, кампания) → заказов, оплат, ₽, оплат клуба, ₽ клуба
    for r in raw["items"]:
        ch = mailing_channel(val(r, "deal_utm_source", "utm_source"), val(r, "deal_utm_medium", "utm_medium"),
                             val(r, "deal_utm_content", "utm_content"))
        if not ch:
            continue
        created = datetime.strptime(r[ix["Дата создания"]], "%Y-%m-%d %H:%M:%S")
        term = re.match(r"(\d{1,2})\.(\d{1,2})\.(\d{4})$", val(r, "deal_utm_term", "utm_term").strip())
        letter_day = f"{term.group(3)}-{int(term.group(2)):02d}-{int(term.group(1)):02d}" if term else ""
        # дата в метке — день письма; если её нет или она позже заказа, берём день заказа
        day = letter_day if letter_day and letter_day <= created.strftime("%Y-%m-%d") else created.strftime("%Y-%m-%d")
        if day < "2026-01-01":
            continue
        paid = r[ix["Оплачен"]] == "Да"
        amount = float(r[ix["Оплачено"]] or 0) if paid else 0.0
        club = classify(r[ix["Состав заказа"]]) is not None
        row = rows[(day, ch, val(r, "deal_utm_campaign", "utm_campaign") or "без кампании")]
        row[0] += 1
        row[1] += paid
        row[2] += amount
        row[3] += paid and club
        row[4] += amount if club else 0
    return sorted([d, ch, camp, v[0], v[1], round(v[2], 2), v[3], round(v[4], 2)] for (d, ch, camp), v in rows.items())


def inactive():
    """Сколько людей давно не открывают письма — из inactive.py (кабинет GetCourse)."""
    path = os.path.join(HERE, "raw", "inactive.json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def compute(now):
    with open(os.path.join(HERE, "raw", "mailings.json"), encoding="utf-8") as f:
        src = json.load(f)
    sends, autos = [], []
    for m in src["items"]:
        if not m["sent"]:
            continue
        row = [m["id"], "", TRANSPORT.get(m["transport"], "other"), m["title"], m["subject"],
               m["sent"], m["total"], m["views"], m["clicks"], m["replies"], m["undelivered"], m["unsub"],
               int(bool(CLUB_RE.search(m["title"] + " " + m["subject"])))]
        if m["state"] == "Ожидание подписчиков":
            row[1] = m["created"]
            autos.append(row)
        else:
            row[1] = (m.get("send_at") or m["created"])[:16]
            if row[1][:10] <= now.strftime("%Y-%m-%d"):
                sends.append(row)
    sends.sort(key=lambda r: r[1], reverse=True)
    autos.sort(key=lambda r: -r[5])

    return {
        "updated": now.strftime("%d.%m, %H:%M"),
        "today": now.strftime("%Y-%m-%d"),
        "fields": ["id", "date", "ch", "title", "subject", "sent", "total", "views", "clicks", "replies",
                   "undelivered", "unsub", "club"],
        "sends": sends,
        "autos": autos,
        "revenue": revenue(now),
        "dns": dns_check(MAIL_DOMAIN),
        "inactive": inactive(),  # день, канал, кампания, заказов, оплат, ₽, оплат клуба, ₽ клуба
    }


if __name__ == "__main__":
    from zoneinfo import ZoneInfo

    now = datetime.now(ZoneInfo("Europe/Moscow")).replace(tzinfo=None)
    data = compute(now)
    site = os.path.join(HERE, "site")
    password = os.environ.get("SITE_PASSWORD")
    if password:
        with open(os.path.join(site, "mail.enc.json"), "w", encoding="utf-8") as f:
            json.dump(encrypt(data, password), f)
        print("Зашифрованные данные рассылок записаны в site/mail.enc.json")
    else:
        with open(os.path.join(site, "mail.plain.json"), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        print("SITE_PASSWORD не задан — записан незашифрованный site/mail.plain.json (не публиковать)")
    print("ok", len(data["sends"]), "рассылок,", len(data["autos"]), "автописем,", len(data["revenue"] or []), "строк оплат")
