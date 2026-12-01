#!/usr/bin/env bash
# Maakt het certificaat van de audit-app voor lokaal testen in ./cert/:
#   cis-audit.cer        publieke deel, komt bij de app-registratie
#   cis-audit.pfx        certificaat met privésleutel, gebruikt door de webapp
#   cis_cert_password    wachtwoord van de .pfx
# Bestaat cert/cis-audit.pfx al, dan gebeurt er niets.
set -euo pipefail
cd "$(dirname "$0")/cert"
if [ -f cis-audit.pfx ]; then echo "cert/cis-audit.pfx bestaat al; niets gedaan."; exit 0; fi
umask 077
openssl rand -base64 24 | tr -d '\n' > cis_cert_password
openssl req -x509 -newkey rsa:3072 -sha256 -nodes -days "${CERT_DAYS:-365}" -subj "/CN=CIS Audit (lokaal)" \
  -keyout cis-audit.key -out cis-audit.cer 2>/dev/null
openssl pkcs12 -export -inkey cis-audit.key -in cis-audit.cer -out cis-audit.pfx -passout file:cis_cert_password
rm -f cis-audit.key
# De containers draaien als gebruiker 1000; die moet de bestanden kunnen lezen.
chmod 644 cis-audit.cer
if [ "$(id -u)" != 1000 ]; then sudo chown 1000:1000 cis-audit.pfx cis_cert_password; fi
echo "Klaar: cert/cis-audit.cer, cert/cis-audit.pfx en cert/cis_cert_password"
openssl x509 -in cis-audit.cer -noout -subject -enddate -fingerprint -sha1
