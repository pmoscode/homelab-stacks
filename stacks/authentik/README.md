# authentik (und Outline)

Identity Provider für die Apps: Anmeldung mit Passwort, optional mit zweitem Faktor (TOTP, Passkey). Läuft auf
**apps-node-2**, öffentlich unter `https://auth.pmsys.dev` (Zoraxy → Traefik `traefik-node-2` → authentik), damit
der Login auch unterwegs geht und die Apps den Token-Endpunkt mit einem öffentlichen Zertifikat erreichen. Im LAN
löst UniFi `auth.pmsys.dev` auf Zoraxy auf.

| Stack            | Server      | Adresse                  |
|------------------|-------------|--------------------------|
| `traefik-node-2` | apps-node-2 | Port 80/443 (nur LAN)    |
| `authentik`      | apps-node-2 | `https://auth.pmsys.dev` |
| `outline`        | apps-node-2 | `https://wiki.pmsys.dev` |

## Sollzustand

**Als Code** (`blueprints/homelab.yaml`, wendet der Worker beim Start an):

- Gruppe `family` (darf sich anmelden, normale Rechte)
- Gruppe `homelab-admins` (Admin in den Apps, die Rollen aus dem Claim `groups` lesen)
- OIDC-Client **Outline**: Callback `https://wiki.pmsys.dev/auth/oidc.callback`, Issuer
  `https://auth.pmsys.dev/application/o/outline/`, nur Gruppe `family`. Client-ID und Secret kommen aus den
  Komodo-Variablen `OUTLINE_OIDC_CLIENT_ID/SECRET`, dieselben nutzt der Stack `outline`.

**In der Oberfläche** (Benutzer und Passwörter gehören nicht ins Repo):

| Benutzer  | Gruppen                     | Hinweis                                        |
|-----------|-----------------------------|------------------------------------------------|
| `akadmin` | `authentik Admins`          | Notzugang, angelegt beim ersten Start          |
| `peter`   | `family`, `homelab-admins`, `authentik Admins` | eigentlicher Admin                 |
| `caro`    | `family`                    |                                                |
| `josy`    | `family`                    |                                                |

Rollen in den Apps vergibt die App selbst. Apps mit Gruppen-Zuordnung bekommen `homelab-admins` als Admin-Gruppe
(Claim `groups`, Teil des Scopes `profile`), sonst den Admin in der App setzen (Outline: Einstellungen → Mitglieder,
wer sich zuerst anmeldet, ist Admin). Eine weitere App bekommt einen
eigenen Provider, eine Application und eine Bindung an `family` im Blueprint.

## Einrichtung

`homelab-komodo` = Repo mit Ansible (Vault, `task site`), `homelab-stacks` = dieses Repo.

### 1. Secrets

```bash
openssl rand -base64 60 | tr -d '\n'   # AUTHENTIK_SECRET_KEY (nie ändern)
openssl rand -hex 24                   # AUTHENTIK_PG_PASSWORD
openssl rand -base64 24                # AUTHENTIK_BOOTSTRAP_PASSWORD (akadmin, in den Passwortmanager)
openssl rand -hex 32                   # OUTLINE_OIDC_CLIENT_ID
openssl rand -hex 32                   # OUTLINE_OIDC_CLIENT_SECRET
openssl rand -hex 32                   # OUTLINE_SECRET_KEY (nie ändern)
openssl rand -hex 32                   # OUTLINE_UTILS_SECRET
openssl rand -hex 24                   # Passwort der Datenbank-Rolle outline (nur in OUTLINE_DATABASE_URL)
```

`ansible-vault edit inventory/group_vars/all/vault.yml` (homelab-komodo):

