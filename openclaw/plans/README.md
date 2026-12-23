# Plans

Implementation plans, specs, and proposals for OpenClaw integrations.

## Active

| Plan | Summary |
|------|---------|
| [health-alerts-and-load-2026-12-14](health-alerts-and-load-2026-12-14.md) | Deployed lightweight health probe, distinct timeout alerts, and measured Mac Mini load-reduction candidates |
| [post-upgrade-review-2026-10-11](post-upgrade-review-2026-10-11.md) | Claude authentication/permissions audit, plugin provenance follow-up, and protected backup review |
| [maintenance-repairs-2026-10](maintenance-repairs-2026-10.md) | Queued dashboard, cron deployment, authentication, finance, Roomba, and heartbeat repairs from the October 10 review |
| [camera-dashboard](camera-dashboard.md) | Image-first Cabin/Crosstown camera wall with exact still capture, protected caching, and session-scoped refresh |
| [dashboard-home-state](dashboard-home-state.md) | Home state dashboard API — aggregated IoT data endpoint |
| [dog-walk-route-visualization](dog-walk-route-visualization.md) | Approximate Fi-based walk maps, per-house filtering, and split `Both` view |
| [grocery-auth-improvement](grocery-auth-improvement.md) | Improve Star Market grocery reorder auth flow |
| [home-events-bus](home-events-bus.md) | Deployed shadow bus: presence, Nest, Ring, and August active for shadow evidence |
| [event-bus-promotion-plan](event-bus-promotion-plan.md) | Promote shadow correlation through Crosstown enrichment, attended source evidence, and narrowly scoped household delivery |
| [home-events-future-sources](home-events-future-sources.md) | Vacant-house action confidence, lighting/HVAC promotion, bounded pet care, and deferred connectivity |
| [cat-feeder-vacancy-automation](cat-feeder-vacancy-automation.md) | Exact Whisker evidence and owned Petlibro schedule transfer for vacant-house cat care |
| [cabin-starlink-presence-enrollment](cabin-starlink-presence-enrollment.md) | Cabin exact controller/mesh schema v2 activated; natural transition verification remains |
| [crosstown-strict-presence-canary](crosstown-strict-presence-canary.md) | Strict Crosstown scanner activated with exact approval and a protected legacy rollback |

## Completed integrations

| Record | Summary |
| --- | --- |
| [ArtCraft for The Cabin](artcraft-magazine.md) | Monthly visual planning, Winter Sampler, fillable worksheets and local proofing with DesignCraft and PhotoCraft |
| [Google OAuth maintenance](../GOOGLE-OAUTH-MAINTENANCE.md) | November 3 inactivity-notice review, Workspace classification, and Nest production migration completed and pushed |
| [nest-agent-oauth-migration](nest-agent-oauth-migration.md) | Separate agent credentials and caller routing deployed; known non-wired Living Room camera availability issue tracked separately |

## Accepted upgrades

| Record | Summary |
| --- | --- |
| [December 23 Mini upgrade](openclaw-upgrade-2026-12-23.md) | OpenClaw 2026.12.18 and Node 24.24.0, live checks, scheduler changes and recovery |
| [October 11 upgrade plan](node24-openclaw-stable-upgrade.md) | Original upgrade design, rehearsal and recovery procedures |
| [October 11 Phase A](node24-phase-a-cutover.md) | Official Node 24.21.0 runtime cutover |
| [October 11 Phase B](node24-phase-b-cutover.md) | OpenClaw 2026.10.1 and matching plugin cutover |

## Archive

Completed or historical plans in [`archive/`](archive/).

| Plan | Summary | Status |
|------|---------|--------|
| [cabin-8sleep-onboarding](archive/cabin-8sleep-onboarding.md) | Add the Cabin Pod with location-safe routing and vacancy automation | Complete |
| [bluebubbles-implementation-current-state](archive/bluebubbles-implementation-current-state.md) | BB integration state snapshot (Mar 2026) | Reference |
| [bluebubbles-private-api](archive/bluebubbles-private-api.md) | Enable BB Private API for reactions/typing | Complete |
| [cli-path-standardization](archive/cli-path-standardization.md) | Standardize CLI wrappers in `~/.openclaw/bin/` | Complete |
| [crosstown-8sleep](archive/crosstown-8sleep.md) | Eight Sleep Pod skill implementation | Complete |
| [crosstown-roomba-10-max](archive/crosstown-roomba-10-max.md) | Crosstown Roomba skill implementation | Complete |
| [dog-walk-listener-hardening](archive/dog-walk-listener-hardening.md) | Thread-safety and async hot-path hardening for `dog-walk-listener.py` | Complete |
| [fi-collar-presence](archive/fi-collar-presence.md) | Add Potato to presence scan via Fi GPS | Complete |
| [financial-dashboard-scraping](archive/financial-dashboard-scraping.md) | Web scraping pattern for utility bills | Complete |
| [gog-cutover](archive/gog-cutover.md) | GOG → GWS CLI migration | Complete |
| [mysa](archive/mysa.md) | Mysa thermostat integration | Complete |
| [openclaw-workspace-state](archive/openclaw-workspace-state.md) | Workspace state snapshot (Mar 2026) | Reference |
| [openclaw-2026-6-native-imessage-migration](archive/openclaw-2026-6-native-imessage-migration.md) | Upgrade to OpenClaw 2026.6 and migrate BlueBubbles to native `imsg` iMessage | Complete; BlueBubbles retired |
| [petlibro](archive/petlibro.md) | Petlibro feeder/fountain skill implementation | Complete |
| [skills-symlink-fix](archive/skills-symlink-fix.md) | Why symlinks broke skills deployment | Post-mortem |
| [system-hardening-2026-04](archive/system-hardening-2026-04.md) | April reliability, deployment, and automation hardening sprint | Complete; historical transport details superseded |
| [weekly-upgrade](archive/weekly-upgrade.md) | Automated weekly OpenClaw npm upgrade script | Removed (Mar 12) |
| [plist-consolidation](archive/plist-consolidation.md) | Move 22 plists from openclaw/ root to launchagents/ | Complete |
| [logs-consolidation](archive/logs-consolidation.md) | Move service logs from /tmp/ to ~/.openclaw/logs/ | Complete |
