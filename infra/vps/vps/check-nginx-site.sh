#!/usr/bin/env bash
set -euo pipefail
# Usage: infra/vps/vps/check-nginx-site.sh infra/vps/vps/nginx.jebat.online.conf [web-root]
# Runs nginx -t on the site config with stub certs, snippets and rate-limit zones.
D=/tmp/ngx
mkdir -p "$D/logs" "$D/snip" "$D/www"
openssl req -x509 -newkey rsa:2048 -nodes -keyout "$D/key.pem" -out "$D/cert.pem" -days 1 -subj /CN=t >/dev/null 2>&1
echo 'add_header X-Content-Type-Options nosniff always;' > "$D/snip/security-headers.conf"
printf '%s\n' 'add_header Strict-Transport-Security "max-age=1" always;' 'set $jebat_ollama_token "stub";' > "$D/snip/hsts.conf"
touch "$D/htpasswd"
sed -e "s#/etc/nginx/snippets/#$D/snip/#g" \
    -e "s#/etc/letsencrypt/live/jebat.online/fullchain.pem#$D/cert.pem#" \
    -e "s#/etc/letsencrypt/live/jebat.online/privkey.pem#$D/key.pem#" \
    -e "s#/etc/nginx/jebat-webui.htpasswd#$D/htpasswd#g" \
    -e "s#/var/log/nginx/#$D/logs/#g" \
    -e "s#listen 80;#listen 18080;#; s#listen 443 ssl;#listen 18443 ssl;#" \
    -e "s|/var/www/jebat.online|${2:-$PWD}|g" "$1" > "$D/site.conf"
cat > "$D/nginx.conf" <<EOF
pid $D/nginx.pid;
error_log $D/logs/error.log;
events {}
http {
  include /etc/nginx/mime.types;
  default_type application/octet-stream;
  access_log $D/logs/access.log;
  client_body_temp_path $D/tmp; proxy_temp_path $D/tmp; fastcgi_temp_path $D/tmp; uwsgi_temp_path $D/tmp; scgi_temp_path $D/tmp;
  limit_req_zone \$binary_remote_addr zone=jebat_site:10m rate=60r/s;
  limit_req_zone \$binary_remote_addr zone=jebat_api:10m rate=20r/s;
  limit_req_zone \$binary_remote_addr zone=jebat_llm:10m rate=2r/s;
  limit_conn_zone \$binary_remote_addr zone=jebat_conn:10m;
  include $D/site.conf;
}
EOF
mkdir -p "$D/tmp"
nginx -t -p "$D" -c "$D/nginx.conf" 2>&1
