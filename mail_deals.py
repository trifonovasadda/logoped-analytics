"""Заказы kurs.mama-logoped.ru для оплат с рассылок → raw/mail_deals.json.

Аккаунт большой: выгрузка всех заказов сразу не успевает сформироваться в GetCourse,
поэтому заказы выгружаются по кварталам. Прошлые кварталы (закончились больше месяца назад)
берутся из raw/, заново выгружаются только свежие.
"""
import json
import os
import subprocess
import sys
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "raw")
START = date(2026, 1, 1)
ENV = dict(os.environ)


def quarters(today):
    d = START
    while d <= today:
        end = date(d.year + (d.month > 9), (d.month + 2) % 12 + 1, 1) - timedelta(days=1)
        yield d, end, f"mail_deals_{d.year}q{(d.month - 1) // 3 + 1}"
        d = end + timedelta(days=1)


def occurrences(fields):
    seen = {}
    out = []
    for k in fields:
        seen[k] = seen.get(k, 0) + 1
        out.append((k, seen[k]))
    return out


def main():
    today = date.today()
    parts = []
    for start, end, name in quarters(today):
        path = os.path.join(RAW, name + ".json")
        settled = end < today - timedelta(days=31)
        fresh = os.path.exists(path) and (today - date.fromtimestamp(os.path.getmtime(path))).days < 1
        if not os.path.exists(path) or not (settled or fresh):
            print(f"Выгружаю заказы {start:%d.%m.%Y}–{end:%d.%m.%Y}…", flush=True)
            subprocess.run([sys.executable, os.path.join(HERE, "gc_export.py"), "deals_range",
                            start.isoformat(), end.isoformat(), name], env=ENV, cwd=HERE, check=True)
        parts.append(path)

    merged = None
    for path in parts:
        with open(path, encoding="utf-8") as f:
            part = json.load(f)
        if merged is None:
            merged = {"fields": part["fields"], "items": []}
        if part["fields"] == merged["fields"]:  # поля utm_* повторяются, поэтому сопоставляем по позиции
            merged["items"] += part["items"]
        else:
            # utm_* повторяются: сопоставляем по паре (имя, номер повтора)
            pos = {key: i for i, key in enumerate(occurrences(part["fields"]))}
            ix = [pos.get(key) for key in occurrences(merged["fields"])]
            merged["items"] += [[r[i] if i is not None else "" for i in ix] for r in part["items"]]
    with open(os.path.join(RAW, "mail_deals.json"), "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False)
    print(f"Готово: {len(merged['items'])} заказов → raw/mail_deals.json")


if __name__ == "__main__":
    main()
