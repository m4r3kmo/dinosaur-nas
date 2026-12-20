# DinoLab Jellyfin SSO

## Components

- Jellyfin: 12.4
- SSO Authentication plugin: 5.1.1
- Identity provider: Authelia
- Deployment: Helm / Argo CD
- Plugin image: localhost/dinolab-jellyfin-sso:5.1.1

## OpenID Connect

- Issuer: https://auth.dinolab.space
- Client ID: jellyfin
- Provider: authelia
- Scopes: openid, profile, groups, email
- PKCE: S256
- Token endpoint authentication: client_secret_post
- Role claim: groups
- Username claim: preferred_username
- User role: dinolab-media
- Admin role: dinolab-admins
- Enable authorization by plugin: true
- Enable all folders: true
- Enable Live TV: true
- Enable Live TV management: true
- Preserve existing admin permissions: false
- Disable pushed authorization: true
- Scheme override: https
- TLS and issuer validation: enabled

## URLs

Login:
https://jellyfin.dinolab.space/sso/OID/start/authelia

Callback:
https://jellyfin.dinolab.space/sso/OID/redirect/authelia

## Branding restoration

Navigate to Dashboard -> Branding.

- Login disclaimer: login.html
- Custom CSS: login.css (includes the DinoCinema animated pixel dinosaur logo from `services/downloader/frontend/src/dinosaur.svg`, the self-contained DinoCinema Premium Dark theme, and DinoLab retro login styling)

## Browser favicon and PWA icons

Browser tab favicon (`dinosaur.svg`, `favicon.ico`), Apple touch / PWA icons (`touchicon*.png`), `index.html` title (`DINOCINEMA`), and `manifest.json` are mounted declaratively via the `web-branding` `initContainer` and `jellyfin-web-branding` ConfigMap in the `apps/jellyfin` Helm chart (source assets in `apps/jellyfin/branding/icons/`). Jellyfin's `ServerName` in `system.xml` is also set to `DINOCINEMA` so both the React AppBar brand label and dynamic browser tab title display `DINOCINEMA`.

## Samsung TV

Native authentication and Quick Connect remain enabled.

## Secrets and persistence

Client secrets must never be committed to Git.
Provider configuration is persisted on the jellyfin-config PVC.
The PV reclaim policy is Retain.

Local administrator access remains available.

## Known limitations

Jellyfin logout does not guarantee central Authelia logout.
Branding files are versioned but currently applied manually.
