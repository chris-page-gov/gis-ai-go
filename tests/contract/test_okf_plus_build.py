"""Independent offline producer and capture-boundary regression tests."""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request
from jsonschema import ValidationError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/okf_plus"))
import model
import harvest
import import_sources
import freeze_locators
import core03_authoring
from context_projection import project as context_project
from explorer_projection import locked_retained_record_reader, project as explorer_project

SPEC = importlib.util.spec_from_file_location("okf_plus_build_assurance", ROOT / "scripts/okf_plus/build.py")
assert SPEC and SPEC.loader
BUILD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BUILD)
PROJECTION_SPEC = importlib.util.spec_from_file_location(
    "okf_plus_core03_markdown_projection", ROOT / "scripts/okf_plus/project_core03_markdown.py")
assert PROJECTION_SPEC and PROJECTION_SPEC.loader
PROJECTION = importlib.util.module_from_spec(PROJECTION_SPEC)
PROJECTION_SPEC.loader.exec_module(PROJECTION)

REVISION = "c" * 40
SOURCE_URL = "https://example.org/synthetic-catalogue"
CAPTURE_TIME = "2026-10-02T00:00:00Z"
SCHEMA_NAMES = ("record.schema.json", "source-snapshot.schema.json", "search-index.schema.json",
                "term-discovery.schema.json", "lexical-form.schema.json")


def fixture(root: Path, *, include_schemas: bool = True):
    core03 = root / "okf-plus-core03"
    core03.mkdir(parents=True, exist_ok=True)
    (core03 / "README.md").write_text("Synthetic Core 0.3 authoring fixture.\\n")
    index = {
        "okf_version": "0.3", "@context": model.CONTEXT,
        "@id": model.BASE + "core03/catalogue", "@type": ["dcat:Catalog"],
        "type": "Knowledge Bundle", "title": "Synthetic Core 0.3 source",
        "description": "A source-only synthetic authoring root.",
        "status": "draft", "sources": [{"resource": SOURCE_URL}],
        "dcterms:conformsTo": {"@id": core03_authoring.CORE03_SPEC},
    }
    model.write_markdown(core03 / "index.md", index, "# Synthetic Core 0.3 source\\n")
    # Minimal fixtures use the same contracts as ordinary builds. An incomplete
    # schema tree is created only when a negative test requests it explicitly.
    context_path = root / "okf-plus/context.jsonld"
    context_path.parent.mkdir(parents=True, exist_ok=True)
    context_path.write_bytes(model.canonical({"@context": model.CTX}))
    if include_schemas:
        schema_directory = root / "okf-plus/schemas"
        schema_directory.mkdir(parents=True)
        for name in SCHEMA_NAMES:
            (schema_directory / name).write_bytes((ROOT / "okf-plus/schemas" / name).read_bytes())
    native = {"id": "synthetic-1", "title": "Synthetic public metadata"}
    receipt = {"status": 200, "url": SOURCE_URL, "retrievedAt": CAPTURE_TIME,
               "sha256": "a" * 64, "bytes": 100}
    snapshot = {
        "schema": "okf-plus-source-snapshot.v1", "family": "synthetic",
        "records": [native], "receipts": [receipt],
        "coverage": {"unit": "synthetic metadata record", "retrievedUnique": 1,
                     "reportedTotal": 1, "catalogueComplete": True,
                     "limitations": ["Synthetic test only."]},
    }
    source = {"resource": SOURCE_URL, "retrievedAt": CAPTURE_TIME,
              "responseSha256": receipt["sha256"], "sourcePointer": "/items/0",
              "normalisedSource": "okf-plus/source/synthetic.json",
              "normalisedPointer": "/records/0", "normalisedRecordSha256": model.digest(native),
              "sourcePointerStatus": "exact-native-id-match", "evidenceKind": "captured-public-metadata"}
    row = model.record("synthetic", "synthetic-1", native["title"],
                       "Synthetic fixture; no provider data or credentials.",
                       "https://example.org/synthetic-record", source)
    source_path = root / source["normalisedSource"]
    source_path.parent.mkdir(parents=True)
    source_path.write_bytes(model.canonical(snapshot))
    (source_path.parent / "locator-index.json").write_bytes(model.canonical({
        "families": {"synthetic": {"synthetic-1": {
            "url": SOURCE_URL, "retrievedAt": CAPTURE_TIME, "sha256": receipt["sha256"],
            "pointer": source["sourcePointer"], "status": source["sourcePointerStatus"],
        }}},
    }))
    record_path = root / "okf-plus/records/synthetic/one.md"
    model.write_markdown(record_path, row, "# Synthetic metadata\n\nNo live observation is present.")
    return row, record_path, snapshot


def generated_bytes(output):
    return {p.relative_to(output).as_posix(): p.read_bytes()
            for p in sorted(output.rglob("*")) if p.is_file()}


class FakeResponse:
    status = 200
    headers = {}
    url = "https://api.os.uk/downloads/v1/products"

    def __init__(self, body=b"[]"):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, limit):
        return self.body[:limit]


def capture_fixture(root, document, url=SOURCE_URL):
    raw = document.encode() if isinstance(document, str) else model.canonical(document)
    checksum = hashlib.sha256(raw).hexdigest()
    directory = root / "artifacts/okf-plus/capture"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / (checksum + ".body")).write_bytes(raw)
    return {"url": url, "retrievedAt": CAPTURE_TIME, "sha256": checksum,
            "status": 200, "bytes": len(raw)}


