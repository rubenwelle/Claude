# Eén image voor webapp en worker: Python + PowerShell 7 met de Microsoft 365-modules.
FROM python:3.12-slim-bookworm

# Microsoft.Graph.Applications alleen voor setup/New-CisAuditMultiTenantApp.ps1 (app-registratie maken)
ARG PS_MODULES="Microsoft.Graph.Authentication Microsoft.Graph.Applications ExchangeOnlineManagement MicrosoftTeams PnP.PowerShell"
RUN apt-get update \
 && apt-get install -y --no-install-recommends wget ca-certificates libicu72 fonts-dejavu-core \
    libreoffice-writer-nogui poppler-utils \
 && wget -q https://packages.microsoft.com/config/debian/12/packages-microsoft-prod.deb \
 && dpkg -i packages-microsoft-prod.deb && rm packages-microsoft-prod.deb \
 && apt-get update && apt-get install -y --no-install-recommends powershell \
 && rm -rf /var/lib/apt/lists/*
RUN pwsh -NoLogo -NoProfile -Command "Set-PSRepository PSGallery -InstallationPolicy Trusted; \
    foreach (\$m in '${PS_MODULES}'.Split(' ')) { Install-Module \$m -Scope AllUsers -Force -AcceptLicense }"

WORKDIR /app
COPY pyproject.toml ./
COPY cisaudit ./cisaudit
COPY webapp ./webapp
RUN pip install --no-cache-dir -e ".[web]"
COPY catalog ./catalog
COPY templates ./templates
COPY collector ./collector
COPY setup ./setup
COPY tests/fixtures/sample-run ./tests/fixtures/sample-run

RUN useradd --create-home --uid 1000 cis && mkdir -p /data && chown cis /data
USER cis
ENV CIS_DATA_DIR=/data PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["python", "-m", "webapp", "serve", "--host", "0.0.0.0", "--port", "8000"]
