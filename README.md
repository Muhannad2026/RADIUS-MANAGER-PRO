# RADIUS MANAGER PRO

Arabic-first MikroTik and FreeRADIUS management platform.

## Deployment target

- Ubuntu Server 24.04 LTS
- FreeRADIUS 3
- MariaDB
- MikroTik RouterOS (PPPoE and HotSpot integration)

## Current implementation

- Original Arabic RTL PRO dashboard is served from the compressed asset in `app/static/dashboard.html.bz2`.
- Dashboard integration script loads management data from the application API.
- Subscriber records support PPPoE and HotSpot service types.
- Speed plans, subscriber management, invoices, payment records, staff roles, and dashboard settings are backed by MariaDB.
- FreeRADIUS SQL tables are used for authentication, authorization, accounting, and NAS registration.
- RouterOS management uses the HTTPS REST API and requires valid TLS trust and a dedicated RouterOS account.
- Live router status and session disconnection require a configured RouterOS REST connection.
- Administrator login is throttled per client IP: five failed attempts within a 15-minute window trigger a 15-minute lockout. Successful login clears that IP's failures. Login throttle records are stored in the local SQLite state database. Administrator sessions expire after eight hours; session cookies are configured Secure by default and SameSite=Lax.\n\nThe dashboard runs as the dedicated unprivileged `rmpapp` account. A root-owned allow-listed helper grants only two privileged actions: starting the fixed system updater and restarting FreeRADIUS. The in-dashboard updater starts the privileged system update task through systemd. Detailed diagnostics are kept in `/var/log/radius-manager-pro-update.log` for server administrators; the dashboard displays only the progress percentage and current stage.

## Deployment branch

The installer creates the restricted `rmpapp` service account, protects the environment file with group-readable permissions, and installs a sudoers rule for the allow-listed helper. The updater applies the same service isolation to existing installations.\n\nThe installer and updater default to:

`feature/pppoe-hotspot-real-integration`

This can be overridden with `RMP_UPDATE_BRANCH`. The updater fetches the selected branch, creates and verifies a MariaDB backup before schema changes, applies migrations 002–007, installs Python requirements, validates FreeRADIUS configuration with `freeradius -XC`, restarts managed services, and checks the local dashboard health endpoint before recording the installed release.

## Install

Run the installer on a clean supported Ubuntu host:

```bash
sudo bash install.sh
```

The installer creates the protected environment file at `/etc/radius-manager-pro.env`. Keep this file private and back it up securely.

## Update from the dashboard

Sign in with an administrator account and use **تحديث النظام** in the general settings. The dashboard displays the update percentage and current stage. Server administrators can inspect detailed diagnostics at:

`/var/log/radius-manager-pro-update.log`

Do not run an update while manually editing tracked application files on the server. The updater intentionally refuses to overwrite local tracked changes.

## Security and production readiness

- Keep the dashboard behind HTTPS and do not expose port 8080 directly to the public internet.
- Restrict RADIUS UDP ports 1812/1813 and CoA UDP 3799 to trusted network addresses.
- Use unique RADIUS shared secrets and a dedicated RouterOS REST account with minimum required permissions.
- RouterOS REST requires HTTPS with a trusted certificate; do not disable certificate verification in production.
- Back up MariaDB and `/var/lib/radius-manager-pro` before updates.
- The GitHub Actions checks cover syntax, compilation, and unit tests. They do not prove a successful deployment on Ubuntu or live interoperability with MariaDB, FreeRADIUS, and RouterOS. Validate those integrations in a lab before production use.