```yaml
vault_komodo_variables:
  AUTHENTIK_SECRET_KEY: <wert>
  AUTHENTIK_PG_PASSWORD: <wert>
  AUTHENTIK_BOOTSTRAP_PASSWORD: <wert>
  AUTHENTIK_BOOTSTRAP_EMAIL: <mail des akadmin>
  AUTHENTIK_SMTP_USER: <konto auf mail.pmsys.de>
  AUTHENTIK_SMTP_PASSWORD: <passwort>
  OUTLINE_OIDC_CLIENT_ID: <wert>
  OUTLINE_OIDC_CLIENT_SECRET: <wert>
  OUTLINE_SECRET_KEY: <wert>
  OUTLINE_UTILS_SECRET: <wert>
  OUTLINE_DATABASE_URL: postgres://outline:<passwort>@postgres:5432/outline
```

Danach `task site` (legt die Komodo-Variablen an und richtet das Backup von authentik-postgres auf apps-node-2 ein).

### 2. Traefik auf apps-node-2

`komodo/traefik-node-2.toml` pushen, `task sync-repo`. Die Sync deployt den Stack selbst (`deploy = true`). Prüfen,
dass `/srv/traefik` auf apps-node-2 existiert (Rolle `tls_internal`).

### 3. authentik

1. Datenordner auf apps-node-2:

   ```bash
   sudo install -d -o 1000 -g 1000 -m 0700 /srv/data/authentik \
     /srv/data/authentik/data /srv/data/authentik/certs /srv/data/authentik/templates
   ```

2. `komodo/authentik.toml` und `stacks/authentik/` pushen, `task sync-repo`, Stack `authentik` → Deploy. Der erste
   Start dauert ein paar Minuten (Migrationen). Im Log des Workers: Blueprint „Homelab“ angewendet.
3. Zoraxy: Regel `auth.pmsys.dev` → `http://10.0.1.231:80`, Wildcard-Zertifikat, Zugriffsregel „Default“.
   Der Admin entsteht aus den Bootstrap-Variablen, eine offene Ersteinrichtung gibt es nicht.
4. `https://auth.pmsys.dev/if/admin/` als `akadmin` anmelden.
5. Benutzer `peter`, `caro`, `josy` anlegen (Directory → Users), Gruppen wie oben, je Benutzer „Set password“
   (Startpasswort weitergeben, Änderung unter `https://auth.pmsys.dev/if/user/`).
6. Zweiter Faktor, optional: Flows → `default-authentication-flow` → Stage `default-authentication-mfa-validation`,
   „Not configured action“ auf „Force the user to configure an authenticator“ (dann richtet jeder beim nächsten
   Login TOTP oder einen Passkey ein).
7. Mail testen: `docker exec authentik-worker ak test_email <adresse>`.

### 4. Outline

1. Datenordner auf **apps-node-2** (die Postgres im Stack legt Datenbank und Rolle beim ersten Start selbst an, das
   Passwort kommt aus `OUTLINE_DATABASE_URL`):

   ```bash
   sudo install -d -o 1001 -g 1001 -m 0700 /srv/data/outline /srv/data/outline/data
   ```

2. `komodo/outline.toml` und `stacks/outline/` pushen, `task sync-repo`, Stack `outline` → Deploy (Log: „Running
   migrations…“).
3. Zoraxy: Regel `wiki.pmsys.dev` → `http://10.0.1.231:80`, Wildcard-Zertifikat, Websocket an (Standard),
   Zugriffsregel „Default“.
4. **Zuerst als peter anmelden:** Wer sich zuerst anmeldet, legt den Workspace an und wird dessen Admin.
   Danach caro und josy.
5. Prüfen: `http://wiki.pmsys.dev` leitet auf HTTPS um (Outline läuft mit `FORCE_HTTPS=false`, die Umleitung macht
   Zoraxy; sonst dort einschalten). Anhang hochladen, Seite in zwei Browsern gleichzeitig bearbeiten, von außen
   (Mobilnetz) anmelden.
