# Handleiding voor de klant: app-registratie voor de CIS Microsoft 365-audit

Voor de audit lezen wij de beveiligingsinstellingen van uw Microsoft 365-omgeving
automatisch uit. Daarvoor maakt u één app-registratie aan in Microsoft Entra ID.
Deze handleiding beschrijft de stappen. Reken op ongeveer 20 minuten.

**Wie:** een beheerder met de rol *Global Administrator*, of *Application
Administrator* samen met *Privileged Role Administrator* (voor admin consent en de
roltoewijzing).

**Wat u van ons krijgt:** een certificaatbestand (`.cer`). Dat bevat alleen de
publieke sleutel; de privésleutel blijft op de laptop van de auditor en kan daar
niet worden geëxporteerd.

**Wat wij van u terugkrijgen:** de *Directory (tenant) ID*, de *Application
(client) ID* en uw `.onmicrosoft.com`-domein. Dit zijn geen geheimen.

> **Waarom een certificaat en geen client secret?**
> Exchange Online, Security & Compliance, Teams en SharePoint staan app-only
> toegang alleen toe met een certificaat. Een client secret (gedeeld wachtwoord)
> werkt daar niet. Een certificaat is bovendien veiliger: er hoeft geen geheim
> verstuurd te worden.

---

## Stap 1. App-registratie aanmaken

1. Ga naar <https://entra.microsoft.com> en meld u aan als beheerder.
2. Ga naar **Identity > Applications > App registrations** en kies **New registration**.
3. Vul in:
   - **Name:** `CIS Audit <naam auditbureau> (alleen lezen)`
   - **Supported account types:** *Accounts in this organizational directory only*
   - **Redirect URI:** leeg laten
4. Klik op **Register**.
5. Noteer op de pagina **Overview** de **Application (client) ID** en de **Directory (tenant) ID**.

## Stap 2. Certificaat uploaden

1. Open in de app **Certificates & secrets > Certificates > Upload certificate**.
2. Kies het `.cer`-bestand dat u van ons heeft ontvangen. Beschrijving bijvoorbeeld `CIS audit 2026`.
3. Klik op **Add**. Maak **geen** client secret aan.

Het certificaat is standaard 90 dagen geldig. Daarna werkt de toegang niet meer,
ook als u vergeet de app te verwijderen.

## Stap 3. API-rechten toevoegen

Open in de app **API permissions**. Verwijder het standaardrecht `User.Read`
(optioneel; het wordt niet gebruikt). Voeg daarna onderstaande rechten toe, steeds
als **Application permissions** (niet *Delegated*).

**Microsoft Graph** (*Add a permission > Microsoft Graph > Application permissions*):

| Recht | Alleen lezen | Waarvoor |
|---|---|---|
| `Directory.Read.All` | ja | Gebruikers, rollen, groepen, directory-instellingen |
| `Policy.Read.All` | ja | Conditional Access, autorisatie-, verificatie- en app-beheerbeleid |
| `RoleManagement.Read.Directory` | ja | Beheerrollen |
| `Domain.Read.All` | ja | Domeinen en wachtwoordbeleid |
| `Organization.Read.All` | ja | Organisatie en licenties |
| `AuditLog.Read.All` | ja | MFA-registratie van gebruikers |
| `UserAuthenticationMethod.Read.All` | ja | MFA-status per gebruiker |
| `SharePointTenantSettings.Read.All` | ja | SharePoint-tenantinstellingen via Graph |
| `Policy.Read.DeviceConfiguration` | ja | Apparaatregistratiebeleid |
| `RoleManagementPolicy.Read.Directory` | ja | PIM-rolinstellingen |
| `RoleEligibilitySchedule.Read.Directory` | ja | PIM-toewijzingen |
| `RoleAssignmentSchedule.Read.Directory` | ja | Permanente roltoewijzingen |
| `AccessReview.Read.All` | ja | Toegangsbeoordelingen |
| `DeviceManagementConfiguration.Read.All` | ja | Intune-compliance-instellingen |
| `DeviceManagementServiceConfig.Read.All` | ja | Intune-inschrijfbeperkingen |
| `OrgSettings-AppsAndServices.Read.All` | ja | Instellingen voor apps en services in het beheercentrum |
| `OrgSettings-Forms.Read.All` | ja | Instellingen van Microsoft Forms |
| `OnPremDirectorySynchronization.Read.All` | ja | Instellingen van directorysynchronisatie |
| `User.Read.All` | ja | Gebruikers en hun rollen/licenties |
| `Group.Read.All` | ja | Groepen |
| `Application.Read.All` | ja | Service principals en apps |
| `Policy.Read.AuthenticationMethod` | ja | Beleid voor verificatiemethoden |

