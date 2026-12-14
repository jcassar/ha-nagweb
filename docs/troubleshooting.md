# Troubleshooting

| Seen | Cause and fix |
|---|---|
| "The server's certificate was refused" | Paste the Web UI's `ca.pem` in *Certificate authority*, and use an address the certificate covers. |
| "does not answer to this name or address" | The URL's name is not in the Web UI's `NAGWEB_PUBLIC_HOST`: use the IP address or `nagios`. |
| "Cannot reach the Nagios Web UI's API" | Wrong address or path (it ends with `/nagios4`), the Web UI is older than 1.3, or Home Assistant is not on the LAN. |
| "The API token was refused" | The token was mistyped, deleted, or replaced: make a new one (step 1). |
| *Status not updating* is on | Nagios is stopped or stuck on the server: `systemctl status nagios4`. |
| "is a viewer token" | Make an `operator` token and enter it through **Reconfigure** or re-authentication. |

**Download diagnostics** on the integration gives the server version, the token's role and the counts, without
the token.

[← Back to the README](../README.md)
