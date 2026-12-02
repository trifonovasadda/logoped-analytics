"""Статистика рассылок из кабинета GetCourse (в API её нет) → raw/mailings.json.

Заходит в GetCourse под сотрудником из ДОСТУП_GETCOURSE.txt, читает список
«Рассылки → Все» (просмотры, клики, отписки…) и дату отправки каждой рассылки.
Даты отправки завершённых рассылок не меняются — они кэшируются в raw/mailing_dates.json.
"""
import html
import http.client
import http.cookiejar
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ACCOUNT = "kurs.mama-logoped.ru"
BASE = f"https://{ACCOUNT}"
SINCE = datetime(2026, 1, 1)
RAW = os.path.join(HERE, "raw")

jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
opener.addheaders = [("User-Agent", "Mozilla/5.0 (Macintosh) club-analytics")]


def get(url, data=None, ajax=False):
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(BASE + url, body)
    if ajax:
        req.add_header("X-Requested-With", "XMLHttpRequest")
        req.add_header("Referer", BASE + "/cms/system/login")
    for attempt in range(5):
        try:
            with opener.open(req, timeout=120) as r:
                return r.read().decode("utf-8", "replace")
        except (OSError, http.client.HTTPException) as e:
            if attempt == 4:
                raise
            print(f"GetCourse не ответил ({e.__class__.__name__}), повтор через 30 с…", flush=True)
            time.sleep(30)


def load_access():
    path = os.path.join(HERE, "ДОСТУП_GETCOURSE.txt")
    fields = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            if ":" in line and not line.lstrip().startswith("#"):
                k, v = line.split(":", 1)
                fields[k.strip().lower()] = v.strip()
    email, password = fields.get("email") or fields.get("логин"), fields.get("пароль")
    if not email or not password:
        sys.exit("Заполните email и пароль в ДОСТУП_GETCOURSE.txt")
    return email, password


def login():
    email, password = load_access()
    page = get("/cms/system/login")
    sign = re.search(r'window\.requestSimpleSign = "(\w+)"', page).group(1)
    req_time = re.search(r"window\.requestTime = (\d+)", page).group(1)
    xdget = re.search(r'xdget-loginUserForm[^>]*data-xdget-id="([\d_]+)"', page, re.S).group(1)
    csrf = re.search(r'window\.csrfToken = "([^"]+)"', page).group(1)
    res = get("/cms/system/login?required=true", {
        "action": "processXdget", "xdgetId": xdget,
        "params[action]": "login", "params[url]": BASE + "/cms/system/login?required=true",
        "params[email]": email, "params[password]": password, "params[null]": "",
        "params[object_type]": "cms_page", "params[object_id]": "-1",
        "requestTime": req_time, "requestSimpleSign": sign, "_csrf": csrf,
    }, ajax=True)
    try:
        ok = json.loads(res).get("success")
    except ValueError:
        ok = False
    if not ok or "Показаны" not in get("/pl/notifications/control/mailings/log"):
        sys.exit("Не удалось войти в GetCourse — проверьте email и пароль в ДОСТУП_GETCOURSE.txt")


# ---------- разбор списка ----------

def text(s):
    s = re.sub(r"<br\s*/?>", "\n", s)
    return html.unescape(re.sub(r"<[^>]+>", " ", s)).replace("\xa0", " ")


MONTHS = ["янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"]


def parse_created(s, now):
    """«Сб 07 Ноя 17:07», «Пн 10 Ноя 2025», «вчера 13:46», «сегодня 09:10»."""
    s = s.strip().lower()
    if s.startswith(("сегодня", "вчера")):
        d = now.date().toordinal() - (1 if s.startswith("вчера") else 0)
        return datetime.fromordinal(d).strftime("%Y-%m-%d")
    m = re.search(r"(\d{1,2}) (\w{3})\w* ?(\d{4})?", s)
    if not m:
        return ""
    day, mon, year = int(m.group(1)), MONTHS.index(m.group(2)[:3]) + 1, m.group(3)
    y = int(year) if year else now.year
    if not year and (mon, day) > (now.month, now.day):
        y -= 1
    return f"{y}-{mon:02d}-{day:02d}"


def stat(s, word):
    m = re.search(r"(\d+)\s+" + word, s)
    return int(m.group(1)) if m else 0


