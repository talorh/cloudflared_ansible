# cloudflared with Ansible

[![CI](https://github.com/talorh/cloudflared_ansible/actions/workflows/ci.yml/badge.svg)](https://github.com/talorh/cloudflared_ansible/actions/workflows/ci.yml)
![Licence: MIT](https://img.shields.io/badge/licence-MIT-blue)

Install cloudflared and run any number of Cloudflare Tunnels on Linux and Windows hosts, from
your own machine or from Ansible Automation Platform (AAP). Each tunnel runs as its own
locked-down service, `cloudflared-<name>`.

> **Not a Cloudflare product, and not supported by Cloudflare.** Please don't open Cloudflare
> support tickets about it; use GitHub Issues here. See the [Disclaimer](#disclaimer). For
> cloudflared itself, see
> [Cloudflare's documentation](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/).

## How it works

```mermaid
%%{init: {'themeVariables': {'background': 'transparent'}}}%%
flowchart TB
    subgraph people["👥 Users"]
        browser(["🌐 Browser<br/><small>any device · no client</small>"])
        device(["💻 Managed laptop<br/><small>Cloudflare One Client (WARP)</small>"])
    end

    idp[/"🔑 Identity provider<br/><small>Entra ID · Okta · Google</small>"/]

    subgraph cf["☁️ Cloudflare global network"]
        subgraph pubapps["Published applications"]
            access["🔒 Access<br/><small>DNS · WAF · SSO login</small>"]
            tw[["Tunnel <b>web</b><br/><small>public hostname<br/>app.example.com</small>"]]
        end
        subgraph privnet["Private network · replaces the VPN"]
            gateway["🛡️ Gateway<br/><small>network policy · device posture</small>"]
            tc[["Tunnel <b>corp</b><br/><small>CIDR route 10.0.0.0/16<br/>hostname route wiki.corp.example</small>"]]
        end
    end

    subgraph lan["🏢 Your network · 10.0.0.0/16 · outbound connections only"]
        subgraph vm1["🐧 vm1 · Debian"]
            c1["cloudflared-web<br/><small>systemd · LoadCredential</small>"]
            a1[("app :8080")]
        end
        subgraph vm2["🐧 vm2 · RHEL · Satellite client"]
            c2["cloudflared-web"]
            c3["cloudflared-corp"]
            a2[("app :8080")]
        end
        subgraph win1["🪟 win1 · Windows Server"]
            c4["cloudflared-corp<br/><small>LocalService · service SID</small>"]
        end
        sat[("Red Hat Satellite 6<br/><small>optional · syncs Cloudflare's repo</small>")]
        subgraph priv["Private services · no cloudflared"]
            ssh[("SSH :22")]
            rdp[("RDP :3389")]
            wiki[("wiki :443")]
        end
    end

    subgraph sources["🌍 Internet downloads"]
        repo[("pkg.cloudflare.com<br/><small>signed apt and dnf repo · default</small>")]
        gh[("GitHub releases<br/><small>Windows · binary method</small>")]
    end

    ansible{{"⚙️ Ansible or AAP<br/><small>site.yml · Vault secrets</small>"}}

    browser -->|HTTPS| access
    device ==>|"WARP · TCP · UDP · ICMP"| gateway
    idp -. SSO .- access
    idp -. "identity · enrolment" .- gateway
    access --> tw
    gateway --> tc
    tw -. ":7844" .- c1
    tw -. ":7844" .- c2
    tc -. ":7844" .- c3
    tc -. ":7844" .- c4
    c1 --> a1
    c2 --> a2
    c3 --> priv
    c4 --> priv
    lan -. "SSH · WinRM" .- ansible
    vm1 -. "apt over HTTPS" .- repo
    vm2 -. "dnf · repo enabled" .- sat
    sat -. "sync" .- repo
    win1 -. "SHA-256 checked" .- gh

    classDef user fill:#1e293b,stroke:#0f172a,color:#ffffff
    classDef idpNode fill:#e0f2fe,stroke:#0284c7,color:#075985
    classDef edgeNode fill:#f38020,stroke:#c2410c,color:#ffffff,font-weight:bold
    classDef tunnel fill:#ffffff,stroke:#f38020,stroke-width:2px,color:#9a3412
    classDef connector fill:#fb923c,stroke:#c2410c,color:#ffffff
    classDef winConnector fill:#0078d4,stroke:#005a9e,color:#ffffff
    classDef app fill:#ecfdf5,stroke:#10b981,color:#065f46
    classDef ctrl fill:#ede9fe,stroke:#7c3aed,color:#4c1d95
    classDef pkg fill:#f1f5f9,stroke:#475569,color:#1e293b
    classDef optional fill:#ffffff,stroke:#94a3b8,stroke-dasharray:4 3,color:#475569

    class browser,device user
    class idp idpNode
    class access,gateway edgeNode
    class tw,tc tunnel
    class c1,c2,c3 connector
    class c4 winConnector
    class a1,a2,ssh,rdp,wiki app
    class ansible ctrl
    class repo,gh pkg
    class sat optional

    style people fill:transparent,stroke:#94a3b8,color:#64748b
    style cf fill:transparent,stroke:#f38020,stroke-width:2px,color:#f38020
    style pubapps fill:transparent,stroke:#fdba74,color:#f38020
    style privnet fill:transparent,stroke:#fdba74,color:#f38020
    style lan fill:transparent,stroke:#64748b,stroke-width:2px,color:#64748b
    style vm1 fill:transparent,stroke:#94a3b8,color:#64748b
    style vm2 fill:transparent,stroke:#94a3b8,color:#64748b
    style win1 fill:transparent,stroke:#60a5fa,color:#3b82f6
    style priv fill:transparent,stroke:#86efac,stroke-dasharray:4 3,color:#10b981
    style sources fill:transparent,stroke:#94a3b8,color:#64748b

    linkStyle 0 stroke:#1e293b,stroke-width:2px
    linkStyle 1 stroke:#1e293b,stroke-width:3px
    linkStyle 2,3 stroke:#0284c7,stroke-width:1.5px,stroke-dasharray:3 3
    linkStyle 4,5 stroke:#f38020,stroke-width:2px
    linkStyle 6,7,8,9 stroke:#f38020,stroke-width:2px,stroke-dasharray:6 4
    linkStyle 10,11,12,13 stroke:#10b981,stroke-width:2px
    linkStyle 14 stroke:#7c3aed,stroke-width:1.5px
    linkStyle 15,18 stroke:#475569,stroke-width:1.5px
    linkStyle 16,17 stroke:#94a3b8,stroke-width:1.5px,stroke-dasharray:2 4
```

Users reach your network two ways, through the same connectors:

- **Published applications:** a browser reaches `app.example.com` through tunnel `web`. An Access
  application in front of it can require an SSO login. Nothing is installed on the user's device.
- **Private network, replacing a VPN:** devices running the Cloudflare One Client (WARP) reach
  any TCP, UDP or ICMP service in `10.0.0.0/16`, or `wiki.corp.example`, through tunnel `corp`.
  Gateway checks identity and device posture first. The target hosts don't run cloudflared.

The role installs and runs the connectors. You set up the rest in Cloudflare: public hostnames,
CIDR and hostname routes, Split Tunnels, device enrolment, and Access and Gateway policies. The
role needs no extra setting for private routing; `ping` and `traceroute` need
`cloudflared_icmp_proxy`, which is on by default. A locally managed tunnel used only for private
routing still needs one ingress rule: `- service: http_status:404`.

- **One tunnel on several hosts:** give each host the same token. Each is a replica, as `corp`
  is on vm2 and win1.
- **Several tunnels on one host:** list them all. Each gets its own service, config, secret and
  metrics port, as on vm2.
- **Hosts without cloudflared:** point ingress rules or a private route at their LAN address.
- **Where the package comes from:** by default each Linux host adds Cloudflare's repository and
  downloads from `pkg.cloudflare.com` over the internet, as vm1 does. If your hosts are
  registered to Red Hat Satellite 6 and it syncs Cloudflare's repository, set
  `cloudflared_package_source: host`: the role removes Cloudflare's repository and dnf installs
  from the Satellite repository the host already has enabled, as vm2 does. Ansible never
  contacts Satellite. Windows hosts, and `cloudflared_install_method: binary`, download from
  GitHub.

Connections are outbound only, so no host needs an inbound rule or public IP.

A tunnel with a token is **remotely managed**: you set its hostnames in the Cloudflare
dashboard. A tunnel with credentials JSON and `ingress` rules is **locally managed**: the role
writes the rules into `config.yml` and, on Linux, checks them with
`cloudflared tunnel ingress validate`.

## Requirements

| Where | Needs |
| --- | --- |
| Control node or AAP | ansible-core 2.16+, `collections/requirements.yml`. For Windows: `pywinrm`, plus Kerberos support if used |
| Linux hosts | A supported distribution, systemd 249+, Python 3, `become`. Fedora also needs `python3-libdnf5` |
| Windows hosts | Build 17763+, WinRM over HTTPS (5986) |
| Cloudflare | A token per remotely managed tunnel, or credentials JSON per locally managed one |

| Platform | Versions |
| --- | --- |
| Debian | 12, 13 |
| Ubuntu | 22.04, 24.04, 26.04 |
| RHEL, Rocky Linux, AlmaLinux, CentOS Stream | 9, 10 |
| Fedora | 43, 44, 45 |
| Windows | Server 2019+, Windows 10 1809+ |

Architectures: Linux x86_64, aarch64, armv7l, armv6l, i386/i686; Windows x86_64, i386, arm64
(runs the x64 build under emulation).

Hosts must reach:

| Destination | Port | When |
| --- | --- | --- |
| `region1.v2.argotunnel.com`, `region2.v2.argotunnel.com` | TCP and UDP 7844 | Always |
| `us-region1.v2.argotunnel.com`, `us-region2.v2.argotunnel.com` | TCP and UDP 7844 | `region: us` |
| `pkg.cloudflare.com` or your mirror | TCP 443 | Package install, unless `cloudflared_package_source: host` |
| `github.com`, `*.githubusercontent.com` | TCP 443 | Binary install, and always on Windows |

See Cloudflare's [firewall guide](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/configure-tunnels/tunnel-with-firewall/)
for SNI-filtering firewalls.

## Quick start

1. Install the collections:

   ```bash
   ansible-galaxy collection install -r collections/requirements.yml -p collections
   ```

2. Add hosts to `inventory/linux.yml` (`cloudflared_linux`) or `inventory/windows.yml`
   (`cloudflared_windows`). Inventories hold connection settings only. Shared settings go in
   `group_vars/all.yml`, per-host ones in `host_vars/<host>.yml`. A host's list replaces the
   shared list; lists are not merged.

3. List your tunnels in `group_vars/all.yml`:

   ```yaml
   cloudflared_tunnels:
     - name: example-com
   ```

4. Encrypt the tokens, a JSON object keyed by tunnel name, and paste the output over
   `cloudflared_tunnel_tokens: {}`:

   ```bash
   ansible-vault encrypt_string --stdin-name cloudflared_tunnel_tokens
   # {"example-com": "<token>"}   then Ctrl-D twice
   ```

   Do the same with `cloudflared_tunnel_credentials` for locally managed tunnels:
   `{"intranet": {"AccountTag": "...", "TunnelID": "...", "TunnelSecret": "..."}}`.

5. Run it. A second run should report `changed=0`.

   ```bash
   ansible-playbook -i inventory/linux.yml site.yml --ask-vault-pass
   ```

6. Check a tunnel:

   ```bash
   systemctl status cloudflared-<name>
   curl -fsS http://127.0.0.1:20241/ready
   ```

   On Windows: `Get-Service cloudflared-*` and
   `C:\ProgramData\cloudflared\<name>\logs\cloudflared.log`.

Adding the role to a larger project with an AI coding agent? Point the agent at
[roles/cloudflared/AGENTS.md](roles/cloudflared/AGENTS.md). It covers keeping tunnel secrets out of
Git and chat logs, and calling the role from your own playbooks and inventory.

## Tunnel examples

```yaml
cloudflared_tunnel_defaults:
  loglevel: warn

cloudflared_tunnels:
  - name: example-com                 # remotely managed, token from cloudflared_tunnel_tokens

  - name: intranet                    # locally managed, credentials from cloudflared_tunnel_credentials
    tunnel_id: 11111111-2222-4333-8444-555555555555
    ingress:
      - hostname: wiki.intranet.example.net
        service: http://127.0.0.1:8080
      - service: http_status:404      # last rule must match everything

  - name: example-org
    protocol: http2
    post_quantum: false               # post-quantum needs QUIC
    metrics: 127.0.0.1:20250
    extra_config:                     # any cloudflared config key, merged last
      retries: 10

  - name: paused
    enabled: false                    # keep files, stop the service

  - name: old-site
    state: absent                     # stop the service and remove its files
```

A tunnel without `metrics` gets `cloudflared_metrics_base_port` plus its position in the list,
so reordering the list moves ports. `host_vars/tunnel-01.example.com.yml` has a fuller example.

## Running from AAP

- **Project:** this repository. Sync installs the collections.
- **Execution environment:** bring your own, with ansible-core 2.16+, `ansible.windows` and
  `pywinrm`.
- **Inventory:** two "Sourced from a Project" sources, `inventory/linux.yml` and
  `inventory/windows.yml`.
- **Secrets:** a Vault credential, or a custom credential type. The secret variables accept a
  JSON string, so one field is enough:

  ```yaml
  # Input configuration
  fields:
    - {id: tunnel_tokens, type: string, label: Tunnel tokens (JSON), secret: true, multiline: true}
  required: [tunnel_tokens]
  # Injector configuration
  extra_vars:
    cloudflared_tunnel_tokens: "{{ tunnel_tokens }}"
  ```

`site.yml` has no `serial`. Add `serial: 1` to restart replicas one at a time.

## Common tasks

| To | Do |
| --- | --- |
| Rotate a token | Re-encrypt `cloudflared_tunnel_tokens` and run. The service restarts |
| Remove tunnels dropped from the list | `cloudflared_purge_unmanaged_tunnels: true`. Only touches services this role created |
| Replace `cloudflared service install` | Add the same token as a tunnel and set `cloudflared_remove_legacy_service: true`. Expect a short gap |
| Upgrade cloudflared | Run again. With `cloudflared_version: latest` each run installs the newest release |
| Hold a release | Set `cloudflared_version` to an exact release. Cloudflare only supports releases less than a year older than the newest. With the package method this needs Satellite or a mirror, as Cloudflare's repository only keeps the newest. With Satellite you can instead keep `latest` and hold the release in the content view |
| Install from Satellite | Sync Cloudflare's repository into a Satellite product with Cloudflare's signing key attached, then set `cloudflared_package_source: host`. Add `cloudflared_package_enablerepo` if the repository is off by default |
| Push config only | `--tags cloudflared.tunnels` |
| Remove everything | `-e cloudflared_state=absent`, with the same `cloudflared_install_method` as the install |

Removing a tunnel from hosts leaves it in Cloudflare. Delete it there separately.

## Troubleshooting

Start with `journalctl -u cloudflared-<name>`, or `logs\cloudflared.log` on Windows.

| Symptom | Fix |
| --- | --- |
| "well-formed token" check fails | Paste the full token. It must be base64 JSON with `a`, `t` and `s` keys |
| "protocol http2, which cannot carry post-quantum" | Set `post_quantum: false` on that tunnel, or use `quic`/`auto` |
| Service start times out, or `/ready` fails | Open TCP and UDP 7844 to the edge. TCP only: `protocol: http2`, `post_quantum: false`. Slow links: raise `cloudflared_verify_retries` |
| "Unauthorized" or "Failed to get tunnel" | Wrong, revoked or truncated token, or credentials for another tunnel |
| UDP buffer or ICMP proxy warnings | Keep `cloudflared_sysctl_manage` on. In a container, set the sysctls on the host |
| apt "Conflicting values set for option Signed-By" | Remove the duplicate `.list` file for the Cloudflare repository |
| "Two or more tunnels share a metrics address" | Give each tunnel its own `metrics` port |
| "No SHA-256 is known for ..." | Set `cloudflared_binary_checksum` |
| dnf fails on Fedora | Install `python3-libdnf5` |

## Security

- **Secrets:** `!vault` values or an AAP credential, never plaintext in git. The
  `no-plaintext-tunnel-secrets` pre-commit hook and CI enforce this. Every task that touches a
  secret uses `no_log`.
- **No secrets in the environment or argv**, because cloudflared logs its environment. On Linux
  the secret is a `root:root 0600` file loaded with `LoadCredential=`. The service only gets a
  path. On Windows only SYSTEM, Administrators and the tunnel's service SID can read it.
- **Linux service:** runs as the `cloudflared` system user with no capabilities, a read-only
  OS, private `/tmp` and devices, and a `@system-service` syscall filter. `systemd-analyze
  security` scores it 1.3; Molecule fails above 2.0. See `templates/cloudflared.service.j2`.
- **Windows service:** `LocalService` with a per-service SID and only `SeChangeNotifyPrivilege`.
  The config directory doesn't inherit ACLs. Each version installs as a new
  `cloudflared-<version>.exe`, so upgrades never replace a running binary.
- **Downloads:** repository keys are checked by SHA-256, and on RPM also by fingerprint.
  Binaries are checked against a SHA-256 pinned in the role. For newer releases the role asks
  the GitHub API, which only catches a broken download; set an exact `cloudflared_version` and
  `cloudflared_binary_checksum` if that matters.
- **Installing from Satellite (`cloudflared_package_source: host`):** the role can't check the
  repository key itself, so on Red Hat family hosts it fails before installing unless dnf checks
  package signatures (`gpgcheck`) for every repository that offers cloudflared. apt checks the
  repository's signature unless the source is marked `trusted=yes`; the role doesn't check for
  that.
- `--no-autoupdate` is always set.

## Variables

`roles/cloudflared/meta/argument_specs.yml` is the source of truth.

| Variable | Default | Description |
| --- | --- | --- |
| `cloudflared_state` | `present` | `absent` removes everything the role manages |
| `cloudflared_install_method` | `package` | `package` (Cloudflare's apt/dnf repository) or `binary`. Windows always uses the binary |
| `cloudflared_version` | `latest` | `latest` or an exact release such as `2026.12.0`. For the binary, `latest` is looked up on GitHub from the controller |
| `cloudflared_package_source` | `cloudflare` | `cloudflare` adds Cloudflare's repository (or the mirror below). `host` installs from repositories the host already has, such as Satellite, and removes Cloudflare's. Not used by the binary method or on Windows |
| `cloudflared_package_enablerepo` | `[]` | Repository IDs or globs to enable for the install. dnf with `host` only |
| `cloudflared_repo_base_url` | `https://pkg.cloudflare.com` | Cloudflare's repository, or a mirror with the same layout |
| `cloudflared_repo_gpg_fingerprint` | `CC94B39C77AE7342A68B89628A682D308D4E5E73` | RPM signing key fingerprint |
| `cloudflared_repo_apt_key_checksum` | `sha256:1bd95f4082b320d541bee351560fc2765aa9f9cd8efa4c9e32135e63f252721d` | Checksum of `cloudflare-main.gpg` |
| `cloudflared_repo_rpm_key_checksum` | `sha256:13cd7aecdf37b445eb5135e967c7913c7fd66f3bd7408a97630e2db257b86281` | Checksum of `cloudflare-ascii-pubkey.gpg` |
| `cloudflared_binary_base_url` | `https://github.com/cloudflare/cloudflared/releases/download` | Release binary URL |
| `cloudflared_binary_checksum` | `""` | SHA-256 of the asset. Empty uses the pinned value, then the GitHub lookup |
| `cloudflared_binary_checksum_lookup` | `true` | Ask the GitHub API which release is newest, and for checksums the role doesn't pin |
| `cloudflared_user` | `cloudflared` | Linux account the tunnels run as |
| `cloudflared_group` | `cloudflared` | Linux group the tunnels run as |
| `cloudflared_config_dir` | `/etc/cloudflared` | Linux config directory, one subdirectory per tunnel |
| `cloudflared_tunnels` | `[]` | Tunnels to manage. See [Tunnel keys](#tunnel-keys) |
| `cloudflared_tunnel_tokens` | `{}` | Tokens keyed by tunnel name, dict or JSON string |
| `cloudflared_tunnel_credentials` | `{}` | Credentials JSON keyed by tunnel name, dict or JSON string |
| `cloudflared_tunnel_defaults` | `{protocol: auto, loglevel: info, edge_ip_version: auto, grace_period: 30s, post_quantum: true}` | Settings every tunnel inherits |
| `cloudflared_metrics_base_port` | `20241` | First port for tunnels without `metrics` |
| `cloudflared_purge_unmanaged_tunnels` | `false` | Remove role-created tunnels no longer listed |
| `cloudflared_remove_legacy_service` | `false` | Remove the `cloudflared service install` service and update timer |
| `cloudflared_service_wait` | `true` | Linux: wait for systemd to report each tunnel connected |
| `cloudflared_verify_ready` | `true` | Poll each enabled tunnel's `/ready` |
| `cloudflared_verify_retries` | `30` | `/ready` polls before failing |
| `cloudflared_verify_delay` | `2` | Seconds between polls |
| `cloudflared_systemd_timeout_start_sec` | `60` | Seconds to wait for the first edge connection |
| `cloudflared_systemd_timeout_stop_sec` | `45` | Seconds to wait for a clean stop. Keep above the grace period |
| `cloudflared_systemd_restart_sec` | `5` | Seconds between restarts after a failure |
| `cloudflared_systemd_limit_nofile` | `65536` | Open file limit per tunnel |
| `cloudflared_log_to_file` | `false` | Also log to `/var/log/cloudflared/<name>` |
| `cloudflared_sysctl_manage` | `true` | Manage the kernel settings below, in `/etc/sysctl.d/90-cloudflared.conf` |
| `cloudflared_udp_buffer_size` | `7500000` | Minimum `net.core.rmem_max`/`wmem_max`. Larger values are kept |
| `cloudflared_icmp_proxy` | `true` | Add the `cloudflared` group to `net.ipv4.ping_group_range` |
| `cloudflared_sysctl_apply` | `auto` | Apply now: `true`, `false` or `auto` (skips containers) |
| `cloudflared_windows_install_dir` | `C:\Program Files\cloudflared` | Versioned executables |
| `cloudflared_windows_config_dir` | `C:\ProgramData\cloudflared` | One subdirectory per tunnel |
| `cloudflared_windows_service_account` | `NT AUTHORITY\LocalService` | Service account |
| `cloudflared_windows_service_privileges` | `[SeChangeNotifyPrivilege]` | The only privileges each service keeps |
| `cloudflared_windows_start_mode` | `delayed` | `auto`, `delayed` or `manual` |

### Tunnel keys

| Key | Type | Default | Description |
| --- | --- | --- | --- |
| `name` | str | required | Service name suffix. Lower-case letters, digits, `.`, `-`, `_`; at most 63 characters; unique |
| `state` | str | `present` | `present` or `absent` |
| `enabled` | bool | `true` | `false` stops and disables the service, keeping its files |
| `token` | str | from `cloudflared_tunnel_tokens` | Remotely managed token. Must be `!vault` |
| `tunnel_id` | str | `TunnelID` from the credentials | Locally managed tunnel UUID |
| `credentials` | raw | from `cloudflared_tunnel_credentials` | Credentials JSON, dict or string |
| `ingress` | list of dict | none | Locally managed ingress rules. The last must match everything |
| `origin_request` | dict | none | Default `originRequest` for every rule |
| `metrics` | str | `127.0.0.1:<base port + index>` | Metrics and `/ready` address |
| `protocol` | str | `auto` | `auto`, `quic` or `http2` |
| `loglevel` | str | `info` | `debug`, `info`, `warn`, `error` or `fatal` |
| `edge_ip_version` | str | `auto` | `auto`, `"4"` or `"6"` |
| `region` | str | global | For example `us` |
| `grace_period` | str | `30s` | Drain time on shutdown |
| `post_quantum` | bool | `true` | Require post-quantum key agreement. Needs QUIC |
| `tags` | dict | none | Tags reported with the connector |
| `extra_config` | dict | none | Further `config.yml` settings, merged last |

`protocol` through `post_quantum` default from `cloudflared_tunnel_defaults`.

### Tags

| Tag | Covers |
| --- | --- |
| `cloudflared` | Everything |
| `cloudflared.install` | Repository, package or binary, service account |
| `cloudflared.sysctl` | Kernel settings (Linux) |
| `cloudflared.service` | Retiring the `cloudflared service install` service |
| `cloudflared.configure` | Top-level config directory and its ACL |
| `cloudflared.tunnels` | Per-tunnel config, secrets and services, absent tunnels, purge |
| `cloudflared.verify` | `/ready` checks |
| `cloudflared.remove` | Removal when `cloudflared_state: absent` |
| `install`, `configure`, `deploy` | Grouped by phase |

Facts, platform checks and validation are tagged `always`.

## Disclaimer

This is an unofficial, community-maintained project. It is **not** an official
Cloudflare product, and it is **not supported by Cloudflare** (including
Cloudflare Support and Customer Success). Please don't open Cloudflare support
tickets about this repository. Use GitHub Issues here instead.

All code and information provided in this repository is made available on an
"as-is" basis with the express understanding that Cloudflare has no obligation
to monitor, control, maintain or otherwise update the materials. Your use of
this repository is at your own discretion and risk. Cloudflare makes no claims
or promises about the quality, accuracy, or reliability of the code, or its
safety or security. Cloudflare is not liable to you for any loss or damage that
might arise from your use of this repository.

"Cloudflare" and "cloudflared" are trademarks of Cloudflare, Inc. This project
is not affiliated with or endorsed by Cloudflare, Inc.

## Contributing

Read [AGENTS.md](AGENTS.md) for the standards and the checks that must pass. Molecule runs
locally only; CI runs the linters and syntax checks.

## Licence

- This role: MIT. See [LICENSE](LICENSE).
- cloudflared: Apache 2.0, from [cloudflare/cloudflared](https://github.com/cloudflare/cloudflared).
  The role downloads it from Cloudflare's repository or GitHub releases on each host. This
  repository does not contain or redistribute it.
