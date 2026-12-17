#!/usr/bin/env bash
# Запуск у прод однією командою з машини власника (docs/LAUNCH_MORNING.md). Вхід: домен, IPv4 VPS, root по SSH-ключу,
# файл секретів (KEY=VALUE: LEAD_WEBHOOK_SECRET; необов'язково TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID).
# Вихід: https://<домен> з TLS, автодеплой зеленого main, health/smoke зелені, відкат перевірено, cutover_check → GO.
#   launch.sh --domain plainbud.com.ua --ip 203.0.113.7 --secrets ~/.config/plainbud-site/launch.env [--ipv6 …] [--no-www]
#             [--tailscale-key ~/.config/plainbud-site/tskey (600)] [--webhook https://<crm-tailnet-ім'я>/api/v1/site/leads]
# Секрети: LEAD_WEBHOOK_SECRET; за бажанням TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, LOGISTICS_SECRET (канал CRM → logistics/v1).
# Кожен крок — вимірювана перевірка; провал → код 1 з назвою кроку; повторний запуск безпечний (ідемпотентно).
set -euo pipefail
REPO_URL=https://github.com/neuron7x/plainbud-site.git
WEBHOOK=https://pbt.taile5d24a.ts.net/api/v1/site/leads
DOMAIN= IP= IPV6= SECRETS= WWW=1 TSKEY=
while [ $# -gt 0 ]; do case "$1" in
  --domain) DOMAIN=$2; shift 2;; --ip) IP=$2; shift 2;; --ipv6) IPV6=$2; shift 2;;
  --secrets) SECRETS=$2; shift 2;; --no-www) WWW=0; shift;; --webhook) WEBHOOK=$2; shift 2;;
  --tailscale-key) TSKEY=$2; shift 2;; *) echo "невідомий аргумент: $1" >&2; exit 2;; esac; done
[ -z "$TSKEY" ] || { [ -f "$TSKEY" ] && [ "$(stat -c %a "$TSKEY")" = 600 ]; } || { echo "tailscale: ключ $TSKEY — файл з правами 600" >&2; exit 2; }
[ -n "$DOMAIN" ] && [ -n "$IP" ] && [ -n "$SECRETS" ] || { sed -n '2,6p' "$0" >&2; exit 2; }
[ -f "$SECRETS" ] && [ "$(stat -c %a "$SECRETS")" = 600 ] || { echo "секрети: файл $SECRETS має існувати з правами 600" >&2; exit 2; }
grep -q '^LEAD_WEBHOOK_SECRET=.\+' "$SECRETS" || { echo "секрети: немає LEAD_WEBHOOK_SECRET" >&2; exit 2; }
HERE=$(cd "$(dirname "$0")/../.." && pwd)
SSH=(ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=15 "root@$IP")
t0=$(date +%s)
step() { printf '\n== %s (%+ds)\n' "$1" $(( $(date +%s) - t0 )); }
fail() { echo "ЗАПУСК ВАДА [$1]: $2" >&2; exit 1; }

step "1. DNS: A $DOMAIN → $IP${WWW:+, www → апекс}"
for name in "$DOMAIN" $( [ "$WWW" = 1 ] && echo "www.$DOMAIN" ); do
  for i in $(seq 1 60); do
    got=$(getent ahostsv4 "$name" | awk '{print $1}' | sort -u | tr '\n' ' ')
    [ "$got" = "$IP " ] && break
    [ "$i" = 60 ] && fail DNS "$name → '${got:-нічого}', очікувано $IP (чекали 30 хв; TTL/реєстратор)"
    sleep 30
  done
  echo "OK $name → $IP"
done

step "2. VPS: Ubuntu 24.04, ≥ 1,9 ГБ RAM, ≥ 10 ГБ вільного диска, root по ключу"
"${SSH[@]}" 'set -e; . /etc/os-release; test "$ID $VERSION_ID" = "ubuntu 24.04"; m=$(awk "/MemTotal/{print int(\$2/1024)}" /proc/meminfo); test "$m" -ge 1900; d=$(df -BG --output=avail / | tail -1 | tr -dc 0-9); test "$d" -ge 10; echo "OK $PRETTY_NAME, RAM ${m} МБ, диск ${d} ГБ"' \
  || fail VPS "не Ubuntu 24.04 / мало RAM чи диска / немає доступу root по ключу"