**Exchange Online** (*Add a permission > APIs my organization uses >* zoek
`Office 365 Exchange Online` *> Application permissions*):

| Recht | Alleen lezen | Waarvoor |
|---|---|---|
| `Exchange.ManageAsApp` | ja (zie stap 5) | Exchange Online en Security & Compliance uitlezen |

**SharePoint** (*Add a permission > SharePoint > Application permissions*):

| Recht | Alleen lezen | Waarvoor |
|---|---|---|
| `Sites.FullControl.All` | **nee** | SharePoint- en OneDrive-tenantinstellingen en sites uitlezen |

> **Over `Sites.FullControl.All`.** Microsoft biedt geen alleen-lezen-recht
> waarmee een app de SharePoint-tenantinstellingen (extern delen, gasttoegang,
> aangepaste scripts) kan uitlezen. Daarom is dit recht nodig. Onze software voert
> in SharePoint uitsluitend leesopdrachten uit, en de toegang werkt alleen met het
> certificaat op de laptop van de auditor. Wilt u dit recht niet geven, sla het dan
> over: de betreffende controls (7.2.2, 7.2.4, 7.2.7 t/m 7.2.11, 7.3.1, 7.3.3,
> 7.3.4) beoordelen we dan samen met u via schermafdrukken.

Geef **geen** Power BI Service-rechten, ook niet als u Fabric meeneemt (zie stap 6).

## Stap 4. Admin consent geven

1. Klik in **API permissions** op **Grant admin consent for <uw organisatie>** en bevestig.
2. Controleer dat bij ieder recht in de kolom *Status* een groen vinkje staat met
   *Granted for <uw organisatie>*.

Zonder admin consent werken de rechten niet. Dit is de meest voorkomende oorzaak
van ontbrekende gegevens.

## Stap 5. Rol Global Reader toekennen

Exchange Online, Teams en Security & Compliance gebruiken de Entra-rol van de app
in plaats van API-rechten. *Global Reader* is een rol met alleen leesrechten.

1. Ga naar **Identity > Roles & admins > Roles & admins** en open **Global Reader**.
2. Kies **Add assignments**, zoek op de naam van de app uit stap 1 en selecteer die.
3. Gebruikt u Privileged Identity Management (PIM): kies als toewijzingstype
   **Active** (niet *Eligible*; een app kan een rol niet zelf activeren) en
   eventueel een einddatum na afloop van de audit.

## Stap 6. Fabric / Power BI (alleen als afgesproken)

Neemt de audit ook de Fabric- en Power BI-instellingen mee (sectie 9), doe dan ook:

1. Maak in Entra een **beveiligingsgroep** aan, bijvoorbeeld `CIS Audit - Fabric`,
   en voeg de app (de *enterprise application* met dezelfde naam) toe als lid.
2. Ga naar het **Fabric admin portal** (<https://app.fabric.microsoft.com/admin-portal>)
   > **Tenant settings** > **Admin API settings**.
3. Zet **Service principals can access read-only admin APIs** aan en beperk dit tot
   de groep uit punt 1.
4. Wijzigingen in Fabric kunnen tot 15 minuten duren voordat ze actief zijn.

Is dit niet afgesproken, sla deze stap dan over.

## Stap 7. Gegevens terugsturen

Stuur ons:

- Directory (tenant) ID
- Application (client) ID
- uw domein dat eindigt op `.onmicrosoft.com`
- of stap 6 (Fabric) is uitgevoerd, en of u `Sites.FullControl.All` heeft overgeslagen

Wij controleren daarna automatisch of alle rechten, de toestemming en de rol goed
staan, en laten het u weten als er iets ontbreekt.

---

## Na de audit: toegang intrekken

Wij adviseren de toegang direct na de audit in te trekken:

1. **Identity > Applications > App registrations** > open de app > **Delete**.
2. Verwijder de app ook definitief uit **Deleted applications**, anders kan hij
   30 dagen lang worden teruggezet.
3. Heeft u stap 6 uitgevoerd: verwijder de beveiligingsgroep `CIS Audit - Fabric`.

Met het verwijderen van de app vervallen ook alle rechten, de admin consent en de
roltoewijzing.

## Toezicht houden (optioneel)

- Alle aanmeldingen van de app ziet u in **Identity > Monitoring & health >
  Sign-in logs > Service principal sign-ins**.
- Met *Microsoft Entra Workload ID Premium* kunt u met Conditional Access voor
  workload identities de app beperken tot het IP-adres van de auditor.

## Alternatief: met een script

Wilt u de stappen 1 t/m 5 liever met PowerShell uitvoeren, dan kan dat samen met
de auditor met `setup/New-CisAuditApp.ps1 -CertificatePath <bestand>.cer`. Dat
script maakt dezelfde app-registratie met dezelfde rechten.
