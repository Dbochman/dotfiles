# Manual walks and Roomba return monitoring

The resident starts each walk through [the Dog Walk skill](skills/dog-walk/SKILL.md).
The Fi subscription ended. No automatic walk start, collar request,
mode change or GPS enrichment remains. Vacancy cleaning has its own controls.

## Start and return

1. On the Mini, `~/.openclaw/bin/dog-walk-start cabin` or
   `~/.openclaw/bin/dog-walk-start crosstown` checks the monitor and rejects
   an active or pending walk. It runs the explicit cleaner commands and
   atomically queues a request under `~/.openclaw/dog-walk/inbox/`. A
   partially accepted start still needs a dock. Check robot status before
   retrying an uncertain command.
2. `ai.openclaw.dog-walk-automation` accepts a recent request for a known
   site. It records the start and checks who may have left after two minutes.
   Its network reads use `presence-detect.sh observe` and never publish
   presence, vacancy decisions or home events.
3. After ten minutes the monitor checks that site's network every 30 seconds.
   A fresh positive for any resident triggers docking, including a resident
   who stayed home. Missing, stale or failed reads cannot trigger a return.
   The two-hour timeout requests docking even if observations never recover.
4. The shared Roomba controller attempts the docks. The existing verifier
   checks the outcome and retries as needed. The walk record keeps duration,
   site and return signal. Historical GPS files remain intact.

## Service boundaries

The separate Ring listener owns doorbells and home-event publication. The
compatibility socket drains its old person-motion hints without acting on
them. No Ring restart or camera change is required for this deployment.
Use the [dashboard](DOG-WALK-DASHBOARD.md) for status.

For deployment, install the CLI, worker, dashboard and skills together while
no walk or request is active. Check the new Mini scanner with its exact-source
canary and install its pinned modules before activating it. See [Presence](PRESENCE.md).
Never use a live cleaning command as a deployment test.
