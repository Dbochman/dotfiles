# Host-to-host SSH access

This document records the private SSH topology used by Dylan's workstation,
the OpenClaw Mac mini, the RTX 5090 desktop, the always-on Crosstown MacBook
Pro, Julia's MacBook Neo, and Reachy Mini. The base topology was verified September 6, 2026;
bidirectional Cabin–Crosstown ZeroTier recovery was added and tested November
8, 2026. Mini-to-Julia SSH and clipboard delivery were verified November 29,
2026. Private keys,
`authorized_keys`, `known_hosts`, and machine-specific overrides remain local to
their hosts and must never be committed.

The October 25 tailnet changes are recorded in
[Tailscale security operations](tailscale-security.md). EchoNest can receive
authorized administration but cannot initiate connections into the personal
tailnet. New or re-enrolled device addresses require policy review; a valid SSH
key alone does not establish network access. Existing host-to-host identities
below were not changed by that rollout.

## Hosts

| Role | SSH endpoint | Account | Network |
| --- | --- | --- | --- |
| Dylan's workstation | `dylans-mac` | `dylanbochman` | Tailscale |
| Julia's MacBook Neo | `julias-macbook-neo` / `julias-mac` / `100.90.154.61` | `juliajoy` | Tailscale |
| OpenClaw Mac mini | Primary: `dylans-mac-mini` / `100.104.114.1`; recovery: `10.23.154.246` | `dbochman` | Tailscale, Cabin LAN, and ZeroTier recovery |
| RTX 5090 desktop (Windows + Ubuntu WSL) | Mini-local `desktop-compute` (trusted) and `desktop-jobs` (restricted) / `127.0.0.1:22022` | `openclaw` | Reverse SSH over Tailscale |
| Crosstown MBP | Primary: `dylans-macbook-pro` / `100.107.209.85`; recovery: `crosstown-recovery` / `10.23.154.208` | `dbochman` | Tailscale, Crosstown LAN (`192.168.165.0/24`), and ZeroTier recovery |
| Reachy Mini | `192.168.165.129` | `pollen` | Crosstown LAN |

The workstation and Crosstown MBP may both report the local hostname
`Mac.lan`. Do not use that ambiguous Bonjour name for automation. Use the
tracked aliases, exact Tailscale IPs, or Reachy's exact LAN IP shown above.

## Julia's MacBook Neo: SSH and clipboard delivery

From the Mac mini, use the tracked alias for unattended SSH or pipe text to
Julia's clipboard:

```bash
ssh julias-macbook-neo 'id -un'
printf '%s' 'Text for Julia' | ssh julias-macbook-neo '/usr/bin/env LC_CTYPE=en_US.UTF-8 /usr/bin/pbcopy'
# Copy a UTF-8 file without putting its contents into shell arguments:
ssh julias-macbook-neo '/usr/bin/env LC_CTYPE=en_US.UTF-8 /usr/bin/pbcopy' < /path/to/text.txt
```

`julias-mac` is an equivalent alias. Julia must be logged into her desktop,
the laptop must be awake, and both machines need Tailscale connectivity.
Clipboard writes replace her current clipboard; use them when requested.
No clipboard synchronization daemon or additional LaunchAgent is required.
The identity grants normal SSH access as `juliajoy`, not just clipboard writes.

The Mini uses `~/.ssh/id_mini_to_julia_neo`, an unencrypted dedicated ED25519
key with mode `0600`, bypassing the 1Password agent. Both aliases require
noninteractive authentication and strict host-key checking. Her laptop has
Remote Login enabled for her account; the owner also enabled its full disk
access option during setup. Clipboard delivery was tested with `pbcopy` and
an exact comparison of the test text using `pbpaste`.

For a replacement Mini or key, restore the tracked SSH config through the
normal dotfiles installation, then provision a dedicated local identity. Do
not overwrite an existing key:

```bash
# Run only if neither this key nor its .pub file already exists:
ssh-keygen -t ed25519 -N '' -C 'mac-mini-to-julias-macbook-neo' -f ~/.ssh/id_mini_to_julia_neo
```

Before the first connection, verify the laptop's ED25519 host-key fingerprint
through its local Terminal:

```bash
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
```

Compare it with the host fingerprint below before adding the scanned public
host key to the Mini's `~/.ssh/known_hosts`. A key scan alone does not verify
identity. Never disable strict host-key checking to bypass this step.

Then run this in an interactive Terminal on the Mini and enter Julia's Mac
login password when prompted:

```bash
ssh-copy-id -i ~/.ssh/id_mini_to_julia_neo.pub -o BatchMode=no julias-macbook-neo
ssh julias-macbook-neo 'id -un'
```

The final command must print `juliajoy` without a password or GUI prompt.
`Connection refused` means to check Remote Login first; an authentication
failure means to check the account and installed public key. For clipboard
trouble, confirm the console user is `juliajoy` with
`ssh julias-macbook-neo 'stat -f %Su /dev/console'`. After replacing or rotating
keys, update the fingerprints below. Git preserves the configuration and
runbook; private keys and host trust remain machine-local provisioning.

## Work Mac recovery from the Cabin

From the personal Mac on the Cabin LAN, use `ssh work-mbp` normally. If
Tailscale is unavailable, use the independent path.

```bash
ssh work-mbp-recovery
```

The personal Mac connects to the Mini over the Cabin LAN. The Mini opens
the ZeroTier hop with its own `crosstown-recovery` identity. The Crosstown
Mac forwards the connection to the work Mac's SSH port on its LAN. The
personal Mac verifies the work Mac's existing Tailscale host key and uses
its local work key. This path needs no agent forwarding or Tailscale DNS.

For initial setup or a DHCP change, verify the work Mac's current LAN lease.
On the personal Mac, keep a single `HostName <verified-LAN-IP>` line in
`~/.ssh/work-mbp-recovery.local` (mode `0600`, outside Git). The tracked
alias includes this file inside its host block. If `ssh -G work-mbp-recovery`
shows `work-mbp.invalid`, the private address is missing. Stop on any host key
mismatch. Both relay Macs, both internet connections and Remote Login on the
work Mac must be available.

To check Tailscale on the work Mac after connecting, run the following in
the recovery shell. If the client is signed in and stopped and reconnecting
is appropriate, use `"$ts" up` with its saved preferences. Keep the recovery
shell open until a fresh `ssh work-mbp` succeeds from the personal Mac.

```bash
export TAILSCALE_BE_CLI=1
ts=/Applications/Tailscale.app/Contents/MacOS/Tailscale
"$ts" status --json | /usr/bin/python3 -c 'import json,sys; print(json.load(sys.stdin)["BackendState"])'
```

