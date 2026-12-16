#!/usr/bin/env bash
# Загартування VPS перед запуском (ідемпотентно, від root): вхід лише за ключем, ufw 22/80/443, fail2ban (sshd),
# unattended-upgrades. Fail-closed: без непорожнього /root/.ssh/authorized_keys НІЧОГО не змінює (інакше — замок).
# Кожен крок має вимірювану перевірку; будь-яка не пройдена → код 1 і назва.
#   harden.sh [--ssh-port 22]
set -euo pipefail
PORT=22
[ "${1:-}" = "--ssh-port" ] && PORT="${2:?порт}"
fail() { echo "harden ВАДА: $*" >&2; exit 1; }
ok() { echo "harden OK: $*"; }

[ "$(id -u)" = 0 ] || fail "потрібен root"
. /etc/os-release
[ "$ID" = ubuntu ] && [ "$VERSION_ID" = 24.04 ] || fail "очікується Ubuntu 24.04, є $PRETTY_NAME"
grep -qE '^(ssh-(ed25519|rsa)|ecdsa-sha2-nistp(256|384|521)|sk-) ' /root/.ssh/authorized_keys 2>/dev/null \
  || { echo "harden ВІДМОВА: у /root/.ssh/authorized_keys немає ключа — вимкнення паролів відрізало б доступ" >&2; exit 2; }
ok "ключ root є, Ubuntu $VERSION_ID"

export DEBIAN_FRONTEND=noninteractive
apt-get -qq update
apt-get -qq install -y openssh-server ufw fail2ban unattended-upgrades >/dev/null

install -d -m 0755 /etc/ssh/sshd_config.d
cat > /etc/ssh/sshd_config.d/10-plainbud-harden.conf <<CONF
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin prohibit-password
PubkeyAuthentication yes
CONF
# Свіжий образ (раннер CI, деякі VPS) може не мати ключів хоста чи /run/sshd — без них sshd -t падає не через наш файл.
install -d -m 0755 /run/sshd
ssh-keygen -A >/dev/null
err=$(sshd -t 2>&1) || fail "sshd -t відхилив конфіг: $err"
[ "$(sshd -T | awk '/^passwordauthentication /{print $2}')" = no ] || fail "PasswordAuthentication не no"
[ "$(sshd -T | awk '/^permitrootlogin /{print $2}')" = without-password ] || fail "PermitRootLogin не prohibit-password"
systemctl reload ssh 2>/dev/null || systemctl reload sshd 2>/dev/null || true
ok "sshd: лише ключ"

ufw default deny incoming >/dev/null
ufw default allow outgoing >/dev/null
for rule in "$PORT/tcp" 80/tcp 443/tcp 443/udp; do ufw allow "$rule" >/dev/null; done
ufw --force enable >/dev/null
st=$(ufw status verbose)
echo "$st" | grep -q 'Status: active' || fail "ufw не активний"
echo "$st" | grep -q 'deny (incoming)' || fail "ufw: вхідні не deny за замовчуванням"
for p in "$PORT/tcp" 80/tcp 443/tcp; do echo "$st" | grep -qE "^$p +ALLOW IN" || fail "ufw: немає дозволу $p"; done
ok "ufw: deny incoming, дозволено $PORT/80/443"

cat > /etc/fail2ban/jail.d/plainbud-sshd.local <<CONF
[sshd]
enabled = true
port = $PORT
backend = systemd
maxretry = 5
bantime = 1h
CONF
systemctl enable --now fail2ban >/dev/null 2>&1
systemctl restart fail2ban
for _ in $(seq 1 20); do fail2ban-client status sshd >/dev/null 2>&1 && break; sleep 0.5; done
fail2ban-client status sshd >/dev/null 2>&1 || fail "fail2ban: в'язниця sshd не працює"
ok "fail2ban: sshd"

cat > /etc/apt/apt.conf.d/20auto-upgrades <<CONF
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
CONF
[ "$(apt-config dump APT::Periodic::Unattended-Upgrade | awk -F'"' '{print $2}')" = 1 ] || fail "unattended-upgrades вимкнено"
systemctl enable --now unattended-upgrades >/dev/null 2>&1 || true
ok "unattended-upgrades увімкнено"
echo "harden PASS"
