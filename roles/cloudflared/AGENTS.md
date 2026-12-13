# AGENTS.md: using this role in another project

Instructions for coding agents that add this role to a broader Ansible
project: an existing playbook repository, a set of roles, or an Ansible
Automation Platform (AAP) project. This file lives inside the role so it
travels with any copy.

If you are changing the role in its own repository
(<https://github.com/talorh/cloudflared_ansible>), follow the root `AGENTS.md`
there instead. Humans should read the repository's `README.md`.

## Secrets come first

A tunnel token or credentials JSON lets anyone who holds it run a connector for
that tunnel and receive its traffic. Treat a leak as a compromise: rotate the
token in Cloudflare, don't just delete the commit.

Rules, in order of importance:

1. **Never write a plaintext token or credentials JSON into the host
   project.** Not in inventory, `group_vars`, `host_vars`, a playbook, a
   README, a commit message, a PR description or a script. Tokens are base64
   JSON starting `eyJhIjo`; credentials JSON contains `TunnelSecret`. If you
   see either unencrypted in a file you are about to write or commit, stop.
2. **Never ask the user to paste a token into the chat**, and never print one:
   no `ansible-vault view`, `decrypt` or `debug: var=` on a secret, and no
   `cat` of a vault password file. Tell the user to run
   `ansible-vault encrypt_string` themselves (below) and paste the encrypted
   block into the file.
3. **Pass secrets only through `cloudflared_tunnel_tokens` and
   `cloudflared_tunnel_credentials`**, from one of:
   - inline `!vault` values in the host project's `group_vars` or `host_vars`,
   - an AAP Vault credential or a custom credential type that injects them
     as extra vars (both accept a JSON string),
   - a lookup into the host project's existing secret store (HashiCorp Vault,
     CyberArk, a cloud secrets manager), if it already has one.
   Never pass them as `-e cloudflared_tunnel_tokens=...` on the command line:
   they land in shell history and the process list. `-e @file.yml` on a
   vault-encrypted file is fine.
4. **Keep `no_log: true`.** Every task in the role that touches a secret has
   it. Don't remove it, don't loop over a structure that holds secrets, and
   don't add tasks that template a secret into a file other than the role's
   own root-only credential file.
5. **Never move a secret into the environment or argv.** cloudflared logs its
   environment at start-up, so `TUNNEL_TOKEN` would end up in the journal. The
   role writes a `root:root 0600` file loaded with systemd `LoadCredential=`
   on Linux, and a file readable only by SYSTEM, Administrators and the
   service SID on Windows. Keep it that way.
6. **Guard the host repository before the first commit**:
   - Add to its `.gitignore`: `.vault_pass*`, `vault_pass*`,
     `vault-password*`, `*.token`, `*credentials*.json`, `secrets.yml`,
     `secrets.yaml`, `.env`.
   - Add this pre-commit hook, or the equivalent CI step, with `files`
     matching wherever the host project keeps variables:

     ```yaml
     - repo: local
       hooks:
         - id: no-plaintext-tunnel-secrets
           name: Check tunnel secrets are encrypted
           entry: >-
             sh -c 'if grep -nE "eyJhIjo[i]|TunnelSecre[t]" "$@"; then
             echo "Plaintext tunnel secret. Encrypt it with ansible-vault encrypt_string."; exit 1; fi' --
           language: system
           files: (^|/)(group_vars|host_vars|inventor(y|ies))/
     ```

   - Before every commit, run
     `git diff --cached | grep -nE 'eyJhIjo[i]|TunnelSecre[t]'` and expect no
     output. `!vault` blocks don't match.
7. **Don't commit the vault password** or reference a password file inside the
   repository from `ansible.cfg`.

Command to give the user, rather than running it with a real token yourself:

```bash
ansible-vault encrypt_string --stdin-name cloudflared_tunnel_tokens
# {"example-com": "<token>"}   then Ctrl-D twice
```

## Bring the role in

The role sits in `roles/cloudflared/` of its repository, not at the root, so
`ansible-galaxy role install` from the Git URL does not work. Pick one:

| Approach | How |
| --- | --- |
| Vendor a copy | Copy `roles/cloudflared/` into the host project's roles directory. Record the upstream commit SHA (see [Record the integration](#record-the-integration)) |
| Git submodule | `git submodule add https://github.com/talorh/cloudflared_ansible vendor/cloudflared_ansible`, then add `vendor/cloudflared_ansible/roles` to `roles_path` in the host's `ansible.cfg` |

Pin to a commit SHA, never a moving branch. Keep the directory name
`cloudflared` so the role name matches this file, the README and
`meta/main.yml`.

