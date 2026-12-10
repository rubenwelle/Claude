# Microsoft Graph-rechten volgens CIS M365 Foundations Benchmark v7.0.0

Afgeleid uit de **Audit**-paragrafen van de benchmark (Remediation-stappen met `ReadWrite`-scopes zijn
bewust weggelaten). Exchange Online, Security & Compliance, SharePoint (SPO) en Teams gebruiken in de PDF
hun eigen modules en geen Graph-scopes; Fabric (9.x) gebruikt de Fabric-API.

## Eén commando voor handmatig/interactief auditen

```powershell
Connect-MgGraph -Scopes "Directory.Read.All","User.Read.All","Group.Read.All","Application.Read.All","Domain.Read.All","RoleManagement.Read.Directory","Policy.Read.All","Policy.Read.AuthenticationMethod","Policy.Read.DeviceConfiguration","UserAuthenticationMethod.Read.All","AuditLog.Read.All","OrgSettings-AppsAndServices.Read.All","OrgSettings-Forms.Read.All","DeviceManagementConfiguration.Read.All","DeviceManagementServiceConfig.Read.All","OnPremDirectorySynchronization.Read.All","RoleAssignmentSchedule.Read.Directory","RoleManagementPolicy.Read.Directory","AccessReview.Read.All"
```

## Per scope

| Scope | Controls | Bron |
|---|---|---|
| `RoleManagement.Read.Directory` | 1.1.1, 1.1.4 (ook 5.3.1 roleDefinitions) | PDF |
| `User.Read.All` | 1.1.1, 1.1.4, 1.2.2 | PDF |
| `Directory.Read.All` | 1.1.3, 5.2.3.2, 5.2.3.3 (ook groupSettings 5.1.3.4, 5.2.3.8, 5.2.3.9) | PDF |
| `Group.Read.All` | 1.2.1 | PDF |
| `Domain.Read.All` | 1.3.1 | PDF |
| `Policy.Read.All` | 1.3.2, 5.1.2.2, 5.1.2.3, 5.1.3.1, 5.1.4.6, 5.1.5.1, 5.1.5.2, 5.1.6.1-5.1.6.3, 5.2.2.x (Conditional Access), 5.2.3.5, 5.2.3.7; ook 5.1.2.1, 5.1.5.3-5.1.5.6, 5.2.3.1, 5.2.3.10 | PDF |
| `OrgSettings-AppsAndServices.Read.All` | 1.3.4 | PDF |
| `OrgSettings-Forms.Read.All` | 1.3.5 | PDF |
| `Application.Read.All` | 1.3.7 | PDF |
| `DeviceManagementConfiguration.Read.All` | 4.1, 4.2 | PDF |
| `OnPremDirectorySynchronization.Read.All` | 5.1.8.1 | PDF |
| `UserAuthenticationMethod.Read.All` | 5.2.3.4 | PDF |
| `AuditLog.Read.All` | 5.2.3.4 | PDF |
| `Policy.Read.AuthenticationMethod` | 5.2.3.6 | PDF |
| `Policy.Read.DeviceConfiguration` | 5.1.4.1-5.1.4.5 (`policies/deviceRegistrationPolicy`) | Graph-documentatie |
| `DeviceManagementServiceConfig.Read.All` | 4.2 (`deviceEnrollmentConfigurations`) | Graph-documentatie |
| `RoleAssignmentSchedule.Read.Directory` | 5.3.1 (`roleAssignmentScheduleInstances`) | Graph-documentatie |
| `AccessReview.Read.All` | 5.3.2, 5.3.3 | Graph-documentatie |
| `RoleManagementPolicy.Read.Directory` | 5.3.4, 5.3.5 | Graph-documentatie |

"PDF" = de scope staat letterlijk in `Connect-MgGraph -Scopes` of "Permission required" van de control.
"Graph-documentatie" = de control gebruikt alleen een Graph-URL zonder scope; het minst bevoegde
leesrecht komt uit de Microsoft Graph-documentatie van dat endpoint.

## Verschil met de interactieve modus van de tool (`interactive.graphScopes`, 19 scopes)

- Sinds 2026-12-10 zitten `OnPremDirectorySynchronization.Read.All` (5.1.8.1) en
  `RoleAssignmentSchedule.Read.Directory` (5.3.1) in de lijst (was 17).
- **Ontbreekt nog:** `Policy.Read.AuthenticationMethod` (5.2.3.6; inhoudelijk al gedekt door `Policy.Read.All`).
- **Extra:** `RoleEligibilitySchedule.Read.Directory`: niet in de PDF, de tool gebruikt het om bij
  5.3.1 ook PIM-geschikte toewijzingen te tonen.
- 5.1.8.1 via Graph: volgens de Microsoft-documentatie is Global Administrator de enige rol waarmee dit
  endpoint gedelegeerd gelezen kan worden. Met een Global Reader-account wordt 5.1.8.1 bij hybride tenants
  handmatig.

## App-registratie (applicatierechten)

`setup/permissions.json` bevat al deze rechten als applicatierechten (zie het veld `cis` per recht),
plus wat de tool daarnaast gebruikt: `Organization.Read.All` (licenties), `SharePointTenantSettings.Read.All`
en `RoleEligibilitySchedule.Read.Directory`. `User.Read.All`, `Group.Read.All`, `Application.Read.All` en
`Policy.Read.AuthenticationMethod` zijn in app-context al gedekt door `Directory.Read.All` en
`Policy.Read.All`; ze staan erin omdat de benchmark ze noemt en ze alleen-lezen zijn.
