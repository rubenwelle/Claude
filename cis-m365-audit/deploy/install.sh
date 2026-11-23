#!/usr/bin/env bash
# Eenmalige voorbereiding op de VM (Ubuntu/Amazon Linux met Docker en openssl), vanuit de map deploy/.
# Maakt de geheimen in deploy/secrets/ aan, inclusief het certificaat van de audit-app.
set -euo pipefail
cd "$(dirname "$0")"
umask 077
mkdir -p secrets

[ -f .env ] || { cp .env.example .env; echo "deploy/.env aangemaakt: vul CIS_BASE_URL, CIS_SITE_ADDRESS en CIS_APP_ID in."; }

if [ ! -f secrets/db_password ]; then
  openssl rand -hex 24 > secrets/db_password
  printf 'postgresql+psycopg://cis:%s@db:5432/cis' "$(cat secrets/db_password)" > secrets/database_url
fi
[ -f secrets/sso_client_secret ] || : > secrets/sso_client_secret

if [ ! -f secrets/cis-audit.pfx ]; then
  days="${CERT_DAYS:-730}"
  openssl rand -base64 24 | tr -d '\n' > secrets/cis_cert_password
  openssl req -x509 -newkey rsa:3072 -sha256 -nodes -days "$days" -subj "/CN=CIS Audit" \
    -keyout secrets/cis-audit.key -out secrets/cis-audit.cer 2>/dev/null
  openssl pkcs12 -export -inkey secrets/cis-audit.key -in secrets/cis-audit.cer -out secrets/cis-audit.pfx \
    -passout file:secrets/cis_cert_password
  shred -u secrets/cis-audit.key 2>/dev/null || rm -f secrets/cis-audit.key
  echo "Certificaat aangemaakt ($days dagen geldig). Upload secrets/cis-audit.cer bij de app-registratie."
  openssl x509 -in secrets/cis-audit.cer -noout -fingerprint -sha1 | sed 's/://g'
fi

# De containers draaien als gebruiker 1000; alleen die mag de geheimen lezen.
sudo chown 1000:1000 secrets/* 2>/dev/null || chown 1000:1000 secrets/* 2>/dev/null || true
chmod 400 secrets/*
echo "Klaar. Start met: docker compose up -d --build"
echo "Eerste beheerder: docker compose run --rm web python -m webapp create-user <naam> --admin --name \"Volledige naam\""
