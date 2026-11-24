#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
APP=/opt/smart-city-console
DATA=/var/lib/smart-city-console
PORT=8080
SERVER_NAME=_
MEDIA_PUBLISH_CIDR=127.0.0.1/32
MEDIA_NET_SET=0
while (( $# )); do
  case "$1" in
    --http-port) PORT="${2:?Missing port}"; shift 2 ;;
    --server-name) SERVER_NAME="${2:?Missing hostname}"; shift 2 ;;
    --media-publish-cidr) MEDIA_PUBLISH_CIDR="${2:?Missing IPv4 CIDR}"; MEDIA_NET_SET=1; shift 2 ;;
    *) printf '未知参数：%s\n' "$1" >&2; exit 2 ;;
  esac
done
[[ "$EUID" -eq 0 ]] || { echo '请使用 sudo bash scripts/install-debian.sh'; exit 1; }
source /etc/os-release
[[ "${ID:-}" == debian && "${VERSION_ID%%.*}" == 13 ]] || { echo '此安装脚本适用于 Debian 13'; exit 1; }
[[ "$PORT" =~ ^[0-9]{1,5}$ ]] && (( 10#$PORT >= 1 && 10#$PORT <= 65535 )) || { echo '端口无效'; exit 2; }
PORT=$((10#$PORT))
[[ "$PORT" -ne 4173 ]] || { echo '4173 为后端内部端口，请选择其他入口端口'; exit 2; }
[[ "$SERVER_NAME" =~ ^[A-Za-z0-9._-]+$ ]] || { echo '域名或 IP 无效'; exit 2; }
if [[ -d "$APP" ]] && [[ -n "$(find "$APP" -mindepth 1 -maxdepth 1 -print -quit)" ]]; then
  echo '目标目录已有内容，未覆盖。升级步骤见 DEPLOY-DEBIAN13.md。'; exit 1
fi
for config in /etc/systemd/system/smart-city-console.service /etc/nginx/sites-available/smart-city-console /etc/nginx/sites-enabled/smart-city-console /etc/smart-city-console.env; do
  [[ ! -e "$config" && ! -L "$config" ]] || { echo "已有配置，未覆盖：$config"; exit 1; }
done
MEDIA_ARCH=$(dpkg --print-architecture)
MEDIA_FILE="$ROOT/runtime/mediamtx/linux_${MEDIA_ARCH}/mediamtx"
WITH_MEDIA=0
if [[ -f "$MEDIA_FILE" ]]; then
  WITH_MEDIA=1
  if ! [[ "$MEDIA_PUBLISH_CIDR" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}/[0-9]{1,2}$ ]]; then
    echo '推流网段格式应为 IPv4 CIDR，例如 192.168.1.0/24。' >&2; exit 2
  fi
  IFS=. read -r -a MEDIA_OCTETS <<< "${MEDIA_PUBLISH_CIDR%/*}"
  for octet in "${MEDIA_OCTETS[@]}"; do
    (( 10#$octet <= 255 )) || { echo '推流网段 IPv4 地址无效。' >&2; exit 2; }
  done
  (( 10#${MEDIA_PUBLISH_CIDR#*/} <= 32 )) || { echo '推流网段前缀无效。' >&2; exit 2; }
  for config in /etc/smart-city-mediamtx.yml /etc/systemd/system/smart-city-mediamtx.service /etc/systemd/system/smart-city-console.service.d/mediamtx.conf; do
    [[ ! -e "$config" && ! -L "$config" ]] || { echo "已有配置，未覆盖：$config" >&2; exit 1; }
  done
  for media_port in 1935 8554 9997; do
    (( PORT != media_port )) || { echo "${media_port} 为 MediaMTX 预留端口" >&2; exit 2; }
  done
  if command -v ss >/dev/null; then
    for media_port in 1935 8554 9997; do
      [[ -z "$(ss -H -ltn "sport = :$media_port")" ]] || { echo "TCP ${media_port} 已被占用" >&2; exit 1; }
    done
    [[ -z "$(ss -H -lun 'sport = :8890')" ]] || { echo 'UDP 8890 已被占用' >&2; exit 1; }
  fi
elif [[ -d "$ROOT/runtime/mediamtx" ]] || (( MEDIA_NET_SET == 1 )); then
  echo "交付包缺少 ${MEDIA_ARCH} 的 MediaMTX 程序。" >&2; exit 1
fi

export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends python3 python3-venv ffmpeg nginx rsync ca-certificates curl libgl1 libglib2.0-0t64
if ! id smartcity >/dev/null 2>&1; then
  useradd --system --home-dir "$DATA" --no-create-home --shell /usr/sbin/nologin smartcity
fi
install -d -m 0755 "$APP"
rsync -a --exclude=.git --exclude=.venv --exclude=data --exclude=test-data --exclude=qa \
  --exclude=node_modules --exclude=__pycache__ --exclude=.pytest_cache --exclude=.openai \
  "$ROOT/" "$APP/"
install -d -m 0700 -o smartcity -g smartcity "$DATA"
bash "$APP/scripts/setup.sh"
cat > /etc/smart-city-console.env <<'ENV'
URBAN_DATA_DIR=/var/lib/smart-city-console
URBAN_FFMPEG=/usr/bin/ffmpeg
URBAN_HTTPS=0
YOLO_CONFIG_DIR=/var/lib/smart-city-console/yolo
PYTHONDONTWRITEBYTECODE=1
ENV
chmod 0600 /etc/smart-city-console.env
install -m 0644 "$APP/deploy/smart-city-console.service" /etc/systemd/system/smart-city-console.service
sed -e "s/listen 8080;/listen ${PORT};/" -e "s/server_name _;/server_name ${SERVER_NAME};/" \
  "$APP/deploy/nginx.conf" > /etc/nginx/sites-available/smart-city-console
ln -s /etc/nginx/sites-available/smart-city-console /etc/nginx/sites-enabled/smart-city-console
if ! nginx -t; then
  unlink /etc/nginx/sites-enabled/smart-city-console
  echo 'Nginx 配置检查失败，已取消本项目站点启用，原有站点未改动。' >&2
  exit 1
fi
if (( WITH_MEDIA )); then
  chmod 0755 "$APP/runtime/mediamtx/linux_${MEDIA_ARCH}/mediamtx"
  ln -s "linux_${MEDIA_ARCH}/mediamtx" "$APP/runtime/mediamtx/mediamtx"
  media_config=$(mktemp)
  sed "s|__PUBLISH_CIDR__|${MEDIA_PUBLISH_CIDR}|g" "$APP/deploy/mediamtx.yml" > "$media_config"
  install -m 0640 -o root -g smartcity "$media_config" /etc/smart-city-mediamtx.yml
  rm -f -- "$media_config"
  install -m 0644 "$APP/deploy/smart-city-mediamtx.service" /etc/systemd/system/smart-city-mediamtx.service
  install -d -m 0755 /etc/systemd/system/smart-city-console.service.d
  install -m 0644 "$APP/deploy/mediamtx-dependency.conf" /etc/systemd/system/smart-city-console.service.d/mediamtx.conf
fi
systemctl daemon-reload
systemctl enable --now smart-city-console
READY=0
for (( attempt=0; attempt<30; attempt++ )); do
  if curl -fsS http://127.0.0.1:4173/api/health >/dev/null &&
    { (( ! WITH_MEDIA )) || { systemctl is-active --quiet smart-city-mediamtx && curl -fsS http://127.0.0.1:9997/v3/paths/list >/dev/null; }; }; then
    READY=1; break
  fi
  sleep 1
done
(( READY == 1 )) || { echo '服务未就绪，请查看 journalctl -u smart-city-console -u smart-city-mediamtx -n 100'; exit 1; }
systemctl enable --now nginx
systemctl reload nginx
printf '\n%s\n' '安装完成。请先在 SSH 终端创建管理员：'
printf '%s\n' 'sudo -u smartcity /opt/smart-city-console/.venv/bin/python /opt/smart-city-console/scripts/create-admin.py --data-dir /var/lib/smart-city-console'
printf '访问地址：http://服务器IP:%s\n' "$PORT"
if (( WITH_MEDIA )); then
  printf 'MediaMTX 接收网段：%s\n' "$MEDIA_PUBLISH_CIDR"
  printf '%s\n' '手机推流：rtmp://服务器IP:1935/patrol-01'
  printf '%s\n' '平台管理入口：采集设备管理 → MediaMTX 接收'
fi
printf '%s\n' '如有云安全组或防火墙，请放行对应端口。公网登录前请按部署文档配置 HTTPS。'