def parse_page(page, now):
    body = page[page.find("<tbody"):page.find("</tbody>")]
    rows = []
    for tr in re.split(r"<tr[ >]", body)[1:]:
        tds = [td.split(">", 1)[-1] for td in re.split(r"<td[ >]", tr)[1:]]
        if len(tds) < 11:
            continue
        name = tds[5]
        title = text((re.search(r"<a[^>]*>(.*?)</a>", name, re.S) or [None, ""])[1]).strip()
        rest = text(name)
        subject = re.search(r"Тема «(.*)»", rest, re.S)
        created = re.search(r'<span class="small">(.*?)</span>', name, re.S)
        created_txt = text(created.group(1)) if created else ""
        counts = re.search(r"(\d+)\s*/\s*(\d+)", text(tds[9]))
        st = " ".join(text(tds[10]).split())
        rows.append({
            "id": int(re.sub(r"\D", "", text(tds[0]))),
            "object": " ".join(text(tds[4]).split()),
            "title": " ".join(title.split()),
            "subject": " ".join(subject.group(1).split()) if subject else "",
            "created": parse_created(created_txt.split(",")[-1], now),
            "transport": " ".join(text(tds[6]).split()),
            "category": " ".join(text(tds[7]).split()),
            "state": " ".join(text(tds[8]).split()),
            "sent": int(counts.group(1)) if counts else 0,
            "total": int(counts.group(2)) if counts else 0,
            "views": stat(st, "просмотр"), "clicks": stat(st, "клик"), "replies": stat(st, "ответ"),
            "undelivered": stat(st, "не доставлен"), "unsub": stat(st, "отпис"),
        })
    return rows


def send_date(mid):
    page = get(f"/notifications/control/mailings/update/id/{mid}")
    m = re.search(r'name="Mailing\[need_send_at\]"[^>]*value="([\d\- :]+)"', page) \
        or re.search(r'value="([\d\- :]+)"[^>]*name="Mailing\[need_send_at\]"', page)
    return m.group(1).strip() if m else ""


def main():
    now = datetime.now()
    login()
    print("Вход в GetCourse выполнен", flush=True)
    rows, page_no = [], 1
    while True:
        part = parse_page(get(f"/pl/notifications/control/mailings/log?page={page_no}"), now)
        if not part:
            break
        rows += part
        # список отсортирован от новых к старым: дальше — только рассылки до 2025 года
        if all(r["created"] and r["created"] < SINCE.strftime("%Y-%m-%d") for r in part):
            break
        page_no += 1
    rows = [r for r in rows if r["created"] >= SINCE.strftime("%Y-%m-%d")]
    print(f"Рассылок с {SINCE:%d.%m.%Y}: {len(rows)} ({page_no} стр.)", flush=True)

    cache_path = os.path.join(RAW, "mailing_dates.json")
    cache = json.load(open(cache_path, encoding="utf-8")) if os.path.exists(cache_path) else {}
    # дата отправки нужна отправленным разовым рассылкам; у завершённых она уже не изменится
    need = [r["id"] for r in rows if r["sent"] and r["state"] != "Ожидание подписчиков"
            and (str(r["id"]) not in cache or r["state"] != "Завершена")]
    print(f"Читаю дату отправки у {len(need)} рассылок…", flush=True)

    def fetch(mid):
        return mid, send_date(mid)

    with ThreadPoolExecutor(8) as pool:
        for i, (mid, dt) in enumerate(pool.map(fetch, need), 1):
            cache[str(mid)] = dt
            if i % 100 == 0:
                print(f"  {i}/{len(need)}", flush=True)
                json.dump(cache, open(cache_path, "w", encoding="utf-8"))
    json.dump(cache, open(cache_path, "w", encoding="utf-8"))
    for r in rows:
        r["send_at"] = cache.get(str(r["id"]), "")

    os.makedirs(RAW, exist_ok=True)
    with open(os.path.join(RAW, "mailings.json"), "w", encoding="utf-8") as f:
        json.dump({"updated": now.strftime("%Y-%m-%d %H:%M"), "items": rows}, f, ensure_ascii=False)
    print(f"Готово: {len(rows)} рассылок → raw/mailings.json")


if __name__ == "__main__":
    main()
