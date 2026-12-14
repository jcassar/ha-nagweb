# Security

- The token is sent only in an `Authorization: Bearer` header, over HTTPS, with the certificate verified against
  the CA you gave. Home Assistant keeps it in its configuration storage, and diagnostics leave it out.
- The Web UI keeps only a hash of the token. It refuses tokens from outside the LAN or by an unknown name, and
  writes every command and every refused token to its audit log, with the token's name as the user.
- A `viewer` token cannot send commands: the Web UI refuses them, and this integration refuses them before
  anything is sent.

[← Back to the README](../README.md)
