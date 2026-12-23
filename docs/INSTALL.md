# ChronicleMCP Installation Guide

This guide covers all installation methods for ChronicleMCP.

## Table of Contents

1. [pip (Recommended)](#pip-recommended)
2. [pipx](#pipx)
3. [Docker](#docker)
4. [From Source](#from-source)
5. [Verifying Installation](#verifying-installation)
6. [Troubleshooting](#troubleshooting)

---

## pip (Recommended)

Best for most users.

### Install

```bash
pip install chronicle-mcp
```

### Upgrade

```bash
pip install --upgrade chronicle-mcp
```

### Uninstall

```bash
pip uninstall chronicle-mcp
```

### Requirements

- Python 3.10 or higher
- pip

---

## pipx

Best for isolated, command-line focused installations.

### Install pipx

```bash
# macOS
pip install --user pipx

# Linux
pip install --user pipx

# Windows
pip install pipx
```

### Install ChronicleMCP

```bash
pipx install chronicle-mcp
```

### Upgrade

```bash
pipx upgrade chronicle-mcp
```

### Uninstall

```bash
pipx uninstall chronicle-mcp
```

---

## Docker

Best for server deployments or containerized environments.

### Prerequisites

- Docker installed
- Docker daemon running

### Pull Image

```bash
# Latest version
docker pull ghcr.io/nikolasil/chronicle-mcp:latest

# Specific version
docker pull ghcr.io/nikolasil/chronicle-mcp:1.6.0
```

### Run Container

There is no authentication, so publish the port on localhost only.

```bash
# Basic run (foreground)
docker run -p 127.0.0.1:8080:8080 ghcr.io/nikolasil/chronicle-mcp:latest

# Run in background
docker run -d -p 127.0.0.1:8080:8080 --name chronicle-mcp ghcr.io/nikolasil/chronicle-mcp:latest

# With another host port
docker run -d -p 127.0.0.1:9000:8080 --name chronicle-mcp ghcr.io/nikolasil/chronicle-mcp:latest
```

### Docker Compose

Create `docker-compose.yml`:

```yaml
services:
  chronicle-mcp:
    image: ghcr.io/nikolasil/chronicle-mcp:latest
    ports:
      - "127.0.0.1:8080:8080"
    environment:
      # Needed only if other containers call it by service name
      - CHRONICLE_ALLOWED_HOSTS=chronicle-mcp
    restart: unless-stopped
```

Start the service:

```bash
docker compose up -d
```

### Build Local Image

```bash
docker build -t chronicle-mcp:local .
docker run -p 127.0.0.1:8080:8080 chronicle-mcp:local
```

### Volume Mounts

Without a mount the container sees no browser history. It looks in the Linux locations under
`/home/chronicle`:

```bash
# Publish on localhost only: there is no authentication
docker run -p 127.0.0.1:8080:8080 \
  -v "$HOME/.config/google-chrome/Default/History:/home/chronicle/.config/google-chrome/Default/History:ro" \
  ghcr.io/nikolasil/chronicle-mcp:latest
```

The container looks for history in the Linux locations under `/home/chronicle`, so mount the file there
(on macOS, use `"$HOME/Library/Application Support/Google/Chrome/Default/History"` as the source).
It runs as user 1000; if the file belongs to another user ID, add `--user "$(id -u)" -e HOME=/home/chronicle`.

---

## From Source

Best for developers or contributors.

### Prerequisites

- Python 3.10+
- git

### Clone Repository

```bash
git clone https://github.com/nikolasil/chronicle-mcp.git
cd chronicle-mcp
```

### Install in Development Mode

```bash
# Create virtual environment
python -m venv venv

# Activate virtual environment
# macOS/Linux:
source venv/bin/activate
# Windows:
venv\Scripts\activate

# Install in development mode
pip install -e ".[dev]"
```

### Install Without Dev Dependencies

```bash
pip install .
```

### Run After Installation

```bash
# Activate virtual environment
source venv/bin/activate  # or venv\Scripts\activate on Windows

# Run CLI
chronicle-mcp --help
```

---

## Verifying Installation

### Check Version

```bash
chronicle-mcp version
```

Expected output:
```
ChronicleMCP version: 1.6.0
```

### Check Available Browsers

```bash
chronicle-mcp list-browsers
```

Expected output:
```
Available browsers:
  - chrome
  - edge
```

### Run a Quick Test

```bash
chronicle-mcp http --port 8080 &
sleep 2
curl http://localhost:8080/health
pkill -f chronicle-mcp
```

---

## Troubleshooting

### "command not found: chronicle-mcp"

**Cause:** PATH not configured

**Solution:**

- Ensure pip's bin directory is in PATH
- Or use `python -m chronicle_mcp` instead

### Python Version Too Old

**Cause:** Python 3.9 or earlier

**Solution:**
```bash
# Check version
python --version

# Install Python 3.10+ from python.org
```

### Permission Denied

**Cause:** Insufficient permissions

**Solution:**
```bash
# Install for user only
pip install --user chronicle-mcp

# Or use sudo (not recommended)
sudo pip install chronicle-mcp
```

### Docker Permission Denied

**Cause:** User not in docker group

**Solution:**
```bash
sudo usermod -aG docker $USER
# Log out and back in
```

### Port Already in Use

**Cause:** Another service using port 8080

**Solution:**
```bash
# Use different port
chronicle-mcp http --port 9000
```

---

## System Requirements

| Component | Minimum | Recommended |
|-----------|----------|-------------|
| Python | 3.10 | 3.11+ |
| RAM | 512 MB | 1 GB |
| Disk | 10 MB | 50 MB |
| OS | Windows/macOS/Linux | Latest versions |

---

## See Also

- [CLI Reference](CLI.md)
- [API Documentation](API.md)
- [Architecture](ARCHITECTURE.md)
- [GitHub Repository](https://github.com/nikolasil/chronicle-mcp)
