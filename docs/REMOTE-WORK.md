# REMOTE-WORK.md — runbook: pair a device, mount a laptop folder

Updated 2027-01-01. This is an operator runbook, not a claim that every host
currently has these pieces installed. The `jebat pair` / `jebat service`
commands it describes are the ones added in `jebat_cli_new/remote_command.py`.

## 1. Pair a phone or second computer with the WebUI

On the host that runs the WebUI (laptop, VPS, or container):

```bash
jebat service install --start      # systemd --user unit, loopback only
jebat pair --tailscale             # prints https://<magicdns>/webui/?pair=<code>
```

- `jebat pair` starts the WebUI if no unit is installed, publishes it over
  Tailscale Serve (`tailscale serve --bg --https=443 localhost:8787`), and
  prints a single-use code valid for 5 minutes.
- Open the URL on any device on the same tailnet. The page exchanges the code
  for the server key, keeps the key in `sessionStorage` only, and strips
  `pair=` from the address bar.
- Replay of the same code fails. The API key is never put in a URL or logged.
- Prerequisites on the host: `sudo pacman -S tailscale` (or the platform
  installer), `sudo tailscale up --ssh`, and MagicDNS enabled in the tailnet
  admin console.
- If port 443 is already in use on the host, pass
  `--tailscale-serve-port 8443`; the printed URL carries the port.

### Service management

```bash
jebat service status       # systemctl --user status jebat-webui.service
jebat service logs --lines 100
jebat service restart
jebat service uninstall    # keeps ~/.jebat/webui.env; delete it to rotate the key
```

The unit binds `127.0.0.1` only. Remote access is Tailscale Serve or an SSH
tunnel — never a public Funnel, never `0.0.0.0`.

If the service must stay up after logout:

```bash
loginctl enable-linger $USER
```

The key lives in `~/.jebat/webui.env` (mode 600). Pairing state lives in
`~/.jebat/webui-pairing.json` (mode 600). Neither belongs in git.

## 2. Share a laptop folder with a VPS (`/srv/rog`)

### Laptop

1. `sudo pacman -S tailscale && sudo tailscale up --ssh`
2. `sudo tailscale set --operator=$USER` (so `tailscale` runs without sudo)
3. Share a *dedicated* folder — never the whole home:

   ```bash
   tailscale drive share rog /home/humm1ngb1rd/<chosen-folder>
   ```

4. The tailnet policy must grant `drive:share` / `drive:access` and the
   `tailscale.com/cap/drive` capability to the two devices.

### VPS

```bash
sudo ./scripts/remote/setup-tailscale-mount.sh check     # tools + tailscale state
sudo ./scripts/remote/setup-tailscale-mount.sh install   # writes /etc/systemd/system/srv-rog.mount
sudo systemctl start srv-rog.mount
ls /srv/rog
```

The unit uses Taildrive WebDAV at
`http://100.100.100.100:8080/<tailnet>/<laptop>/rog` with `_netdev` and
`After=tailscaled.service`. Put `use_locks 0` in `/etc/davfs2/davfs2.conf` and
an empty credential pair in `/etc/davfs2/secrets` (Taildrive has no password).

Fallback when Taildrive is unavailable: Tailscale SSH + `sshfs` over the
tailnet only, with `reconnect,ServerAliveInterval=15,ServerAliveCountMax=3,allow_other`
and `user_allow_other` in `/etc/fuse.conf`.

### Hermes container

Add to the `nusabyte-orchestrator` compose service:

```yaml
volumes:
  - /srv/rog:/srv/rog:shared
```

Then `docker restart nusabyte-orchestrator` and verify with
`docker exec nusabyte-orchestrator ls -la /srv/rog`.

### Orca

Check the `orca` user can read/write `/srv/rog` (davfs `uid`/`gid`/`allow_other`
or a shared group), then add `/srv/rog` as a workspace path in Orca. The
laptop must be awake and online — an unmounted path is not an error to hide.

### Rollback

```bash
sudo ./scripts/remote/setup-tailscale-mount.sh unmount   # stop + remove the unit
```

## 3. Optional: Hermes / JEBAT web over the tailnet only

```bash
tailscale serve --bg 18790     # Hermes
tailscale serve --bg 8787      # JEBAT WebUI
```

Tailnet-only. Do not use `tailscale funnel` here.

## 4. Optional: T3 Code as a companion control plane (laptop)

```bash
curl -fsSL https://t3.codes/install.sh | sh
t3 service install
tailscale set --operator=$USER
t3 pair --tailscale            # or --tailscale-serve-port 8443
```

T3 Code is an agent control plane, not a file share. JEBAT is the runtime;
T3 is an optional remote front-end for the same tailnet.

## 5. What is deliberately NOT here

- No `tailscale funnel` / public exposure.
- No cloud account, billing, or multi-tenant layer.
- No whole-home share: share a dedicated folder.
