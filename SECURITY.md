# Security policy

## Reporting a vulnerability

Please report security issues through
[GitHub private vulnerability reporting](https://github.com/GImDX/huawei-esm48100/security/advisories/new).
Do not include credentials, private network addresses, battery serial numbers,
bar codes, or unredacted captures in a public issue.

For ordinary protocol errors or hardware compatibility reports, use the public
issue tracker after removing identifying information.

## Hardware safety

The default live transport is read-only. Write support is limited to explicitly
enabled, allowlisted settings with range checks and read-back verification.
Do not use undocumented write operations against production battery systems.
