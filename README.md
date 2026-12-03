# cloudflared with Ansible

[![CI](https://github.com/talorh/ansible_role_cloudflared/actions/workflows/ci.yml/badge.svg)](https://github.com/talorh/ansible_role_cloudflared/actions/workflows/ci.yml)
![Licence: MIT](https://img.shields.io/badge/licence-MIT-blue)

Install cloudflared and run any number of Cloudflare Tunnels on Linux and Windows hosts, from
your own machine or from Ansible Automation Platform (AAP).

- **The role** (`roles/cloudflared`) installs cloudflared, writes one config and one secret per
  tunnel, and runs each tunnel as its own locked-down service, `cloudflared-<name>`.
- **The playbook** (`site.yml`) runs the role against the hosts in `inventory/linux.yml` and
  `inventory/windows.yml`.
- **Your settings** live in `group_vars/all.yml` (shared by every host) and
  `host_vars/<host>.yml` (one file per host). Tokens are stored encrypted with ansible-vault,
  or come from an AAP credential. They never go into git in plain text.

> **Not a Cloudflare product.** This is a community project. It is not affiliated with,
> endorsed by or supported by Cloudflare. Use it at your own risk; your mileage may vary.
> Test it somewhere safe before you rely on it. For cloudflared itself, see
> [Cloudflare's documentation](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/).

## Contents

1. [How it works](#how-it-works)
2. [Before you start](#before-you-start)
3. [Setup steps](#setup-steps)
4. [Describing your tunnels](#describing-your-tunnels)
5. [Running from AAP](#running-from-aap)
6. [Changing things later](#changing-things-later)
7. [Troubleshooting](#troubleshooting)
8. [How secrets are kept safe](#how-secrets-are-kept-safe)
9. [Hardening](#hardening)
10. [Reference: variables, tunnel keys and tags](#reference-variables-tunnel-keys-and-tags)
11. [Repository](#repository)

## How it works

### Tunnels and VMs

One tunnel can run on several VMs, one VM can run several tunnels, and a tunnel can reach VMs
that don't run cloudflared at all.

```mermaid
flowchart LR
    USER["Users and devices"]

    subgraph cf["Cloudflare"]
        direction TB
        EDGE["Edge<br/>DNS, Access, WAF"]
        TW["Tunnel: web<br/>app.example.com"]
        TL["Tunnel: lab<br/>ssh.example.com, git.example.com"]
        EDGE --- TW
        EDGE --- TL
    end

    subgraph net["Your network"]
        subgraph vm1["vm1"]
            W1["cloudflared-web"]
            A1["app :8080"]
        end
        subgraph vm2["vm2"]
            W2["cloudflared-web"]
            L2["cloudflared-lab"]
            A2["app :8080"]
        end
        VM3["vm3 (no cloudflared)<br/>SSH :22"]
        VM4["vm4 (no cloudflared)<br/>Git :443"]
    end

    ANS["Laptop or AAP<br/>runs site.yml"]

    USER -->|HTTPS| EDGE
    W1 -.->|"outbound 7844"| TW
    W2 -.->|"outbound 7844"| TW
    L2 -.->|"outbound 7844"| TL
    W1 --> A1
    W2 --> A2
    L2 --> VM3
    L2 --> VM4
    ANS -->|"SSH or WinRM"| vm1
    ANS -->|"SSH or WinRM"| vm2
```

| Pattern | In the diagram | How to set it up |
| --- | --- | --- |
| One tunnel, several VMs | `web` on vm1 and vm2 | Give each VM the same tunnel token or credentials. Each one is a replica. Cloudflare sends traffic to any healthy one, so the tunnel stays up when one VM is down. |
| One VM, several tunnels | vm2 runs `web` and `lab` | List both in `cloudflared_tunnels`. Each gets its own `cloudflared-<name>` service, config, secret and metrics port. |
| Reach VMs without cloudflared | `lab` serves vm3 and vm4 | Point the tunnel's ingress rules at their LAN addresses, for example `ssh://10.0.0.30:22`. Only vm2 needs cloudflared. |

No VM needs an inbound firewall rule or a public IP. cloudflared opens every connection
outbound, to the Cloudflare edge on port 7844. A user's request reaches Cloudflare first, then
travels down one of those open connections to a replica, which hands it to the service named
in the ingress rules.

### The two kinds of tunnel

- **Remotely managed:** you create the tunnel and its public hostnames in the Cloudflare
  dashboard and give the role its token. Most people want this.
- **Locally managed:** you give the role the tunnel's credentials JSON and the ingress rules.
  The role writes them into `config.yml`. On Linux it checks them with
  `cloudflared tunnel ingress validate` before saving.

### What a run does

```mermaid
flowchart TD
    A["Gather facts"] --> B["Load the settings for this OS"]
    B --> C["Validate: platform, version, names, secrets, metrics ports, ingress"]
    C --> D{"cloudflared_state"}
    D -->|absent| R["Remove services, files, package or binary, repository, account"]
    D -->|present| E{"OS"}
    E -->|Linux| L1["Install from Cloudflare's repository, or the release binary"]
    L1 --> L2["Create the cloudflared user and group"]
    L2 --> L3["Raise UDP buffers and ping_group_range"]
    L3 --> L4["Retire the old cloudflared service install (optional)"]
    L4 --> L5["Create /etc/cloudflared"]
    E -->|Windows| W1["Install a versioned cloudflared-VERSION.exe"]
    W1 --> W2["Retire the old Cloudflared service (optional)"]
    W2 --> W3["Create C:\ProgramData\cloudflared with a locked-down ACL"]
    L5 --> T["Each tunnel: write config and secret, start its service"]
    W3 --> T
    T --> X["Remove tunnels marked state: absent"]
    X --> P["Remove tunnels no longer listed (optional)"]
    P --> PR["Windows: delete old executables"]
    PR --> V["Wait until each tunnel's /ready returns 200"]
```

On Linux, the kernel settings are only ever raised, never lowered.

### What ends up on a Linux host

```mermaid
flowchart LR
    subgraph host["Linux host"]
        unit["/etc/systemd/system/cloudflared-NAME.service<br/>root:root 0644"]
        subgraph etc["/etc/cloudflared  root:cloudflared 0750"]
            subgraph tdir["NAME/  root:cloudflared 0750"]
                conf["config.yml<br/>root:cloudflared 0640"]
                secret["token or credentials.json<br/>root:root 0600"]
            end
        end
        cred["/run/credentials/cloudflared-NAME.service/<br/>systemd credentials directory"]
        proc["cloudflared tunnel run<br/>User=cloudflared, sandboxed"]
        metrics["127.0.0.1:20241<br/>/ready and /metrics"]
    end
    edge["Cloudflare edge<br/>region1 and region2.v2.argotunnel.com"]

    unit -->|starts| proc
    secret -->|"LoadCredential= (read by systemd as root)"| cred
    cred -->|"TUNNEL_TOKEN_FILE or TUNNEL_CRED_FILE (a path)"| proc
    conf -->|"read with --config"| proc
    proc -->|"QUIC on UDP 7844 or HTTP/2 on TCP 7844"| edge
    proc --- metrics
```

The tunnel runs as the `cloudflared` user, which has no login shell and no home. It never
sees the secret file itself. systemd reads it as root and hands the process a private copy.

### What ends up on a Windows host

```mermaid
flowchart LR
    subgraph host["Windows host"]
        svc["Service cloudflared-NAME<br/>NT AUTHORITY\LocalService<br/>SID type unrestricted<br/>SeChangeNotifyPrivilege only"]
        exe["C:\Program Files\cloudflared\cloudflared-VERSION.exe"]
        subgraph cfg["C:\ProgramData\cloudflared<br/>inheritance removed; SYSTEM and Administrators full control"]
            subgraph tdir["NAME\  plus NT SERVICE\cloudflared-NAME: read and execute"]
                conf["config.yml"]
                secret["token or credentials.json"]
                subgraph logs["logs\  plus service SID: modify"]
                    log["cloudflared.log"]
                end
            end
        end
        metrics["127.0.0.1:20241<br/>/ready and /metrics"]
    end
    edge["Cloudflare edge<br/>region1 and region2.v2.argotunnel.com"]

    svc -->|runs| exe
    exe -->|"--config"| conf
    conf -->|"token-file or credentials-file"| secret
    exe -->|writes| log
    exe -->|"UDP or TCP 7844"| edge
    exe --- metrics
```

## Before you start

| Where | What you need |
| --- | --- |
| Your machine or AAP | ansible-core 2.16 or newer (CI pins 2.22.1), and the collections in `collections/requirements.yml` (`ansible.windows >=3.0.0,<4.0.0`). Linux hosts need only `ansible.builtin`. |
| Your machine or AAP, for Windows | `pywinrm`, plus `pykerberos` and the krb5 client tools if you use Kerberos, as `inventory/windows.yml` does |
| Linux hosts | A supported distribution (below), systemd 249 or newer, Python 3, and `sudo` or another `become` method |
| Fedora hosts | `python3-libdnf5`. The role does not install it |
| Windows hosts | Build 17763 or later, with WinRM over HTTPS on port 5986. Never use 5985 (plain HTTP) |
| Cloudflare | A tunnel token for each remotely managed tunnel, or the credentials JSON for each locally managed one |

The role uses `LoadCredential=` and `ProtectProc=`, so it needs systemd 249, which is what
Ubuntu 22.04 ships. The role doesn't check the version itself.

### Supported platforms

Anything not in this list fails validation (`__cloudflared_supported_platforms` in
`roles/cloudflared/vars/main.yml`, and `tasks/validate.yml`).

| Platform | Versions |
| --- | --- |
| Debian | 12, 13 |
| Ubuntu | 22.04, 24.04, 26.04 |
| Red Hat Enterprise Linux | 9, 10 |
| Rocky Linux | 9, 10 |
| AlmaLinux | 9, 10 |
| CentOS Stream | 9, 10 |
| Fedora | 43, 44, 45 |
| Windows | Server 2019 or newer, Windows 10 1809 or newer (build 17763+) |

Release binaries exist for these architectures:

| OS | Architectures |
| --- | --- |
| Linux | x86_64, aarch64, armv7l, armv6l, i386/i686 |
| Windows | x86_64, i386, arm64 (no native build; the x64 executable runs under emulation) |

### What the hosts must reach

From Cloudflare's [tunnel firewall guide](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/configure-tunnels/tunnel-with-firewall/) and what the role downloads:

| Destination | Port | When |
| --- | --- | --- |
| `region1.v2.argotunnel.com`, `region2.v2.argotunnel.com` | TCP and UDP 7844 | Always. UDP for QUIC, TCP for HTTP/2 |
| `us-region1.v2.argotunnel.com`, `us-region2.v2.argotunnel.com` | TCP and UDP 7844 | Only with `region: us` |
| `api.cloudflare.com` | TCP 443 | Optional per Cloudflare (update checks). The role passes `--no-autoupdate` |
| `pkg.cloudflare.com` (or your `cloudflared_repo_base_url` mirror) | TCP 443 | `cloudflared_install_method: package` |
| `github.com` and its release-asset CDN (`*.githubusercontent.com`) | TCP 443 | `cloudflared_install_method: binary`, and always on Windows |
| DNS | 53 | Name resolution for all of the above |

If your firewall checks SNI, Cloudflare's guide lists more hostnames (`cftunnel.com`,
`h2.cftunnel.com`, `quic.cftunnel.com`).

Your machine (or AAP) also needs HTTPS to `api.github.com`, but only for a binary install of a
version the role has no pinned checksum for.

## Setup steps

Run these from the repository root. The examples use Linux hosts; Windows works the same way
with `inventory/windows.yml`.

### 1. Install the collections

```bash
ansible-galaxy collection install -r collections/requirements.yml -p collections
```

### 2. Add your hosts

Put Linux hosts in `inventory/linux.yml` under `cloudflared_linux`, and Windows hosts in
`inventory/windows.yml` under `cloudflared_windows`.

Inventory files hold hosts and connection settings only. Everything else goes in one of two
places:

| File | What goes in it |
| --- | --- |
| `group_vars/all.yml` | Settings every host shares, including the encrypted tokens |
| `host_vars/<host>.yml` | Settings for one host, for example `host_vars/tunnel-01.example.com.yml` |

A setting in a host's file replaces the same setting in `all.yml` for that host. Lists are not
merged, so a host with its own `cloudflared_tunnels` runs only the tunnels in that list.

### 3. Describe your tunnels

The simplest case is one remotely managed tunnel on every host. In `group_vars/all.yml`:

```yaml
cloudflared_tunnels:
  - name: example-com
```

Every host in the inventory then runs `example-com`, so each one is a replica of it. More
examples are in [Describing your tunnels](#describing-your-tunnels).

### 4. Add the tokens, encrypted

The tokens are one JSON object keyed by tunnel name. Encrypt it with ansible-vault:

```bash
ansible-vault encrypt_string --stdin-name cloudflared_tunnel_tokens
```

Paste the JSON, then press Ctrl-D twice:

```json
{"example-com": "<token from the Cloudflare dashboard>", "example-org": "<token>"}
```

Copy the output into `group_vars/all.yml` in place of `cloudflared_tunnel_tokens: {}`. It looks
like this:

```yaml
cloudflared_tunnel_tokens: !vault |
  $ANSIBLE_VAULT;1.1;AES256
  6233...
```

For locally managed tunnels, do the same for `cloudflared_tunnel_credentials`. Its JSON is keyed
by tunnel name, and each value is that tunnel's credentials JSON:

```json
{"intranet": {"AccountTag": "<account tag>", "TunnelID": "<tunnel UUID>", "TunnelSecret": "<tunnel secret>"}}
```

`--stdin-name` reads from the terminal, so the token stays out of your shell history. The
pre-commit hook refuses a commit that has a plaintext token or `TunnelSecret` in
`group_vars/` or `host_vars/`.

### 5. Run the playbook

```bash
ansible-playbook -i inventory/linux.yml site.yml --ask-vault-pass
```

The run ends by waiting for every enabled tunnel to report ready. A successful run ends with
`failed=0`. Run it a second time: it should report `changed=0`.

| If you see | Likely cause | Fix |
| --- | --- | --- |
| "Check remotely managed tunnels have a well-formed token" | The token is not base64 JSON with `a`, `t` and `s` keys | Paste the full token. Whitespace is stripped for you |
| "Tunnel NAME sets protocol http2, which cannot carry post-quantum key agreement" | Post-quantum is on by default and needs QUIC | Use `protocol: quic` or `auto`, or set `post_quantum: false` on that tunnel |
| The service start times out after 60 s | The host can't reach the edge on UDP 7844, which QUIC needs | Open TCP and UDP 7844 (see [What the hosts must reach](#what-the-hosts-must-reach)). If only TCP is allowed, set `protocol: http2` and `post_quantum: false` |
| `/ready` checks fail after 30 tries | Same as above, or a bad secret | `journalctl -u cloudflared-<name>`. Raise `cloudflared_verify_retries` for slow links |
| dnf tasks fail on Fedora | `python3-libdnf5` is missing | Install it on the host |

More in [Troubleshooting](#troubleshooting).

### 6. Check the tunnel

On a Linux host:

```bash
systemctl status cloudflared-<name>
journalctl -u cloudflared-<name> -f
curl -fsS http://127.0.0.1:20241/ready     # 200 when at least one edge connection is up
curl -s http://127.0.0.1:20241/metrics     # Prometheus metrics
```

On a Windows host (PowerShell):

```powershell
Get-Service cloudflared-*
Get-Content C:\ProgramData\cloudflared\<name>\logs\cloudflared.log -Tail 50
Invoke-WebRequest http://127.0.0.1:20241/ready -UseBasicParsing
```

Each tunnel has its own metrics port, counted up from 20241 by the tunnel's position in the
list. The port in use is in the tunnel's `config.yml`.

## Describing your tunnels

Each entry in `cloudflared_tunnels` becomes one service. A tunnel with a token is remotely
managed. Without one, it is locally managed and needs credentials, a `tunnel_id` (or
`TunnelID` in the credentials) and ingress rules.

Put a list in `group_vars/all.yml` to run it on every host, or in `host_vars/<host>.yml` to
run it on one. `host_vars/tunnel-01.example.com.yml` in this repository shows a host with four
tunnels.

### Several tunnels on one host

```yaml
cloudflared_tunnels:
  - name: example-com
  - name: example-org
  - name: intranet
    ingress:
      - service: http_status:404
```

### A remotely managed tunnel

```yaml
cloudflared_tunnels:
  - name: example-com
```

The role looks the token up by name in `cloudflared_tunnel_tokens`. A `token:` key on the
tunnel also works, but it must be a `!vault` value.

### A locally managed tunnel with ingress rules

The last rule must catch everything: no `hostname` and no `path`.

The credentials come from `cloudflared_tunnel_credentials`, looked up by name.

```yaml
cloudflared_tunnels:
  - name: intranet
    tunnel_id: 11111111-2222-4333-8444-555555555555
    origin_request:
      connectTimeout: 10s
    warp_routing: true
    ingress:
      - hostname: wiki.intranet.example.net
        service: http://127.0.0.1:8080
      - hostname: ssh.intranet.example.net
        service: ssh://127.0.0.1:22
      - service: http_status:404
```

### Stopping a tunnel without removing it

The files stay; the service is stopped and disabled.

```yaml
  - name: example-org
    enabled: false
```

### Removing a tunnel from a host

The service is stopped and its unit and directory are removed.

```yaml
  - name: old-site
    state: absent
```

### Changing settings per tunnel

```yaml
cloudflared_tunnel_defaults:
  loglevel: warn
  tags:
    site: syd1

cloudflared_tunnels:
  - name: example-org
    protocol: http2
    post_quantum: false
    loglevel: debug
    region: us
    metrics: 127.0.0.1:20250
    extra_config:
      retries: 10
```

- Every tunnel inherits `cloudflared_tunnel_defaults`. Set only the keys you want to change;
  the rest keep the role's values (`protocol: auto`, `loglevel: info`,
  `edge_ip_version: auto`, `grace_period: 30s`, `post_quantum: true`).
- `post_quantum` is on by default and needs QUIC. A tunnel with `protocol: http2` must set
  `post_quantum: false`, or validation stops the run. cloudflared itself would connect over
  HTTP/2 without post-quantum key agreement and not say so.
- `extra_config` is merged into `config.yml` last, so it can set any cloudflared config key.
- A tunnel without `metrics` gets `127.0.0.1:<cloudflared_metrics_base_port + its position in
  the list>`, so reordering the list moves the ports. Set `metrics` yourself if that matters.

All tunnel keys are listed in [Tunnel keys](#tunnel-keys).

## Running from AAP

| Part | What to do |
| --- | --- |
| Project | Point it at this repository. Project sync installs `collections/requirements.yml`. |
| Execution environment | Use your own. It needs ansible-core 2.16 or newer, the `ansible.windows` collection, and `pywinrm` (plus Kerberos support if your Windows hosts use it). |
| Inventory | Add one source of type "Sourced from a Project" for `inventory/linux.yml` and another for `inventory/windows.yml`. `group_vars/all.yml` and `host_vars/` beside the playbook are read as usual. |
| Secrets | Attach a Vault credential so AAP can decrypt the `!vault` values, or inject the secrets with a custom credential type (below). |

### A custom credential type for tokens

`cloudflared_tunnel_tokens` and `cloudflared_tunnel_credentials` accept a dict or a JSON
string, so one secret text field is enough.

Input configuration:

```yaml
fields:
  - id: tunnel_tokens
    type: string
    label: Tunnel tokens (JSON object keyed by tunnel name)
    secret: true
    multiline: true
required:
  - tunnel_tokens
```

Injector configuration:

```yaml
extra_vars:
  cloudflared_tunnel_tokens: "{{ tunnel_tokens }}"
```

Extra vars win over `group_vars/all.yml`, so the injected value replaces whatever is there.

What goes in the field:

```json
{"example-com": "<token>", "example-org": "<token>"}
```

For credentials JSON, make a second type the same way that injects
`cloudflared_tunnel_credentials`. An empty or blank string counts as no secrets, so an
optional field left empty is fine.

### Rolling changes across replicas

`site.yml` has no `serial`. To restart one replica at a time, add `serial: 1` to the play, or
use a copy of `site.yml` that sets it. The role waits for `/ready` on each host before moving
on.

## Changing things later

| To | Change | Then run |
| --- | --- | --- |
| Add a tunnel | Add it to `cloudflared_tunnels`, and its token to the encrypted `cloudflared_tunnel_tokens` (step 4) | The playbook |
| Rotate a tunnel token | Re-encrypt `cloudflared_tunnel_tokens` with the new token (step 4) | The playbook. The secret file changes, so the service restarts |
| Run a tunnel on another VM too | Add the VM to the inventory with the same tunnel and token | The playbook, with `serial: 1` if you are touching existing replicas |
| Stop a tunnel but keep its files | `enabled: false` on the tunnel | The playbook |
| Remove a tunnel from a host | `state: absent` on the tunnel. After the run, delete the entry | The playbook |
| Remove tunnels you've deleted from the list | `cloudflared_purge_unmanaged_tunnels: true`. It only touches units (Linux) or services (Windows) marked "Managed by Ansible role cloudflared" | The playbook |
| Upgrade cloudflared | Follow "Upgrade cloudflared" in [AGENTS.md](AGENTS.md): add the release's SHA-256 values to `__cloudflared_known_checksums` in `roles/cloudflared/vars/main.yml` and bump the default version. Or set `cloudflared_version` in group vars. For a binary install of an unpinned version, the role asks the GitHub API for the checksum, or uses `cloudflared_binary_checksum` | The playbook. Services restart only if the binary, secret, config or unit changed |
| Rotate Cloudflare's package signing key | Follow "Rotate the Cloudflare package signing key" in [AGENTS.md](AGENTS.md). Confirm the fingerprint against Cloudflare's announcement, then update `cloudflared_repo_gpg_fingerprint`, `cloudflared_repo_apt_key_checksum` and `cloudflared_repo_rpm_key_checksum` | The playbook |
| Move off `cloudflared service install` | Add the same token as a tunnel, and set `cloudflared_remove_legacy_service: true` | The playbook. See below |
| Push config changes only | nothing | `ansible-playbook -i inventory/linux.yml site.yml --tags cloudflared.tunnels --ask-vault-pass` |
| Remove everything | nothing | `ansible-playbook -i inventory/linux.yml site.yml -e cloudflared_state=absent --ask-vault-pass` |

Removing a tunnel from a host, or from every host, leaves it in Cloudflare. Delete it there
separately.

**Moving off `cloudflared service install`.** On Linux the role stops, disables and deletes
`cloudflared.service`, `cloudflared-update.service` and `cloudflared-update.timer` from
`/etc/systemd/system`. On Windows it removes the `Cloudflared` service. The old service stops
before the new one starts, so expect a short gap on that host. If the tunnel has several
replicas, move one at a time.

**Removing everything** with `cloudflared_state=absent`:

- On Linux it removes every managed unit, `/etc/cloudflared`, `/var/log/cloudflared`,
  `/etc/sysctl.d/90-cloudflared.conf`, the package or binary, the repository and key file, and
  the user and group.
- On Windows it removes every managed service, the config directory and the install directory.
- Keep `cloudflared_install_method` as it was when you installed. Only that method's files are
  removed.
- Kernel values already applied stay in effect until the next reboot.

## Troubleshooting

Start with `journalctl -u cloudflared-<name>` on Linux, or the tunnel's
`logs\cloudflared.log` on Windows.

| Symptom | Cause | Fix |
| --- | --- | --- |
| The log warns the ICMP proxy is disabled, or that the group ID is not in `ping_group_range` | `net.ipv4.ping_group_range` does not include the `cloudflared` group | Keep `cloudflared_icmp_proxy` and `cloudflared_sysctl_manage` on. In a container, set it on the host |
| The log warns it failed to increase the UDP receive buffer size | `net.core.rmem_max`/`wmem_max` are too low for QUIC | As above. In a container, set it on the host |
| The sysctl file is written but the values aren't applied | Running in a container, where `cloudflared_sysctl_apply: auto` skips applying | Set it on the host, or `cloudflared_sysctl_apply: true` if the container may change it |
| "Failed to get tunnel" or "Unauthorized" in the log | The token is wrong, revoked or cut short, or the credentials belong to another tunnel | Copy the token from the dashboard again, re-encrypt `cloudflared_tunnel_tokens` and rerun |
| "Check remotely managed tunnels have a well-formed token" | The token is not base64 JSON with `a`, `t` and `s` keys | Paste the full token. Whitespace is stripped for you |
| apt fails with "Conflicting values set for option Signed-By" | An older one-line `.list` file for the same repository | The role removes `/etc/apt/sources.list.d/cloudflared.list`. Remove any other duplicate by hand |
| The service start times out after 60 s | No route to the edge on 7844 | Open TCP and UDP 7844 to `region1`/`region2.v2.argotunnel.com`, or set `protocol: http2` if only TCP is allowed |
| `/ready` checks fail after 30 tries | As above, or a bad secret | Check the log. Raise `cloudflared_verify_retries` for slow links |
| "Two or more tunnels share a metrics address" | An explicit `metrics` clashes with another tunnel or a generated port | Give each tunnel its own port |
| "No SHA-256 is known for ..." | Binary install of an unpinned version, with the GitHub lookup off or unreachable | Set `cloudflared_binary_checksum` |
| dnf tasks fail on Fedora | `python3-libdnf5` is missing | Install it on the host |

## How secrets are kept safe

- **Nothing in git in plain text.** Tokens and credentials are `!vault` values in
  `group_vars/all.yml` or `host_vars/<host>.yml`, or come from an AAP credential.
  `.gitignore` blocks common secret file names.
- **A pre-commit check.** The `no-plaintext-tunnel-secrets` hook rejects any file in
  `group_vars/` or `host_vars/` that contains a plaintext tunnel token or `TunnelSecret`. CI
  runs the same check.
- **Checked without being shown.** Tokens must be base64 JSON with `a`, `t` and `s` keys.
  Credentials must have `AccountTag`, `TunnelSecret` and `TunnelID`. These checks run with
  `no_log: true`, so their task names say what is expected.
- **`no_log` wherever a secret is touched.** Loops run over the public tunnel list, and each
  task reads its secret from a separate internal fact.
- **Files, not environment variables.** cloudflared logs its environment at start-up, so
  `TUNNEL_TOKEN` would end up in the journal. Instead:
  - On Linux the secret is written to `/etc/cloudflared/<name>/token` or `credentials.json`,
    owned `root:root`, mode `0600`. systemd loads it with `LoadCredential=` into the unit's
    private credentials directory. The process only gets a path (`TUNNEL_TOKEN_FILE` or
    `TUNNEL_CRED_FILE`).
  - On Windows the secret is a file in the tunnel's directory, referenced by `token-file` or
    `credentials-file` in `config.yml`. Only SYSTEM, Administrators and that tunnel's service
    SID can read it.
- **Not on the command line either.** The service runs
  `--no-autoupdate --config <path> tunnel run` and nothing else.
- **Old secrets removed.** Switching a tunnel between a token and credentials deletes the file
  it no longer uses.

## Hardening

### Linux

The systemd unit comes from `templates/cloudflared.service.j2`. Molecule fails if
`systemd-analyze security` scores a unit above 2.0. A test run scored 1.3, and so did
`systemd-analyze security --offline=true` on systemd 262.

| Area | Directives | Stops |
| --- | --- | --- |
| Identity | `User=cloudflared`, `Group=cloudflared` (system account, `nologin`, no home) | Running as root |
| Privileges | `CapabilityBoundingSet=` (empty), `AmbientCapabilities=` (empty), `NoNewPrivileges=yes`, `RestrictSUIDSGID=yes` | Gaining capabilities, or escalating through setuid binaries |
| Secrets | `LoadCredential=`, `UMask=0077` | Secrets readable by other users or passed in the environment |
| Filesystem | `ProtectSystem=strict`, `ProtectHome=yes`, `PrivateTmp=yes` | Writing to the OS, reading home directories, shared `/tmp` attacks |
| Devices | `PrivateDevices=yes`, `DevicePolicy=closed` | Access to raw devices |
| Kernel | `ProtectKernelTunables=yes`, `ProtectKernelModules=yes`, `ProtectKernelLogs=yes`, `ProtectControlGroups=yes`, `ProtectClock=yes`, `ProtectHostname=yes` | Changing sysctls, loading modules, reading kernel logs, changing cgroups, the clock or the hostname |
| Processes | `ProtectProc=invisible`, `ProcSubset=pid`, `RemoveIPC=yes` | Seeing other processes, or leaving IPC objects behind |
| Namespaces and scheduling | `RestrictNamespaces=yes`, `RestrictRealtime=yes`, `LockPersonality=yes` | Container escapes through namespaces, CPU starvation, personality tricks |
| Memory | `MemoryDenyWriteExecute=yes` | Writable and executable memory (code injection) |
| Network | `RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX AF_NETLINK` | Other socket families (packet, Bluetooth and so on) |
| System calls | `SystemCallArchitectures=native`, `SystemCallFilter=@system-service`, `SystemCallFilter=~@privileged @resources`, `SystemCallErrorNumber=EPERM` | Calls outside a normal service's set, including privileged and resource-control calls |
| Updates | `--no-autoupdate` | The binary replacing itself outside change control |

Also on Linux:

- Repository signing keys are checked by SHA-256. On RPM the key is also checked by
  fingerprint before import. dnf checks every package's signature against it (`gpgcheck`).
  The repository metadata is not signature-checked (`repo_gpgcheck` is off), as in
  Cloudflare's own `.repo` file: Cloudflare signs it with a key it does not publish. It still
  arrives over HTTPS.
- Release binaries are checked against a SHA-256 before use. Checksums for the default version
  are pinned in the role. For other versions the role asks the GitHub API, which comes from the
  same place as the binary. That catches a broken download, not a tampered release, so pin
  `cloudflared_binary_checksum` yourself if that matters.
- Locally managed configs are checked with `cloudflared tunnel ingress validate` before they
  are written.

### Windows

| Control | Where | Effect |
| --- | --- | --- |
| `NT AUTHORITY\LocalService` | `tunnel_present.yml` | A minimal built-in account with no admin rights |
| Service SID type `unrestricted` | `tunnel_present.yml` | Each service has its own identity, `NT SERVICE\cloudflared-<name>`, to use in ACLs |
| Required privileges: `SeChangeNotifyPrivilege` only | `tunnel_present.yml` | Every other LocalService privilege is dropped |
| Inheritance removed on the config directory | `config_dir.yml` | `C:\ProgramData\cloudflared` doesn't inherit the `Users` read access from ProgramData |
| SYSTEM and Administrators full control | `config_dir.yml` | Only they, plus the tunnel's own SID, can read a tunnel's files (Molecule checks this) |
| Read access per tunnel, write to logs only | `tunnel_present.yml` | The service SID gets read and execute on its directory, and modify on `logs\` only |
| Versioned executables | `install.yml`, `prune.yml` | Each version is a new file (`cloudflared-<version>.exe`), so an upgrade never replaces a running binary. An old version is deleted once no `cloudflared-*` service points at it |
| SHA-256 check | `install.yml` | The download fails if the checksum doesn't match |

## Reference: variables, tunnel keys and tags

`roles/cloudflared/meta/argument_specs.yml` and `roles/cloudflared/defaults/main.yml` are the
source of truth.

### Lifecycle

| Variable | Default | Description |
| --- | --- | --- |
| `cloudflared_state` | `present` | `present` installs and configures. `absent` removes everything the role manages |

### Install

| Variable | Default | Description |
| --- | --- | --- |
| `cloudflared_install_method` | `package` | `package` (Cloudflare's signed apt or dnf repository) or `binary` (the GitHub release). Windows always uses the binary |
| `cloudflared_version` | `"2026.11.2"` | Exact release. `latest` is only valid with `package` on Linux |

### Repository

| Variable | Default | Description |
| --- | --- | --- |
| `cloudflared_repo_manage` | `true` | Configure the Cloudflare repository. Turn it off if something else manages it |
| `cloudflared_repo_base_url` | `https://pkg.cloudflare.com` | Repository base URL, or an internal mirror |
| `cloudflared_repo_gpg_fingerprint` | `CC94B39C77AE7342A68B89628A682D308D4E5E73` | Fingerprint the RPM signing key must match before import |
| `cloudflared_repo_apt_key_checksum` | `sha256:1bd95f4082b320d541bee351560fc2765aa9f9cd8efa4c9e32135e63f252721d` | Checksum of `cloudflare-main.gpg` |
| `cloudflared_repo_rpm_key_checksum` | `sha256:13cd7aecdf37b445eb5135e967c7913c7fd66f3bd7408a97630e2db257b86281` | Checksum of `cloudflare-ascii-pubkey.gpg` |

### Binary

| Variable | Default | Description |
| --- | --- | --- |
| `cloudflared_binary_base_url` | `https://github.com/cloudflare/cloudflared/releases/download` | Base URL of release binaries |
| `cloudflared_binary_checksum` | `""` | SHA-256 of the asset. Empty uses the pinned value, then the GitHub lookup |
| `cloudflared_binary_checksum_lookup` | `true` | Ask the GitHub API, once from your machine, for versions the role doesn't pin |

### Account and paths

| Variable | Default | Description |
| --- | --- | --- |
| `cloudflared_user` | `cloudflared` | Linux account the tunnels run as |
| `cloudflared_group` | `cloudflared` | Linux group the tunnels run as |
| `cloudflared_config_dir` | `/etc/cloudflared` | Linux directory with one subdirectory per tunnel |

### Tunnels

| Variable | Default | Description |
| --- | --- | --- |
| `cloudflared_tunnels` | `[]` | Tunnels to manage. See [Tunnel keys](#tunnel-keys) |
| `cloudflared_tunnel_tokens` | `{}` | Tokens keyed by tunnel name, as a dict or JSON string |
| `cloudflared_tunnel_credentials` | `{}` | Credentials JSON keyed by tunnel name, as a dict or JSON string |
| `cloudflared_tunnel_defaults` | `{protocol: auto, loglevel: info, edge_ip_version: auto, grace_period: 30s, post_quantum: true}` | Settings every tunnel inherits. Keys you leave out keep these values |
| `cloudflared_metrics_base_port` | `20241` | First port for tunnels without `metrics` |
| `cloudflared_purge_unmanaged_tunnels` | `false` | Remove tunnels this role created that are no longer listed |
| `cloudflared_remove_legacy_service` | `false` | Remove the service (and Linux update timer) from `cloudflared service install` |

### Service behaviour

| Variable | Default | Description |
| --- | --- | --- |
| `cloudflared_service_wait` | `true` | Linux: wait for each tunnel to tell systemd it is connected before moving on |
| `cloudflared_verify_ready` | `true` | Poll each enabled tunnel's `/ready` until it returns 200 |
| `cloudflared_verify_retries` | `30` | Number of `/ready` polls before failing |
| `cloudflared_verify_delay` | `2` | Seconds between polls |

### systemd (Linux)

| Variable | Default | Description |
| --- | --- | --- |
| `cloudflared_systemd_timeout_start_sec` | `60` | Seconds systemd waits for the first edge connection |
| `cloudflared_systemd_timeout_stop_sec` | `45` | Seconds systemd waits for a clean stop. Keep it above the grace period |
| `cloudflared_systemd_restart_sec` | `5` | Seconds between restarts after a failure |
| `cloudflared_systemd_limit_nofile` | `65536` | Open file limit per tunnel |
| `cloudflared_log_to_file` | `false` | Also write rotating logs to `/var/log/cloudflared/<name>` |

### Kernel (Linux)

| Variable | Default | Description |
| --- | --- | --- |
| `cloudflared_sysctl_manage` | `true` | Manage the settings below |
| `cloudflared_udp_buffer_size` | `7500000` | Minimum `net.core.rmem_max` and `net.core.wmem_max`. Larger existing values are kept |
| `cloudflared_icmp_proxy` | `true` | Widen `net.ipv4.ping_group_range` to include the `cloudflared` group, so tunnels can proxy ICMP |
| `cloudflared_sysctl_apply` | `auto` | Apply now: `true`, `false` or `auto`. `auto` skips containers |

The settings are saved in `/etc/sysctl.d/90-cloudflared.conf` and applied with `systemd-sysctl`
before tunnels start.

### Windows

| Variable | Default | Description |
| --- | --- | --- |
| `cloudflared_windows_install_dir` | `C:\Program Files\cloudflared` | Holds the versioned executables |
| `cloudflared_windows_config_dir` | `C:\ProgramData\cloudflared` | One subdirectory per tunnel |
| `cloudflared_windows_service_account` | `NT AUTHORITY\LocalService` | Account the services run as |
| `cloudflared_windows_service_privileges` | `[SeChangeNotifyPrivilege]` | The only privileges each service keeps |
| `cloudflared_windows_start_mode` | `delayed` | `auto`, `delayed` or `manual` for enabled services |

Windows services restart 5 s, 15 s and 60 s after a failure, and the counter resets after one
day. These values are fixed.

### Tunnel keys

| Key | Type | Default | Description |
| --- | --- | --- | --- |
| `name` | str | required | Short name used in `cloudflared-<name>`. Lower-case letters, digits, `.`, `-`, `_`; at most 63 characters; unique |
| `state` | str | `present` | `present` or `absent`. `absent` stops the service and removes its files |
| `enabled` | bool | `true` | `false` keeps the configuration but stops and disables the service |
| `token` | str | from `cloudflared_tunnel_tokens` | Token of a remotely managed tunnel. Prefer `cloudflared_tunnel_tokens` |
| `tunnel_id` | str | `TunnelID` from the credentials | UUID of a locally managed tunnel |
| `credentials` | raw | from `cloudflared_tunnel_credentials` | Credentials JSON, as a dict or a string. Prefer `cloudflared_tunnel_credentials` |
| `ingress` | list of dict | none | Ingress rules of a locally managed tunnel. The last rule must match everything |
| `origin_request` | dict | none | Default `originRequest` settings for every ingress rule |
| `warp_routing` | bool | none | Allow private network traffic from WARP clients (locally managed only) |
| `metrics` | str | `127.0.0.1:<base port + index>` | Address of the metrics and `/ready` endpoint |
| `protocol` | str | `auto` | `auto`, `quic` or `http2` |
| `loglevel` | str | `info` | `debug`, `info`, `warn`, `error` or `fatal` |
| `edge_ip_version` | str | `auto` | `auto`, `"4"` or `"6"` |
| `region` | str | empty (global) | Keep edge connections in one region, for example `us` |
| `grace_period` | str | `30s` | Time to drain connections on shutdown |
| `post_quantum` | bool | `true` | Require post-quantum key agreement. Needs QUIC, so set `false` on tunnels with `protocol: http2` |
| `tags` | dict | none | Key/value tags reported with the connector (`tag:` in config) |
| `extra_config` | dict | none | Further `config.yml` settings, merged last |

The defaults for `protocol` through `post_quantum` come from `cloudflared_tunnel_defaults`.

### Tags

Every task carries `cloudflared`, one component tag, and one or more of `install`,
`configure` and `deploy`. Fact gathering, the platform check, loading the OS settings,
validation and "Record which binary the services run" are tagged `always`, so they run
whatever you select. Removal carries only `cloudflared` and `cloudflared.remove`.

| Tag | Covers |
| --- | --- |
| `always` | Fact gathering, the platform check, platform vars, all of `validate.yml`, recording the binary path |
| `cloudflared` | Everything below |
| `cloudflared.install` | Repository, package or binary, service account (Linux); executable download and pruning (Windows) |
| `cloudflared.sysctl` | Kernel settings (Linux) |
| `cloudflared.service` | Retiring the `cloudflared service install` service |
| `cloudflared.configure` | The top-level configuration directory (and its ACL on Windows). `cloudflared.tunnels` runs it too, because tunnel directories rely on its permissions |
| `cloudflared.tunnels` | Per-tunnel config, secrets and services; absent tunnels; purge |
| `cloudflared.verify` | `/ready` checks |
| `cloudflared.remove` | Removal when `cloudflared_state: absent` (no `install`/`configure`/`deploy` tag) |
| `install` | `cloudflared.install` tasks |
| `configure` | `cloudflared.sysctl`, `cloudflared.service`, `cloudflared.configure`, `cloudflared.tunnels` |
| `deploy` | `cloudflared.tunnels`, `cloudflared.verify` |

## Repository

```text
.
├── AGENTS.md                       # Guidance for coding agents working on this repo
├── README.md                       # This file
├── LICENSE                         # MIT
├── ansible.cfg                     # Roles and collections paths, SSH settings
├── site.yml                        # Linux play (become) and Windows play
├── collections/requirements.yml    # Runtime collections
├── inventory/
│   ├── linux.yml                   # Linux hosts and connection settings
│   └── windows.yml                 # Windows hosts and WinRM settings
├── group_vars/
│   └── all.yml                     # Settings every host shares, encrypted tokens
├── host_vars/
│   └── tunnel-01.example.com.yml   # One file per host
├── .github/workflows/ci.yml        # Linters and the Molecule matrix
├── .pre-commit-config.yaml         # Linters and the plaintext secret check
├── .ansible-lint                   # Production profile, strict
├── .yamllint
├── .gitignore
└── roles/cloudflared/
    ├── defaults/main.yml           # Defaults you can change
    ├── meta/argument_specs.yml     # Typed inputs, the source of truth
    ├── meta/main.yml               # Galaxy metadata
    ├── vars/                       # Platforms, assets, pinned checksums, per-OS paths
    ├── tasks/main.yml              # Facts, vars, validation, OS dispatch
    ├── tasks/validate.yml          # Platform, version, name, secret and ingress checks
    ├── tasks/checksum.yml          # Find the release SHA-256
    ├── tasks/linux/                # Install, account, sysctl, legacy, tunnels, purge, verify, remove
    ├── tasks/windows/              # Install, config dir, tunnels, purge, prune, verify, remove
    ├── templates/                  # systemd unit, config.yml, apt source, sysctl
    ├── handlers/main.yml           # systemd reload, sysctl apply
    └── molecule/                   # default, binary and windows scenarios, shared resources
```

Before changing anything, read [AGENTS.md](AGENTS.md): it has the standards, the common changes
and the checks that must pass.

MIT licence. See [LICENSE](LICENSE).
