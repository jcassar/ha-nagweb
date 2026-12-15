# Troubleshooting

| Seen | Cause and fix |
|---|---|
| "The server's certificate was refused" | Paste nagweb-api's `cert.pem` (or the Web UI's `ca.pem`) in *Certificate authority*, and use an address the certificate covers. |
| "does not answer to this name or address" | The URL's name and port are not in the server's `NAGWEB_PUBLIC_HOST`: add them there, or use the address that is. |
| "Cannot reach the API at this address" | Wrong address, port or path (nagweb-api: `https://IP:8781`; the Web UI: ends with `/nagios4`), nagweb-api is not running (`systemctl status nagweb-api`), the Web UI is older than 1.3, or Home Assistant is not on the LAN. |
| "The API token was refused" | The token was mistyped, deleted, or replaced: make a new one (step 1). |
| *Status not updating* is on | Nagios is stopped or stuck on the server: `systemctl status nagios4`. |
| "is a viewer token" | Make an `operator` token and enter it through **Reconfigure** or re-authentication. |

**Download diagnostics** on the integration gives the server version, the token's role and the counts, without
the token.

[← Back to the README](../README.md)
