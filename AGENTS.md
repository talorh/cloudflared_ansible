# AGENTS.md

Instructions for coding agents working in this repository. Humans should start
with [README.md](README.md).

**Adding this role to another project** (an existing playbook repository or an
AAP project)? Read [roles/cloudflared/AGENTS.md](roles/cloudflared/AGENTS.md)
first. It covers protecting tunnel secrets, how to bring the role in, and what
to watch for in a shared inventory. It lives inside the role so it travels with
any copy.

## Ground rules

- Ask before any commit, push, merge, tag or destructive git operation.
- Keep changes scoped to the task. Leave unrelated user changes alone.
- Read the existing role before changing its structure, secrets flow or `site.yml`.
- Report what you changed and which checks you ran, with their results.
- `README.md`, this file and `roles/cloudflared/AGENTS.md` are the only prose
  documents. Do not add design notes, plans, ADRs, changelogs or summaries.
- Never print, paste or commit a real tunnel token or credentials JSON, and
  never ask the user for one. See [Secrets](#secrets).

## Repository map

| Path | Purpose |
| --- | --- |
| `site.yml` | Canonical playbook. Linux play uses `become`; Windows play does not. |
| `inventory/linux.yml`, `inventory/windows.yml` | Hosts and connection settings only. |
| `group_vars/all.yml` | The only group vars file. Settings every host shares; secrets as inline `!vault` values. |
| `host_vars/<host>.yml` | Per-host overrides, one flat file per host. No subdirectories. |
| `roles/cloudflared/` | The role. One deployable unit. |
| `roles/cloudflared/AGENTS.md` | Instructions for agents reusing the role in another project. Update it when an input, the secret flow or a host-level side effect changes. |
| `roles/cloudflared/meta/argument_specs.yml` | Typed, documented inputs. Source of truth for every variable. |
| `roles/cloudflared/defaults/main.yml` | Operator-tunable defaults. No logic. |
| `roles/cloudflared/vars/` | Locked values: supported platforms, asset names, pinned checksums, per-OS paths. |
| `roles/cloudflared/tasks/linux/`, `tasks/windows/` | Per-OS task files, imported from `tasks/main.yml` by `os_family`. |
| `roles/cloudflared/molecule/` | `default` and `binary` (podman), `windows` (delegated). |
| `collections/requirements.yml` | Runtime collections, version ranges pinned. |

The project ships no execution environment. AAP users bring their own.

## Engineering standards

### Tasks and structure

- Every task has a sentence-case `name:` that starts with a verb and says what
  happens. Jinja goes only at the end of a name.
- Every module uses its FQCN (`ansible.builtin.copy`, `ansible.windows.win_service`).
- `tasks/main.yml` stays a short list of imports. Put new work in a component
  file named after what it does (`repo_apt.yml`, `tunnel_present.yml`).
- Tag every task `cloudflared` plus a component tag (`cloudflared.install`,
  `cloudflared.tunnels`, ...) and one of `install`, `configure`, `deploy`.
  Two exceptions: fact gathering, the platform check, platform vars and
  `validate.yml` are tagged `always`, and removal (`cloudflared.remove`) has no
  `install`/`configure`/`deploy` tag.
- Long config belongs in `templates/*.j2`, never inline in tasks or defaults.
- Prefix internal variables with `__cloudflared_`. Public inputs use `cloudflared_`.

### Inputs

- Every new input goes in `defaults/main.yml` **and** `meta/argument_specs.yml`
  (type, default, choices, description) **and** the README variable table.
- Use `argument_specs` for type and choice validation. Use `assert` in
  `tasks/validate.yml` only for rules the spec cannot express, such as
  cross-field checks or token format.
- New tunnel keys must be added to the `cloudflared_tunnels` suboptions or
  argument validation will reject them.

### Idempotency and check mode

- A second run must report zero changes. Molecule enforces this.
- Prefer modules to `command`/`shell`. When a command is unavoidable, set
  `changed_when`, plus `creates`/`removes` where they apply.
- `--check` must not fail on a converged host. Guard tasks that depend on
  something an earlier task would have created (see the
  `not (ansible_check_mode and ... is changed)` pattern).
- Never use `ignore_errors`. Use `failed_when` only with an exact condition.

### Secrets

- No plaintext secret in git: tokens, credentials JSON, vault passwords, keys.
- Secrets reach the role through `cloudflared_tunnel_tokens` and
  `cloudflared_tunnel_credentials`, as `!vault` values in `group_vars/all.yml`
  or `host_vars/<host>.yml`, or from an AAP credential. The
  `no-plaintext-tunnel-secrets` pre-commit hook rejects plaintext ones.
- Any task that reads or writes a secret has `no_log: true`. Loop over the
  public `__cloudflared_tunnels` list; read secrets from `__cloudflared_secrets`
  inside the task. Never loop over a structure that contains secrets.
- Never put a secret in argv or an environment variable. On Linux it goes in a
  root-only file loaded with `LoadCredential=`. cloudflared logs its
  environment at start-up, so `TUNNEL_TOKEN` would end up in the journal.

### Comments and writing

- Keep comments rare. A well-named task needs none. Comment only on *why*
  something unusual is done.
- Documentation uses Australian English (organise, behaviour, licence as a noun).
- Write plainly. Avoid: delve, leverage, seamless, robust, cutting-edge,
  paradigm, holistic, journey, pivotal, "testament to", "It's important to
  note", "In conclusion", "In summary". Replace adjectives with a measurable fact.

### Security baseline

These must not regress:

- The systemd unit's exposure score stays at 2.0 or lower (`systemd-analyze security`).
- Repository keys are checked by checksum, and on RPM also by fingerprint. With
  `cloudflared_package_source: host`, dnf must check package signatures from every
  repository that offers cloudflared.
- Binaries are checked against a SHA-256 before use.
- Services run as `cloudflared` (Linux) or LocalService with a per-service SID (Windows).

## Common changes

### Pin checksums for a new cloudflared release

The default `cloudflared_version` is `latest`, so hosts upgrade without a role
change. Pinning a release's checksums means the binary install no longer relies
on the GitHub API alone for it.

1. Pick the release from <https://github.com/cloudflare/cloudflared/releases>.
2. Copy the SHA-256 of every Linux and Windows asset listed in
   `__cloudflared_known_checksums` from the release notes, or from
   `curl -s https://api.github.com/repos/cloudflare/cloudflared/releases/tags/<version> | jq -r '.assets[] | "\(.name) \(.digest)"'`.
   Add a new version block to `roles/cloudflared/vars/main.yml`. Remove
   blocks more than two releases old.
3. Check the release notes and the
   [Cloudflare Tunnel changelog](https://developers.cloudflare.com/changelog/product/tunnel/),
   where Cloudflare announces removals before they ship, for removed flags or changed
   defaults that touch `templates/config.yml.j2` or `templates/cloudflared.service.j2`.
4. Run the full verification below. The Molecule verify steps ask the package
   manager and GitHub for the newest release, so they need no edits.

### Rotate the Cloudflare package signing key

1. Download `https://pkg.cloudflare.com/cloudflare-main.gpg` and
   `https://pkg.cloudflare.com/cloudflare-ascii-pubkey.gpg`.
2. Confirm the fingerprint with `gpg --show-keys --with-fingerprint` against
   Cloudflare's announcement, not just the file itself.
3. Update `cloudflared_repo_gpg_fingerprint`, `cloudflared_repo_apt_key_checksum`
   and `cloudflared_repo_rpm_key_checksum` in defaults, argument specs and README.

### Upgrade Ansible or collections

- Collections: adjust ranges in `collections/requirements.yml` and
  `roles/cloudflared/molecule/requirements.yml`. Keep an upper bound.
- ansible-core and the linters: bump the exact pins in `.github/workflows/ci.yml`.
- Linters: bump `rev:` in `.pre-commit-config.yaml` and the pins in CI together.
- GitHub Actions are pinned by commit SHA with the tag in a comment. Resolve
  the new SHA with `git ls-remote https://github.com/<owner>/<repo> refs/tags/<tag>`.

### Add a Linux platform

1. Add the distribution and major version to `__cloudflared_supported_platforms`.
2. Add a platform to `molecule/default/molecule.yml`.
3. If the OS family is new, add `vars/<os_family>.yml` and any per-family tasks.
4. Update the platform tables in `meta/main.yml` and the README.

### Add a tunnel setting

1. Add the suboption to `cloudflared_tunnels` in `meta/argument_specs.yml`.
2. Render it in `templates/config.yml.j2` using the cloudflared config key.
3. Add an assertion for it in `molecule/default/verify.yml`.
4. Document it in the README tunnel key table.

## Verification

Run from the repository root unless noted. All must pass before you report done.

```bash
pre-commit run --all-files
yamllint .
ansible-lint
ansible-playbook --syntax-check -i inventory/linux.yml site.yml
ansible-playbook --syntax-check -i inventory/windows.yml site.yml

cd roles/cloudflared
molecule test -s default -p debian-13   # quick loop while iterating
molecule test -s default                # every Linux platform
molecule test -s binary
```

- Change anything under `tasks/windows/`? Say so, and say whether the `windows`
  scenario was run against a real host (it needs `MOLECULE_WINDOWS_HOST`,
  `MOLECULE_WINDOWS_USER` and `MOLECULE_WINDOWS_PASSWORD`).
- Quarantine a flaky test only with a named owner, or fix it. Never just retry
  until it passes.