6. API für die Automatisierung: Einstellungen → API & Apps → API-Key (`ol_api_…`). `POST
   https://wiki.pmsys.dev/api/documents.create` mit `Authorization: Bearer <key>` und `{title, text (Markdown),
   collectionId, publish: true}`, Änderungen per `documents.update` mit `editMode` `replace`/`append`/`prepend`/`patch`.

### 5. Gatus

Erst jetzt `stacks/gatus/config/config.yaml` pushen (Checks „authentik“ und „Outline“, beide öffentlich), dann
`task stacks-deploy STACKS=gatus`.

### 6. Paperless (apps-node-1)

Client `paperless` im Blueprint: **public** mit PKCE, ohne Secret, weil die iOS-App Swift Paperless denselben Client
nutzt (Callback `x-paperless://oidc-callback`). Paperless lädt dafür `allauth.socialaccount.providers.openid_connect`,
Anbieter `authentik`, Callback `https://paperless.apps.lan/accounts/oidc/authentik/login/callback/`.

1. `task stacks-deploy STACKS=authentik` (legt den Client an), dann `task stacks-deploy STACKS=paperless`.
2. Keine Registrierung über authentik (`PAPERLESS_SOCIALACCOUNT_ALLOW_SIGNUPS=false`). Jeder bestehende Benutzer meldet
   sich **einmal lokal** an und verknüpft authentik unter Profil → Verbundene Konten → „authentik“. Danach geht
   „Anmelden mit authentik“ im Browser und in Swift Paperless (Server-URL, dann authentik wählen).
3. Lokaler Login, API-Token und Basic Auth bleiben (Notzugang, Browsererweiterungen, Scanner).

### 7. Audiobookshelf (apps-node-1)

Client `audiobookshelf` im Blueprint (confidential, Secret erzeugt authentik), dazu der Claim `abs_roles`:
`homelab-admins` → `admin`, `family` → `user`. Die OIDC-Einstellungen liegen in Audiobookshelf selbst
(Einstellungen → Authentifizierung), nicht im Stack:

| Feld | Wert |
|---|---|
| Issuer URL | `https://auth.pmsys.dev/application/o/audiobookshelf/` (dann „Auto-populate“) |
| Client ID / Secret | `audiobookshelf` / aus authentik (Applications → Providers → Audiobookshelf) |
| Signing Algorithm | `RS256` |
| Allowed Mobile Redirect URIs | `audiobookshelf://oauth` |
| Match existing users by | `username` (E-Mail geht nicht: authentik meldet `email_verified: false`) |
| Auto Register | aus |
| Group Claim | `abs_roles` |

Lokaler Login bleibt an (AudioBooth kann kein OIDC). Der Benutzer `root` lässt sich per OIDC nicht herabstufen.

### 8. pgAdmin (apps-node-1)

Client `pgadmin` im Blueprint: public mit PKCE, nur Gruppe `homelab-admins`. Konfiguration im Stack
(`PGADMIN_CONFIG_AUTHENTICATION_SOURCES`, `PGADMIN_CONFIG_OAUTH2_CONFIG`), Callback `https://pgadmin.apps.lan/oauth2/authorize`.
Der Login per authentik legt einen **eigenen** pgAdmin-Benutzer an (Benutzername = E-Mail, Rolle „User“), getrennt
vom lokalen Admin. Gespeicherte Server sieht er nur, wenn der lokale Admin sie als „Shared“ markiert, sonst neu anlegen.
Der lokale Login bleibt als Notzugang.

### 9. Vaultwarden (apps-node-1)

