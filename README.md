# homelab-stacks

Docker-Compose-Stacks für den Homelab-Host, verwaltet über **Komodo v2** per Resource Sync. Host, Komodo und die Sync
selbst richtet [homelab-komodo](https://github.com/pmoscode/homelab-komodo) mit Ansible ein.

```
stacks/<name>/compose.yaml   ein Ordner pro Stack
komodo/<name>.toml           Komodo-Ressourcen (Resource Sync liest den ganzen Ordner)
```

## Regeln

- **Infrastruktur** (Traefik, Postgres, NetBird, Gatus) hat `deploy = true`, die Sync deployt sie.
- **App-Stacks ohne `deploy = true`.** Den ersten Deploy macht der Migrations-Cutover in `homelab-komodo`, danach
  Komodo (UI oder Sync).
- Images mit fester Version, nie `latest`. Bei der Migration dieselbe Version wie im Cluster, Updates danach über
  Renovate (siehe unten).
- Hostnamen und andere Werte je Stack stehen im `environment` der TOML (wird zur `.env` im Stack-Ordner) und werden
  in der Compose-Datei als `${VAR}` genutzt. Secrets als Komodo-Variable `[[NAME]]`, nie im Repo.

## Ingress

| Art                         | Weg                                         | Entrypoint          | TLS                                   |
|-----------------------------|---------------------------------------------|---------------------|---------------------------------------|
| **Öffentlich** `*.pmsys.dev` | Internet → Zoraxy → Traefik `:80`           | `web`               | Zoraxy (Wildcard über desec.io)       |
| **Intern** `*.apps.lan`      | LAN → Traefik `:443` (DNS `*.apps.lan` → Tiny) | `websecure`      | Traefik, Wildcard `*.apps.lan` eigene CA |

Das Zertifikat für `*.apps.lan` stellt Ansible aus (homelab-komodo, Rolle `tls_internal`) und legt es mit der
dynamischen Traefik-Config unter `/srv/traefik` ab. `http://apps.lan` und `http://<app>.apps.lan` leiten auf HTTPS um.

Apps hängen am externen Netzwerk `proxy` und setzen Traefik-Labels. Öffentliche App:

```yaml
services:
  app:
    networks: [proxy]
    labels:
      - traefik.enable=true
      - traefik.http.routers.app.rule=Host(`${APP_HOST}`)
      - traefik.http.routers.app.entrypoints=web
      - traefik.http.services.app.loadbalancer.server.port=8080

networks:
  proxy:
    external: true
```

Interne App: gleich, nur `entrypoints=websecure` (TLS ist dort Standard):

```yaml
      - traefik.http.routers.app.entrypoints=websecure
```

Apps mit Datenbank hängen zusätzlich am externen Netzwerk `db` (vom Stack `postgres` angelegt, intern, ohne
Internetzugang) und verbinden sich mit `postgres:5432`. Datenbank und Rolle legt die Migration an, neue Apps per
`docker exec -it postgres psql -U postgres`.

**SerMon** hängt nicht an `proxy`, sondern mit Traefik an `sermon_edge` (vom Stack `traefik` angelegt, 172.30.78.0/24,
Traefik fest auf `172.30.78.10`): Nur diese Adresse darf SerMon `X-Forwarded-For` setzen, und keine andere App erreicht
den Server direkt. Traefik spricht `h2c` mit ihm (`loadbalancer.server.scheme=h2c`), weil das Enrollment der Agents
gRPC auf dem Web-Listener ist. Der Agent-Port 8443 geht an Traefik vorbei direkt an den Container (mTLS, der Server
braucht die echten Adressen der Agents). Ändert sich `stacks/traefik`, zuerst Traefik deployen, dann `sermon`.

Traefik spricht die Docker-API nur über den Socket-Proxy (Netzwerk `socket_proxy`, intern, nur lesend). Andere
Dienste, die die Docker-API brauchen (z. B. Alloy), hängen sich an dasselbe Netzwerk.

## Stacks

| Stack        | Hostnamen                             | Hinweis                                                     |
|--------------|---------------------------------------|-------------------------------------------------------------|
| `traefik`    | –                                     | Port 80/443, mit Socket-Proxy, Netz `sermon_edge` (feste Adresse), `deploy = true` |
| `traefik-node-2` | –                                 | dieselbe Compose-Datei auf **apps-node-2**, `deploy = true` |
| `postgres`   | –                                     | Postgres 17.5 für alle Apps, Netzwerk `db`, `deploy = true` |
| `netbird`    | –                                     | Routing-Peer (NetBird Cloud) für das LAN, Host-Netzwerk, `deploy = true` |
| `ddns`       | –                                     | DynDNS: öffentliche IPv4 auf `pmsys.dev` (deSEC), `*.pmsys.dev` als CNAME darauf, Secret `DESEC_TOKEN`, `deploy = true` |
| `zoraxy`     | `*.pmsys.dev` (öffentlich)            | auf dem UGreen-NAS (`nas-ugreen`), WAN 80/443, Wildcard per DNS-01 |
| `gatus`      | `http://<nas>:8080` (LAN)             | auf `nas-ugreen`, HTTP- und Zertifikatsprüfung aller Apps, Alarm an ntfy, `deploy = true` |
| `excalidraw` | `draw.pmsys.dev`, `ws-draw.pmsys.dev` | öffentlich, Collab-Server braucht eigene Route, Share-Links und Collab-Räume in `/srv/data/excalidraw/storage` (UID 65532) |
| `portal`     | `apps.lan`                            | intern, Übersicht aller Stacks aus der Komodo-API (Service-User `portal`, nur Read), Secrets `PORTAL_KOMODO_API_*`, siehe unten |
| `trmnl`      | `trmnl.pmsys.dev`                     | öffentlich, SQLite, Secret `TRMNL_APP_KEY`, `APP_URL` gesetzt |
| `outline`    | `wiki.pmsys.dev`                      | öffentlich, auf **apps-node-2**, Wiki (ersetzte Docmost am 2026-12-20), Login nur über authentik, eigene Postgres und Redis, Secrets `OUTLINE_*`, Datenordner vor dem ersten Deploy anlegen (UID 1001) |
| `authentik`  | `auth.pmsys.dev`                      | öffentlich, auf **apps-node-2**, IdP (OIDC, Passwort + MFA), eigene Postgres, Gruppe und Clients als Blueprint (`stacks/authentik/blueprints/`), Secrets `AUTHENTIK_*`, Einrichtung in `stacks/authentik/README.md` |
| `pgadmin`    | `pgadmin.apps.lan`                    | intern, Netzwerk `db`, Login aus der migrierten Config-DB   |
| `navidrome`  | `music.pmsys.dev`                     | öffentlich, Musik vom NAS (`/mnt/music`, nur lesend)        |
| `audiobookshelf` | `books.pmsys.dev`                  | öffentlich, Hörbücher lokal (~90 GB), Version fest 2.35.0  |
| `toniebox-manager` | `tonie.apps.lan`                  | intern, SQLite, distroless, Secrets `TONIEBOX_*`           |
| `sanierungs-tracker` | `sanierung.apps.lan`                | intern, SQLite, privates Image (ghcr.io, Registry-Konto in Komodo), Datenordner vor dem ersten Deploy anlegen (UID 65532) |
| `wp-waechter` | `wp.apps.lan`                         | intern, SQLite, privates Image (ghcr.io), Wärmepumpe über ebusd/MQTT (Mosquitto in Home Assistant), Secrets `WPW_MQTT_PASSWORD` und `WPW_HA_TOKEN`, Datenordner vor dem ersten Deploy anlegen (UID 65532); zwei Dienste aus einem Image: `wp-waechter-collector` (schreibt) und `wp-waechter` (Oberfläche) |
| `jdownloader` | `jd.apps.lan`                        | intern, Daten auf dem NAS (`/mnt/nas/jdownloader`)          |
| `paperless`  | `paperless.apps.lan`                  | intern, Postgres (`db`), eigenes Redis, consume auf dem NAS |
| `opencloud`  | `cloud.apps.lan`                      | intern, PosixFS auf dem NAS (`/mnt/opencloud`), eingebauter IdP |
| `vaultwarden`    | `vault.pmsys.dev`                  | öffentlich, SQLite, Admin-Token/SMTP in `config.json`      |
| `minecraft`  | `mc.apps.lan:25565`, Karte `:8080`    | intern, Fabric 26.2, läuft dauerhaft (lazymc startet ihn, legt ihn nicht schlafen), Komodo-Alarme aus |
| `projekt-linde` | `10.0.1.231`, UDP 24680 und 24681   | intern, auf **apps-node-2**, keine Weboberfläche, privates Image (ghcr.io), Daten in `/srv/data/projekt-linde` (UID 1000), Name und Beschreibung absichtlich neutral |
| `sermon`     | `sermon.apps.lan`, Agents `:8443`     | intern, SerMon-Testbetrieb, eigene TimescaleDB und Loki, Netz `sermon_edge`, Secrets als Dateien (homelab-komodo, Rolle `sermon_server`) |

### Portal (`https://apps.lan/`)

Listet alle Stacks aus Komodo mit Beschreibung (`description` der TOML), Zustand und Link, mit Suche
(Enter öffnet den ersten Treffer). Der Link kommt aus dem `environment` des Stacks:

- `PORTAL_URL=<url>` gewinnt, `PORTAL_URL=none` unterdrückt den Link (z. B. `ddns`).
- Sonst der erste Wert einer Variablen `*_HOST` oder `*_DOMAIN` unter `pmsys.dev` oder `apps.lan` (`https://<wert>`).
- Stacks ohne Link stehen unten unter „Ohne Weboberfläche“. Weitere Links (Komodo selbst) in `PORTAL_EXTRA_LINKS`.

Eine neue App erscheint also ohne weiteren Schritt, sobald die Sync sie angelegt hat (Abruf höchstens alle 60 s).
Das Skript (`stacks/portal/app/portal.py`, nur Standardbibliothek) läuft im offiziellen Python-Image, kein Build.
Eine Änderung daran braucht `DeployStack` von Hand.

Einrichtung (einmalig):

1. Komodo: Service-User `portal` anlegen, Berechtigung Read auf Stacks, API-Key erzeugen.
2. homelab-komodo: `PORTAL_KOMODO_API_KEY` und `PORTAL_KOMODO_API_SECRET` in `vault_komodo_variables`, `task site`.
3. UniFi: DNS-Eintrag `apps.lan` → `10.0.1.230` (der Wildcard `*.apps.lan` deckt die Domain selbst nicht ab).
   Das Zertifikat der Rolle `tls_internal` enthält `apps.lan` schon.
4. Push, `task sync-repo`, dann Stack `portal` deployen.

## Komodo-Ressourcen außer Stacks

| Datei                 | Inhalt                                                                                   |
|-----------------------|------------------------------------------------------------------------------------------|
| `komodo/alerter.toml` | Alerter `ntfy`: alle Alarme als Push über ntfy.sh, Topic aus der Secret-Variable `NTFY_TOPIC` |
| `komodo/servers.toml` | Schwellen für CPU, RAM und Platte je Server. Die Server legt das Onboarding an, die Sync ändert nur die genannten Felder |

Komodo meldet CPU, RAM und Platte erst, wenn der Wert zwei Messungen hintereinander (ca. 10 s) über der Schwelle
liegt, und schließt den Alarm wieder, wenn er darunter fällt. Platten zählen nur, wenn die Periphery sie meldet
(`include_disk_mounts`, setzt homelab-komodo). Nach einem Push meldet die Sync außerdem „Pending“, bis sie läuft.

Gatus (`stacks/gatus/config/config.yaml`) prüft vom NAS aus jede App über ihren normalen Hostnamen und meldet an dasselbe
ntfy-Topic: nach drei Fehlschlägen in Folge (3 min), Entwarnung nach zwei guten. Zertifikate: öffentlich mindestens
14 Tage, `*.apps.lan` mindestens 30 Tage Restlaufzeit. Neue App: Endpoint in `config/config.yaml` ergänzen, Gatus lädt ihn nach dem Deploy von selbst.
Das nächtliche Backup (homelab-komodo, Rolle `backup`) meldet sich als externer Endpoint `backup/apps-node-1`: Alarm
bei einem Fehler oder wenn 25 h keine Meldung kommt.

## Updates (Renovate)

Renovate (Mend-App auf GitHub, Konfiguration in `renovate.json5`) prüft die Image-Tags in `stacks/*/compose.yaml`
einmal pro Woche (montags vor 4 Uhr) und schlägt jedes Update als eigenen Pull Request vor. Nichts wird automatisch
gemergt. Die Übersicht steht im Issue „Dependency Dashboard“.

- **Major-Updates** erst nach Haken im Dependency Dashboard, vorher Release Notes und Migrationshinweise lesen.
- **Postgres** bekommt keine Major-Updates (17 → 18 braucht Dump und Restore), Minor-Updates schon.
- **Toniebox-Manager** ist ausgenommen, das eigene Image hat nur Tags `main-<commit>`.
- **Sanierungs-Tracker** (`ghcr.io/pmoscode/sanierungs-tracker`) ist ausgenommen: Das Image ist privat, Renovate sieht
  die Tags nicht. Nach einem Release (Tag `vX.Y.Z` im Sanierungs-Tracker) den Tag `X.Y.Z` in der Compose-Datei von Hand setzen.
- **WP-Wächter** (`ghcr.io/pmoscode/wp-waechter`) ist aus demselben Grund ausgenommen: Nach einem Release (Tag `vX.Y.Z`
  in WP-Wächter) den Tag `X.Y.Z` in der Compose-Datei von Hand setzen. Betrifft das Release nur Oberfläche oder
  Auswertung, nur den Tag von `wp-waechter` erhöhen; dann läuft der Datensammler beim Deploy ungestört weiter.
- **Projekt Linde** ist ebenfalls ausgenommen: Nach einem Release (Tag `vX.Y.Z` im Spiel-Repo) den Tag `X.Y.Z` in der
  Compose-Datei von Hand setzen und deployen. Server und Spiele brauchen dieselbe Version.
- **SerMon** (`ghcr.io/pmoscode/sermon-server`): Tag und Digest, Versionen nach SemVer (vom Kandidaten `-rc.N` zum
  nächsten Kandidaten oder zum Release). Vor dem Merge die Signatur mit cosign prüfen und vergleichen, ob cosign den
  Digest des PRs nennt (Befehl im PR); `initdb/` und `loki/` mit `deploy/compose/` des Tags vergleichen. Nach dem
  Deploy läuft zuerst `migrate`. TimescaleDB bleibt auf PostgreSQL 17 (Suffix `-pg17`).
- **Minecraft:** Das Image-Update ändert nur den Starter, Spielversion, Fabric und Mods stehen fest im `environment`.

Ein Merge deployt nicht: Die Sync deployt nur bei Änderungen an einer TOML neu, auch für Stacks mit `deploy = true`.
Nach dem Merge den Stack in Komodo deployen (Stack → Deploy) und kurz prüfen, ob Gatus grün bleibt.

**Minecraft nach einem Deploy:** Ändert sich nur der Service `mc`, erstellt Komodo nur diesen neu und startet ihn
selbst, an lazymc vorbei. lazymc stoppt ihn dann hart und bleibt danach bei „Server startet …“ hängen, Spieler
laufen in den Timeout. Deshalb nach jedem Deploy den Service `lazymc` neu starten (Komodo: Stack → Services →
`lazymc` → Restart). Ein Hinweis darauf im Log von `minecraft-lazymc`: „Failed to stop server, no more suitable
stopping method“, danach „Received command to start group“ ohne „Starting container“.