class OkfPlusImportBoundaryTests(unittest.TestCase):
    @staticmethod
    def source_snapshot(root, filename, family):
        source = root / "okf-plus/source"
        source.mkdir(parents=True, exist_ok=True)
        (root / "okf-plus/records").mkdir(parents=True, exist_ok=True)
        path = source / filename
        snapshot = {"schema": "okf-plus-source-snapshot.v1", "family": family,
                    "records": [], "receipts": [], "coverage": {}}
        path.write_text(json.dumps(snapshot))
        return path, snapshot

    def test_family_is_safe_filename_bound_and_explicitly_admitted(self):
        cases = [
            ("safe.json", "../.."),
            ("safe.json", "/tmp/outside"),
            ("safe.json", "safe/other"),
            ("safe.json", "safe\\other"),
            ("safe.json", "different"),
        ]
        for filename, family in cases:
            with self.subTest(family=family), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                path, snapshot = self.source_snapshot(root, filename, family)
                sentinel = root / "README.md"; sentinel.write_text("keep\n")
                with self.assertRaisesRegex(ValueError, "admitted filename-bound"):
                    import_sources.snapshot_family(root, path, snapshot, {family})
                self.assertEqual(sentinel.read_text(), "keep\n")

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path, snapshot = self.source_snapshot(
                root, "geospatial-concepts.json", "geospatial-concepts")
            authored = root / "okf-plus/records/geospatial-concepts/authored.md"
            authored.parent.mkdir(); authored.write_text("keep authored record\n")
            with self.assertRaisesRegex(ValueError, "admitted filename-bound"):
                import_sources.snapshot_family(root, path, snapshot)
            self.assertEqual(authored.read_text(), "keep authored record\n")

    def test_import_rejects_traversal_before_cleanup_or_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); source = root / "okf-plus/source"
            records = root / "okf-plus/records"; source.mkdir(parents=True); records.mkdir()
            (source / "locator-index.json").write_text(json.dumps({"families": {}}))
            (source / "attack.json").write_text(json.dumps({
                "schema": "okf-plus-source-snapshot.v1", "family": "../..",
                "records": [], "receipts": [], "coverage": {},
            }))
            sentinel = root / "README.md"; sentinel.write_text("keep root Markdown\n")
            with mock.patch.object(import_sources, "ROOT", root), \
                    mock.patch.object(sys, "argv", ["import_sources.py"]), \
                    self.assertRaisesRegex(ValueError, "admitted filename-bound"):
                import_sources.main()
            self.assertEqual(sentinel.read_text(), "keep root Markdown\n")

    def test_source_target_output_and_cleanup_reject_symbolic_redirection(self):
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as external:
            root = Path(directory); outside = Path(external)
            path, snapshot = self.source_snapshot(root, "synthetic.json", "synthetic")
            external_snapshot = outside / "synthetic.json"
            external_snapshot.write_text(path.read_text()); path.unlink(); path.symlink_to(external_snapshot)
            with self.assertRaisesRegex(ValueError, "ordinary direct source file"):
                import_sources.snapshot_family(root, path, snapshot, {"synthetic"})

            path.unlink(); path.write_text(json.dumps(snapshot))
            family = import_sources.snapshot_family(root, path, snapshot, {"synthetic"})
            external_target = outside / "records"; external_target.mkdir()
            target = root / "okf-plus/records/synthetic"; target.symlink_to(external_target)
            with self.assertRaisesRegex(ValueError, "ordinary direct records directory"):
                import_sources.family_target(root, family)

            target.unlink(); target.mkdir()
            outside_file = outside / "outside.md"; outside_file.write_text("keep outside\n")
            redirected = target / "record.md"; redirected.symlink_to(outside_file)
            with self.assertRaisesRegex(ValueError, "remain inside"):
                import_sources.family_output(target, "record.md")
            with self.assertRaisesRegex(ValueError, "cleanup entry"):
                list(import_sources.stale_family_files(target))
            self.assertEqual(outside_file.read_text(), "keep outside\n")

    def test_source_and_records_roots_reject_symbolic_ancestors(self):
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as external:
            root = Path(directory); outside = Path(external) / "okf-plus"
            (outside / "source").mkdir(parents=True); (outside / "records").mkdir()
            snapshot = {"schema": "okf-plus-source-snapshot.v1", "family": "synthetic",
                        "records": [], "receipts": [], "coverage": {}}
            path = outside / "source/synthetic.json"; path.write_text(json.dumps(snapshot))
            (root / "okf-plus").symlink_to(outside, target_is_directory=True)
            with self.assertRaises(ValueError):
                import_sources.snapshot_family(root, root / "okf-plus/source/synthetic.json",
                                               snapshot, {"synthetic"})
            with self.assertRaises(ValueError):
                import_sources.family_target(root, "synthetic")

    def test_legitimate_family_paths_remain_usable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path, snapshot = self.source_snapshot(root, "synthetic.json", "synthetic")
            family = import_sources.snapshot_family(root, path, snapshot, {"synthetic"})
            target = import_sources.family_target(root, family); target.mkdir()
            output = import_sources.family_output(target, "record.md"); output.write_text("record\n")
            self.assertEqual(list(import_sources.stale_family_files(target)), [output])