step "3. Код на VPS і загартування (ключ, ufw 22/80/443, fail2ban, unattended-upgrades)"
SHA=$(git ls-remote "$REPO_URL" refs/heads/main | cut -f1)
[ ${#SHA} = 40 ] || fail код "не вдалося взяти SHA main"
"${SSH[@]}" "set -e; export DEBIAN_FRONTEND=noninteractive; apt-get -qq update; apt-get -qq install -y git python3 >/dev/null;
  [ -d /root/plainbud-site/.git ] || git clone -q $REPO_URL /root/plainbud-site; cd /root/plainbud-site; git fetch -q origin; git checkout -q --detach $SHA;
  bash ops/deploy/harden.sh" || fail загартування "див. рядок «harden ВАДА» вище"

if [ -n "$TSKEY" ]; then
  step "3а. Приватна мережа: VPS у tailnet (ключ — лише файлом, знищується); вебхук і logistics/v1 — через tailnet"
  scp -q -o BatchMode=yes "$TSKEY" "root@$IP:/root/.tskey"
  "${SSH[@]}" "set -e; chmod 600 /root/.tskey; . /etc/os-release
    curl -fsSL https://pkgs.tailscale.com/stable/ubuntu/\$VERSION_CODENAME.noarmor.gpg -o /usr/share/keyrings/tailscale-archive-keyring.gpg
    curl -fsSL https://pkgs.tailscale.com/stable/ubuntu/\$VERSION_CODENAME.tailscale-keyring.list -o /etc/apt/sources.list.d/tailscale.list
    apt-get -qq update && DEBIAN_FRONTEND=noninteractive apt-get -qq install -y tailscale >/dev/null
    tailscale up --auth-key=file:/root/.tskey --hostname=plainbud-vps; shred -u /root/.tskey
    tailscale status --peers=false | head -1" || fail tailnet "tailscale up"
  code=$("${SSH[@]}" "curl -s -o /dev/null -w '%{http_code}' --max-time 15 '$WEBHOOK'" || true)
  [ -n "$code" ] && [ "$code" != 000 ] || fail tailnet "вебхук CRM $WEBHOOK з VPS недосяжний (HTTP $code)"
  echo "OK вебхук CRM з VPS відповідає (HTTP $code; без підпису — очікувано 4xx)"
fi

step "4. Факти розгортання і секрети (лише файли 0600 на VPS; у журнал не друкуються)"
"${SSH[@]}" "set -e; install -d -m 0700 /etc/pbt-site; umask 077;
  printf 'PBT_DOMAIN=%s\nPBT_AUTHORIZED_SHA=%s\nPBT_AUTODEPLOY=green-main\nPBT_WWW_REDIRECT=%s\n' '$DOMAIN' '$SHA' '$WWW' > /etc/pbt-site/deploy.env;
  cd /root/plainbud-site && python3 ops/deploy/deploy.py check" || fail факти "deploy.py check"
scp -q -o BatchMode=yes "$SECRETS" "root@$IP:/etc/pbt-site/launch.secrets"
"${SSH[@]}" "set -e; chmod 600 /etc/pbt-site/launch.secrets; cd /root/plainbud-site;
  python3 ops/deploy/deploy.py bootstrap >/dev/null; test -f /etc/pbt-site/env || install -m 0600 config/env.template /etc/pbt-site/env;
  python3 - <<'PY'
import re
env = '/etc/pbt-site/env'; text = open(env).read()
want = {'LEAD_WEBHOOK_URL': '$WEBHOOK'}
for line in open('/etc/pbt-site/launch.secrets'):
    k, _, v = line.strip().partition('=')
    if k in ('LEAD_WEBHOOK_SECRET', 'TELEGRAM_BOT_TOKEN', 'TELEGRAM_CHAT_ID', 'LOGISTICS_SECRET') and v:
        want[k] = v
for k, v in want.items():
    # lambda: значення секрету — буквальний текст, не шаблон заміни re (\1, \n у секреті ламали .env; аудит ASVS 17.12, Д6)
    text = re.sub(rf'^{k}=.*$', lambda _m, k=k, v=v: f'{k}={v}', text, flags=re.M) if re.search(rf'^{k}=', text, re.M) else text + f'\n{k}={v}\n'
open(env, 'w').write(text)
print('env: ' + ', '.join(sorted(want)))
PY
  shred -u /etc/pbt-site/launch.secrets" || fail секрети "запис /etc/pbt-site/env"

step "5. Розгортання (health + smoke; автовідкат при збої)"
"${SSH[@]}" "cd /root/plainbud-site && python3 ops/deploy/deploy.py install --sha $SHA" || fail розгортання "deploy.py install"

step "6. Відкат перевірено: попередній зелений SHA → назад на $SHA"
PREV=$(git -C "$HERE" rev-list --first-parent -n 1 "$SHA~1" 2>/dev/null || true)
if [ -n "$PREV" ]; then
  "${SSH[@]}" "set -e; cd /root/plainbud-site; git fetch -q origin; sed -i 's/^PBT_AUTHORIZED_SHA=.*/PBT_AUTHORIZED_SHA=$PREV/' /etc/pbt-site/deploy.env;
    python3 ops/deploy/deploy.py install --sha $PREV; sed -i 's/^PBT_AUTHORIZED_SHA=.*/PBT_AUTHORIZED_SHA=$SHA/' /etc/pbt-site/deploy.env;
    python3 ops/deploy/deploy.py install --sha $SHA; python3 ops/deploy/deploy.py rollback --to $PREV;
    python3 ops/deploy/deploy.py install --sha $SHA; python3 ops/deploy/deploy.py status" || fail відкат "install/rollback/install"
else echo "ПРОПУЩЕНО: немає попереднього SHA локально (git fetch у $HERE)"; fi

step "7. Карта: геодані з релізу geo-* (≈ 2,2 ГБ)"
"${SSH[@]}" "cd /opt/pbt-site/current && python3 ops/geo/install.py --system" || fail карта "ops/geo/install.py --system"

step "8. Зовні: cutover_check → GO"
args=(--domain "$DOMAIN" --ip "$IP" --skip canonical); [ -n "$IPV6" ] && args+=(--ip "$IPV6"); [ "$WWW" = 1 ] && args+=(--www)
echo "canonical пропущено до PR з url у config/business.json (docs/LAUNCH_MORNING.md, «Після GO» п.1); після нього — повний cutover_check"
for i in $(seq 1 20); do python3 "$HERE/ops/deploy/cutover_check.py" "${args[@]}" && break; [ "$i" = 20 ] && fail cutover "NO-GO після 10 хв (сертифікат/DNS)"; sleep 30; done

step "ГОТОВО: https://$DOMAIN — $(( ($(date +%s) - t0) / 60 )) хв"
echo "Далі: url у config/business.json (tools/contacts_build.py --write) окремим PR; UPTIME_URL у секретах; контрольна заявка — за погодженням із CRM."
