#!/usr/bin/env python3
"""Regression tests for safety-critical canonical cron prompt contracts."""

from __future__ import annotations

import json
import unittest
from pathlib import Path


JOBS_PATH = Path(__file__).parents[1] / "cron" / "jobs.json"
SCOPES_PATH = Path(__file__).parents[1] / "cron" / "restaurant-booking-scopes.json"

RESTAURANT_JOBS = {
    "datenight-aug-farmtotable": {
        "at": "2026-08-01T12:00:00.000Z",
        "tokens": (
            "Farm-to-Table",
            "Newton or Brookline",
            "2 people",
            "August 7, 14, or 21, 2026",
        ),
    },
    "datenight-sep-steakhouse": {
        "at": "2026-09-01T12:00:00.000Z",
        "tokens": (
            "American or Steakhouse",
            "Newton or Brookline",
            "2 people",
            "September 11, 18, or 25, 2026",
        ),
    },
    "datenight-oct-indian": {
        "at": "2026-10-01T12:00:00.000Z",
        "tokens": (
            "Indian",
            "Newton or Brookline",
            "2 people",
            "October 9, 16, or 23, 2026",
        ),
    },
    "datenight-nov-american": {
        "at": "2026-11-01T12:00:00.000Z",
        "tokens": (
            "Modern American",
            "Newton or Brookline",
            "2 people",
            "November 6, 13, or 20, 2026",
        ),
    },
    "datenight-dec-upscale": {
        "at": "2026-12-01T12:00:00.000Z",
        "tokens": (
            "French, Italian, or Contemporary",
            "Newton or Brookline",
            "2 people",
            "December 4, 11, or 18, 2026",
        ),
    },
    "doubledate-q4-oct-mexican": {
        "at": "2026-10-01T14:00:00.000Z",
        "tokens": ("Mexican", "Brookline", "party of 4", "October 15 or 16, 2026"),
    },
    "doubledate-q1-jan27-french": {
        "at": "2027-01-02T12:00:00.000Z",
        "tokens": ("French", "Brookline", "party of 4", "January 14 or 15, 2027"),
    },
    "qd-booking-2026-10-sep15": {
        "at": "2026-09-15T14:00:00.000Z",
        "tokens": (
            "Brookline or Jamaica Plain",
            "party of 4",
            "6:30 PM",
            "October 9, 16, 23, or 30, 2026",
        ),
    },
    "qd-booking-2027-01-dec15": {
        "at": "2026-12-15T15:00:00.000Z",
        "tokens": (
            "Brookline or Jamaica Plain",
            "party of 4",
            "6:30 PM",
            "January 8, 15, 22, or 29, 2027",
        ),
    },
}


class CronPromptContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        payload = json.loads(JOBS_PATH.read_text())
        cls.jobs = {job["id"]: job for job in payload["jobs"]}
        cls.scopes = json.loads(SCOPES_PATH.read_text())["jobs"]
        cls.active_jobs = dict(cls.jobs)
        cls.active_scopes = dict(cls.scopes)
        archive = JOBS_PATH.parent / "archive"
        for date in ("2026-10-10", "2026-12-23"):
            retired = json.loads((archive / f"retired-one-shots-{date}.json").read_text())
            scopes = json.loads((archive / f"retired-booking-scopes-{date}.json").read_text())
            cls.jobs.update({job["id"]: job for job in retired["jobs"]})
            cls.scopes.update(scopes["jobs"])

    def test_only_remaining_restaurant_jobs_have_deployable_scopes(self) -> None:
        expected = {"doubledate-q1-jan27-french", "qd-booking-2027-01-dec15"}
        self.assertEqual(set(self.active_scopes), expected)
        self.assertEqual({job_id for job_id in self.active_jobs
                          if job_id.startswith(("datenight-", "doubledate-", "qd-booking-"))}, expected)

    def test_julia_triage_uses_raw_api_environment_account_routing(self) -> None:
        job = self.jobs["gws-julia-morning-triage-0001"]
        prompt = job["payload"]["message"]

        self.assertIn("GOOGLE_WORKSPACE_CLI_ACCOUNT=${JULIA_EMAIL}", prompt)
        self.assertNotIn("--account", prompt)
        self.assertNotIn("STARMARKET_GMAIL", prompt)
        self.assertNotIn("TRYFI_EMAIL", prompt)
        self.assertIn(
            "Retry once after 5 seconds only when the response contains the "
            'exact transient error `"Failed to get token"`',
            prompt,
        )
        self.assertIn(
            "A `No credentials provided` response is non-retryable",
            prompt,
        )
        self.assertIn("does not prove credentials were revoked", prompt)
        self.assertEqual(job["payload"]["timeoutSeconds"], 900)
        self.assertEqual(job["delivery"]["mode"], "none")
        self.assertEqual(job["schedule"]["expr"], "45 6 * * *")
        self.assertEqual(job["schedule"]["tz"], "America/New_York")

    def test_flower_bloom_watch_uses_allowlisted_openai_model_route(self) -> None:
        job = self.jobs["plant-watch-julia-blooms-2026"]

        self.assertEqual(job["payload"]["model"], "openai/gpt-5.6-sol")

    def test_julia_briefing_uses_only_deterministic_collector(self) -> None:
        job = self.jobs["gws-julia-morning-briefing-0001"]
        prompt = job["payload"]["message"]
        self.assertFalse(prompt.endswith("\n"), "Match the live briefing without a trailing newline")
        helper = (
            "/usr/bin/python3 /Users/dbochman/dotfiles/openclaw/bin/"
            "julia-morning-briefing-data.py"
        )

        self.assertEqual(prompt.count(helper), 1)
        self.assertNotIn("GOOGLE_WORKSPACE_CLI_ACCOUNT", prompt)
        self.assertNotIn("gws calendar", prompt)
        self.assertNotIn("gws gmail", prompt)
        self.assertNotIn("set +e", prompt)
        self.assertNotIn("status=$?", prompt)
        self.assertIn("do not make unrelated tool calls", prompt)
        self.assertNotIn("STARMARKET_GMAIL", prompt)
        self.assertNotIn("TRYFI_EMAIL", prompt)
        self.assertEqual(job["payload"]["timeoutSeconds"], 240)

    def test_briefings_preserve_handles_and_wait_for_terminal_results(self) -> None:
        for owner in ("julia", "dylan"):
            with self.subTest(owner=owner):
                job = self.jobs[f"gws-{owner}-morning-briefing-0001"]
                prompt = job["payload"]["message"]
                helper = (
                    "/usr/bin/python3 /Users/dbochman/dotfiles/openclaw/bin/"
                    f"{owner}-morning-briefing-data.py"
                )

                self.assertEqual(prompt.count(helper), 1)
                self.assertIn("Exactly one command launch does not mean exactly one tool call", prompt)
                self.assertIn("session_id, exit_code, output, and any outer exec cell ID", prompt)
                self.assertIn("use text(result), not text(result.output)", prompt)
                self.assertIn("If exec yields a running cell, use its wait tool", prompt)
                self.assertIn("write_stdin (empty chars) or process poll until terminal", prompt)
                self.assertIn("Accumulate output from the initial call and every poll in order", prompt)
                self.assertIn("Empty output while running is not a collection failure", prompt)
                self.assertNotIn("do not make any other tool calls", prompt)

    def test_briefings_bound_waiting_and_reject_incomplete_or_stale_results(self) -> None:
        for owner in ("julia", "dylan"):
            with self.subTest(owner=owner):
                job = self.jobs[f"gws-{owner}-morning-briefing-0001"]
                prompt = job["payload"]["message"]

                self.assertIn("at most 180 seconds from command launch", prompt)
                turn_timeout = {"julia": 240, "dylan": 360}[owner]
                self.assertEqual(job["payload"]["timeoutSeconds"], turn_timeout)
                self.assertIn(f"within the {turn_timeout}-second turn timeout", prompt)
                self.assertIn("150-second data deadline", prompt)
                self.assertIn("cancel only that execution", prompt)
                self.assertIn("without claiming cleanup", prompt)
                self.assertIn("Require a terminal exit code of 0", prompt)
                self.assertIn("exit_code or the tool's equivalent", prompt)
                self.assertIn("one complete schemaVersion 1 JSON object", prompt)
                self.assertIn("today's America/New_York date", prompt)
                if owner == "dylan":
                    self.assertIn("section objects (calendar, inbox, triage, and postTriage)", prompt)
                self.assertIn("all expected section objects", prompt)
                self.assertIn("Do not rerun the helper or substitute yesterday's output", prompt)
                self.assertIn("one source or triage failure must not suppress healthy sections", prompt)

    def test_julia_briefing_never_gives_all_clear_from_failed_triage(self) -> None:
        prompt = self.jobs["gws-julia-morning-briefing-0001"]["payload"]["message"]

        self.assertIn("triage.status ok means the handoff was parsed", prompt)
        self.assertIn("Only when handoffStatus is ok and attention is empty", prompt)
        self.assertIn("Never give an inbox all-clear from a failed or incomplete handoff", prompt)

    def test_dylan_briefing_never_calls_a_bounded_sample_the_whole_inbox(self) -> None:
        prompt = self.jobs["gws-dylan-morning-briefing-0001"]["payload"]["message"]
        self.assertIn("inventoryComplete", prompt)
        self.assertIn("observedCount", prompt)
        self.assertIn("not the whole inbox", prompt)
        self.assertIn("Never infer no outstanding work", prompt)
        self.assertIn("Unknown/null counts are not zero", prompt)

    def test_dylan_triage_matches_reviewed_julia_policy_with_separate_account(self) -> None:
        job = self.jobs["b7119197-b8e5-4f7d-9af2-edd268637cc8"]
        expected = self.jobs["gws-julia-morning-triage-0001"]["payload"]["message"]
        expected = expected.replace("Julia", "Dylan").replace("julia", "dylan")
        expected = expected.replace("JULIA_EMAIL", "DYLAN_EMAIL")
        expected = expected.replace("7:00 AM briefing", "8:00 AM briefing")
        expected = expected.replace("she must read", "he must read").replace("needs her", "needs him")
        self.assertEqual(job["payload"]["message"], expected)
        self.assertIn("GOOGLE_WORKSPACE_CLI_ACCOUNT=${DYLAN_EMAIL}", expected)
        self.assertNotIn("JULIA_EMAIL", expected)
        self.assertNotIn("julia-", expected)
        self.assertIn("dylan-inbox-review.py --scope actions", expected)
        self.assertIn("dylan-morning-briefing-data.py --publish-handoff <private-file>", expected)
        self.assertIn("currently running exact cron job", expected)
        self.assertIn("Your final response must be exactly that complete receipt JSON", expected)
        self.assertTrue(job["enabled"])
        self.assertEqual(job["delivery"]["mode"], "none")
        self.assertEqual(job["payload"]["timeoutSeconds"], 900)
        self.assertEqual(job["schedule"], {"kind": "cron", "expr": "40 7 * * *", "tz": "America/New_York"})

    def test_dylan_briefing_prioritizes_confirmed_actions_and_preserves_read_only_boundary(self) -> None:
        job = self.jobs["gws-dylan-morning-briefing-0001"]
        prompt = job["payload"]["message"]
        self.assertEqual(job["schedule"]["expr"], "0 8 * * *")
        self.assertEqual(job["payload"]["timeoutSeconds"], 360)
        self.assertEqual(job["delivery"]["to"], "chat_id:${DYLAN_CHAT_ID}")
        self.assertIn("Confirmed attention takes precedence", prompt)
        self.assertIn("keep open, defer, or close", prompt)
        self.assertIn("does not disable a verified post-triage new-arrival check", prompt)
        self.assertIn("unclassified read backlog is not reviewed daily", prompt)
        self.assertIn("postTriage.status ok or partial", prompt)
        self.assertIn("No email actions", prompt)
        self.assertNotIn("no action items unless", prompt)
        self.assertNotIn("julia-", prompt)

    def test_julia_triage_serializes_gmail_calls(self) -> None:
        prompt = self.jobs["gws-julia-morning-triage-0001"]["payload"]["message"]

        self.assertIn("Run Gmail CLI calls sequentially: at most one gws process at a time", prompt)
        self.assertIn("Do not use ThreadPoolExecutor, concurrent futures, xargs -P", prompt)
        self.assertIn("or parallel tool calls for Gmail", prompt)

    def test_julia_outcome_review_is_bounded_and_recommendations_only(self) -> None:
        prompt = self.jobs["gws-julia-morning-triage-0001"]["payload"]["message"]
        self.assertIn("Keep steps 1-6 unchanged", prompt)
        self.assertIn("no new labeling, stars, archiving, read-state changes, trashing, drafts, draft deletion, or sending", prompt)
        self.assertIn("Never feed these candidates back into steps 1-6", prompt)
        self.assertIn("20 distinct threads", prompt)
        self.assertIn("regardless of read state", prompt)
        self.assertIn("A sent reply alone is not proof of resolution", prompt)
        self.assertIn("do not infer success from an accepted write or counts alone", prompt)
        self.assertIn("--publish-handoff <private-file>", prompt)
        self.assertIn('"schemaVersion": 2', prompt)
        self.assertIn("Your final response must be exactly that complete receipt JSON", prompt)
        self.assertIn("Cron summaries are truncated at 2000 characters", prompt)
        self.assertIn("HANDOFF_PUBLICATION_FAILED", prompt)
        self.assertIn("never repeat Gmail mutations", prompt)
        self.assertIn("No corrective writes or retries during this verification", prompt)
        self.assertIn("julia-inbox-review.py --scope actions", prompt)
        self.assertNotIn("--scope backlog", prompt)
        self.assertNotIn('"backlogPreview"', prompt)
        self.assertNotIn("unclassifiedReadCount", prompt)
        self.assertIn("Never run backlog review in this scheduled job", prompt)
        self.assertLess(prompt.index("7. VERIFY CLEANUP"), prompt.index("8. OPTIONAL READ-ONLY"))
        self.assertIn("at least 210 seconds remain", prompt)
        self.assertIn("Reserve at least 30 seconds", prompt)
        self.assertIn("Store optional failures in review.errors, not the primary errors", prompt)
        self.assertIn("An optional review failure never retroactively invalidates the verified primary result", prompt)

    def test_julia_review_reminders_never_hide_unresolved_read_mail(self) -> None:
        prompt = self.jobs["gws-julia-morning-briefing-0001"]["payload"]["message"]
        self.assertIn("read as well as unread threads", prompt)
        self.assertIn("do not silently drop them", prompt)
        self.assertIn("keep open, defer, or close", prompt)
        self.assertIn("recommendations, not proof of completion", prompt)
        self.assertIn("actionMessageCount zero", prompt)
        self.assertIn("postTriage.status is ok with count zero", prompt)
        self.assertIn("Unknown/null counts or incomplete inventories are not zeros", prompt)
        self.assertIn("Confirmed attention takes precedence", prompt)
        self.assertIn("unclassified read backlog is not reviewed daily", prompt)
        self.assertIn("do not call verified cleanup failed", prompt)
        self.assertIn("does not disable a verified post-triage new-arrival check", prompt)

    def test_julia_triage_preserves_completed_work_after_later_auth_failure(self) -> None:
        prompt = self.jobs["gws-julia-morning-triage-0001"]["payload"]["message"]

        self.assertIn("After a successful preflight", prompt)
        self.assertIn("stop further Gmail calls without retrying the failed operation", prompt)
        self.assertIn("return `status: partial`, preserve actual completed-work counters", prompt)
        self.assertIn("Never reset counters or claim no mailbox changes if earlier changes succeeded", prompt)
        self.assertIn("record that it was not refreshed", prompt)
        self.assertIn("The single allowed token retry applies only to the read-only preflight", prompt)
        self.assertIn("reserve `auth_error` with zero counters for a failed preflight before mailbox changes", prompt)
        self.assertIn("Never automatically retry a send, draft creation", prompt)

    def test_double_date_invites_use_general_identity_keys(self) -> None:
        for job_id in (
            "doubledate-q4-oct-mexican",
            "doubledate-q1-jan27-french",
        ):
            with self.subTest(job_id=job_id):
                prompt = self.jobs[job_id]["payload"]["message"]
                self.assertIn("${DYLAN_EMAIL}", prompt)
                self.assertIn("${JULIA_EMAIL}", prompt)
                self.assertNotIn("TRYFI_EMAIL", prompt)
                self.assertNotIn("STARMARKET_GMAIL", prompt)

    def test_restaurant_jobs_keep_standing_authorization_and_safeguards(self) -> None:
        restaurant_ids = [
            job_id
            for job_id in self.jobs
            if job_id.startswith(("datenight-", "doubledate-", "qd-booking-"))
        ]
        self.assertEqual(set(restaurant_ids), set(RESTAURANT_JOBS))
        self.assertEqual(set(self.scopes), set(RESTAURANT_JOBS))
        for job_id in restaurant_ids:
            with self.subTest(job_id=job_id):
                job = self.jobs[job_id]
                self.assertEqual(job["enabled"], job_id != "qd-booking-2027-01-dec15")
                self.assertTrue(job["deleteAfterRun"])
                self.assertEqual(job["delivery"]["mode"], "none")
                self.assertEqual(job["schedule"]["kind"], "at")
                self.assertEqual(job["schedule"]["at"], RESTAURANT_JOBS[job_id]["at"])
                prompt = job["payload"]["message"]
                self.assertTrue(prompt.startswith("IDEMPOTENCY CHECK FIRST:"))
                command = f"`~/.openclaw/bin/restaurant-book run --job-id {job_id}`"
                self.assertEqual(prompt.count(command), 1)
                self.assertIn(
                    "the sole reservation-account idempotency check, restaurant "
                    "search, ranking, and booking path",
                    prompt,
                )
                self.assertIn("It searches both Resy and OpenTable", prompt)
                self.assertIn("This enabled canonical one-shot and its deployed scope authorize one surprise", prompt)
                self.assertIn("No durable exact-restaurant or exact-platform approval is required", prompt)
                self.assertIn(
                    "Across both providers, at most one total reservation "
                    "mutation is allowed",
                    prompt,
                )
                self.assertIn(
                    "do not retry and do not fall back to another provider, "
                    "restaurant, date, or time",
                    prompt,
                )
                self.assertIn("If `mutation_attempted` or `reservation_may_exist` is true", prompt)
                self.assertIn("send exactly one final status message yourself", prompt)
                self.assertIn("Do not perform another reservation action", prompt)
                self.assertNotIn("restaurant-book plan", prompt)
                self.assertNotIn("resy reservations", prompt.lower())
                self.assertNotIn("resy availability", prompt.lower())
                self.assertNotIn("resy book", prompt.lower())
                self.assertNotIn("opentable-book", prompt.lower())
                self.assertNotIn("opentable-reservations", prompt.lower())
                self.assertNotIn("confirmation number", prompt.lower())
                self.assertNotIn("RESY_CACHE_ONLY", prompt)
                self.assertNotIn(".secrets-cache", prompt)
                self.assertNotIn("OP_SERVICE_ACCOUNT_TOKEN", prompt)
                self.assertNotIn("op read", prompt)
                for token in RESTAURANT_JOBS[job_id]["tokens"]:
                    self.assertIn(token, prompt)

                scope = self.scopes[job_id]
                self.assertEqual(scope["providers"], ["resy", "opentable"])
                self.assertEqual(scope["authorization"]["kind"], "canonical-cron-standing")
                self.assertEqual(scope["authorization"]["max_mutation_attempts"], 1)

    def test_restaurant_calendar_side_effects_follow_confirmation(self) -> None:
        for job_id in RESTAURANT_JOBS:
            prompt = self.jobs[job_id]["payload"]["message"]
            with self.subTest(job_id=job_id):
                if job_id.startswith("datenight-"):
                    self.assertIn(
                        "perform a complete and conclusive matching-event check",
                        prompt,
                    )
                    self.assertIn("create at most one event only when that check succeeds", prompt)
                    self.assertIn(
                        "If Calendar is unavailable, incomplete, malformed, or uncertain, "
                        "create no event",
                        prompt,
                    )
                    self.assertIn(
                        "For `already_reserved`, report the existing reservation "
                        "and do not create an event",
                        prompt,
                    )
                else:
                    self.assertIn("Inspect Julia's Google Calendar", prompt)
                    self.assertIn(
                        "Treat the precheck as clear only when the Calendar query succeeds",
                        prompt,
                    )
                    self.assertIn(
                        "If Calendar is unavailable, authentication fails, pagination "
                        "is incomplete, or any result is malformed or uncertain",
                        prompt,
                    )
                    self.assertIn(
                        "That repeat check must meet the same complete and conclusive standard",
                        prompt,
                    )
                    self.assertIn(
                        "if it does not, do not create or update any event",
                        prompt,
                    )
                    self.assertIn("If a matching event exists, reuse it", prompt)
                    self.assertIn(
                        "Include a confirmation/reference only if the coordinator "
                        "result explicitly returns one",
                        prompt,
                    )
                    self.assertIn(
                        "never fetch, derive, or invent it",
                        prompt,
                    )
                    self.assertIn(
                        "Do not create a calendar event for any non-confirmed "
                        "coordinator result",
                        prompt,
                    )

    def test_restaurant_scope_metadata_matches_the_standing_authorization(self) -> None:
        self.assertEqual(
            self.scopes["datenight-aug-farmtotable"]["search"]["eligible_cuisine_terms"],
            ["Farm-to-Table"],
        )
        self.assertEqual(
            self.scopes["datenight-nov-american"]["search"]["eligible_cuisine_terms"],
            ["Modern American", "New American"],
        )
        self.assertEqual(
            self.scopes["datenight-dec-upscale"]["search"]["minimum_price_tier"],
            3,
        )
        for job_id in set(RESTAURANT_JOBS) - {"datenight-dec-upscale"}:
            with self.subTest(job_id=job_id):
                self.assertIsNone(self.scopes[job_id]["search"]["minimum_price_tier"])
        for job_id in ("qd-booking-2026-10-sep15", "qd-booking-2027-01-dec15"):
            with self.subTest(job_id=job_id):
                prompt = self.jobs[job_id]["payload"]["message"]
                self.assertNotIn("varying from previous quarters", prompt)
                self.assertNotIn("choosing a fresh restaurant", prompt)

    def test_completed_july_restaurant_jobs_are_not_redeployable(self) -> None:
        self.assertNotIn("datenight-jul-japanese", self.jobs)
        self.assertNotIn("doubledate-q3-jul-korean", self.jobs)

    def test_weekly_finance_cron_is_bounded_exact_command(self) -> None:
        job = self.jobs["financial-scrape-0001"]
        self.assertEqual(
            job["payload"],
            {
                "kind": "command",
                "argv": [
                    "/opt/homebrew/bin/python3",
                    "/Users/dbochman/.openclaw/bin/weekly-financial-scrape.py",
                ],
                "timeoutSeconds": 14_400,
                "noOutputTimeoutSeconds": 3_000,
                "outputMaxBytes": 32_768,
            },
        )
        self.assertEqual(job["delivery"], {"mode": "none"})
        self.assertEqual(
            job["failureAlert"],
            {
                "after": 1,
                "mode": "announce",
                "channel": "imessage",
                "to": "chat_id:${DYLAN_CHAT_ID}",
                "cooldownMs": 21_600_000,
            },
        )

    def test_weekly_finance_alert_delivery_cannot_rerun_financial_work(self) -> None:
        job = self.jobs["financial-scrape-alert-delivery-0001"]

        self.assertEqual(job["schedule"]["expr"], "*/15 * * * *")
        self.assertEqual(job["delivery"], {"mode": "none"})
        self.assertEqual(
            job["payload"],
            {
                "kind": "command",
                "argv": [
                    "/opt/homebrew/bin/python3",
                    "/Users/dbochman/.openclaw/bin/financial-scrape-alert-notifier.py",
                ],
                "timeoutSeconds": 600,
                "noOutputTimeoutSeconds": 420,
                "outputMaxBytes": 4_096,
            },
        )
        self.assertNotIn("weekly-financial-scrape.py", json.dumps(job["payload"]))
        self.assertEqual(
            job["failureAlert"],
            {
                "after": 1,
                "mode": "announce",
                "channel": "imessage",
                "to": "chat_id:${DYLAN_CHAT_ID}",
                "cooldownMs": 21_600_000,
            },
        )


if __name__ == "__main__":
    unittest.main()
