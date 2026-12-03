# Multi-tenant audit-app aanmaken vanaf Windows

Eén app-registratie in jullie eigen productietenant, waarmee de audittool alle klanttenants
alleen-lezend uitleest. Script: [`setup/Install-CisAuditApp-Windows.ps1`](../setup/Install-CisAuditApp-Windows.ps1)
(Windows PowerShell 5.1 of PowerShell 7).

## Wat je nodig hebt

- Een account in jullie tenant met **Application Administrator** of **Cloud Application Administrator**.
- Het publieke certificaat van de webapp-VM, `deploy/secrets/cis-audit.cer` (aanbevolen), of laat het
  script een nieuw certificaat maken met `-NewCertificate`.
- Internet naar de PowerShell Gallery; het script installeert zo nodig `Microsoft.Graph.Authentication`
  en `Microsoft.Graph.Applications` voor de huidige gebruiker.

## Uitvoeren

Open PowerShell in de map `cis-m365-audit\setup` (dan gebruikt het script `permissions.json` uit de repo;
los gebruikt het een ingebouwde kopie).

```powershell
Unblock-File .\Install-CisAuditApp-Windows.ps1

# Aanbevolen: certificaat van de VM, privésleutel blijft op de VM
.\Install-CisAuditApp-Windows.ps1 -BaseUrl https://audit.bureau.nl -CertificatePath C:\Temp\cis-audit.cer

# Nog geen VM: certificaat hier maken (24 maanden), .cer en wachtwoord-beveiligde .pfx in Documenten\CisAuditApp
.\Install-CisAuditApp-Windows.ps1 -BaseUrl https://audit.bureau.nl -NewCertificate

# Alleen een toestemmingslink maken voor een klant (meldt niet aan, wijzigt niets)
.\Install-CisAuditApp-Windows.ps1 -AppId <app-id> -CustomerTenantId contoso.onmicrosoft.com -BaseUrl https://audit.bureau.nl
```

Handige opties: `-TenantId` (aanmelden bij een specifieke tenant), `-UseDeviceCode`, `-AppName`,
`-LogoPath logo.png`, `-SkipSharePoint` (geen `Sites.FullControl.All`; dan worden de SharePoint-checks
handmatig), `-CustomerTenantId` (toont meteen de link voor één klant), `-OutputFolder`.

Het script is herhaalbaar: bestaat er al een app met dezelfde naam, dan worden rechten, multi-tenant-instelling
en redirect-URI bijgewerkt. Een ander certificaat wordt dan niet stilzwijgend toegevoegd; gebruik daarvoor
de portal (rotatie zonder onderbreking) of `-ReplaceCertificates`.

## Wat het script doet en niet doet

- Maakt de app met *Accounts in any organizational directory* en een certificaat (geen client secret).
- Zet alleen **applicatierechten** uit `setup/permissions.json`: Graph-leesrechten, `Exchange.ManageAsApp`
  en `Sites.FullControl.All` op SharePoint (geen alleen-lezen-variant beschikbaar; de tool doet alleen Get).
- Registreert `<BaseUrl>/consent/callback` zodat de klant na toestemming terugkomt in de webapp.
- Geeft **geen** admin consent in jullie eigen tenant: daar kan de app dus niets lezen.
- Schrijft naar `Documenten\CisAuditApp\`: `cis-audit-app.json` (app-ID, certificaat, link-sjabloon)
  en `klant-onboarding.txt` (instructie voor de klant: toestemming geven, Global Reader toekennen, na de audit intrekken).

## Daarna

1. Zet `CIS_APP_ID=<app-id>` in `deploy/.env` van de webapp.
2. Met `-NewCertificate`: zet `cis-audit.pfx` op de VM als `deploy/secrets/cis-audit.pfx`, het wachtwoord in
   `deploy/secrets/cis_cert_password`, en verwijder de lokale kopie. Dit certificaat geeft leestoegang tot alle
   klanten die toestemming geven.
3. In Entra > App registrations > *CIS Audit* > Branding & properties: logo, homepage, privacy- en
   voorwaarden-URL, publisher domain op jullie domein, en markeer de app als **verified publisher** (Partner ID).
4. Per klant: stuur de toestemmingslink (of maak hem in de webapp) en `klant-onboarding.txt`.

Welke Graph-rechten per CIS-control nodig zijn, en het bijbehorende `Connect-MgGraph`-commando: [graph-scopes-cis-v7.md](graph-scopes-cis-v7.md).