class OkfPlusLocatorTests(unittest.TestCase):
    def test_exact_native_identifier_is_bound_to_its_page(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = capture_fixture(root, {"items": [{"id": "first"}]})
            second = capture_fixture(root, {"items": [{"id": "second"}]}, SOURCE_URL + "?page=2")
            snapshot = {"family": "synthetic", "records": [{"id": "second"}], "receipts": [first, second]}
            actual = import_sources.original_locators(root, snapshot)
            self.assertEqual(actual["second"], (second, "/items/0"))
            snapshot["records"] = [{"id": "absent"}]
            with self.assertRaises(ValueError):
                import_sources.original_locators(root, snapshot)

    def test_explicit_native_uri_or_name_pointer_is_checked(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for field in ("uri", "name"):
                receipt = capture_fixture(root, {"items": [{field: "native-value"}]})
                item = {"id": "native-value", "nativeIdentityField": field,
                        "sourceEvidence": {**receipt, "pointer": "/items/0"}}
                snapshot = {"family": "synthetic", "records": [item], "receipts": [receipt]}
                self.assertEqual(import_sources.original_locators(root, snapshot)["native-value"],
                                 (receipt, "/items/0"))
                for pointer in ("/items/1", "/items/-1", "/items/01", "/it~2ems/0"):
                    item["sourceEvidence"]["pointer"] = pointer
                    with self.subTest(pointer=pointer), self.assertRaises(ValueError):
                        import_sources.original_locators(root, snapshot)
                item["sourceEvidence"]["pointer"] = "/items/0"
                item["id"] = "wrong-native-id"
                with self.assertRaises(ValueError):
                    import_sources.original_locators(root, snapshot)

    def test_private_raw_tampering_or_missing_response_stops_freezing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            receipt = capture_fixture(root, {"id": "a"})
            snapshot = {"family": "synthetic", "records": [{"id": "a"}], "receipts": [receipt]}
            raw = root / "artifacts/okf-plus/capture" / (receipt["sha256"] + ".body")
            raw.write_bytes(b"{}")
            with self.assertRaises(ValueError):
                import_sources.original_locators(root, snapshot)
            raw.unlink()
            with self.assertRaises(FileNotFoundError):
                import_sources.original_locators(root, snapshot)

    def test_reviewed_nested_code_list_identity_is_resolved_from_the_raw_item(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            receipt = capture_fixture(root, {"items": [{"links": {"self": {"id": "native-code-list"}}}]})
            item = {"id": "native-code-list", "nativeIdentityField": "/links/self/id",
                    "sourceEvidence": {**receipt, "pointer": "/items/0"}}
            snapshot = {"family": "synthetic", "records": [item], "receipts": [receipt]}
            self.assertEqual(import_sources.original_locators(root, snapshot)[item['id']], (receipt, "/items/0"))
            item['nativeIdentityField'] = '/links/self/missing'
            with self.assertRaises(ValueError):
                import_sources.original_locators(root, snapshot)

    def test_document_binding_needs_explicit_matching_url_and_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            receipt = capture_fixture(root, "# Public synthetic guide\n")
            item = {"id": SOURCE_URL, "url": SOURCE_URL, "sourceSha256": receipt["sha256"]}
            snapshot = {"family": "synthetic", "records": [item], "receipts": [receipt]}
            self.assertEqual(import_sources.original_locators(root, snapshot)[SOURCE_URL], (receipt, None))
            item["url"] = SOURCE_URL + "/wrong"
            with self.assertRaises(ValueError):
                import_sources.original_locators(root, snapshot)

    def test_navigation_document_must_contain_the_native_link(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            link = "https://example.org/guide"
            receipt = capture_fixture(root, "- [Guide](" + link + ")\n")
            snapshot = {"family": "synthetic-documentation", "records": [{"id": link}], "receipts": [receipt]}
            self.assertEqual(import_sources.original_locators(root, snapshot)[link], (receipt, None))
            snapshot["records"] = [{"id": link + "/absent"}]
            with self.assertRaises(ValueError):
                import_sources.original_locators(root, snapshot)

    def test_failed_metadata_is_never_rebound_to_successful_capture(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            success = capture_fixture(root, {"id": "other"})
            failed = {"url": SOURCE_URL + "/failed", "retrievedAt": CAPTURE_TIME, "status": 500}
            item = {"id": "failed-id", "metadataStatus": "request-failed", "metadataEvidence": failed}
            snapshot = {"family": "synthetic", "records": [item], "receipts": [success, failed]}
            self.assertEqual(import_sources.original_locators(root, snapshot), {})
            evidence = import_sources.source_evidence(snapshot, Path("okf-plus/source/synthetic.json"), 0, item, {})
            self.assertEqual(evidence["evidenceKind"], "failed-metadata-request")
            self.assertEqual(evidence["requestStatus"], 500)
            self.assertNotIn("responseSha256", evidence)
            self.assertNotIn("sourcePointer", evidence)
            item["metadataEvidence"] = {**failed, "url": SOURCE_URL + "/unrecorded"}
            with self.assertRaises(ValueError):
                import_sources.original_locators(root, snapshot)

    def test_metadata_document_requires_the_exact_receipt_tuple(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            receipt = capture_fixture(root, {"version": 1, "title": "Synthetic metadata"})
            item = {"id": "dataset", "metadataEvidence": copy.deepcopy(receipt)}
            snapshot = {"family": "synthetic", "records": [item], "receipts": [receipt]}
            self.assertEqual(import_sources.original_locators(root, snapshot)["dataset"], (receipt, None))
            for field, value in (("url", SOURCE_URL + "/unrelated"),
                                 ("retrievedAt", "2025-01-01T00:00:00Z")):
                item["metadataEvidence"] = {**receipt, field: value}
                with self.subTest(field=field), self.assertRaises(ValueError):
                    import_sources.original_locators(root, snapshot)

    def test_browser_observation_has_no_invented_http_binding(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            item = {"id": "browser-only", "sourceObservation": {
                "status": "browser-observed", "sourceUrl": SOURCE_URL, "observedOn": "2026-10-02"}}
            snapshot = {"family": "synthetic", "records": [item], "receipts": []}
            self.assertEqual(import_sources.original_locators(root, snapshot), {})
            evidence = import_sources.source_evidence(snapshot, Path("okf-plus/source/synthetic.json"), 0, item, {})
            self.assertEqual(evidence["evidenceKind"], "rendered-public-catalogue")
            for field in ("responseSha256", "retrievedAt", "sourcePointer"):
                self.assertNotIn(field, evidence)

    def test_failed_freeze_preserves_the_previous_public_locator_index(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture(root)
            path = root / "okf-plus/source/locator-index.json"
            before = path.read_bytes()
            with self.assertRaises(FileNotFoundError):
                freeze_locators.freeze(root)
            self.assertEqual(path.read_bytes(), before)

    def test_verified_freeze_is_deterministic_and_import_is_cache_independent(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _row, _path, snapshot = fixture(root)
            receipt = capture_fixture(root, {"items": snapshot["records"]})
            snapshot["receipts"] = [receipt]
            source_path = root / "okf-plus/source/synthetic.json"
            source_path.write_bytes(model.canonical(snapshot))
            first = freeze_locators.freeze(root)
            index_path = source_path.parent / "locator-index.json"
            frozen_bytes = index_path.read_bytes()
            self.assertEqual(freeze_locators.freeze(root), first)
            self.assertEqual(index_path.read_bytes(), frozen_bytes)
            raw = root / "artifacts/okf-plus/capture" / (receipt["sha256"] + ".body")
            raw.unlink()
            evidence = import_sources.source_evidence(snapshot, Path("okf-plus/source/synthetic.json"),
                0, snapshot["records"][0], first["families"]["synthetic"])
            self.assertEqual(evidence["responseSha256"], receipt["sha256"])
            self.assertEqual(evidence["sourcePointer"], "/items/0")


class OkfPlusBuildTests(unittest.TestCase):
    def validate(self, root, row, path, snapshot):
        row = BUILD.migrate_generated(copy.deepcopy(row))
        with mock.patch.object(BUILD, "ROOT", root):
            BUILD.validate_record(row, path, {"okf-plus/source/synthetic.json": snapshot})

    def test_core03_successor_contract_keeps_historical_authoring_explicit(self):
        contract = json.loads((ROOT / "okf-plus/profile/core03-successor.json").read_text())
        semantic = json.loads((ROOT / "okf-plus/okf.semantic.json").read_text())
        self.assertEqual(contract["mode"], "mixed-version-source-and-projection")
        self.assertFalse(contract["authoritative"])
        self.assertEqual(contract["authoringStatus"], "supported-for-new-core03-records")
        self.assertEqual(contract["authoringRoot"], "okf-plus-core03/")
        self.assertEqual(contract["nativeAuthoringRecords"], "okf-plus-core03/records/**/*.md")
        self.assertEqual(contract["sourceCoreVersion"], "0.2")
        self.assertEqual(contract["outputCoreVersion"], "0.3")
        self.assertEqual(contract["conformsTo"],
                         "https://github.com/open-knowledge-format/open-knowledge-format/blob/527e81aff55992be21507e97004286789126f88c/SPEC.md")
        self.assertEqual(contract["historicalAuthoring"]["coreVersion"], "0.2")
        self.assertEqual(contract["historicalAuthoring"]["sourceRoot"], "okf-plus/")
        self.assertEqual(contract["historicalAuthoring"]["sourceRecords"], "okf-plus/records/**/*.md")
        self.assertEqual(contract["successorProduction"]["sourceContract"], "okf-plus-core03/index.md")
        self.assertEqual(contract["successorProduction"]["builder"], "scripts/okf_plus/build.py")
        self.assertEqual(contract["successorProduction"]["markdownProjection"],
                         "scripts/okf_plus/project_core03_markdown.py")
        self.assertEqual(contract["successorProduction"]["bundleOutput"], "artifacts/okf-plus/bundle/")
        self.assertEqual(contract["promotionConditions"], [
            "Run full-corpus source, rights, identity, semantic graph and Reader-consumer parity checks for the exact revision before publication."
        ])
        self.assertEqual(semantic["okfVersion"], "0.2")
        self.assertEqual(semantic["historicalAuthoringCoreVersion"], "0.2")
        self.assertEqual(semantic["successorProfileContract"], "profile/core03-successor.json")
        self.assertEqual(semantic["successorAuthoringStatus"], "supported-for-new-core03-records")
        self.assertIn("okf-plus-core03/records/**/*.md", semantic["successorAuthoringInputs"])

    def test_core03_authoring_root_and_reader_source_routes_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture(root)
            index_path = root / "okf-plus-core03/index.md"
            index, body = model.read_markdown(index_path)
            index["okf_version"] = "0.2"
            model.write_markdown(index_path, index, body)
            with self.assertRaisesRegex(ValueError, "declare okf_version 0.3"):
                core03_authoring.load_root(root)

            index["okf_version"] = "0.3"
            model.write_markdown(index_path, index, body)
            self.assertEqual(core03_authoring.load_root(root)[1], [])
            for route in ("/records/core03/a.md", "records/core03/../a.md", "outside/a.md"):
                with self.subTest(route=route), self.assertRaises(ValueError):
                    core03_authoring.source_artifact_for_route(route)

    def test_core03_native_authoring_builds_with_rights_and_reader_graph_parity(self):
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as projected:
            root = Path(directory)
            historical, _path, snapshot = fixture(root)
            historical_raw = (root / "okf-plus/records/synthetic/one.md").read_bytes()
            native = {"id": "native-2", "title": "Native Core 0.3 concept"}
            snapshot["records"].append(native)
            snapshot["coverage"]["retrievedUnique"] = 2
            snapshot["coverage"]["reportedTotal"] = 2
            source_path = root / "okf-plus/source/synthetic.json"
            source_path.write_bytes(model.canonical(snapshot))
            locator_path = root / "okf-plus/source/locator-index.json"
            locators = model.load_json(locator_path.read_text())
            locators["families"]["synthetic"]["native-2"] = {
                "url": SOURCE_URL, "retrievedAt": CAPTURE_TIME, "sha256": "a" * 64,
                "pointer": "/items/1", "status": "exact-native-id-match",
            }
            locator_path.write_bytes(model.canonical(locators))
            source = {
                "resource": SOURCE_URL, "retrievedAt": CAPTURE_TIME,
                "responseSha256": "a" * 64, "sourcePointer": "/items/1",
                "normalisedSource": "okf-plus/source/synthetic.json",
                "normalisedPointer": "/records/1",
                "normalisedRecordSha256": model.digest(native),
                "sourcePointerStatus": "exact-native-id-match",
                "evidenceKind": "captured-public-metadata",
            }
            authored = model.record("synthetic", "native-2", native["title"],
                                    "Native Core 0.3 authored concept.",
                                    "https://example.org/native-2", source)
            authored["generated"] = {"by": "agent:synthetic-core03-author"}
            authored["skos:related"] = [{"@id": historical["@id"]}]
            native_path = root / "okf-plus-core03/records/concepts/native-2.md"
            model.write_markdown(native_path, authored, "# Native Core 0.3 concept\\n")
            native_bytes = native_path.read_bytes()

            bundle_path = root / "generated"
            coverage = BUILD.build(root, bundle_path, REVISION)
            bundle = model.load_json((bundle_path / "okf-bundle.json").read_text())
            graph = model.load_json((bundle_path / "okf-bundle.jsonld").read_text())
            search = model.load_json((bundle_path / "search-index.json").read_text())
            self.assertEqual(coverage["recordCount"], 2)
            self.assertEqual(bundle["okf_version"], "0.3")
            self.assertEqual(len(graph["@graph"]), 2)
            self.assertEqual((root / "okf-plus/records/synthetic/one.md").read_bytes(), historical_raw)
            projected_native = next(row for row in bundle["records"] if row["@id"] == authored["@id"])
            self.assertEqual(projected_native["generated"], authored["generated"])
            self.assertEqual(projected_native["rights"], authored["rights"])
            self.assertFalse(projected_native["rights"]["executionAdmitted"])
            native_search = next(row for row in search["records"] if row["id"] == authored["@id"])
            self.assertEqual(native_search["route"], "records/core03/concepts/native-2.md")

            markdown_path = Path(projected) / "core03-markdown"
            projection = PROJECTION.project(root, bundle_path, markdown_path)
            self.assertEqual(projection["recordCount"], 2)
            self.assertEqual(projection["nativeCore03RecordCount"], 1)
            markdown_row, markdown_body = model.read_markdown(markdown_path / "records/core03/concepts/native-2.md")
            self.assertEqual(markdown_row, authored)
            self.assertEqual(markdown_body, '\n# Native Core 0.3 concept\\n\n')
            self.assertEqual(native_path.read_bytes(), native_bytes)

            context, context_report = context_project(
                search, bundle, base_url="https://example.test/context/", captured_at=CAPTURE_TIME)
            self.assertEqual(context_report["wholeCorpus"]["inputRecords"], 2)
            self.assertEqual(context_report["wholeCorpus"]["omittedRecordIds"], [])
            lock = model.load_json((bundle_path / "source-lock.json").read_text())
            retained = locked_retained_record_reader(root, lock, bundle)
            reader, reader_report = explorer_project(
                search, bundle, context, captured_at=CAPTURE_TIME, retained_record=retained)
            descriptor = model.load_json(reader["okf-explorer.json"].decode())
            self.assertEqual(descriptor["counts"]["records"], 2)
            self.assertEqual(descriptor["counts"]["relationships"], 1)
            relationship = model.load_json(reader["relationships/00000.json"].decode())[0]
            self.assertEqual(relationship["source"], "records/core03/concepts/native-2.md")
            self.assertEqual(relationship["evidence"][0]["source_artifact"],
                             "okf-plus-core03/records/concepts/native-2.md")
            self.assertEqual(relationship["rights"]["inherited_record_rights"], authored["rights"])
            self.assertTrue(relationship["rights"]["no_rights_expansion"])
            self.assertEqual(reader_report["discovery"]["relationships"], 1)

            invalid_output = root / "invalid-core03-output"
            denied_rights = copy.deepcopy(authored)
            denied_rights["rights"]["executionAdmitted"] = True
            model.write_markdown(native_path, denied_rights, "# Invalid rights\n")
            with self.assertRaisesRegex(ValueError, "Metadata cannot activate execution"):
                BUILD.build(root, invalid_output, REVISION)
            self.assertFalse(invalid_output.exists())

            duplicate = copy.deepcopy(authored)
            duplicate["@id"] = historical["@id"]
            model.write_markdown(native_path, duplicate, "# Duplicate identity\n")
            with self.assertRaisesRegex(ValueError, "Duplicate semantic identity"):
                BUILD.build(root, invalid_output, REVISION)
            self.assertFalse(invalid_output.exists())

    def test_core03_generation_migration_is_attribution_preserving_and_fail_closed(self):
        producer = {"generated": {"by": "gis-ai-go OKF+ source producer"}}
        projected = BUILD.migrate_generated(copy.deepcopy(producer))
        self.assertEqual(projected["generated"]["by"],
                         "process:gis-ai-go-okf-plus-source-producer")
        self.assertNotIn(BUILD.LEGACY_GENERATED_EXTENSION, projected)

        authored = {"generated": {"by": "gis-ai-go authored vocabulary research"}}
        projected = BUILD.migrate_generated(copy.deepcopy(authored))
        self.assertNotIn("generated", projected)
        self.assertEqual(projected[BUILD.LEGACY_GENERATED_EXTENSION], authored["generated"])
        self.assertNotIn("verified", projected)
        learning = {"generated": {"by": "gis-ai-go authored learning-path metadata"}}
        projected = BUILD.migrate_generated(copy.deepcopy(learning))
        self.assertEqual(projected[BUILD.LEGACY_GENERATED_EXTENSION], learning["generated"])
        agent = {"generated": {"by": "agent:legacy-cataloguer"}}
        self.assertTrue(BUILD.valid_actor(agent["generated"]["by"]))
        self.assertEqual(BUILD.migrate_generated(copy.deepcopy(agent)), agent)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            row, path, _snapshot = fixture(root)
            row["generated"] = authored["generated"]
            model.write_markdown(path, row, "# Authored legacy metadata")
            output = root / "generated"
            with mock.patch.object(BUILD, "ROOT", root):
                BUILD.build(root, output, REVISION)
            emitted = json.loads((output / "okf-bundle.json").read_text())["records"][0]
            self.assertEqual(emitted[BUILD.LEGACY_GENERATED_EXTENSION], authored["generated"])
            self.assertNotIn("generated", emitted)
            self.assertNotIn("verified", emitted)
            self.assertIn("gis-ai-go authored vocabulary research", path.read_text())

    def test_core03_markdown_projection_preserves_body_and_all_other_fields(self):
        row = model.record("synthetic", "synthetic-3", "Synthetic", "Synthetic only.",
                           "https://example.org/synthetic", {"resource": SOURCE_URL})
        row["generated"] = {"by": "gis-ai-go authored learning-path metadata"}
        row["details"]["reviewBoundary"] = "No human review is recorded."
        body = "\n# Authored body\n\nRetain this text exactly.  \n"
        source = model.markdown_text(row, body)
        source_body = source.split("\n---\n", 1)[1]
        projected_text, projected = PROJECTION.project_record_text(source)
        source_without_generated = {key: value for key, value in row.items() if key != "generated"}
        projected_without_legacy = {key: value for key, value in projected.items()
                                    if key != BUILD.LEGACY_GENERATED_EXTENSION}
        self.assertEqual(projected_without_legacy, source_without_generated)
        self.assertEqual(projected[BUILD.LEGACY_GENERATED_EXTENSION], row["generated"])
        self.assertIn("No human review is recorded.", projected_text)
        self.assertEqual(projected_text.split("\n---\n", 1)[1], source_body)
        self.assertEqual(projected["@id"], row["@id"])
        self.assertEqual(projected["sources"], row["sources"])

        with self.assertRaisesRegex(ValueError, "Unrecognised non-conformant generated.by"):
            BUILD.migrate_generated({"generated": {"by": "unknown legacy actor"}})

    def test_core03_generated_metadata_is_optional(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            row, path, snapshot = fixture(root)
            row.pop("generated")
            model.write_markdown(path, row, "# Metadata without a generator assertion")
            output = root / "generated"
            with mock.patch.object(BUILD, "ROOT", root):
                coverage = BUILD.build(root, output, REVISION)
            self.assertEqual(coverage["recordCount"], 1)
            bundle = json.loads((output / "okf-bundle.json").read_text())
            self.assertEqual(bundle["okf_version"], "0.3")
            self.assertEqual(bundle["okfVersion"], "0.3")
            self.assertNotIn("generated", bundle["records"][0])
            graph = json.loads((output / "okf-bundle.jsonld").read_text())
            self.assertEqual(graph["okf_version"], "0.3")
            descriptor = json.loads((output / "okf.json").read_text())
            self.assertEqual(descriptor["okf_version"], "0.3")

    def test_new_imports_use_the_canonical_process_actor(self):
        row = model.record("synthetic", "synthetic-2", "Synthetic", "Synthetic only.",
                           "https://example.org/synthetic", {"resource": SOURCE_URL})
        self.assertEqual(row["generated"]["by"],
                         "process:gis-ai-go-okf-plus-source-producer")
        self.assertTrue(BUILD.valid_actor("agent:legacy-cataloguer"))

    def test_missing_required_schemas_fail_before_record_reads_or_publication(self):
        for missing in (*SCHEMA_NAMES, "all"):
            with self.subTest(missing=missing), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                fixture(root, include_schemas=missing != "all")
                if missing != "all":
                    (root / "okf-plus/schemas" / missing).unlink()
                output = root / "generated"
                with mock.patch.object(BUILD, "read_markdown", wraps=BUILD.read_markdown) as read:
                    with self.assertRaisesRegex(ValueError, "Required OKF\\+ schema"):
                        BUILD.build(root, output, REVISION)
                    read.assert_not_called()
                self.assertFalse(output.exists())
                self.assertEqual(list(root.glob(".okf-plus-build-*")), [])

    def test_missing_required_schemas_preserve_previous_bundle(self):
        for missing in (*SCHEMA_NAMES, "all"):
            with self.subTest(missing=missing), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                fixture(root)
                output = root / "generated"
                BUILD.build(root, output, REVISION)
                before = generated_bytes(output)
                for name in SCHEMA_NAMES if missing == "all" else (missing,):
                    (root / "okf-plus/schemas" / name).unlink()
                with self.assertRaisesRegex(ValueError, "Required OKF\\+ schema"):
                    BUILD.build(root, output, REVISION)
                self.assertEqual(generated_bytes(output), before)
                self.assertEqual(list(root.glob(".okf-plus-build-*")), [])

    def test_minimal_fixture_retains_schema_validation_beyond_provenance_checks(self):
        for invalid in ("record", "snapshot"):
            with self.subTest(invalid=invalid), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                row, path, snapshot = fixture(root)
                if invalid == "record":
                    row["generated"]["unexpected"] = "Synthetic unknown field"
                    model.write_markdown(path, row, "# Invalid synthetic record shape")
                else:
                    snapshot["unexpected"] = "Synthetic unknown field"
                    (root / "okf-plus/source/synthetic.json").write_bytes(model.canonical(snapshot))
                # The pre-existing provenance checks permit these extra fields;
                # only the complete JSON Schema pass can reject their shapes.
                self.validate(root, row, path, snapshot)
                output = root / "generated"
                with self.assertRaises(ValidationError):
                    BUILD.build(root, output, REVISION)
                self.assertFalse(output.exists())

    def test_relocated_builds_are_byte_identical_and_checksums_cover_outputs(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            outputs = []
            for directory in (a, b):
                root = Path(directory)
                fixture(root)
                output = root / "generated"
                with mock.patch.object(BUILD, "ROOT", root):
                    coverage = BUILD.build(root, output, REVISION)
                self.assertEqual(coverage["recordCount"], 1)
                self.assertEqual(coverage["globalCompleteness"], "not-established")
                checksums = json.loads((output / "checksums.json").read_text())
                self.assertEqual(set(checksums), {p.name for p in output.iterdir()
                                                if p.is_file() and p.name != "checksums.json"})
                for relative, digest in checksums.items():
                    self.assertEqual(hashlib.sha256((output / relative).read_bytes()).hexdigest(), digest)
                outputs.append(generated_bytes(output))
                self.assertNotIn(directory.encode(), b"".join(outputs[-1].values()))
            self.assertEqual(*outputs)

    def test_changed_source_bytes_fail_the_existing_record_binding(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            row, path, snapshot = fixture(root)
            snapshot["records"][0]["title"] = "Changed source metadata"
            with self.assertRaises(ValueError):
                self.validate(root, row, path, snapshot)

    def test_import_uses_frozen_locator_without_private_capture_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            row, _path, snapshot = fixture(root)
            locators = model.load_json((root / "okf-plus/source/locator-index.json").read_text())
            self.assertFalse((root / "artifacts").exists())
            imported = import_sources.source_evidence(
                snapshot, Path("okf-plus/source/synthetic.json"), 0,
                snapshot["records"][0], locators["families"]["synthetic"])
            self.assertEqual(imported, row["sources"][0])
            with self.assertRaises(ValueError):
                import_sources.source_evidence(snapshot, Path("okf-plus/source/synthetic.json"),
                                               0, snapshot["records"][0], {})

    def test_provenance_url_and_time_must_match_the_digest_bound_receipt(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            row, path, snapshot = fixture(root)
            for field, value in (("resource", "https://example.org/wrong-source"),
                                 ("retrievedAt", "1900-01-01T00:00:00Z")):
                mutated = copy.deepcopy(row)
                mutated["sources"][0][field] = value
                with self.subTest(field=field), self.assertRaises(ValueError):
                    self.validate(root, mutated, path, snapshot)

    def test_native_identifier_and_family_cannot_drift_from_normalised_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            row, path, snapshot = fixture(root)
            for field, value in (("nativeIdentifier", "other-id"), ("sourceFamily", "other-family")):
                mutated = copy.deepcopy(row)
                mutated[field] = value
                with self.subTest(field=field), self.assertRaises(ValueError):
                    self.validate(root, mutated, path, snapshot)

    def test_provenance_and_reference_urls_reject_credentials_and_control_bytes(self):
        unsafe = ("https://example.org/data?%74oken=synthetic", "https://example.org/data?key=synthetic",
                  "https://example.org:99999/data", "https://example.org/data\n#outside",
                  "https://example.org/data with spaces", "https://user:synthetic@example.org/data")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            row, path, snapshot = fixture(root)
            for url in unsafe:
                mutated = copy.deepcopy(row)
                mutated["resource"] = url
                with self.subTest(url=url), self.assertRaises(ValueError):
                    self.validate(root, mutated, path, snapshot)

    def test_unknown_temporal_bounds_and_execution_authority_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            row, path, snapshot = fixture(root)
            mutated = copy.deepcopy(row)
            mutated["temporal"]["start"] = "2024-01-01"
            with self.assertRaises(ValueError):
                self.validate(root, mutated, path, snapshot)
            mutated = copy.deepcopy(row)
            mutated["rights"]["executionAdmitted"] = True
            with self.assertRaises(ValueError):
                self.validate(root, mutated, path, snapshot)

    def test_invalid_typed_dates_and_reversed_extent_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            row, path, snapshot = fixture(root)
            for start, end in (("2024-13-99", None), ("2025-01-01", "2024-01-01")):
                mutated = copy.deepcopy(row)
                with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                    model.apply_temporal(mutated, start, end, "dataset-reference-period", "synthetic")
                    self.validate(root, mutated, path, snapshot)

    def test_duplicate_identity_and_record_symlinks_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            row, path, _snapshot = fixture(root)
            other = path.with_name("two.md")
            model.write_markdown(other, row, "# Duplicate synthetic identity")
            with self.assertRaises(ValueError):
                BUILD.build(root, root / "generated-one", REVISION)
            other.unlink()
            other.symlink_to(path)
            with self.assertRaises(ValueError):
                BUILD.build(root, root / "generated-two", REVISION)

    def test_normalised_source_symlink_cannot_escape_the_checkout(self):
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as external:
            root = Path(directory)
            _row, _path, snapshot = fixture(root)
            target = Path(external) / "source.json"
            target.write_bytes(model.canonical(snapshot))
            source = root / "okf-plus/source/synthetic.json"
            source.unlink()
            source.symlink_to(target)
            with self.assertRaises(ValueError):
                BUILD.build(root, root / "generated", REVISION)

    def test_unmarked_output_and_source_directories_are_never_replaced(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture(root)
            output = root / "unrelated"
            output.mkdir()
            (output / "keep.txt").write_text("Keep this user file.")
            with self.assertRaises(ValueError):
                BUILD.build(root, output, REVISION)
            self.assertEqual((output / "keep.txt").read_text(), "Keep this user file.")
            for candidate in (root, root / "okf-plus", root / "okf-plus/records", root / "okf-plus-core03"):
                with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                    BUILD.build(root, candidate, REVISION)

    def test_failed_rebuild_preserves_every_previous_bundle_byte(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            row, path, _snapshot = fixture(root)
            output = root / "generated"
            BUILD.build(root, output, REVISION)
            before = generated_bytes(output)
            row["rights"]["executionAdmitted"] = True
            model.write_markdown(path, row, "# Invalid synthetic input")
            with self.assertRaises(ValueError):
                BUILD.build(root, output, REVISION)
            self.assertEqual(generated_bytes(output), before)
            self.assertEqual(list(root.glob(".okf-plus-build-*")), [])

    def test_capture_rejects_encoded_credentials_and_noncanonical_paths(self):
        for url in ("https://api.os.uk/downloads/v1/products?%74oken=synthetic",
                    "https://api.os.uk/downloads/v1/products?key",
                    "https://docs.os.uk/../private.md",
                    "https://docs.os.uk/a/../private.md",
                    "https://docs.os.uk/a%2f..%2fprivate.md"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                harvest.allowed(url)

    def test_redirect_does_not_bypass_request_accounting(self):
        handler = harvest.Redirect()
        url = "https://api.os.uk/downloads/v1/products"
        with self.assertRaises((HTTPError, ValueError)):
            handler.redirect_request(Request(url), None, 302, "Found", {}, url + "/OpenNames")

    def test_wall_deadline_interrupts_work_and_restores_signal_handler(self):
        previous = object()
        with mock.patch.object(harvest.signal, "getsignal", return_value=previous), \
             mock.patch.object(harvest.signal, "getitimer", return_value=(0, 0)), \
             mock.patch.object(harvest.signal, "signal") as install, \
             mock.patch.object(harvest.signal, "setitimer") as timer:
            with self.assertRaises(TimeoutError):
                with harvest.deadline():
                    handler = install.call_args.args[1]
                    handler(None, None)
            self.assertEqual(timer.call_args_list, [
                mock.call(harvest.signal.ITIMER_REAL, 30),
                mock.call(harvest.signal.ITIMER_REAL, 0),
            ])
            self.assertEqual(install.call_args, mock.call(harvest.signal.SIGALRM, previous))

    def test_wall_deadline_does_not_replace_an_existing_alarm(self):
        with mock.patch.object(harvest.signal, "getsignal"), \
             mock.patch.object(harvest.signal, "getitimer", return_value=(10, 0)), \
             mock.patch.object(harvest.signal, "signal") as install:
            with self.assertRaises(RuntimeError):
                with harvest.deadline():
                    self.fail("An existing alarm must block this capture.")
            install.assert_not_called()

    def test_request_ceiling_prevents_the_next_network_attempt(self):
        with tempfile.TemporaryDirectory() as directory:
            cap = harvest.Capture(Path(directory), max_requests=1)
            cap.ledger["requests"] = [{"url": "https://example.org/previous", "status": "failed"}]
            cap.opener = mock.Mock()
            with self.assertRaises(RuntimeError):
                cap.get("https://api.os.uk/downloads/v1/products")
            cap.opener.open.assert_not_called()

    def test_response_byte_overflow_is_recorded_and_not_published(self):
        with tempfile.TemporaryDirectory() as directory:
            cap = harvest.Capture(Path(directory), max_requests=1)
            cap.opener = mock.Mock()
            cap.opener.open.return_value = FakeResponse(b"x" * 33)
            with mock.patch.object(harvest, "MAX_BYTES", 32), mock.patch.object(harvest.time, "sleep"):
                data, receipt = cap.get("https://api.os.uk/downloads/v1/products")
            self.assertIsNone(data)
            self.assertEqual(receipt["status"], "failed")
            self.assertEqual(receipt["bytes"], 33)
            self.assertFalse(list(cap.public.glob("*.json")))

    def test_verified_cache_avoids_a_second_request_and_rejects_tampering(self):
        with tempfile.TemporaryDirectory() as directory:
            cap = harvest.Capture(Path(directory), max_requests=1)
            cap.opener = mock.Mock()
            cap.opener.open.return_value = FakeResponse()
            with mock.patch.object(harvest.time, "sleep"):
                value, receipt = cap.get("https://api.os.uk/downloads/v1/products")
                replay, _ = cap.get("https://api.os.uk/downloads/v1/products")
            self.assertEqual(value, replay)
            self.assertEqual(cap.opener.open.call_count, 1)
            (cap.private / receipt["rawFile"]).write_bytes(b"[1]")
            with self.assertRaises(ValueError):
                cap.get("https://api.os.uk/downloads/v1/products")
            self.assertEqual(cap.opener.open.call_count, 1)


if __name__ == "__main__":
    unittest.main()
