# Security Hardening Guide

ChronicleMCP gives whoever can talk to it your browsing history. It is meant to run on your own
machine, for your own clients.

## No Authentication

The HTTP and SSE servers have **no authentication**. Anyone who can reach the port can read your
history. Prefer stdio mode (`chronicle-mcp mcp`), which opens no port.

## Network

- Keep the default `127.0.0.1` binding. The server logs a warning when bound elsewhere.
- For remote access, use an SSH tunnel or VPN, or put a reverse proxy that authenticates users in
  front of the server. TLS alone does not restrict who can connect.

## Host and Origin Checks

To block DNS rebinding and cross-site browser requests, the servers:

- reject a `Host` other than `localhost`, an IP address or a listed name (421)
- reject an `Origin` that is neither the server's own nor listed (403)
- require `Content-Type: application/json` on request bodies (415)

These checks do not stop a program on your network from connecting by IP address.

```toml
[security]
allowed_hosts = ["chronicle.internal", "chronicle-mcp"]
allowed_origins = ["http://localhost:3000"]
```

The same lists can be set with `CHRONICLE_ALLOWED_HOSTS` and `CHRONICLE_ALLOWED_ORIGINS` (comma
separated). Wildcards are ignored. Behind a reverse proxy, list the public host name if the proxy
forwards it.

## Rate Limiting

Built in, per client IP address: 100 requests per minute, 30 for search, recent and count, 10 for
delete. Health and metrics endpoints are exempt. Behind a proxy all clients share the proxy's limit.

## Data Protection

- Sensitive query and fragment parameters are removed from returned URLs, for example `token`,
  `session`, `key`, `password`, `auth`, `sid`, `access_token`, `refresh_token`, `id_token`, `code`,
  `client_secret`, `signature` and `api_key`. The list is fixed. Secrets in URL paths or page titles
  are not removed.
- History is copied to a private temporary directory, readable by the owner only, and removed after
  each query.
- History is never deleted. The only operation that writes to a browser database is a
  `sync_history` call with `dry_run=False`.
- MCP clients receive the results and may send them to their model provider.

## Containers

The image runs as a non-root user. Publish the port on localhost only:

```yaml
services:
  chronicle-mcp:
    image: ghcr.io/nikolasil/chronicle-mcp:latest
    ports:
      - "127.0.0.1:8080:8080"
    environment:
      - CHRONICLE_ALLOWED_HOSTS=chronicle-mcp
    volumes:
      - ${HOME}/.config/google-chrome/Default/History:/home/chronicle/.config/google-chrome/Default/History:ro
    restart: unless-stopped
```

In Kubernetes, list every Service DNS name clients use in `CHRONICLE_ALLOWED_HOSTS`, and restrict
access with a NetworkPolicy.

```yaml
env:
  - name: CHRONICLE_ALLOWED_HOSTS
    value: "chronicle-mcp,chronicle-mcp.default.svc.cluster.local"
```

## Logging

Set `[logging] json_format = true` and `file_path` in the config file for structured logs. There is
no audit log.

## Checklist

- [ ] Use stdio mode if you do not need a server
- [ ] Keep the server on `127.0.0.1`
- [ ] Put an authenticating proxy in front of any remote access
- [ ] List only the hosts and origins you need
- [ ] Keep ChronicleMCP up to date
