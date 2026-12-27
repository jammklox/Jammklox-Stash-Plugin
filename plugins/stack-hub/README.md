# Stack Hub for Stash

One page for everything around Stash. It only reads, it never changes anything in the other services.

| Card | Shows | From |
|---|---|---|
| Downloads | speed, running and stuck torrents | qBittorrent |
| Whisparr | queue, imports that need attention, health warnings | Whisparr v3 |
| Indexer | indexers paused after errors, health warnings | Prowlarr |
| VPN | exit IP and place | gluetun control server |
| Disk space | free space of all file systems Stash uses | local |
| Server | backup age, SMART, containers, failed services, restart needed | host collector (optional) |
| Beta Safe | backlog | [Beta Safe](../beta-safe/README.md), if Stash is opened through it |

Problems are listed at the top. The page is English or German, like Stash's interface language.

**Tools menu:** pick links of other plugins in the tab *Tools menu*. They move from the navbar into one "Tools" entry.

## Setup

1. Install the plugin (source `https://jammklox.github.io/Jammklox-Stash-Plugin/main/index.yml`) and open **Stack Hub** in the navbar.
2. Tab *Setup*: enter address and key per service, then **Save and test**. Addresses are as seen from Stash. If all containers share one network namespace (gluetun), the defaults `http://localhost:…` fit.

**Access data** are stored in `<stash config>/plugin_data/stack-hub/access.json`, readable only by Stash's user. They are never sent back to the browser. If you change an address, the key has to be entered again.

### VPN card

gluetun's control server needs a role. Create `/gluetun/auth/config.toml` and restart gluetun:

```toml
[[roles]]
name = "stack-hub"
routes = ["GET /v1/publicip/ip"]
auth = "apikey"
apikey = "<long random text>"
```

### Server card

Install the collector once on the host. It needs root for SMART and Docker, and runs every 15 minutes:

```
sudo bash <stash config>/plugins/stack-hub/host/install.sh \
  --backup "Stash DB=/path/to/backups/stash-db=8" --lang en
```

- `--backup NAME=PATH[=DAYS]` can be repeated. The newest file counts, older than `DAYS` is a problem.
- `--ntfy https://ntfy.example/topic` pushes new problems to your phone, each one once. This also works while Stash or the VPN is down.
- `--ignore NAME` skips a container that is stopped on purpose.
- `--data DIR` if the plugin's data folder is somewhere else on the host.
- After a plugin update that changes the collector, run the script again. `--uninstall` removes it.
