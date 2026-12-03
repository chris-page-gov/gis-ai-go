from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from plan_ci_impact import (  # noqa: E402
    ImpactPlanError,
    MAX_CHANGED_PATHS,
    MAX_PATH_BYTES,
    canonical_json_bytes,
    changed_paths_between,
    load_impact_map,
    plan_for_paths,
    resolve_repository_root,
    write_new_output,
)
from gateway_image import CONTEXT_FILES, CONTEXT_ROOTS  # noqa: E402


MAP_RELATIVE_PATH = Path(".github/ci/verification-impact-map.v2.json")
MAP_PATH = ROOT / MAP_RELATIVE_PATH
SOURCE_LOCK_PATH = ROOT / "okf" / "source-lock.json"
BASE = "1" * 40
HEAD = "2" * 40
REQUIRED_OKF_PR_LANES = {"gateway_image", "repository_assurance"}
RESEARCH_OKF_INPUTS = (
    "docs/research/2026-08-19/research-pack/data/providers.json",
    "docs/research/2026-08-19/research-pack/data/sources.json",
    "docs/research/2026-08-19/research-pack/data/workflows.json",
)
LOCKED_OKF_INPUTS = tuple(
    item["path"]
    for item in json.loads(SOURCE_LOCK_PATH.read_text(encoding="utf-8"))["inputs"]
)
TRACKED_PATHS = tuple(
    path.decode("utf-8")
    for path in subprocess.check_output(
        ("git", "ls-files", "--cached", "-z"), cwd=ROOT
    ).split(b"\0")
    if path
)
GATEWAY_CONTEXT_PATHS = tuple(
    path
    for path in TRACKED_PATHS
    if path in CONTEXT_FILES
    or any(path == root or path.startswith(f"{root}/") for root in CONTEXT_ROOTS)
)


class CiImpactPlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.impact_map = load_impact_map(MAP_PATH)

    def plan(self, *paths: str) -> dict[str, object]:
        return plan_for_paths(
            self.impact_map,
            paths,
            base_commit=BASE,
            head_commit=HEAD,
            event="pull_request",
        )

    def assert_locked_okf_inputs_select_image_assurance(self, impact_map: object) -> None:
        for path in LOCKED_OKF_INPUTS:
            plan = plan_for_paths(
                impact_map,
                [path],
                base_commit=BASE,
                head_commit=HEAD,
                event="pull_request",
            )
            self.assertTrue(
                REQUIRED_OKF_PR_LANES.issubset(set(plan["selected_lanes"])),
                f"locked OKF input {path!r} did not select repository and image assurance",
            )

    def test_plan_v2_is_closed_and_uses_a_boolean_gateway_scalar(self) -> None:
        plan = self.plan("docs/implementation/ROADMAP.md")
        self.assertEqual(
            set(plan),
            {
                "always_run",
                "applicable_lanes",
                "base_commit",
                "changed_path_count",
                "changed_paths",
                "enforced",
                "event",
                "force_full",
                "force_full_rule_ids",
                "gateway_image_required",
                "head_commit",
                "lane_decisions",
                "map_sha256",
                "matched_rule_ids",
                "matches",
                "mode",
                "reason",
                "schema",
                "selected_lanes",
                "unmatched_paths",
            },
        )
        self.assertEqual(plan["schema"], "gis-ai-go.ci-impact-plan.v2")
        self.assertEqual(plan["mode"], "shadow")
        self.assertIs(plan["enforced"], False)
        self.assertIs(type(plan["gateway_image_required"]), bool)
        self.assertIs(plan["gateway_image_required"], False)
        self.assertEqual(
            plan["lane_decisions"],
            {
                "gateway-provenance": False,
                "gateway_attestation_verification": False,
                "gateway_image": False,
                "gateway_independent_image": False,
                "provenance": False,
                "repository_assurance": True,
            },
        )
        self.assertIn(b'"gateway_image_required":false', canonical_json_bytes(plan))

    def test_every_current_tracked_path_has_an_explicit_fail_closed_route(self) -> None:
        self.assertGreaterEqual(len(TRACKED_PATHS), 832)
        for path in TRACKED_PATHS:
            with self.subTest(path=path):
                self.assertEqual(self.plan(path)["unmatched_paths"], [])

    def test_every_current_gateway_context_path_requires_image_assurance(self) -> None:
        self.assertGreaterEqual(len(GATEWAY_CONTEXT_PATHS), 235)
        omitted: list[str] = []
        for path in GATEWAY_CONTEXT_PATHS:
            plan = self.plan(path)
            if plan["gateway_image_required"] is not True:
                omitted.append(path)
        self.assertEqual(omitted, [])

    def test_qual_harness_change_selects_repository_assurance_only(self) -> None:
        plan = self.plan("scripts/qual_206_claude_capability_harness.mjs")
        self.assertFalse(plan["force_full"])
        self.assertIs(plan["gateway_image_required"], False)
        self.assertEqual(plan["reason"], "matched-rules")
        self.assertEqual(plan["selected_lanes"], ["repository_assurance"])
        self.assertEqual(
            plan["matched_rule_ids"],
            ["qual-206-evidence", "repository-tests-and-tooling"],
        )

    def test_qual_schema_also_selects_the_gateway_derivation_chain(self) -> None:
        plan = self.plan("schemas/qual-206-claude-capability-evidence-v1.schema.json")
        self.assertFalse(plan["force_full"])
        self.assertIs(plan["gateway_image_required"], True)
        self.assertEqual(
            plan["selected_lanes"],
            [
                "gateway_image",
                "repository_assurance",
            ],
        )
        self.assertEqual(plan["matched_rule_ids"], ["gateway-build-context"])

    def test_documentation_change_selects_repository_assurance_only(self) -> None:
        plan = self.plan("docs/implementation/ROADMAP.md")
        self.assertFalse(plan["force_full"])
        self.assertIs(plan["gateway_image_required"], False)
        self.assertEqual(plan["selected_lanes"], ["repository_assurance"])
        self.assertEqual(plan["matched_rule_ids"], ["documentation-and-governance"])

    def test_explorer_publication_pin_requires_complete_assurance(self) -> None:
        plan = self.plan("config/explorer-publication.json")
        self.assertTrue(plan["force_full"])
        self.assertTrue(plan["gateway_image_required"])
        self.assertEqual(plan["unmatched_paths"], [])
        self.assertIn("global-assurance-control", plan["matched_rule_ids"])
        self.assertEqual(
            set(plan["selected_lanes"]), set(plan["applicable_lanes"])
        )
        self.assertIn("explorer_pages_candidate", plan["always_run"])

    def test_locked_research_inputs_select_okf_image_assurance(self) -> None:
        for path in RESEARCH_OKF_INPUTS:
            with self.subTest(path=path):
                plan = self.plan(path)
                self.assertFalse(plan["force_full"])
                self.assertEqual(
                    plan["selected_lanes"],
                    ["gateway_image", "repository_assurance"],
                )
                self.assertEqual(
                    plan["matched_rule_ids"],
                    ["documentation-and-governance", "governed-okf-publication"],
                )

    def test_every_locked_okf_input_selects_repository_and_image_assurance(self) -> None:
        self.assert_locked_okf_inputs_select_image_assurance(self.impact_map)

    def test_nearby_unlocked_research_document_remains_repository_only(self) -> None:
        plan = self.plan(
            "docs/research/2026-08-19/research-pack/data/decisions.json"
        )
        self.assertFalse(plan["force_full"])
        self.assertEqual(plan["selected_lanes"], ["repository_assurance"])
        self.assertEqual(plan["matched_rule_ids"], ["documentation-and-governance"])

    def test_locked_research_inputs_force_full_exact_commit_on_main(self) -> None:
        for path in RESEARCH_OKF_INPUTS:
            with self.subTest(path=path):
                plan = plan_for_paths(
                    self.impact_map,
                    [path],
                    base_commit=BASE,
                    head_commit=HEAD,
                    event="push_main",
                )
                self.assertTrue(plan["force_full"])
                self.assertEqual(plan["reason"], "protected-main-exact-commit")
                self.assertEqual(
                    plan["selected_lanes"], list(self.impact_map.full_lanes)
                )

    def test_source_lock_coverage_fails_if_a_locked_mapping_is_removed(self) -> None:
        document = json.loads(MAP_PATH.read_text(encoding="utf-8"))
        rule = next(
            item
            for item in document["rules"]
            if item["id"] == "governed-okf-publication"
        )
        rule["patterns"].remove(RESEARCH_OKF_INPUTS[0])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "map.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            mutated_map = load_impact_map(path)
            with self.assertRaises(AssertionError):
                self.assert_locked_okf_inputs_select_image_assurance(mutated_map)

    def test_global_workflow_change_selects_every_lane(self) -> None:
        plan = self.plan(".github/workflows/ci.yml")
        self.assertTrue(plan["force_full"])
        self.assertIs(plan["gateway_image_required"], True)
        self.assertEqual(plan["reason"], "force-full-rule")
        self.assertEqual(
            plan["selected_lanes"], ["gateway_image", "repository_assurance"]
        )
        self.assertEqual(plan["force_full_rule_ids"], ["global-assurance-control"])

    def test_unknown_path_fails_closed_to_every_lane(self) -> None:
        plan = self.plan("future-component/source/new-runtime.ts")
        self.assertTrue(plan["force_full"])
        self.assertIs(plan["gateway_image_required"], True)
        self.assertEqual(plan["reason"], "unmatched-path")
        self.assertEqual(plan["unmatched_paths"], ["future-component/source/new-runtime.ts"])
        self.assertEqual(
            plan["selected_lanes"], ["gateway_image", "repository_assurance"]
        )

    def test_private_sites_pilot_retains_full_shadow_assurance(self) -> None:
        for relative in (
            "README.md", "app/pilot/mcp/route.ts", "app/pilot/page.tsx",
            "drizzle/0001_sites_pilot.sql", "server/sites-pilot-runtime.mjs",
            "future-config.json",
        ):
            path = f"sites/private-pilot/{relative}"
            with self.subTest(path=path):
                plan = self.plan(path)
                self.assertEqual(plan["unmatched_paths"], [])
                self.assertEqual(plan["matched_rule_ids"], ["private-sites-pilot"])
                self.assertEqual(plan["force_full_rule_ids"], ["private-sites-pilot"])
                self.assertTrue(plan["force_full"])
                self.assertTrue(plan["gateway_image_required"])
                self.assertEqual(
                    plan["selected_lanes"], ["gateway_image", "repository_assurance"]
                )
                self.assertEqual(plan["mode"], "shadow")
                self.assertIs(plan["enforced"], False)
                main = plan_for_paths(
                    self.impact_map, [path], base_commit=BASE,
                    head_commit=HEAD, event="push_main",
                )
                self.assertEqual(main["reason"], "protected-main-exact-commit")
                self.assertEqual(main["selected_lanes"], list(self.impact_map.full_lanes))
        sibling = self.plan("sites/private-pilot-next/app/pilot/mcp/route.ts")
        self.assertEqual(sibling["reason"], "unmatched-path")
        self.assertTrue(sibling["force_full"])

    def test_okf_plus_inventory_has_explicit_full_shadow_assurance(self) -> None:
        for path in (
            "okf-plus/README.md", "okf-plus/context.jsonld", "okf-plus/records/os-ngd/collection.md",
            "okf-plus/source-snapshots/os-ngd.json", "okf-plus/profile/record.schema.json",
            "okf-plus/vendor/okf-explorer/engine.mjs", "okf-plus/evaluation/questions.json",
            "okf-plus/future-config.json", "okf-plus-core03/index.md",
            "okf-plus-core03/records/geospatial-concepts/example.md",
        ):
            with self.subTest(path=path):
                plan = self.plan(path)
                self.assertEqual(plan["unmatched_paths"], [])
                self.assertEqual(plan["matched_rule_ids"], ["okf-plus-metadata-inventory"])
                self.assertEqual(plan["force_full_rule_ids"], ["okf-plus-metadata-inventory"])
                self.assertIs(plan["force_full"], True)
                self.assertEqual(plan["selected_lanes"], plan["applicable_lanes"])
                self.assertEqual(plan["mode"], "shadow")
                self.assertIs(plan["enforced"], False)
                main = plan_for_paths(
                    self.impact_map, [path], base_commit=BASE,
                    head_commit=HEAD, event="push_main",
                )
                self.assertEqual(main["reason"], "protected-main-exact-commit")
                self.assertEqual(main["selected_lanes"], list(self.impact_map.full_lanes))
        sibling = self.plan("okf-plus-next/records/new.md")
        self.assertEqual(sibling["reason"], "unmatched-path")
        self.assertIs(sibling["force_full"], True)

    def test_each_frontend_has_an_explicit_source_and_configuration_route(self) -> None:
        for app, rule in (
            ("public-explorer", "public-explorer-publication"),
            ("webmcp-explorer", "webmcp-explorer-candidate"),
            ("public-data-workbench", "public-data-workbench-candidate"),
        ):
            for relative in (
                ".gitignore", "README.md", "index.html", "package.json",
                "src/future-module.ts", "test/future-module.test.ts",
                "tsconfig.json", "vite.config.ts", "vitest.config.ts",
            ):
                with self.subTest(app=app, relative=relative):
                    plan = self.plan(f"apps/{app}/{relative}")
                    self.assertEqual(plan["unmatched_paths"], [])
                    self.assertEqual(plan["matched_rule_ids"], [rule])
                    self.assertEqual(plan["selected_lanes"], ["repository_assurance"])
                    self.assertFalse(plan["force_full"])
                    self.assertFalse(plan["gateway_image_required"])
                    self.assertIs(plan["enforced"], False)
        # The explicit app rule must not admit a similarly named future sibling.
        unknown = self.plan("apps/public-data-workbench-next/src/main.ts")
        self.assertEqual(unknown["reason"], "unmatched-path")
        self.assertTrue(unknown["force_full"])

    def test_workbench_main_changes_still_require_full_exact_commit_assurance(self) -> None:
        plan = plan_for_paths(
            self.impact_map,
            ["apps/public-data-workbench/src/controller.ts"],
            base_commit=BASE,
            head_commit=HEAD,
            event="push_main",
        )
        self.assertEqual(plan["reason"], "protected-main-exact-commit")
        self.assertEqual(plan["selected_lanes"], list(self.impact_map.full_lanes))
        self.assertTrue(plan["force_full"])

    def test_empty_change_set_fails_closed_to_every_lane(self) -> None:
        plan = self.plan()
        self.assertTrue(plan["force_full"])
        self.assertIs(plan["gateway_image_required"], True)
        self.assertEqual(plan["reason"], "empty-change-set")
        self.assertEqual(
            plan["selected_lanes"], ["gateway_image", "repository_assurance"]
        )

    def test_gateway_dependency_closure_is_expanded_deterministically(self) -> None:
        plan = self.plan("apps/mcp-gateway/src/server.ts")
        self.assertEqual(
            plan["selected_lanes"],
            [
                "gateway_image",
                "repository_assurance",
            ],
        )
        self.assertEqual(
            canonical_json_bytes(plan),
            canonical_json_bytes(self.plan("apps/mcp-gateway/src/server.ts")),
        )

    def test_push_main_gateway_plan_expands_the_provenance_chain(self) -> None:
        plan = plan_for_paths(
            self.impact_map,
            ["apps/mcp-gateway/src/server.ts"],
            base_commit=BASE,
            head_commit=HEAD,
            event="push_main",
        )
        self.assertEqual(
            plan["selected_lanes"],
            [
                "gateway-provenance",
                "gateway_attestation_verification",
                "gateway_image",
                "gateway_independent_image",
                "provenance",
                "repository_assurance",
            ],
        )
        self.assertEqual(plan["reason"], "protected-main-exact-commit")
        self.assertTrue(plan["force_full"])
        self.assertIs(plan["gateway_image_required"], True)

    def test_push_main_documentation_plan_retains_full_exact_commit_evidence(self) -> None:
        plan = plan_for_paths(
            self.impact_map,
            ["docs/implementation/ROADMAP.md"],
            base_commit=BASE,
            head_commit=HEAD,
            event="push_main",
        )
        self.assertEqual(plan["reason"], "protected-main-exact-commit")
        self.assertEqual(plan["selected_lanes"], list(self.impact_map.full_lanes))

    def test_unsafe_changed_path_is_rejected(self) -> None:
        with self.assertRaisesRegex(ImpactPlanError, "unsafe path component"):
            self.plan("../outside")
        with self.assertRaisesRegex(ImpactPlanError, "control character"):
            self.plan("docs/forged\nheading.md")

    def test_exact_changed_path_limit_preserves_full_assurance_for_unknown_path(self) -> None:
        paths = [f"docs/metadata-{index:05d}.md" for index in range(65_535)]
        paths.append("unmapped-metadata/inventory.json")
        self.assertEqual(MAX_CHANGED_PATHS, 65_536)
        plan = self.plan(*paths)
        self.assertEqual(plan["changed_path_count"], 65_536)
        self.assertEqual(plan["unmatched_paths"], ["unmapped-metadata/inventory.json"])
        self.assertEqual(plan["reason"], "unmatched-path")
        self.assertIs(plan["force_full"], True)
        self.assertEqual(plan["selected_lanes"], plan["applicable_lanes"])
        self.assertEqual(plan["mode"], "shadow")
        self.assertIs(plan["enforced"], False)

    def test_changed_path_limit_rejects_one_over_before_deduplication(self) -> None:
        with self.assertRaisesRegex(ImpactPlanError, "changed-path count"):
            self.plan(*(["docs/repeated.md"] * 65_537))

    def test_path_byte_limit_is_retained_for_large_inventory_support(self) -> None:
        # Count UTF-8 bytes, including a multibyte character, rather than characters.
        path = "docs/" + ("a" * (4_096 - 7)) + "é"
        self.assertEqual(MAX_PATH_BYTES, 4_096)
        self.assertEqual(len(path.encode("utf-8")), 4_096)
        self.assertEqual(self.plan(path)["changed_paths"], [path])
        with self.assertRaisesRegex(ImpactPlanError, "invalid byte length"):
            self.plan(path + "x")

    def test_map_rejects_a_non_full_unknown_path_policy(self) -> None:
        document = json.loads(MAP_PATH.read_text(encoding="utf-8"))
        document["unknown_path_policy"] = "none"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "map.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            with self.assertRaisesRegex(ImpactPlanError, "must select full assurance"):
                load_impact_map(path)

    def test_map_requires_gateway_image_for_both_planning_events(self) -> None:
        document = json.loads(MAP_PATH.read_text(encoding="utf-8"))
        lane = next(
            item for item in document["lanes"] if item["id"] == "gateway_image"
        )
        lane["events"] = ["push_main"]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "map.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            with self.assertRaisesRegex(
                ImpactPlanError, "must be available for pull requests"
            ):
                load_impact_map(path)

    def test_map_rejects_duplicate_keys_and_non_standard_constants(self) -> None:
        source = MAP_PATH.read_text(encoding="utf-8")
        invalid_documents = (
            (
                source.replace(
                    '"mode": "shadow",',
                    '"mode": "shadow",\n  "mode": "shadow",',
                    1,
                ),
                "duplicate JSON key",
            ),
            (
                source.replace('"mode": "shadow"', '"mode": NaN', 1),
                "non-standard JSON constant",
            ),
        )
        with tempfile.TemporaryDirectory() as directory:
            for index, (content, message) in enumerate(invalid_documents):
                with self.subTest(message=message):
                    path = Path(directory) / f"invalid-{index}.json"
                    path.write_text(content, encoding="utf-8")
                    with self.assertRaisesRegex(ImpactPlanError, message):
                        load_impact_map(path)

    def test_map_rejects_an_event_incompatible_dependency(self) -> None:
        document = json.loads(MAP_PATH.read_text(encoding="utf-8"))
        lane = next(
            item
            for item in document["lanes"]
            if item["id"] == "gateway_attestation_verification"
        )
        lane["events"] = ["pull_request", "push_main"]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "map.json"
            path.write_text(json.dumps(document), encoding="utf-8")
            with self.assertRaisesRegex(ImpactPlanError, "not available"):
                load_impact_map(path)

    def test_git_rename_inventory_includes_old_and_new_paths(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run(("git", "init", "-q"), cwd=root, check=True)
            subprocess.run(
                ("git", "config", "user.email", "ci-impact@example.invalid"),
                cwd=root,
                check=True,
            )
            subprocess.run(
                ("git", "config", "user.name", "CI impact test"),
                cwd=root,
                check=True,
            )
            old = root / "docs" / "old.md"
            old.parent.mkdir()
            old.write_text("bounded\n", encoding="utf-8")
            subprocess.run(("git", "add", "docs/old.md"), cwd=root, check=True)
            subprocess.run(("git", "commit", "-qm", "first"), cwd=root, check=True)
            base = subprocess.check_output(("git", "rev-parse", "HEAD"), cwd=root).decode(
                "ascii"
            ).strip()
            subprocess.run(
                ("git", "mv", "docs/old.md", "docs/new.md"), cwd=root, check=True
            )
            subprocess.run(("git", "commit", "-qm", "rename"), cwd=root, check=True)
            head = subprocess.check_output(("git", "rev-parse", "HEAD"), cwd=root).decode(
                "ascii"
            ).strip()
            self.assertEqual(
                changed_paths_between(root, base, head),
                ("docs/new.md", "docs/old.md"),
            )

    def test_git_inventory_limit_counts_both_rename_paths(self) -> None:
        for count in (65_536, 65_537):
            with self.subTest(changed_path_count=count):
                paths = [f"docs/metadata-{index:05d}.md" for index in range(count - 2)]
                raw = b"".join(b"A\0" + path.encode("utf-8") + b"\0" for path in paths)
                raw += b"R100\0docs/old.md\0docs/new.md\0"
                with patch(
                    "plan_ci_impact._run_git",
                    side_effect=[b"", b"", HEAD.encode("ascii") + b"\n", raw],
                ):
                    if count == 65_536:
                        observed = changed_paths_between(ROOT, BASE, HEAD)
                        self.assertEqual(len(observed), 65_536)
                        self.assertEqual(
                            observed,
                            tuple(sorted([*paths, "docs/old.md", "docs/new.md"])),
                        )
                    else:
                        with self.assertRaisesRegex(ImpactPlanError, "changed-path count"):
                            changed_paths_between(ROOT, BASE, HEAD)

    def test_locked_input_rename_evaluates_old_and_new_paths(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run(("git", "init", "-q"), cwd=root, check=True)
            subprocess.run(
                ("git", "config", "user.email", "ci-impact@example.invalid"),
                cwd=root,
                check=True,
            )
            subprocess.run(
                ("git", "config", "user.name", "CI impact test"),
                cwd=root,
                check=True,
            )
            old = root / RESEARCH_OKF_INPUTS[0]
            old.parent.mkdir(parents=True)
            old.write_text("{}\n", encoding="utf-8")
            subprocess.run(("git", "add", RESEARCH_OKF_INPUTS[0]), cwd=root, check=True)
            subprocess.run(("git", "commit", "-qm", "first"), cwd=root, check=True)
            base = subprocess.check_output(("git", "rev-parse", "HEAD"), cwd=root).decode(
                "ascii"
            ).strip()
            new_path = "docs/research/2026-08-19/research-pack/data/decisions.json"
            subprocess.run(
                ("git", "mv", RESEARCH_OKF_INPUTS[0], new_path), cwd=root, check=True
            )
            subprocess.run(("git", "commit", "-qm", "rename"), cwd=root, check=True)
            head = subprocess.check_output(("git", "rev-parse", "HEAD"), cwd=root).decode(
                "ascii"
            ).strip()
            changed_paths = changed_paths_between(root, base, head)
            self.assertEqual(changed_paths, (new_path, RESEARCH_OKF_INPUTS[0]))
            plan = plan_for_paths(
                self.impact_map,
                changed_paths,
                base_commit=base,
                head_commit=head,
                event="pull_request",
            )
            self.assertTrue(REQUIRED_OKF_PR_LANES.issubset(set(plan["selected_lanes"])))

    def test_cli_plans_an_explicit_repository_root_independent_of_script_location(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            subprocess.run(("git", "init", "-q"), cwd=root, check=True)
            subprocess.run(
                ("git", "config", "user.email", "ci-impact@example.invalid"),
                cwd=root,
                check=True,
            )
            subprocess.run(
                ("git", "config", "user.name", "CI impact test"),
                cwd=root,
                check=True,
            )
            map_path = root / MAP_RELATIVE_PATH
            map_path.parent.mkdir(parents=True)
            map_path.write_bytes(MAP_PATH.read_bytes())
            document = root / "docs" / "example.md"
            document.parent.mkdir()
            document.write_text("first\n", encoding="utf-8")
            subprocess.run(("git", "add", "."), cwd=root, check=True)
            subprocess.run(("git", "commit", "-qm", "base"), cwd=root, check=True)
            base = subprocess.check_output(("git", "rev-parse", "HEAD"), cwd=root).decode(
                "ascii"
            ).strip()
            document.write_text("second\n", encoding="utf-8")
            subprocess.run(("git", "add", "docs/example.md"), cwd=root, check=True)
            subprocess.run(("git", "commit", "-qm", "head"), cwd=root, check=True)
            head = subprocess.check_output(("git", "rev-parse", "HEAD"), cwd=root).decode(
                "ascii"
            ).strip()

            result = subprocess.run(
                (
                    sys.executable,
                    str(SCRIPTS / "plan_ci_impact.py"),
                    "--base",
                    base,
                    "--head",
                    head,
                    "--repository-root",
                    str(root),
                    "--event",
                    "pull_request",
                    "--map",
                    MAP_RELATIVE_PATH.as_posix(),
                    "--output",
                    "artifacts/ci/impact-plan.json",
                ),
                cwd=ROOT,
                check=True,
                capture_output=True,
            )
            plan = json.loads(result.stdout)
            self.assertEqual(plan["changed_paths"], ["docs/example.md"])
            self.assertIs(plan["gateway_image_required"], False)
            self.assertEqual(
                (root / "artifacts/ci/impact-plan.json").read_bytes(),
                canonical_json_bytes(plan),
            )

    def test_repository_root_rejects_nested_and_linked_aliases(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            subprocess.run(("git", "init", "-q"), cwd=root, check=True)
            nested = root / "nested"
            nested.mkdir()
            self.assertEqual(resolve_repository_root(root), root)
            with self.assertRaisesRegex(ImpactPlanError, "exact Git worktree root"):
                resolve_repository_root(nested)
            linked = root.parent / f"{root.name}-linked"
            linked.symlink_to(root, target_is_directory=True)
            try:
                with self.assertRaisesRegex(ImpactPlanError, "real directory"):
                    resolve_repository_root(linked)
            finally:
                linked.unlink()

    def test_output_is_new_and_repository_relative(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = write_new_output(root, Path("artifacts/ci/plan.json"), b"{}\n")
            self.assertEqual(target.read_bytes(), b"{}\n")
            with self.assertRaisesRegex(ImpactPlanError, "already exists"):
                write_new_output(root, Path("artifacts/ci/plan.json"), b"{}\n")
            with self.assertRaisesRegex(ImpactPlanError, "repository relative"):
                write_new_output(root, Path("/tmp/plan.json"), b"{}\n")


if __name__ == "__main__":
    unittest.main()
