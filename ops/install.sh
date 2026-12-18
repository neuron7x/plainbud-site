#!/usr/bin/env bash
# Оновлює user-юніти ПЛЕЙНБУД (systemd --user, linger має бути увімкнено). Директиви юнітів у ops/systemd/ збігаються з живими.
# Нові юніти — лише plainbud-*: pbt-* належить еталону живої CRM (її local_check), лишено тільки давні pbt-site*.
set -euo pipefail
unset CDPATH
cd -P -- "$(dirname -- "$0")/.."
source_dir=$PWD
checkout="$HOME/plainbud-site"
if ! target_dir=$(cd -P -- "$checkout" 2>/dev/null && pwd -P) || [[ "$source_dir" != "$target_dir" ]]; then
    printf 'User-юніти ПЛЕЙНБУД прив’язані до %s. Запустіть інсталятор із цієї копії.\n' "$checkout" >&2
    exit 1
fi

site=pbt-site.service
services=("$site" pbt-site-health.service plainbud-site-backup.service plainbud-site-autodeploy.service plainbud-geo.service plainbud-outbox-health.service plainbud-site-retention.service plainbud-public-probe.service plainbud-tunnel.service plainbud-site-offsite.service)
timers=(pbt-site-health.timer plainbud-site-backup.timer plainbud-site-autodeploy.timer plainbud-outbox-health.timer plainbud-site-retention.timer plainbud-public-probe.timer plainbud-site-offsite.timer)
dst="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
mkdir -p -- "$dst"
for unit in "${services[@]}" "${timers[@]}"; do
    install -m 0644 -- "ops/systemd/$unit" "$dst/$unit"
done
# Тривога про збій наглядів (OnFailure=plainbud-alert@%n.service) — шаблон, вмикати не треба.
install -m 0644 -- ops/systemd/plainbud-alert@.service "$dst/plainbud-alert@.service"
install -m 0644 -- ops/systemd/plainbud-alert-replay.service "$dst/plainbud-alert-replay.service"
install -d -m 0755 -- "$dst/$site.d"
install -m 0644 -- "ops/systemd/$site.d/log.conf" "$dst/$site.d/log.conf"

systemctl --user daemon-reload
for unit in "${services[@]}"; do
    working_dir=$(systemctl --user show --property=WorkingDirectory --value "$unit")
    if [[ "$working_dir" != /* ]] || ! effective_dir=$(cd -P -- "$working_dir" 2>/dev/null && pwd -P) || [[ "$effective_dir" != "$source_dir" ]]; then
        printf 'Робочий каталог юніта %s не відповідає копії %s.\n' "$unit" "$source_dir" >&2
        exit 1
    fi
done

systemctl --user enable "$site"
systemctl --user restart "$site"
systemctl --user is-active --quiet "$site"
systemctl --user enable --now "${timers[@]}"
# пропущені без сесії тривоги — при вході (graphical-session.target); --now не треба: сесія вже йде
systemctl --user enable plainbud-alert-replay.service
# рушій карти стартує лише з даними (ConditionPathExists у юніті): без них enable нічого не запускає
systemctl --user enable --now plainbud-geo.service
