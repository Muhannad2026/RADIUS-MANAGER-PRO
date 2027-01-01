# RADIUS MANAGER PRO

Arabic-first MikroTik and FreeRADIUS management platform.

## Deployment target

- Ubuntu Server 24.04 LTS
- FreeRADIUS 3
- MariaDB
- MikroTik RouterOS (HotSpot and PPPoE)

## Current features

- Arabic RTL administration dashboard
- Subscriber and plan management
- MikroTik NAS client registration, listing, and removal through the FreeRADIUS SQL `nas` table
- Read-only RADIUS accounting sessions and traffic usage view (latest 200 `radacct` records)
- Subscriber enable/disable controls and plan-duration renewal from the subscribers page
- FreeRADIUS SQL integration
- Authenticated in-dashboard updater that fetches the latest `main` branch from GitHub
- Dependency installation, FreeRADIUS configuration validation, and service restart during updates

## Update from the dashboard

Sign in as the administrator and use **تحديث النظام من GitHub** on the dashboard. The updater:

1. Fetches the latest `main` branch.
2. Uses fast-forward-only Git updates and refuses to overwrite tracked local modifications.
3. Installs Python requirements from `requirements.txt`.
4. Validates FreeRADIUS configuration with `freeradius -XC`.
5. Restarts FreeRADIUS and the web application.

Update output is written to `/var/log/radius-manager-pro-update.log`.

The web service currently runs with root privileges in the provided installer because the application invokes system service management. Restrict dashboard access to trusted administrators and protect it behind HTTPS. A future hardening pass should move privileged update execution to a narrowly scoped service account/helper.

## Security

- Use a unique RADIUS shared secret for every NAS where practical.
- Restrict UDP 1812/1813 to known MikroTik public IP addresses in the AWS Security Group.
- Never commit database passwords, API tokens, private keys, or RADIUS secrets.
- Keep the dashboard behind HTTPS and do not expose the application port directly to the public internet.


## PPPoE + HotSpot and RouterOS management (in progress)

- Subscriber records now include a service type (`pppoe` or `hotspot`).
- RouterOS REST client requires HTTPS and verifies TLS certificates.
- RouterOS API passwords are encrypted at rest using a key derived from `RMP_SESSION_SECRET`.
- The management UI can test router connectivity, read live PPP active and HotSpot active sessions, and disconnect a selected live session.
- Apply `database/migrations/002_service_types_and_router_credentials.sql` before starting the upgraded application (the installer and updater apply it automatically).

**Important:** This integration is an initial development stage, not a production-ready ISP platform. It does not yet generate RouterOS PPPoE/HotSpot server configuration, captive portal pages, payment invoices, role-based staff access, or automated expiry disconnection. Test on a lab router before production. Use a dedicated RouterOS API account and restrict HTTPS access to the management server.
