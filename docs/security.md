# Security

- The token is sent only in an `Authorization: Bearer` header, over HTTPS, with the certificate verified against
  the one you gave. Home Assistant keeps it in its configuration storage, and diagnostics leave it out.
- The server ([nagweb-api](server.md#security-in-short), or the Nagios Web UI) keeps only a hash of the token. It
  refuses requests from outside the LAN, under an unknown name or with a bad token, and writes every command and
  every refusal to its audit log, with the token's name as the user.
- A `viewer` token cannot send commands: the server refuses them, and this integration refuses them before
  anything is sent.
- Commands are built on the server, for hosts and services Nagios lists at that moment, with their text cleaned:
  a request cannot make Nagios run anything but the few commands of the [actions](actions.md).

[← Back to the README](../README.md)
