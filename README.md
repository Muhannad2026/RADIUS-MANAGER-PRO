# RADIUS MANAGER PRO

Arabic-first MikroTik and FreeRADIUS management platform.

## Deployment target

- Ubuntu Server 24.04 LTS
- FreeRADIUS 3
- MariaDB
- MikroTik RouterOS (HotSpot and PPPoE)

## Project status

Repository connection is active. The application and installer are being prepared.

**Important:** Do not run an installation command until the complete installer and dashboard have been published and tested. The repository is not yet a production-ready deployment.

## Planned modules

- Arabic RTL administration dashboard
- MikroTik NAS/client management
- RADIUS users and credentials
- HotSpot and PPPoE profiles
- Plans, rate limits, expiry and accounting
- Session monitoring and reports
- Secure one-command Ubuntu installer

## Security

- Use a unique RADIUS shared secret for every NAS where practical.
- Restrict UDP 1812/1813 to known MikroTik public IP addresses in the AWS Security Group.
- Never commit database passwords, API tokens, private keys, or RADIUS secrets.
