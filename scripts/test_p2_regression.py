"""P2 12–21：真实 CLI 回归及统一验收的错误分支。"""
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from run_suite_tests import SuiteTests
from test_simulation_regression import TTL

SUITE = Path(__file__).resolve().parents[1]
CLI = SUITE / "scripts/ontology_cli.py"


class P2RegressionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)

    def put(self, name, value):
        path = self.work / name
        if not isinstance(value, str):
            value = json.dumps(value, ensure_ascii=False)
        path.write_text(value, encoding="utf-8")
        return path

    def cli(self, *args, status=0, env=None):
        proc = subprocess.run([sys.executable, str(CLI), *map(str, args)], cwd=self.work, env=env,
                              capture_output=True, encoding="utf-8", errors="replace")
        self.assertEqual(proc.returncode, status, proc.stdout + proc.stderr)
        return proc

    def test_golden_checks_expected_terms_by_kind_and_namespace(self):
        ttl = self.put("base.ttl", TTL + """
:reviewer a owl:ObjectProperty .
<https://other.example/reviewer2> a owl:ObjectProperty .
""")
        cases = []
        for name, exp in [
            ("valid", ["no_prop_value", "a", "reviewer", "b"]),
            ("spelling", ["no_prop_value", "a", "reviewr", "b"]),
            ("foreign", ["no_prop_value", "a", "reviewer2", "b"]),
            ("classAsProp", ["prop_value", "a", "Input", "b"]),
            ("propAsClass", ["not_in_class", "a", "reviewer"]),
            ("badObject", ["no_prop_value", "a", "reviewer", "typo"]),
            ("badSubject", ["not_in_class", "typo", "Input"]),
            ("literal", ["no_prop_value", "a", "status", "free text"]),
        ]:
            cases.append(dict(id=name, desc=name, kind="ai_negative",
                              ttl=":a a :Input . :b a :Input .", expect=[exp]))
        data = dict(meta=dict(schema_version="1.0", scenario="test", source="test"), cases=cases)
        path = self.put("cases.json", data)
        self.cli("model", "golden", ttl, path, "--precheck", "--json-output", "out.json", status=1)
        rows = json.loads((self.work / "out.json").read_text(encoding="utf-8"))["precheck"]
        self.assertEqual([r["id"] for r in rows if r["ok"]], ["valid", "literal"])

    def test_role_warning_tracks_the_same_variable_and_functional_restriction(self):
        fixture = TTL + """
:Signer a owl:Class .
:Event a owl:Class ; rdfs:subClassOf [ a owl:Restriction ;
    owl:onProperty :signedBy ; owl:someValuesFrom :Signer ] .
:signedBy a owl:ObjectProperty, owl:FunctionalProperty ; rdfs:range :Signer .
:w a swrl:Variable .
:check a swrl:Imp ; swrl:body (
    [ a swrl:ClassAtom ; swrl:classPredicate :Event ; swrl:argument1 :v ]
    [ a swrl:IndividualPropertyAtom ; swrl:propertyPredicate :signedBy ;
      swrl:argument1 :v ; swrl:argument2 :w ]
    [ a swrl:ClassAtom ; swrl:classPredicate :Signer ; swrl:argument1 :w ]
) ; swrl:head ( [ a swrl:ClassAtom ; swrl:classPredicate :Outcome ; swrl:argument1 :v ] ) .
"""
        neutral = fixture.replace("rdfs:range :Signer", "rdfs:range owl:Thing")
        for label, source, expected in [
            ("both", fixture, 2), ("restriction", neutral, 1),
            ("nonfunctional", neutral.replace(", owl:FunctionalProperty", ""), 0),
            ("different", fixture.replace("classPredicate :Signer ; swrl:argument1 :w",
                                          "classPredicate :Signer ; swrl:argument1 :v"), 0)
        ]:
            with self.subTest(label=label):
                path = self.put("check.ttl", source)
                self.cli("model", "validate", path, "--json-output", "check.json")
                rows = json.loads((self.work / "check.json").read_text(encoding="utf-8"))["findings"]
                hits = [f for f in rows if f["check_id"] == "L2-SWRL-TYPE-SOURCE"]
                self.assertEqual(len(hits), expected)
                self.assertTrue(all(f["severity"] == "warning" and "signedBy" in f["message"]
                                    and "Signer" in f["message"] for f in hits))

        ordinary = neutral.replace(", owl:FunctionalProperty ; rdfs:range owl:Thing", "")
        reversed_edge = ordinary.replace("swrl:argument1 :v ; swrl:argument2 :w",
                                         "swrl:argument1 :w ; swrl:argument2 :v")
        for label, graph, count in [
            ("reversed", reversed_edge + ":signedBy rdfs:domain :Signer .", 1),
            ("inherited", ordinary + ":signedBy rdfs:range :Junior . :Junior a owl:Class ; rdfs:subClassOf :Signer .", 1),
            ("opposite", ordinary + ":signedBy rdfs:range :Staff . :Staff a owl:Class . :Signer rdfs:subClassOf :Staff .", 0),
            ("universal", ordinary.replace("owl:someValuesFrom", "owl:allValuesFrom"), 1),
            ("equivalent", ordinary + ":signedBy rdfs:range :Officer . :Officer a owl:Class . :Signer owl:equivalentClass :Officer .", 1),
            ("inverse", ordinary + ":signs owl:inverseOf :signedBy ; rdfs:domain :Signer ; a owl:ObjectProperty .", 1),
            ("super", ordinary + ":signedBy rdfs:subPropertyOf :acts . :acts a owl:ObjectProperty ; rdfs:range :Signer .", 1),
            ("union", ordinary + ":signedBy rdfs:range [ owl:unionOf (:Signer :Event) ] .", 0),
        ]:
            with self.subTest(label=label):
                path = self.put("check.ttl", graph)
                self.cli("model", "validate", path, "--json-output", "check.json")
                rows = json.loads((self.work / "check.json").read_text(encoding="utf-8"))["findings"]
                self.assertEqual([f["severity"] for f in rows if f["check_id"] == "L2-SWRL-TYPE-SOURCE"],
                                 ["warning"] * count)

        for assignee, severity in [(False, "info"), (True, "warning")]:
            source = neutral.replace(", owl:FunctionalProperty", "").replace(
                "rdfs:range owl:Thing", "rdfs:domain :Event")
            if assignee:
                source += "\n:grant <http://www.w3.org/ns/odrl/2/assignee> :party . :party a :Event ."
            path = self.put("check.ttl", source)
            self.cli("model", "validate", path, "--json-output", "check.json")
            rows = json.loads((self.work / "check.json").read_text(encoding="utf-8"))["findings"]
            self.assertEqual([f["severity"] for f in rows if f["check_id"] == "L2-SWRL-TYPE-SOURCE"],
                             [severity])

    def test_pdf_password_and_repeatable_attachments(self):
        try:
            from pypdf import PdfWriter
            import pypdfium2  # noqa: F401
        except ImportError:
            self.skipTest("需要 pypdf 与 pypdfium2")
        writer = PdfWriter()
        for _ in range(3):
            writer.add_blank_page(width=72, height=100)
        writer.encrypt("test-secret")
        pdf = self.work / "locked.pdf"
        writer.write(pdf)
        for root, options, diagnostic in (
                ("wrong", ("--password", "wrong"), "密码错"),
                ("missing", (), "缺少密码")):
            proc = self.cli("ingest", "parse", pdf, "--output-dir", root, *options, status=2)
            self.assertIn(diagnostic, proc.stderr)
            self.assertFalse((self.work / root / "locked").exists())
        for root in ("one", "two"):
            self.cli("ingest", "parse", pdf, "--password", "test-secret", "--output-dir", root)
        first, second = (self.work / root / "locked" for root in ("one", "two"))
        for path in first.rglob("*"):
            if path.is_file():
                self.assertEqual(path.read_bytes(), (second / path.relative_to(first)).read_bytes())
        manifest = json.loads((first / "manifest.json").read_text())
        self.assertEqual(len(manifest["attachments"]), 3)
        for page in manifest["sections"]:
            meta = page["rendered_image"]
            png = (first / "attachments" / meta["name"]).read_bytes()
            self.assertTrue(png.startswith(b"\x89PNG"))
            self.assertEqual(hashlib.sha256(png).hexdigest(), meta["sha256"])

    def test_decimal_shapes_accept_only_compatible_numbers(self):
        ttl = self.put("amount.ttl", '''@prefix : <urn:amount:> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
:Bill a owl:Class .
:amount a owl:DatatypeProperty ; rdfs:domain :Bill ; rdfs:range xsd:decimal .''')
        self.cli("model", "shapes", ttl, "--output-shapes", "shapes.ttl", "--report", "shapes.json")
        for lexical, status in (("12", 0), ("12.5", 0), ('"12"^^xsd:int', 0),
                                ('"pending"', 1), ("true", 1), ('"12"^^xsd:double', 1)):
            with self.subTest(lexical=lexical):
                data = self.put("data.ttl", '''@prefix : <urn:amount:> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
:bill a :Bill ; :amount %s .''' % lexical)
                self.cli("model", "shacl", data, "shapes.ttl", "--strict", status=status)

    def test_generator_and_auditor_share_swrl_argument_contract(self):
        for rel in ("agents/ontology-auditor.md", "skills/ontology-model/assets/prompt-generator.md",
                    "skills/ontology-model/assets/prompt-auditor.md"):
            self.assertIn("reasoner-limits.md", (SUITE / rel).read_text())
            self.assertIn("L2-SWRL-ARGUMENT", (SUITE / rel).read_text())
        for label, text, count in (
                ("named", TTL, 0),
                ("undeclared", TTL.replace(":v a swrl:Variable .", ""), 4),
                ("wrapped", TTL.replace("swrl:argument1 :v",
                                        "swrl:argument1 [ a swrl:Variable ]", 1), 1)):
            with self.subTest(label=label):
                path = self.put("swrl.ttl", text)
                self.cli("model", "validate", path, "--json-output", "findings.json", status=int(bool(count)))
                report = json.loads((self.work / "findings.json").read_text())
                errors = [f for f in report["findings"] if f["check_id"] == "L2-SWRL-ARGUMENT"]
                self.assertEqual(len(errors), count)

    def test_review_resolves_run_and_shows_process_and_permissions(self):
        nested = self.work / "票据_测试/交付物"
        flat = self.work / "平铺_测试"
        nested.mkdir(parents=True)
        flat.mkdir()
        process = '''
@prefix bpmn: <http://www.omg.org/spec/BPMN/20100524/MODEL#> .
@prefix odrl: <http://www.w3.org/ns/odrl/2/> .
:start a bpmn:StartEvent .
:review a bpmn:UserTask .
:next a bpmn:SequenceFlow ; bpmn:sourceRef :start ; bpmn:targetRef :review .
:policy a odrl:Policy ; odrl:permission [ a odrl:Permission ; odrl:assignee :Reviewer ;
    odrl:action :ReviewInvoice ] .
'''
        original = TTL + process
        for directory in (nested, flat):
            (directory / "ontology.ttl").write_text(original)
        self.cli("review", "extract", nested.parent, "--output", "root.json")
        self.cli("review", "extract", nested, "--output", "nested.json")
        self.cli("review", "extract", flat, "--output", "flat.json")
        data = json.loads((self.work / "root.json").read_text())
        self.assertEqual(data, json.loads((self.work / "nested.json").read_text()))
        self.assertEqual(data["meta"]["run_dir"], nested.parent.name)
        self.assertEqual(data["meta"]["sources"]["ttl"]["path"], "交付物/ontology.ttl")
        flat_data = json.loads((self.work / "flat.json").read_text())
        self.assertEqual(flat_data["meta"]["run_dir"], flat.name)
        self.assertEqual(flat_data["meta"]["sources"]["ttl"]["path"], "ontology.ttl")
        view = data["process_permissions"]
        self.assertEqual(view["flows"][0]["target"][0]["label"], "review")
        self.assertEqual(view["permissions"][0]["roles"][0]["label"], "Reviewer")
        self.assertEqual(view["permissions"][0]["actions"][0]["label"], "ReviewInvoice")
        (nested / "ontology.ttl").write_text(original.replace("ReviewInvoice", "ApproveInvoice"))
        self.cli("review", "extract", nested, "--output", "changed.json")
        changed = json.loads((self.work / "changed.json").read_text())
        self.assertEqual(changed["process_permissions"]["permissions"][0]["actions"][0]["label"], "ApproveInvoice")
        if shutil.which("node"):
            renderer = r'''
const fs=require("fs"), vm=require("vm"), assert=require("assert");
const data=JSON.parse(fs.readFileSync(process.argv[2],"utf8"));
const tpl=fs.readFileSync(process.argv[1],"utf8");
const nodes={};
const dom={getElementById:id=>nodes[id]||(nodes[id]={hidden:true,innerHTML:""})};
vm.runInNewContext(tpl.slice(tpl.indexOf("(function renderProcessPermissions()"),tpl.indexOf("// 北京时间")),
                  {DATA:data,document:dom,esc:String});
assert.match(nodes["process-permissions"].innerHTML,/ApproveInvoice/);
assert.match(nodes["process-permissions"].innerHTML,/流程时序/);
assert.equal(nodes["nav-process-permissions"].hidden,false);
'''
            template = SUITE / "skills/ontology-review/assets/review-page-template.html"
            check = subprocess.run(["node", "-e", renderer, str(template), str(self.work / "changed.json")],
                                   capture_output=True, text=True)
            self.assertEqual(check.returncode, 0, check.stderr)

    def test_aggregate_rejects_invalid_ratings_and_counts_missing(self):
        self.put("key.json", {"Q01": {"A": "arm1", "B": "arm2"}, "Q02": {"A": "arm1"}})
        row = {"expert": "E1", "qid": "Q01", "code": "A", "correctness": 4}
        out = self.put("report.md", "previous")
        args = ("simulate", "ab-score", "aggregate", "--key", "key.json", "--scores", "scores.json",
                "--experts", "E1", "E2", "E3", "--output", "report.md")
        for rows in ([row, row], *[[dict(row, correctness=v)] for v in (0, 8, True, float("nan"), float("inf"))]):
            self.put("scores.json", rows)
            self.cli(*args, status=2)
            self.assertEqual(out.read_text(), "previous")
        self.put("scores.json", [row, dict(row, expert="E2")])
        self.cli(*args)
        content = out.read_text()
        self.assertIn("有效专家 2 / 3 · 有效题数 1 / 2", content)
        self.assertIn("缺评分数 25", content)
        self.assertIn("100%（1/1", content)

    def test_simulation_paths_cannot_overwrite_inputs_or_previous_results(self):
        ttl = self.put("ontology.ttl", TTL)
        inst = self.put("input.json", {"scenario": "P2", "query": "review",
                                       "individuals": [{"name": "sample", "classes": ["Input"]}]})
        golden = self.put("golden-cases.json", "keep golden")
        alias = self.work / "alias.ttl"
        os.link(ttl, alias)
        before = [path.read_bytes() for path in (inst, ttl, golden)]
        fatal = dict(os.environ, OWL_JAVA_EXE=sys.executable)
        for cmd, extra, path in (("reason", (), inst), ("reason", (), alias),
                                 ("quick-test", ("--rule", "ruleR1"), golden)):
            proc = self.cli("simulate", cmd, "--ttl", ttl, "--instance", inst, "--json-output", path,
                            *extra, status=2, env=fatal)
            self.assertIn("重合", proc.stderr)
        args = ("simulate", "reason", "--ttl", ttl, "--instance", inst, "--json-output", "output.json")
        proc = self.cli(*args, "--render-md", "output.json", status=2, env=fatal)
        self.assertIn("重合", proc.stderr)
        output = self.put("output.json", "previous json")
        md = self.put("output.md", "previous md")
        self.cli(*args, "--render-md", md, status=2, env=fatal)
        self.assertEqual(output.read_text(), "previous json")
        self.assertEqual(md.read_text(), "previous md")
        self.cli("simulate", "quick-test", "--rule", "ruleR1", "--ttl", ttl,
                 "--instance", inst, "--json-output", output, status=2, env=fatal)
        self.assertEqual(output.read_text(), "previous json")
        self.assertEqual([path.read_bytes() for path in (inst, ttl, golden)], before)
        manifest = self.put("manifest.json", {"doc_id": "guard",
                            "source": {"sha256": "f" * 64}, "sections": [
                              {"section_id": "s001", "extraction": "transcribed", "text": "fixture"}]})
        prior_manifest = manifest.read_bytes()
        (self.work / "guard.md").symlink_to(manifest)
        proc = self.cli("ingest", "assemble", self.work, status=2)
        self.assertIn("符号链接", proc.stderr)
        self.assertEqual(manifest.read_bytes(), prior_manifest)
        invalid = json.loads(prior_manifest)
        invalid["doc_id"] = "../other"
        self.put("manifest.json", invalid)
        self.cli("ingest", "assemble", self.work, status=2)

    def test_secondary_result_failure_restores_primary(self):
        from simulate_reason import write_results
        first = self.put("first.json", "old JSON")
        second = self.put("second.md", "old MD")
        replace = os.replace

        def fail_second(source, destination):
            if destination == second:
                raise PermissionError("fixture MD failure")
            return replace(source, destination)

        with patch.object(os, "replace", side_effect=fail_second), self.assertRaises(PermissionError):
            write_results([(first, "new JSON"), (second, "new MD")])
        self.assertEqual(first.read_text(), "old JSON")
        self.assertEqual(second.read_text(), "old MD")

    def test_acceptance_checks_ids_and_preserves_pure_failure(self):
        suite = SuiteTests(str(SUITE), str(self.work), skip_java=False)
        fake = subprocess.CompletedProcess([], 0, "\n".join("PASS E%d fixture" % n for n in range(1, 17)), "")
        with patch.object(suite, "py", return_value=fake):
            suite.t1_self_test()
        self.assertEqual(suite.results[-1][2], "FAIL")
        unavailable = subprocess.CompletedProcess([], 2, "未找到 Java", "")
        bad_layer = subprocess.CompletedProcess([], 0, json.dumps(
            {"ko": [], "da": [], "hit": 1, "hints": 1, "md": "R3", "l14s": False}), "")
        with patch.object(suite, "py", side_effect=[bad_layer, unavailable]):
            suite.t23_quick_test()
        self.assertEqual(suite.results[-1][2], "FAIL")
        with patch.object(suite, "py", return_value=unavailable):
            suite.t24_process_permission()
        self.assertEqual(suite.results[-1][2], "FAIL")


if __name__ == "__main__":
    unittest.main()