The [Cabin Mini monitor](../openclaw/LAUNCHAGENTS.md#work-mac-connectivity-monitor)
checks the Tailscale path independently of SSH. It never triggers recovery.

## Cabin and Crosstown recovery over ZeroTier

Configured November 8, 2026. Both Macs have the official ZeroTier One 1.16.2
package and its system LaunchDaemon. The Cabin Mini uses Starlink; Crosstown
uses AmpliFi. The owner's phone is separately paired with Crosstown Teleport.

Use this path for manual administration when Tailscale cannot connect. It is
available in both directions without changing either site's normal internet
route. The phone's Teleport pairing provides a separate way into Crosstown;
the Mac-to-Mac backup uses ZeroTier, not the Teleport app.

From the Cabin Mini:

```bash
ssh crosstown-recovery
```

From the Crosstown Mac, the reverse path uses its existing Mini-authorized key:

```bash
ssh -o HostKeyAlias=100.104.114.1 -o StrictHostKeyChecking=yes \
  -o IdentityAgent=none -o IdentitiesOnly=yes -i ~/.ssh/id_rsa \
  dbochman@10.23.154.246
```

Fresh authenticated SSH was verified in both directions. Neither path needs
new SSH keys or changes to `authorized_keys`.

The `crosstown-recovery` alias uses Crosstown's ZeroTier address, its existing SSH
identity policy and the already-trusted Tailscale host key via `HostKeyAlias`.
Strict host-key checking is enabled. The normal `crosstown-mac` and
`dylans-macbook-pro` aliases continue to use Tailscale. The alias is not an
automatic failover mechanism for existing jobs.

The private ZeroTier network uses `10.23.154.0/24`; the Mini is
`10.23.154.246` and Crosstown is `10.23.154.208`. Keep these managed assignments
stable in ZeroTier Central. Both clients accept managed private addresses and
routes, with `allowDefault`, `allowGlobal`, and `allowDNS` disabled. Only this
subnet is currently advertised. Review future controller route changes for
overlap with either LAN or Tailscale routes.

Use Crosstown as an SSH jump host or an SSH forwarding endpoint for its LAN
devices. No whole-LAN subnet route, default-route override, DNS override,
router port forward, or new SSH key was added. This path still depends on both
internet connections, both Macs, and power; it does not provide ISP failover.

Verification established a fresh SSH session over ZeroTier while Crosstown's
Tailscale backend was `Stopped`, and confirmed Reachy's LAN SSH port remained
reachable from that session. The primary Tailscale SSH path recovered, and a
fresh recovery SSH session also succeeded after restarting Crosstown's
ZeroTier service. Both Macs retained their original default routes and DNS.
ZeroTier's active peer endpoints were public internet addresses. Full reboot
verification requires a later attended maintenance window.

When restoring Tailscale on Crosstown, preserve its existing route acceptance:

```bash
TAILSCALE_BE_CLI=1 /Applications/Tailscale.app/Contents/MacOS/Tailscale up --accept-routes
```

A plain `tailscale up` can refuse to reconnect because this non-default setting
must be supplied explicitly. Arm and verify an independent restoration path
before future disconnection tests; do not reset Tailscale preferences.

### Health checks and failure handling

On either Mac, inspect the vendor-managed system service and network status:

```bash
launchctl print system/com.zerotier.one | grep -E 'state =|pid =|last exit code'
sudo /usr/local/bin/zerotier-cli info
sudo /usr/local/bin/zerotier-cli listnetworks
```

The recovery network should show `OK` and `PRIVATE`, with that Mac's expected
address. `ONLINE` or `TUNNELED` alone does not prove the peer is reachable. From
the Mini, verify a fresh authenticated connection without SSH multiplexing:

```bash
ssh -o ControlMaster=no -o ControlPath=none crosstown-recovery 'id -un'
```

Use the reverse command above from Crosstown to check the Mini. Ping is not a
reliable acceptance test here: Crosstown accepted SSH during verification
while inbound ICMP timed out. If SSH fails, check service state, network
authorization, assigned addresses, and the selected SSH identity before
changing routes or firewall settings. A newly installed client may need time
to establish its peer path.

The existing Reachy gateway forwards, presence/Taildrop transfers, and other
Tailscale-based jobs do not switch to ZeroTier automatically. Use the recovery
shell to repair their primary connection. Reachy's LAN SSH port was tested;
an end-to-end Reachy application failover was not performed. Do not treat the
backup as a replacement for either site's internet service or for console
access when a Mac cannot boot.

## Access matrix

| From | To | Authentication | Purpose |
| --- | --- | --- | --- |
| Dylan's workstation | Crosstown MBP | 1Password-agent ED25519 key authorized on the MBP | Direct attended administration without the Mac mini jump host |
| Dylan's workstation | Mac mini | Existing `dylans-mac-mini` policy; dedicated local key when configured, otherwise the 1Password agent | OpenClaw administration |
| Mac mini | Dylan's workstation | `~/.ssh/id_mini_to_mac`, selected for `dylans-mac` with `IdentitiesOnly yes` and `IdentityAgent none` | Unattended deployment verification and workstation administration |
| Mac mini | Crosstown MBP | `~/.ssh/id_mini_to_mbp`, selected for `dylans-macbook-pro` with `IdentityAgent none` | Reachy relay control, Crosstown presence, August, Roomba, and LAN operations |
| Mac mini | Crosstown MBP over ZeroTier | Same `~/.ssh/id_mini_to_mbp`, selected by `crosstown-recovery`; existing host key pinned | Manual recovery independent of Tailscale |
| Mac mini operator | RTX 5090 desktop WSL | `~/.ssh/id_openclaw_desktop`, selected by the Mini-local `desktop-compute` alias | Trusted interactive maintenance |
| OpenClaw jobs | RTX 5090 desktop WSL | `~/.ssh/id_desktop_compute_jobs`, selected by `desktop-jobs` and forced through the root-owned dispatcher | Fixed-root transfer, hash-approved execution, bounded tmux monitoring, and verified artifact retrieval |
| RTX 5090 desktop WSL | Mac mini | `~/.ssh/id_desktop_compute_tunnel`, restricted on the Mini to reverse forwarding on `127.0.0.1:22022` with no shell | Persistent private transport back to the Mini |
| Crosstown MBP | Mac mini | MBP `~/.ssh/id_rsa` (an ED25519 key despite its legacy filename) to `dbochman@100.104.114.1` | Persistent loopback gateway upstream |
| Crosstown MBP | Mac mini over ZeroTier | Same MBP `~/.ssh/id_rsa` to `dbochman@10.23.154.246`; existing host key pinned | Manual recovery independent of Tailscale |
| Crosstown MBP | Reachy | `~/.ssh/openclaw-reachy` to `pollen@192.168.165.129` | Primary `reachyctl` and reverse gateway relay |
| Mac mini | Reachy | The same dedicated `~/.ssh/openclaw-reachy` identity over the existing Crosstown subnet route | Legacy gateway and direct-control rollback |

The Mac mini remains a valid recovery jump host, but it is no longer required
for an attended workstation-to-MBP shell. The direct path is:

```bash
ssh dbochman@100.107.209.85
# The tracked alias is equivalent when the local identity policy is present:
ssh dylans-macbook-pro
```

If direct access is unavailable, use the verified nested recovery path:

```bash
ssh dylans-mac-mini 'ssh -o BatchMode=yes dylans-macbook-pro "hostname; id -un"'
```

## Changes made for the Reachy migration

1. Confirmed that Remote Login was already enabled for `dbochman` on the
   Crosstown MBP.
2. Added the workstation's existing agent-backed public key to the MBP's
   owner-only `~/.ssh/authorized_keys`, preserving all existing entries.
3. Authorized the MBP's existing `~/.ssh/id_rsa.pub` on the Mac mini. This
   created the reverse MBP-to-Mini path needed for the persistent gateway
   upstream.
4. Verified the Mac mini host key independently, then pinned its numeric
   Tailscale endpoint in the MBP's `known_hosts` before allowing strict
   noninteractive SSH.
5. Securely copied the dedicated `openclaw-reachy` key pair from the Mac mini
   to the MBP, retained mode `0600`, and verified that both copies have the same
   public-key fingerprint.
6. Verified Reachy's host key from both the Mac mini and MBP before pinning it
   on the MBP.
7. Kept the existing Mini-to-MBP `id_mini_to_mbp` path unchanged for OpenClaw
   and other Crosstown automation.

No private key or `authorized_keys` content was added to Git. Only host aliases,
key locations, operational fingerprints, and services that consume them are
documented.

## Mini-to-workstation unattended path

The Mac mini uses a dedicated ED25519 identity for `dylans-mac`. This avoids
the 1Password SSH agent's GUI approval requirement in headless OpenClaw,
launchd, and remote Codex sessions. The public half is authorized only for
`dylanbochman` on Dylan's workstation; the private key remains owner-readable
only on the Mac mini.

The tracked rule is existence-gated, so laptops without
`~/.ssh/id_mini_to_mac` retain their existing attended 1Password behavior.
Provision and verify the dedicated key before relying on the alias; never
export a 1Password-held private key to make this path unattended.
After the dedicated path was verified, the Crosstown-only
`id_mini_to_mbp` identity was removed from the workstation's authorization so
the two Mini-originated paths remain independently scoped.

## Desktop compute reverse bridge

The RTX 5090 desktop is a general compute host. Splat reconstruction and
training are its first workload, but neither the account nor the transport is
named or restricted to that application. The desktop's Tailscale address is
`100.121.232.95`; it is the transport source, not a directly exposed SSH
endpoint.

```text
Windows boot task (with the user Startup launcher retained as a fallback)
  -> Ubuntu WSL root helper starts sshd and autossh
  -> openclaw@desktop opens an outbound Tailscale SSH connection to the Mini
  -> Mini 127.0.0.1:22022 forwards back to WSL 127.0.0.1:2222
  -> desktop-compute reaches trusted maintenance; desktop-jobs reaches only the dispatcher
```

The WSL SSH service listens only on loopback. The reverse listener also binds
only to the Mac mini's loopback interface. No Windows firewall opening,
Tailscale Serve rule, public listener, password authentication, root login, or
Linux sudo membership is involved. The `openclaw` account is password-locked
and is the only account allowed by the dedicated SSH configuration.

This is an operational boundary, not a hostile-user sandbox. Windows interop
is required for the native CUDA tools, and an approved WSL job can use
`wsl.exe` to re-enter the distro as root under the Windows user's authority.
Possession of the trusted `id_openclaw_desktop` identity must therefore be
treated as administrator-equivalent access even though ordinary Linux `sudo`
is unavailable. OpenClaw instead uses `id_desktop_compute_jobs`; its
`authorized_keys` entry applies `restrict` and a forced root-owned dispatcher,
so that key cannot open a raw shell or forwarding session. The dispatcher
accepts only fixed Linux/Windows job roots, exact SHA-256-approved scripts,
bounded logs, and hash-verified output retrieval.

The tracked `desktop-compute` and `desktop-jobs` aliases are intentionally
Mini-local because the reverse listener and their private client keys live on
the Mac mini. From another machine, connect to the Mini first. The bridge
carries TCP only, so SSH and remote `tmux` work; Mosh requires a future direct
UDP-capable path and is not part of this setup.

Desktop-local persistence uses the root-owned WSL helper
`/usr/local/sbin/openclaw-wsl-reverse-ssh`. The tracked Windows installer at
`openclaw/desktop-compute/install-prelogin-bridge.ps1` registers an `AtStartup`
S4U task with a 30-second boot delay and twelve one-minute retries, allowing
the Owner-registered Ubuntu distribution to start before interactive login.
As of September 6, the installer is staged on the Windows Owner Desktop but
the task still needs one attended elevated registration; the
non-elevated remote token was correctly denied by Task Scheduler. The task
itself uses a limited Owner S4U token, not an elevated runtime token.
Until a cold-boot canary succeeds, retain the existing
`OpenClaw WSL SSH Bridge.cmd` user Startup launcher as a rollback path. Both
call the same idempotent helper, which validates/starts `sshd`, refuses to
duplicate `autossh`, and maintains SSH keepalives. Its target key is restricted
on the Mini to `permitlisten="127.0.0.1:22022"` and cannot open a shell.

Tailscale key expiry is disabled for this stationary trusted desktop. The WSL
utility baseline includes `rg`, `jq`, `unzip`, `zip`, `sqlite3`, `ffmpeg`,
`shellcheck`, Git, `rsync`, `tmux`, Python, and user-local `uv`.

## Identity fingerprints

Fingerprints identify keys without publishing private material. The deployed
state is:

| Identity | SHA256 fingerprint |
| --- | --- |
| Workstation agent key authorized on Crosstown MBP | `SHA256:BYtX+JUe/NAY1YDGImvODV/X0uJwemNmbV4K0un5IkU` |
| Mac mini `id_mini_to_mac` | `SHA256:hyh/jORlARVCko5eAzL9dzqD2WJJeRA7LS8jmJGOD4c` |
| Mac mini `id_mini_to_julia_neo` | `SHA256:bBLd3FlYl30NZqcntp1qis7pb9FVhyrGrnYHWIP6bLw` |
| Mac mini `id_mini_to_mbp` | `SHA256:BRLlK2OWzu+UpcPqg2JURcAcnchd0IcaFOG/22dpdNw` |
| Mac mini `id_openclaw_desktop` | `SHA256:RSUz+cQSET5eF+afrtAJnTkhfxZU/fcwbt9dwP681Iw` |
| Mac mini `id_desktop_compute_jobs` | `SHA256:+Laxvz5gnmLk8ERvUIDE5bwkbGkvDCWrEb93LrCKzy4` |
| Desktop WSL `id_desktop_compute_tunnel` | `SHA256:X2oYiyuscOe4EOaCJupo5W7r526LtlmhEG86yQ0yOzI` |
| Crosstown MBP `id_rsa` | `SHA256:AZ9qqvjaUwLBT6gi0DEkvueE03m7LTV6gLCttHhCt/o` |
| Shared dedicated `openclaw-reachy` identity | `SHA256:DQ3KpSgkP6Uev4zum1L4ObbOwNOyc/1cc8fb1oqHwK4` |

The verified ED25519 host-key fingerprints are:

| Host | SHA256 fingerprint |
| --- | --- |
| Crosstown MBP | `SHA256:p/+EyYg9X2mmHWvnpQiS6+Rhj0Uq5XbNhzEB9jrrru8` |
| Mac mini | `SHA256:tQUKmFRHQWVOShAsFJ15pn/6+X6uhhWiCZvgkGT7plk` |
| Julia's MacBook Neo | `SHA256:8EJYFh1I0Un3vKiVsSxo/hzc/T7B8f3QsG+BMmeCmXU` |
| RTX 5090 desktop WSL | `SHA256:acQukxk9IelrdZAj5Ypjwjkh3JpV/mweXJSVEvn7TI8` |
| Reachy Mini | `SHA256:E6YjxmKDL1gKCrFvi0CVV7n4Jx8ACF8zdx8KD7Oo4/I` |

Verify a key from its public half with `ssh-keygen -lf`; never print a private
key:

```bash
ssh dylans-mac-mini 'ssh-keygen -lf ~/.ssh/id_mini_to_mbp.pub; ssh-keygen -lf ~/.ssh/openclaw-reachy.pub'
ssh dbochman@100.107.209.85 'ssh-keygen -lf ~/.ssh/id_rsa.pub; ssh-keygen -lf ~/.ssh/openclaw-reachy.pub'
```

## Tracked SSH policy

[`ssh_config`](../ssh_config) is symlinked to `~/.ssh/config` and follows
first-match-wins behavior:

- `~/.ssh/config.local` is included first for untracked machine-specific
  overrides.
- `dylans-mac-mini` identifies the OpenClaw host.
- `julias-macbook-neo` and `julias-mac` select `juliajoy@100.90.154.61`
  with `~/.ssh/id_mini_to_julia_neo`, no identity agent, noninteractive
  authentication, and strict host-key checking.
- `desktop-compute` identifies the dedicated Ubuntu/WSL account through the
  Mini-local reverse listener, pins a logical host-key name, selects
  `~/.ssh/id_openclaw_desktop`, and disables other identities and agents.
- `desktop-jobs` reaches the same listener and host key with the separate
  `~/.ssh/id_desktop_compute_jobs` identity. The server binds that identity to
  the fixed `openclaw-job-v1` dispatcher protocol.
- `dylans-macbook-pro` and `crosstown-mac` identify the same Crosstown MBP
  and share the machine-specific authentication rules.
- `crosstown-recovery` selects that Mac's ZeroTier address, reuses its trusted
  numeric Tailscale host-key entry, and requires noninteractive authentication
  with strict host-key checking.
- On the Mac mini, a `Match originalhost dylans-mac` block selects
  `~/.ssh/id_mini_to_mac`, restricts authentication to that identity, and
  disables the 1Password agent.
- On the Mac mini, the matching block for all three Crosstown aliases selects
  `~/.ssh/id_mini_to_mbp` and disables the 1Password agent.
- On a workstation with `~/.ssh/id_crosstown`, the matching block selects that
  dedicated local key for all three aliases. If neither local key exists,
  ordinary Crosstown aliases use the default 1Password SSH agent; the recovery
  alias is intended for an already-provisioned unattended identity.
- The default `Host *` block retains the 1Password SSH agent for ordinary
  attended access.

Persistent services do not rely on GUI agents or agent forwarding. The Reachy
relay LaunchAgents specify exact identities, `BatchMode=yes`,
`IdentityAgent=none`, `ExitOnForwardFailure=yes`, strict host-key checking, and
keepalives. The MBP upstream deliberately uses the numeric Mac mini Tailscale
address and `~/.ssh/id_rsa`; the Reachy relay deliberately uses Reachy's LAN IP
and `~/.ssh/openclaw-reachy`.

See [`openclaw/REACHY.md`](../openclaw/REACHY.md) for the ports, LaunchAgents,
control path, health checks, and gateway rollback procedure.

## Machine-local files

| Host | File | Required state |
| --- | --- | --- |
| Crosstown MBP | `~/.ssh/authorized_keys` | Owner-only; includes the workstation and Mac mini public identities |
| Crosstown MBP | `~/.ssh/id_rsa` | Mode `0600`; authenticates the MBP to the Mac mini upstream |
| Crosstown MBP | `~/.ssh/openclaw-reachy` | Mode `0600`; authenticates the MBP to Reachy |
| Crosstown MBP | `~/.ssh/known_hosts` | Contains verified numeric Mac mini and Reachy host keys |
| Mac mini | `~/.ssh/id_mini_to_mac` | Mode `0600`; authenticates unattended access to Dylan's workstation |
| Mac mini | `~/.ssh/id_mini_to_julia_neo` | Mode `0600`; authenticates unattended access to Julia's MacBook Neo |
| Mac mini | `~/.ssh/known_hosts` entry for `100.90.154.61` | Verified Julia Neo ED25519 host key; required by strict checking |
| Julia's MacBook Neo | `~/.ssh/authorized_keys` | Mode `0600` inside mode `0700` `~/.ssh`; includes the Mini's Julia Neo public identity |
| Mac mini | `~/.ssh/id_mini_to_mbp` | Mode `0600`; authenticates automation to the MBP |
| Mac mini | `~/.ssh/openclaw-reachy` | Mode `0600`; retained for rollback |
| Mac mini | `~/.ssh/id_openclaw_desktop` | Mode `0600`; authenticates the Mini to the desktop's dedicated WSL account |
| Mac mini | `~/.ssh/id_desktop_compute_jobs` | Mode `0600`; restricted OpenClaw job identity, separate from trusted maintenance |
| Mac mini | `~/.ssh/authorized_keys` | Owner-only; includes the MBP identity and the restricted desktop reverse-tunnel identity |
| Mac mini | `~/.ssh/known_hosts` | Contains the desktop WSL host key under the logical `desktop-compute-wsl` name |
| Desktop Windows profile | `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\OpenClaw WSL SSH Bridge.cmd` | Sign-in fallback retained until the pre-login boot canary succeeds |
| Desktop Windows Task Scheduler | `OpenClaw WSL SSH Bridge` | Target persistence: Owner S4U `AtStartup` task invokes the WSL helper before login and retries failures |
| Desktop Windows profile | `C:\Users\Owner\.wslconfig` | Uses NAT networking with DNS tunneling; the pre-repair backup is `C:\Users\Owner\.wslconfig.openclaw-backup-20260906-153014` |
| Desktop WSL | `/home/openclaw/.ssh/authorized_keys` | Owner-only; includes the trusted Mini identity plus the restricted forced-command jobs identity |
| Desktop WSL | `/home/openclaw/.ssh/id_desktop_compute_tunnel` | Mode `0600`; opens only the restricted reverse tunnel to the Mini |
| Desktop WSL | `/etc/ssh/sshd_config.d/99-openclaw-bridge.conf` | Loopback-only port 2222, public-key-only, root login disabled, `AllowUsers openclaw` |
| Desktop WSL | `/usr/local/sbin/openclaw-wsl-reverse-ssh` | Root-owned bridge startup helper |
| Desktop WSL | `/usr/local/libexec/openclaw-desktop-dispatch` | Root-owned fixed-protocol dispatcher for autonomous jobs |
| Reachy | `~/.ssh/authorized_keys` | Owner-only; includes the `openclaw-reachy` public identity |

Private keys are deliberately on disk for these unattended paths because the
1Password agent can require GUI approval or refuse signing in launchd/headless
contexts. Scope them to the intended hosts and do not copy them to unrelated
machines.

## Verification

Verify the workstation's direct MBP access:

```bash
ssh -o BatchMode=yes -o ConnectTimeout=8 dbochman@100.107.209.85 'hostname; id -un'
```

Verify the Mini-to-workstation path without a GUI agent:

```bash
ssh -o BatchMode=yes -o ConnectTimeout=8 dylans-mac 'hostname -s; id -un'
```

Verify the desktop compute path from the Mac mini without changing remote
state:

```bash
ssh desktop-compute 'hostname; id -un; command -v tmux; command -v rsync'
ssh desktop-compute '/usr/lib/wsl/lib/nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader'
desktop-compute status
desktop-compute status --scope windows
# This must fail closed with "outside the desktop-compute protocol":
ssh desktop-jobs 'uname -a'
```

Verify both host-to-host directions:

```bash
ssh dylans-mac-mini 'ssh -o BatchMode=yes -o IdentityAgent=none dylans-macbook-pro "hostname; id -un"'
ssh dbochman@100.107.209.85 'ssh -i ~/.ssh/id_rsa -o BatchMode=yes -o IdentityAgent=none dbochman@100.104.114.1 "hostname; id -un"'
```

Verify MBP-to-Reachy without changing robot state:

```bash
ssh dbochman@100.107.209.85 '~/.openclaw/bin/reachyctl status'
```

Check the selected identity policy before debugging authentication:

```bash
ssh -G dylans-macbook-pro | awk '$1 == "hostname" || $1 == "user" || $1 == "identityfile" || $1 == "identityagent"'
ssh dylans-mac-mini 'ssh -G dylans-macbook-pro | awk '\''$1 == "hostname" || $1 == "user" || $1 == "identityfile" || $1 == "identityagent"'\'''
```

All commands should complete noninteractively. An authentication prompt,
1Password popup, unknown-host prompt, or fallback to an unrelated key is a
configuration failure for an unattended path.

## Recovery and rotation

For a Tailscale connectivity outage between the two Macs, first use
[ZeroTier recovery](#cabin-and-crosstown-recovery-over-zerotier). Repairing the
primary path does not require changing SSH keys or weakening tailnet policy.

For a host-key warning, stop and compare the presented fingerprint through a
second trusted path or the host console. Do not blindly remove `known_hosts`
entries or use `StrictHostKeyChecking=no`.

For `Permission denied (publickey,...)`:

1. Confirm the source selects the intended identity with `ssh -G`.
2. Compare the local `.pub` fingerprint with the expected table.
3. From an already trusted path or the destination console, confirm the public
   identity remains in the correct account's `authorized_keys`.
4. Confirm `~/.ssh` is mode `0700`, private keys and `authorized_keys` are mode
   `0600`, and ownership matches the login account.
5. Keep `IdentityAgent=none` for dedicated unattended paths. Add
   `IdentitiesOnly=yes` when an alias or host configuration could otherwise add
   unrelated on-disk identities.

For `desktop-compute: Connection refused`, check for the Mini-local listener
first:

```bash
lsof -nP -iTCP:22022 -sTCP:LISTEN
```

If it is absent, inspect the Windows scheduled task first:

```powershell
Get-ScheduledTask -TaskName "OpenClaw WSL SSH Bridge"
Get-ScheduledTaskInfo -TaskName "OpenClaw WSL SSH Bridge"
```

If the task has not been installed or its boot canary has not yet passed, use
the desktop's attended Windows session to run the existing Startup command.
Then confirm Ubuntu's `ssh` service and `autossh` process are active before
retrying from the Mini. Do not expose WSL port 2222 through Windows Firewall or
replace the loopback listener with a public bind as a shortcut.

If Ubuntu loses DNS and HTTPS together, confirm `.wslconfig` still uses NAT
networking and `dnsTunneling=true`. The earlier `networkingMode=none` setting
disabled all WSL networking; changing only the resolver could not repair it.

When rotating a dedicated key, add and verify the new public key before removing
the old one. Update every consuming host and LaunchAgent, confirm the fingerprint
through a trusted path, run the read-only checks above, and only then revoke the
old public key. Never rotate both sides of the MBP relay simultaneously without
retaining the Mac mini jump path.
