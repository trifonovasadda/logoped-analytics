#!/bin/bash
# Обновление аналитики рассылок мама-логопеда: кабинет и API GetCourse → расчёт → шифрование → публикация на GitHub Pages.
# Запускается автоматически раз в 2 часа (launchd), можно запустить вручную: ./update.sh
set -euo pipefail
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
LOG=update.log
exec >>"$LOG" 2>&1
echo "=== $(date '+%d.%m.%Y %H:%M') ==="

PW_FILE="ПАРОЛЬ_САЙТА.txt"
if [ ! -s "$PW_FILE" ] || grep -q "ВСТАВЬТЕ" "$PW_FILE"; then
  echo "Нет пароля сайта в $PW_FILE — пропуск"; exit 1
fi

fresh() { [ -f "raw/$1.json" ] && [ -n "$(find "raw/$1.json" -mmin -90)" ]; }
python3 mail_export.py || echo "Рассылки: не удалось обновить статистику"
python3 inactive.py || echo "Рассылки: не удалось посчитать неоткрывающих"
fresh mail_deals || python3 mail_deals.py || echo "Рассылки: не удалось выгрузить заказы"
[ -f raw/mailings.json ] || { echo "Нет статистики рассылок — пропуск"; exit 1; }
export SITE_PASSWORD="$(tr -d '\r\n' < "$PW_FILE")"
python3 build_mail.py
unset SITE_PASSWORD
rm -f site/mail.plain.json

# публикация: ветка gh-pages содержит только страницу и зашифрованные данные, без истории
PUB=$(mktemp -d)
cp site/index.html site/mail.enc.json "$PUB"/
touch "$PUB/.nojekyll"
REMOTE=$(git remote get-url origin)
cd "$PUB"
git init -q -b gh-pages
git add -A
git -c user.name="mail-analytics" -c user.email="noreply@users.noreply.github.com" commit -q -m "Обновление $(date '+%d.%m %H:%M')"
git push -q -f "$REMOTE" gh-pages
cd - >/dev/null
rm -rf "${PUB:?}"
echo "Опубликовано"