Client `vaultwarden` im Blueprint (confidential, nur `family`). Secret `VAULTWARDEN_OIDC_CLIENT_SECRET` im Vault, das
authentik (Blueprint) und Vaultwarden (`SSO_CLIENT_SECRET`) nutzen. Eigene Zuordnung für `email` mit
`email_verified: true`, sonst verknüpft Vaultwarden bestehende Konten nicht. SSO ersetzt nur den Login, das
Master-Passwort entschlüsselt weiter den Tresor. Login mit Master-Passwort bleibt (`SSO_ONLY=false`).
Weicht die E-Mail des Kontos in der App von der in authentik ab: am Benutzer das Attribut
`legacy_email: <adresse>` setzen (Directory → Users → Bearbeiten → Attribute). Nur Vaultwarden und trmnl sehen sie
(Zuordnung „Homelab: email (verified)“), der alte Name `vaultwarden_email` geht weiter.

1. Vault: `VAULTWARDEN_OIDC_CLIENT_SECRET` (`openssl rand -hex 32`), dann `task site TAGS=komodo_sync`.
2. `task stacks-deploy STACKS=authentik`, dann `task stacks-deploy STACKS=vaultwarden`.
3. Bitwarden-Apps: „Single Sign-On verwenden“, Org-Kennung beliebig, danach Master-Passwort.

### 10. OpenCloud (apps-node-1)

Vier public clients mit den festen IDs der OpenCloud-Apps: `web`, `OpenCloudDesktop`, `OpenCloudAndroid`,
`OpenCloudIOS` (Redirects wie in OpenClouds Keycloak-Beispiel). OpenCloud prüft jedes Token gegen **einen**
Issuer, deshalb `issuer_mode: global` (`https://auth.pmsys.dev/`). authentik liefert dafür keine Discovery:
Traefik schreibt `https://auth.pmsys.dev/.well-known/openid-configuration` auf die Discovery der Anwendung
`opencloud` um (Labels in `compose.yaml`). Die Schule (FS-Stundenerfassung) nutzt stattdessen einen Provider
`OpenCloudDesktop` ohne Umleitung, dort gehen iOS/Android nicht.

- OpenCloud: eingebauter IdP aus (`OC_EXCLUDE_RUN_SERVICES=idp`), Benutzer bleiben im IDM, Zuordnung
  `preferred_username` → `username`, keine neuen Konten, Rollen wie in OpenCloud gesetzt. CSP-Ergänzung in
  `stacks/opencloud/config/csp.yaml`. App-Tokens (rclone) gehen weiter.
- Zugriff: `family` und Gruppe `opencloud` (nur OpenCloud: `admin`, `coaching`, `kita`, angelegt 2026-12-20 ohne
  Passwort, Passwort in der Oberfläche setzen).
- Apps (Desktop, iOS, Android) einmal neu anmelden.
- Zurück zum eingebauten Login: die OIDC-Variablen in `stacks/opencloud/compose.yaml` entfernen, neu deployen.

### 11. trmnl (apps-node-1)

Client `trmnl` im Blueprint (confidential, nur `homelab-admins`), Secret `TRMNL_OIDC_CLIENT_SECRET` im Vault (authentik
und trmnl). trmnl verknüpft über die E-Mail (`legacy_email`) und legt sonst ein neues Konto an. Passwort-Login bleibt,
das Display nutzt seinen API-Key.

1. Vault: `TRMNL_OIDC_CLIENT_SECRET` (`openssl rand -hex 32`), `task site TAGS=komodo_sync`.
2. `task stacks-deploy STACKS=authentik`, dann `task stacks-deploy STACKS=trmnl`.

### 12. SerMon (apps-node-1)

Client `sermon` (confidential, nur `homelab-admins`). Secret `SERMON_OIDC_CLIENT_SECRET` in `vault_komodo_variables`:
authentik liest es als Komodo-Variable, SerMon als Datei `/srv/secrets/sermon/oidc_client_secret` (Rolle
`sermon_server`). SerMon erreicht `auth.pmsys.dev` im LAN über Zoraxy, daher `SERMON_OUTBOUND_ALLOWLIST=10.0.1.15`.

