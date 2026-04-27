# Connecting a Containerized Application to a Database on a Separate Server

> A step-by-step hands-on demo
> **Stack:** Docker · Flask (Python) · PostgreSQL
> **Setup:** Two Linux servers on the same private network

---

## Table of Contents

1. [What This Demo Does](#1-what-this-demo-does)
2. [The Problem We Are Solving](#2-the-problem-we-are-solving)
3. [How It Works (The Big Picture)](#3-how-it-works-the-big-picture)
4. [Prerequisites](#4-prerequisites)
5. [The Two Servers Used](#5-the-two-servers-used)
6. [Setting Up the Database Server](#6-setting-up-the-database-server)
7. [Setting Up the Docker Server](#7-setting-up-the-docker-server)
8. [Running the Demo and Testing It](#8-running-the-demo-and-testing-it)
9. [How to Verify Each Layer](#9-how-to-verify-each-layer)
10. [Common Problems and Fixes](#10-common-problems-and-fixes)
11. [Things to Know Before Going to Production](#11-things-to-know-before-going-to-production)
12. [Quick Reference Card](#12-quick-reference-card)

---

## 1. What This Demo Does

This demo shows you how to make a small web application — running inside a Docker container on one server — talk to a PostgreSQL database that is running directly on a second, separate server.

When you finish this demo, you will be able to open a web browser, hit a URL on the Docker server, and watch it pull live data from the database that lives on a different machine.

### What you will build

- A simple Python web app (Flask) that has three URLs: a health check, a database connectivity check, and a real query that returns rows from the database.
- A Docker image that packages this app so it can run anywhere.
- A working network connection between the container on Server A and the database on Server B.

### Why this setup is common in real life

In most companies, the database is **not** put inside a container. It usually runs on its own dedicated server because:

- Databases hold important data and need careful backup, patching, and tuning. Keeping them on a fixed server is simpler.
- Many teams already have an existing database server they cannot move.
- Some compliance rules say the database must run on a specific machine.
- Database performance is often better on bare-metal or VMs without the extra container layer.

So the typical pattern looks like this: the application is modern and containerized, while the database is the old, stable, well-known server. This demo recreates exactly that pattern.

---

## 2. The Problem We Are Solving

When the application and the database run on the same machine, the application can simply say "connect to localhost" and it works. But the moment you move them to different machines, **three things must be configured correctly**. If even one of them is wrong, the connection will fail.

### The three things that must be right

1. **PostgreSQL must be told to listen on its network card**, not only on its own loopback. By default, PostgreSQL only accepts connections from inside its own machine.
2. **PostgreSQL must be told who is allowed to connect from outside.** This is done in a file called `pg_hba.conf`. Without an entry there, PostgreSQL will reject the connection even after it accepts the network packet.
3. **The firewall on the database server** (and the cloud-level firewall, if any) must allow TCP traffic on port 5432 from the Docker server.

> 💡 **Key insight:** The application code is the easy part. About 90% of the time spent on this kind of setup goes into network and security configuration, not code. This document spends most of its pages on those topics for that reason.

---

## 3. How It Works (The Big Picture)

Picture two servers sitting on the same private network. They can ping each other. Server A runs Docker, and inside Docker we run a small Flask app. Server B runs PostgreSQL directly on the operating system.

### Visual layout

```
  +---------------------------+        +---------------------------+
  |  SERVER A (Docker host)   |        |  SERVER B (DB host)       |
  |  IP: 10.128.0.2           |        |  IP: 10.128.0.3           |
  |                           |  TCP   |                           |
  |  +---------------------+  |  port  |  +---------------------+  |
  |  |  Flask container    |--+--5432--+->|  PostgreSQL         |  |
  |  |  (port 5000)        |  |======> |  |  10.128.0.3:5432    |  |
  |  |  DB_HOST=10.128.0.3 |  |        |  +---------------------+  |
  |  +---------------------+  |        |                           |
  +---------------------------+        +---------------------------+

       Browser hits port 5000              PostgreSQL sees the
       on Server A from outside            connection coming from
                                           Server A (10.128.0.2)
```

### Step-by-step what happens when you hit the URL

1. You open a browser and go to `http://10.128.0.2:5000/db-check`.
2. Server A receives the request on port 5000 and Docker forwards it to the Flask container.
3. The Flask app reads its environment variables and sees `DB_HOST=10.128.0.3`.
4. The Flask app opens a TCP connection from inside the container to `10.128.0.3` on port 5432.
5. Docker translates the source IP (NAT) so PostgreSQL on Server B sees the request as coming from `10.128.0.2` (Server A), not from the container's internal IP.
6. PostgreSQL checks `pg_hba.conf`, finds an entry that allows `10.128.0.2` with password authentication, and asks for the password.
7. Flask sends the password, gets a session, runs a `SELECT` query, and returns the result as JSON.
8. You see the data in your browser.

---

## 4. Prerequisites

Before you start, make sure you have the following ready:

| Requirement | Why it is needed |
|---|---|
| Two Linux servers | Both should be reachable from each other on a private network. |
| Root or sudo access | Needed to install packages, edit config files, and open firewall ports. |
| Docker installed on Server A | Version 20.10 or newer. Run `docker --version` to confirm. |
| PostgreSQL on Server B | Version 14 or newer is recommended. We use PostgreSQL 16 in this demo. |
| Internet access on Server A | Required to pull the Python base image and install pip packages while building the Docker image. |
| Network reachability | Server A must be able to reach Server B on TCP port 5432. If both are in a cloud (GCP, AWS, OCI, Azure), the cloud-level firewall rules must allow this too. |

---

## 5. The Two Servers Used

For the rest of this document we use these IP addresses. If yours are different, just replace them everywhere you see them.

| Role | IP address | Runs |
|---|---|---|
| Docker host (Server A) | `10.128.0.2` | Flask container on port 5000 |
| Database host (Server B) | `10.128.0.3` | PostgreSQL 16 on port 5432 |

---

## 6. Setting Up the Database Server

> Everything in this section is done on **Server B (`10.128.0.3`)**.

### 6.1  Install PostgreSQL

If PostgreSQL is not already installed, install it:

```bash
# Update package list and install PostgreSQL
sudo apt update
sudo apt install -y postgresql

# Confirm the service is running
sudo systemctl status postgresql
```

If you are on RHEL, Rocky, or Alma Linux, the install command is different (use `dnf` instead of `apt`) but the rest of the steps stay the same.

### 6.2  Create the demo database and user

We will create a database called `demodb`, a user called `demo`, and a small `users` table with sample data.

```bash
# Switch to the postgres OS user and open the SQL shell
sudo -u postgres psql
```

Inside the `psql` shell, run:

```sql
-- Create the database
CREATE DATABASE demodb;

-- Create the user with a password
CREATE USER demo WITH PASSWORD 'demo123';

-- Give the user full access to that database
GRANT ALL PRIVILEGES ON DATABASE demodb TO demo;

-- Switch into the new database
\c demodb

-- Allow the demo user to create tables in the public schema
GRANT ALL ON SCHEMA public TO demo;

-- Quit psql
\q
```

Now load the sample table and rows:

```bash
# Save this as init.sql
cat > /tmp/init.sql <<'EOF'
CREATE TABLE IF NOT EXISTS users (
    id    SERIAL PRIMARY KEY,
    name  VARCHAR(100) NOT NULL,
    email VARCHAR(100) UNIQUE NOT NULL
);

INSERT INTO users (name, email) VALUES
  ('Alice', 'alice@example.com'),
  ('Bob',   'bob@example.com'),
  ('Ketan', 'ketan@example.com')
ON CONFLICT (email) DO NOTHING;
EOF

# Load the file into the demodb database
sudo -u postgres psql -d demodb -f /tmp/init.sql
```

### 6.3  Tell PostgreSQL to listen on the network

By default, PostgreSQL only accepts connections from inside its own machine. We need it to listen on its network card so Server A can reach it.

Find the config file:

```bash
# This prints the full path of postgresql.conf
sudo -u postgres psql -c "SHOW config_file;"

# Typical path on Ubuntu: /etc/postgresql/16/main/postgresql.conf
```

Open it in an editor and find the line that says `listen_addresses`. Change it to point to Server B's IP:

```conf
# Inside /etc/postgresql/16/main/postgresql.conf
listen_addresses = '10.128.0.3'
```

> 💡 **Why not use `'*'` (all interfaces)?**
> Using a specific IP is safer because it limits PostgreSQL to one network card. If your server has multiple networks (for example a public one and a private one), `'*'` would expose PostgreSQL on all of them, including the public side. Using the private IP keeps it on the internal network only.

### 6.4  Tell PostgreSQL who is allowed to connect

This is done in a file called `pg_hba.conf`. It is in the same folder as `postgresql.conf`. Each line in this file is a rule that says "this kind of connection from this IP using this method is allowed." Rules are checked in order from top to bottom.

Open the file:

```bash
sudo nano /etc/postgresql/16/main/pg_hba.conf
```

Add the following line in the IPv4 section:

```conf
# Allow the Docker host (Server A) to connect to any database
host    all             all             10.128.0.2/32           scram-sha-256
```

Here is what each column means:

| Column | Value | Type | What it means | Why this value |
|---|---|---|---|---|
| TYPE | `host` | keyword | TCP/IP connection | The container connects over the network, not via a local socket |
| DATABASE | `all` | keyword | Any database | Simple for demo. In production, restrict to `demodb` only |
| USER | `all` | keyword | Any user | Same as above. In production, restrict to `demo` user only |
| ADDRESS | `10.128.0.2/32` | CIDR | Only this exact IP | `/32` means a single host. Tighter than allowing a whole subnet |
| METHOD | `scram-sha-256` | auth method | Modern password auth | Default since PG 14. Stronger than the older `md5` |

### 6.5  Apply the configuration changes

```bash
# A reload picks up pg_hba.conf changes
# But listen_addresses needs a full restart, so we restart instead
sudo systemctl restart postgresql

# Confirm PostgreSQL is now listening on 10.128.0.3:5432
sudo ss -tlnp | grep 5432
```

You should see a line that ends with `10.128.0.3:5432`. If it shows `127.0.0.1:5432` instead, the `listen_addresses` change did not take effect.

### 6.6  Open the firewall on Server B

Even with PostgreSQL configured correctly, the operating system firewall can still block traffic. Run the command that matches your distribution.

#### Ubuntu / Debian (UFW)

```bash
# Allow only Server A to reach port 5432
sudo ufw allow from 10.128.0.2 to any port 5432 proto tcp

# Confirm the rule is active
sudo ufw status
```

#### RHEL / Rocky / Alma (firewalld)

```bash
# Add a rich rule that scopes by source IP
sudo firewall-cmd --permanent --add-rich-rule='rule family="ipv4" source address="10.128.0.2" port port="5432" protocol="tcp" accept'
sudo firewall-cmd --reload
```

> ⚠️ **Important: cloud firewalls are separate**
>
> If your servers are in a cloud (GCP, AWS, Azure, Oracle Cloud), the cloud has its own firewall that runs **before** the OS firewall. Even if the OS firewall is open, traffic is still blocked at the cloud level until you add a rule there too.
>
> On GCP this is a VPC firewall rule. On AWS it is a security group. On Azure it is a network security group. On OCI it is a security list or NSG. The rule should allow TCP `5432` from `10.128.0.2` to `10.128.0.3`.

---

## 7. Setting Up the Docker Server

> Everything in this section is done on **Server A (`10.128.0.2`)**.

### 7.1  Project layout

Create a folder for the demo and put four files in it:

```
db-demo/
├── app.py             # The Flask web application
├── requirements.txt   # Python packages the app needs
├── Dockerfile         # Instructions to build the image
└── init.sql           # Sample data (already loaded on Server B)
```

```bash
# Create the folder and move into it
mkdir -p ~/db-demo && cd ~/db-demo
```

### 7.2  `app.py` — the application code

This is a small Flask app with three URLs. The most important point: **the database details come from environment variables**. They are not hard-coded. This makes the same image work in dev, test, and production by just changing the env values.

```python
# app.py — minimal Flask app to prove DB connectivity
import os
from flask import Flask, jsonify
import psycopg2

app = Flask(__name__)

# Database settings are read from environment variables
# This way the same Docker image works in any environment
DB_CONFIG = {
    "host":     os.getenv("DB_HOST", "localhost"),
    "port":     os.getenv("DB_PORT", "5432"),
    "dbname":   os.getenv("DB_NAME", "demodb"),
    "user":     os.getenv("DB_USER", "demo"),
    "password": os.getenv("DB_PASSWORD", "demo123"),
}

def get_conn():
    # Open a new database connection with a 5 second timeout
    return psycopg2.connect(**DB_CONFIG, connect_timeout=5)

@app.route("/health")
def health():
    # Liveness check — does NOT touch the database
    # Used by Kubernetes / Docker to know the process is alive
    return jsonify(status="ok"), 200

@app.route("/db-check")
def db_check():
    # Readiness check — proves the database is reachable
    try:
        with get_conn() as conn, conn.cursor() as cur:
            cur.execute("SELECT version();")
            version = cur.fetchone()[0]
        return jsonify(connected=True, db_host=DB_CONFIG["host"], db_version=version)
    except Exception as e:
        return jsonify(connected=False, error=str(e)), 500

@app.route("/users")
def users():
    # A real query that reads sample data
    try:
        with get_conn() as conn, conn.cursor() as cur:
            cur.execute("SELECT id, name, email FROM users ORDER BY id;")
            rows = cur.fetchall()
        return jsonify(users=[
            {"id": r[0], "name": r[1], "email": r[2]} for r in rows
        ])
    except Exception as e:
        return jsonify(error=str(e)), 500

if __name__ == "__main__":
    # 0.0.0.0 means listen on all network interfaces inside the container
    # If you use 127.0.0.1 here, Docker port mapping will not work
    app.run(host="0.0.0.0", port=5000)
```

#### Why three separate URLs?

- **`/health`** — answers "is the app process alive?". It must NOT depend on the database. If you put a DB call here, every database hiccup will make Kubernetes restart the pod.
- **`/db-check`** — answers "can the app reach the database right now?". This is what readiness probes use.
- **`/users`** — actually runs a `SELECT` and returns rows. This proves the full path works end-to-end.

### 7.3  `requirements.txt`

```
flask==3.0.3
psycopg2-binary==2.9.9
```

`psycopg2-binary` is a pre-built version of the PostgreSQL driver. It avoids needing a C compiler in the Docker image, which keeps the image small and the build fast.

### 7.4  `Dockerfile`

```dockerfile
# Use a small Python base image. "slim" gives Python without extra tools
FROM python:3.12-slim

# Set the working directory inside the image
WORKDIR /app

# Copy requirements first. This layer is cached, so changing app.py
# does NOT trigger a re-install of all packages
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Now copy the application code
COPY app.py .

# Document which port the app listens on inside the container
EXPOSE 5000

# Create a non-root user for security
RUN useradd -m appuser
USER appuser

# Command that runs when the container starts
CMD ["python", "app.py"]
```

#### Why each line matters

- **`FROM python:3.12-slim`** — starts from an official Python image. "slim" is around 130 MB instead of the 1 GB full image.
- **`WORKDIR /app`** — every command after this runs inside `/app` inside the image.
- **The two-step copy** (`requirements.txt` first, code second) is a caching trick. Docker only re-runs steps that changed. By copying requirements first, code changes do not force pip to reinstall.
- **`EXPOSE 5000`** — documentation only. Real port exposure happens at `docker run` time using `-p`.
- **`USER appuser`** — runs the app as a non-root user. If something escapes the app, it cannot become root inside the container.

### 7.5  Build the image

```bash
# Build the image and tag it as flask-db-demo
docker build -t flask-db-demo .

# Confirm the image exists
docker images | grep flask-db-demo
```

### 7.6  Run the container

This is the most important command. Notice that `DB_HOST` points to Server B's IP.

```bash
# Run the container in the background, name it flask-app,
# expose port 5000, and pass the database connection details
docker run -d --name flask-app \
  -p 5000:5000 \
  -e DB_HOST=10.128.0.3 \
  -e DB_PORT=5432 \
  -e DB_NAME=demodb \
  -e DB_USER=demo \
  -e DB_PASSWORD=demo123 \
  flask-db-demo
```

#### Breaking down the `docker run` command

| Flag | Meaning |
|---|---|
| `-d` | Detached. Container runs in the background. |
| `--name flask-app` | Gives the container a name so you can refer to it later (logs, exec, stop). |
| `-p 5000:5000` | Maps port 5000 on the host to port 5000 inside the container. Without this, nothing outside can reach the app. |
| `-e DB_HOST=10.128.0.3` | Sets an environment variable inside the container. The Flask app reads this to know where the DB is. |
| `flask-db-demo` | The image name to run. |

> ⚠️ **Important footgun**
>
> Environment variables are baked in when the container is **created**. Restarting the container does NOT pick up new `-e` values.
>
> If you change a setting like `DB_HOST`, you must remove the old container first (`docker rm -f flask-app`) and run `docker run` again with the new value. This catches a lot of people.

---

## 8. Running the Demo and Testing It

### 8.1  Confirm the container is running

```bash
# List running containers
docker ps

# Look at the application's log output
docker logs flask-app
```

You should see Flask saying it is running on `http://0.0.0.0:5000`.

### 8.2  Hit the three URLs

```bash
# Health check — should always succeed if the app is up
curl http://localhost:5000/health
# Expected: {"status":"ok"}

# Database check — proves connectivity to Server B
curl http://localhost:5000/db-check
# Expected: {"connected":true,"db_host":"10.128.0.3","db_version":"PostgreSQL 16.x ..."}

# Real query — pulls rows from the users table
curl http://localhost:5000/users
# Expected: {"users":[{"id":1,"name":"Alice","email":"alice@example.com"}, ...]}
```

> ✅ **Success looks like this**
>
> The `/db-check` response says `"connected":true`, the `db_host` shown is your DB server's IP, and `/users` returns three rows including Alice, Bob, and Ketan. If you see all three, the demo is fully working.

---

## 9. How to Verify Each Layer

If anything goes wrong, **do not change five things at once**. Test each layer separately, from the lowest to the highest. The first one that fails tells you where the problem is.

### Layer 1 — Network reachability

From Server A, can we even reach port 5432 on Server B?

```bash
# Run on Server A
nc -zv 10.128.0.3 5432
```

| Result | What it means | Where to look |
|---|---|---|
| ✅ `succeeded!` | Network and port are open | Move to Layer 2 |
| ❌ `Connection refused` | Port reached, but nothing is listening | PostgreSQL not running, or `listen_addresses` is wrong |
| ❌ `Connection timed out` | Packets were dropped silently | Firewall blocking — OS firewall or cloud firewall |
| ❌ `No route to host` | Servers cannot find each other | VPC, subnet, or routing issue |

### Layer 2 — Container can reach the database

```bash
# Get a shell inside the container
docker exec -it flask-app sh

# From inside, try to open a TCP connection
python -c "import socket; s=socket.socket(); s.settimeout(3); s.connect(('10.128.0.3',5432)); print('OK')"
```

If Layer 1 worked but Layer 2 fails, it is unusual but check if Docker has any iptables rules blocking outbound traffic from containers.

### Layer 3 — PostgreSQL accepts authentication

```bash
# From the container, try a real SQL connection
docker exec -it flask-app python -c "
import psycopg2
conn = psycopg2.connect(
    host='10.128.0.3', port='5432',
    dbname='demodb', user='demo', password='demo123',
    connect_timeout=5
)
print('Connected:', conn.server_version)
"
```

If this works but the Flask app does not, the problem is in how the env vars are being passed. Run `docker exec flask-app env | grep DB_` to confirm what the container actually sees.

### Layer 4 — The application logic

```bash
# This should print the same as a manual SQL connection
curl http://localhost:5000/db-check
```

> 💡 **The single most useful debug step**
>
> Open the PostgreSQL log on Server B in one terminal:
>
> ```bash
> sudo tail -f /var/log/postgresql/postgresql-16-main.log
> ```
>
> Then run your test on Server A. Every connection attempt — successful or failed — appears in this log with the exact reason. **This one trick saves more debugging time than anything else.**

---

## 10. Common Problems and Fixes

### 10.1  `Connection refused`

The TCP connection reaches the server but is rejected immediately. This means PostgreSQL is not listening on that IP or port.

**Fix:** check `listen_addresses` in `postgresql.conf` and restart the service. Confirm with `sudo ss -tlnp | grep 5432` — the IP shown there is what PostgreSQL is actually using.

### 10.2  `Connection timed out`

Packets are being silently dropped, almost always by a firewall.

- Check the OS firewall on Server B: `sudo ufw status` or `sudo firewall-cmd --list-all`
- Check the cloud firewall (GCP VPC, AWS Security Group, Azure NSG, OCI Security List)
- Check if there is a network firewall between the two servers

### 10.3  `no pg_hba.conf entry for host`

PostgreSQL accepted the network connection but rejected it because no rule allows that source IP.

**Fix:** add a `host` line in `pg_hba.conf` for the correct IP. Then `sudo systemctl reload postgresql`.

> 💡 **Tip:** The error message in the PostgreSQL log will tell you the **exact IP address** PostgreSQL saw. If that IP is not what you expected, your Docker host might have multiple network interfaces and the outgoing IP may differ. Use the IP from the log, not the one you assumed.

### 10.4  `password authentication failed for user`

The IP is allowed, but the password is wrong, or the password hash is in an old format.

**Fix:** reset the password under the current auth method:

```bash
sudo -u postgres psql -c "ALTER USER demo WITH PASSWORD 'demo123';"
```

### 10.5  Container still uses old environment values

**Symptom:** you changed `-e DB_HOST` but the error still mentions the old host.

**Why:** `docker restart` and `docker stop`/`start` re-use the same container. They do NOT re-read env vars.

**Fix:**

```bash
# Remove the old container
docker rm -f flask-app

# Run a new one with the updated values
docker run -d --name flask-app -p 5000:5000 \
  -e DB_HOST=10.128.0.3 \
  ...
  flask-db-demo

# Confirm what the container sees
docker exec flask-app env | grep DB_HOST
```

### 10.6  Cannot reach the app from outside Server A

The container is running and `curl http://localhost:5000` works on Server A, but external access fails.

- Make sure `docker run` uses `-p 5000:5000` (not just `--expose 5000`).
- Open port 5000 in the OS firewall on Server A.
- If on a cloud, open port 5000 in the cloud firewall as well.

---

## 11. Things to Know Before Going to Production

This demo is intentionally simple. For real production use, change these things:

| Topic | What to change |
|---|---|
| **Secrets** | Never put passwords in `-e` flags or shell history. Use Docker secrets, Kubernetes Secrets, HashiCorp Vault, or your cloud's secret manager. |
| **TLS** | Enable SSL on PostgreSQL and connect with `sslmode=require`. Plain text passwords across the network are fine for a lab, never for production. |
| **Least privilege** | In `pg_hba.conf`, replace `all all` with `demodb demo`. Only the `demo` user should connect, and only to the `demodb` database. |
| **Connection pooling** | Opening a new connection per request is slow. Use psycopg2 pools, SQLAlchemy, or PgBouncer in front of PostgreSQL. |
| **Health vs readiness** | Use `/health` for liveness and `/db-check` for readiness. Never put DB calls in liveness — DB blips will cause restart loops. |
| **Image hardening** | Use a multi-stage build, run as non-root (already done in this demo), pin all package versions, and scan with Trivy or Grype in CI. |
| **Logging** | Send container logs to a central system (ELK, Loki, CloudWatch, Datadog). Do not rely on `docker logs` in production. |
| **Backups** | Take regular `pg_dump` or PITR backups of the database. Test restoring them. A backup you cannot restore is worthless. |

---

## 12. Quick Reference Card

### Files to create

- `app.py` — Flask application
- `requirements.txt` — Python packages
- `Dockerfile` — image build instructions

### Server B (DB) — files to edit

- `/etc/postgresql/16/main/postgresql.conf` — set `listen_addresses = '10.128.0.3'`
- `/etc/postgresql/16/main/pg_hba.conf` — add `host all all 10.128.0.2/32 scram-sha-256`

### Key commands in order

```bash
# === Server B (database) ===
sudo systemctl restart postgresql
sudo ss -tlnp | grep 5432
sudo ufw allow from 10.128.0.2 to any port 5432 proto tcp

# === Server A (Docker) ===
docker build -t flask-db-demo .
docker run -d --name flask-app -p 5000:5000 \
  -e DB_HOST=10.128.0.3 -e DB_PORT=5432 \
  -e DB_NAME=demodb -e DB_USER=demo -e DB_PASSWORD=demo123 \
  flask-db-demo

# === Test ===
curl http://localhost:5000/health
curl http://localhost:5000/db-check
curl http://localhost:5000/users
```

### Debug commands

```bash
# Network reachability
nc -zv 10.128.0.3 5432

# What is PostgreSQL listening on?
sudo ss -tlnp | grep 5432

# What does PostgreSQL log say?
sudo tail -f /var/log/postgresql/postgresql-16-main.log

# What env vars does the container actually have?
docker exec flask-app env | grep DB_

# Is the app reachable inside the container?
docker exec flask-app python -c "import socket; s=socket.socket(); s.settimeout(3); s.connect(('10.128.0.3',5432)); print('OK')"
```

---

*End of document*