Add the role's collection to the host project's `collections/requirements.yml`
(and its AAP execution environment), keeping the upper bound:

```yaml
collections:
  - name: ansible.windows
    version: ">=3.0.0,<4.0.0"
```

The role needs ansible-core 2.16 or later. `molecule/` can be dropped from a
vendored copy if the host project doesn't run it.

## Call the role

```yaml
- name: Deploy Cloudflare Tunnel connectors on Linux
  hosts: <your linux group>
  become: true
  tasks:
    - name: Run the cloudflared role
      ansible.builtin.import_role:
        name: cloudflared

- name: Deploy Cloudflare Tunnel connectors on Windows
  hosts: <your windows group>
  tasks:
    - name: Run the cloudflared role
      ansible.builtin.import_role:
        name: cloudflared
```

- Linux needs `become`; Windows must not use it. The role picks per-OS tasks
  from `os_family` and gathers the minimal facts it needs itself.
- Use the host project's own group names. `cloudflared_linux` and
  `cloudflared_windows` are only this repository's inventory.
- `import_role` keeps the role's tags (`cloudflared`, `cloudflared.tunnels`,
  ...) usable from the host playbook. `include_role` needs `apply: {tags: ...}`
  for that.
- All public inputs start with `cloudflared_`; internal ones with
  `__cloudflared_`. `meta/argument_specs.yml` validates every input, so a
  misspelt key fails the run.

## Things that bite in a shared project

- **Lists replace, they don't merge.** A host's `cloudflared_tunnels` in
  `host_vars` replaces the group's list. Repeat shared tunnels in the host
  list.
- **Purge is per host and per list.** `cloudflared_purge_unmanaged_tunnels:
  true` removes every role-created tunnel on a host that is not in that host's
  list. If two plays or two inventories give the same host different lists,
  each run removes the other's tunnels. Use one list per host.
- **Metrics ports.** A tunnel without `metrics` gets
  `127.0.0.1:<cloudflared_metrics_base_port + index>`, from 20241. Check the
  host project for other services on those ports, and set `metrics` explicitly
  if the list order may change.
- **Kernel settings.** With `cloudflared_sysctl_manage` the role writes
  `/etc/sysctl.d/90-cloudflared.conf` (UDP buffers, `ping_group_range`). If the
  host project already manages these, set it to `false` and keep the values.
- **The controller calls GitHub.** With the binary method, and always on
  Windows, `cloudflared_version: latest` is looked up on `api.github.com` from
  the controller once per batch. An offline controller needs an exact
  `cloudflared_version` and `cloudflared_binary_checksum`.
- **Package source.** Hosts on Satellite, Pulp or Artifactory: set
  `cloudflared_package_source: host`. The role then removes Cloudflare's
  repository and requires `gpgcheck` on Red Hat family hosts.
- **Replacing an existing install.** If hosts already run
  `cloudflared service install`, add the same token as a tunnel and set
  `cloudflared_remove_legacy_service: true`. Expect a short gap.
- **Rolling restarts.** The role has no `serial`. Add `serial: 1` to the host
  play when several hosts are replicas of the same tunnel.

## Don't

- Don't run the playbook, `--check` included, against real hosts without
  asking the user. A run restarts tunnels whose config or secret changed.
- Don't edit the vendored role to change behaviour a variable already
  controls. If you must patch it, keep the patch small, list it in the host
  project, and don't weaken the systemd hardening, the checksum checks,
  `no_log` or `--no-autoupdate`.
- Don't delete the tunnel in Cloudflare when removing it from hosts unless the
  user asks; the two are separate.

## Verify

Offline, from the host project:

```bash
ansible-galaxy collection install -r collections/requirements.yml
ansible-playbook --syntax-check -i <inventory> <playbook>
ansible-lint <playbook>
git diff --cached | grep -nE 'eyJhIjo[i]|TunnelSecre[t]'   # expect nothing
```

With the user's go-ahead, against one host first:

```bash
ansible-playbook -i <inventory> <playbook> --limit <host> --check --diff
```

A second real run must report `changed=0`. Tell the user what you ran and
whether anything ran against a real host.

## Record the integration

Add a short note to the host project's own `AGENTS.md` (or `CLAUDE.md`) so the
next agent knows:

- where the role lives and the upstream commit SHA it came from,
- where the tunnel secrets come from (which vars file or AAP credential), by
  name, never the value,
- any local patches to the vendored role,
- that this file (`<roles path>/cloudflared/AGENTS.md`) holds the rules above.