1. Vault: `SERMON_OIDC_CLIENT_SECRET` (`openssl rand -hex 32`), dann `task site TAGS=komodo_sync,sermon`.
2. `task stacks-deploy STACKS=authentik`, dann `task stacks-deploy STACKS=sermon`.
3. In SerMon angemeldet unter „Kontosicherheit“ authentik verknüpfen (SerMon ordnet über Issuer und Subject zu,
   nie über die E-Mail). Rollen aus Gruppen optional unter „Organisation“ → „SSO-Gruppen“ (`homelab-admins`).
   2FA: `SERMON_OIDC_MFA=amr` (Standard), authentik setzt `amr` nur mit zweitem Faktor.

### 13. Toniebox-Manager (apps-node-1)

Client `toniebox-manager` (confidential mit PKCE, nur `homelab-admins`), Secret `TONIEBOX_OIDC_CLIENT_SECRET` im Vault
(authentik und Toniebox-Manager), ab Image 0.2.0. Die App verknüpft beim ersten Login über die bestätigte E-Mail
(`legacy_email`, Zuordnung „Homelab: email (verified)“), danach über Issuer und Subject. Sie legt keine Benutzer an,
Rollen bleiben in der App, der Passwort-Login bleibt.

1. Vault: `TONIEBOX_OIDC_CLIENT_SECRET` (`openssl rand -hex 32`), `task site TAGS=komodo_sync`.
2. `task stacks-deploy STACKS=authentik`, dann `task stacks-deploy STACKS=toniebox-manager`.

### 14. Sanierungs-Tracker (apps-node-1)

Client `sanierungs-tracker` (confidential mit PKCE, Gruppe `family`), Secret `SANIERUNG_OIDC_CLIENT_SECRET` im Vault
(authentik und Tracker), ab Image 0.2.0. Der Tracker verknüpft beim ersten Login über `preferred_username` = Login
(peter), danach über Issuer und Subject. Unbekannte Konten (caro, josy) legt er als Benutzer mit Rolle `user` an; sie
sehen keine Projekte, bis der Eigentümer sie unter „Zusammenarbeit“ freigibt. Der Passwort-Login bleibt.

1. Vault: `SANIERUNG_OIDC_CLIENT_SECRET` (`openssl rand -hex 32`), `task site TAGS=komodo_sync`.
2. `task stacks-deploy STACKS=authentik`, dann `task stacks-deploy STACKS=sanierungs-tracker`.

## Betrieb

- Backup: nächtlicher `pg_dumpall` von `authentik-postgres` und `outline-postgres` nach `/srv/backup/postgres` auf
  apps-node-2, dazu `/srv/data/authentik` und `/srv/data/outline` per restic (Repo von apps-node-2). `AUTHENTIK_SECRET_KEY` gehört zum Backup.
- Anmeldungen und Fehlversuche: Events → Logs (Admin-Oberfläche), Benachrichtigungen per Mail über Events →
  Notification Rules.
- Fällt authentik aus, geht keine Anmeldung in Outline mehr (Outline hat keine lokalen Konten).
- Updates über Renovate. Vor einem Update die Release Notes lesen, nur Versionen nacheinander (kein Sprung über
  mehrere Releases), vorher Dump.

## Später

- Weitere Apps an authentik: keine mit eigenem OIDC mehr (Gatus bleibt ohne Login: OIDC würde die Status-API für trmnl sperren). Apps ohne OIDC (JDownloader, WP-Wächter, Navidrome)
  über den eingebetteten Outpost als Forward-Auth. Komodo bleibt außen vor.

## Offene Punkte

- Ob Outline mit `OIDC_ISSUER_URL` allein auskommt (Discovery). Falls nicht: `OIDC_AUTH_URI`, `OIDC_TOKEN_URI`,
  `OIDC_USERINFO_URI` aus `https://auth.pmsys.dev/application/o/outline/.well-known/openid-configuration`.
- Blueprint ist nicht gegen eine laufende Instanz getestet: Status unter Customization → Blueprints prüfen.
