"""P1 04–08：模拟与快测生产入口的回归用例。"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import XSD

SUITE = Path(os.environ.get("ONTOLOGY_TEST_SUITE", Path(__file__).resolve().parents[1]))
SIM = SUITE / "skills/ontology-simulate/scripts"
sys.path.insert(0, str(SIM))
import quick_test as qt
import simulate_reason as sr
from check_instance import check_instance
from extract_signature import build_signature

HAS_JAVA = "--skip-java" not in sys.argv and sr.find_java() is not None
NS = "http://example.org/sim#"
TTL = """@prefix : <http://example.org/sim#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix swrl: <http://www.w3.org/2003/11/swrl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
<http://example.org/sim> a owl:Ontology .
:Input a owl:Class .
:Never a owl:Class ; owl:disjointWith :Input .
:Outcome a owl:Class .
:approved a owl:DatatypeProperty ; rdfs:domain :Input ; rdfs:range xsd:boolean .
:status a owl:DatatypeProperty ; rdfs:domain :Input ; rdfs:range xsd:string .
:statusCopy a owl:DatatypeProperty ; rdfs:range xsd:string .
:status rdfs:subPropertyOf :statusCopy .
:v a swrl:Variable .
:ruleR1 a swrl:Imp ;
  swrl:body ( [ a swrl:ClassAtom ; swrl:classPredicate :Input ; swrl:argument1 :v ] ) ;
  swrl:head ( [ a swrl:ClassAtom ; swrl:classPredicate :Outcome ; swrl:argument1 :v ] ) .
:ruleR99 a swrl:Imp ;
  swrl:body ( [ a swrl:ClassAtom ; swrl:classPredicate :Never ; swrl:argument1 :v ] ) ;
  swrl:head ( [ a swrl:ClassAtom ; swrl:classPredicate :Outcome ; swrl:argument1 :v ] ) .
"""


class SimulationRegressionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.ttl = self.work / "ontology.ttl"
        self.ttl.write_text(TTL, encoding="utf-8")
        self.inst = {"scenario": "P1", "query": "归因与输入保真",
                     "individuals": [{"name": "sample", "classes": ["Input"],
                                      "facts": {"approved": "false", "status": "已提交"}}]}
        self.write_instance()
        self.sig = build_signature(self.ttl)
        (self.work / "sig.json").write_text(json.dumps(self.sig), encoding="utf-8")

    def write_instance(self):
        (self.work / "instance.json").write_text(
            json.dumps(self.inst, ensure_ascii=False), encoding="utf-8")

    def args(self, cmd, *extra):
        base = ["--ttl", str(self.ttl), "--instance", "instance.json",
                "--json-output", "out.json"]
        return base + (["--rule", "ruleR99"] if cmd == "quick-test" else []) + list(extra)

    def cli(self, cmd, *extra, env=None):
        out = self.work / "out.json"
        out.unlink(missing_ok=True)
        before = hashlib.sha256(self.ttl.read_bytes()).hexdigest()
        proc = subprocess.run([sys.executable, str(SUITE / "scripts/ontology_cli.py"),
                               "simulate", cmd, *self.args(cmd, *extra)],
                              cwd=self.work, env=env, capture_output=True,
                              encoding="utf-8", errors="replace")
        self.assertEqual(hashlib.sha256(self.ttl.read_bytes()).hexdigest(), before)
        return proc, json.loads(out.read_text(encoding="utf-8")) if out.exists() else None

    def test_declared_boolean_round_trip(self):
        facts = self.inst["individuals"][0]["facts"]
        for value, expected in ((True, True), ("true", True), (False, False), ("false", False)):
            with self.subTest(value=value):
                facts["approved"] = value
                self.assertEqual(check_instance(self.inst, self.sig), ([], []))
                header = sr._prefix_header(TTL)
                graph = Graph().parse(data=header + sr.compile_instance_ttl(self.inst, self.sig, header),
                                      format="turtle")
                self.assertEqual(graph.value(URIRef(NS + "sample"), URIRef(NS + "approved")),
                                 Literal(expected, datatype=XSD.boolean))
        for value in (1, "false\n", "yes"):
            facts["approved"] = value
            self.assertEqual([v["code"] for v in check_instance(self.inst, self.sig)[0]], ["E08"])

    def test_stale_and_missing_signatures_are_input_errors(self):
        self.ttl.write_text(TTL.replace(":Input", ":InputV2"), encoding="utf-8")
        for cmd in ("reason", "quick-test"):
            for path, diagnostic in (("sig.json", "ttl_sha"), ("missing.json", "missing.json")):
                with self.subTest(cmd=cmd, path=path):
                    proc, result = self.cli(cmd, "--signature", path, env=dict(
                        os.environ, OWL_JAVA_EXE=sys.executable))
                    self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                    self.assertIn(diagnostic, proc.stderr)
                    self.assertIsNone(result)

    def test_failed_engine_has_no_business_verdict(self):
        env = dict(os.environ, OWL_JAVA_EXE=sys.executable)
        proc, result = self.cli("reason", "--signature", "sig.json", "--render-md", "result.md", env=env)
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertEqual((result["consistency"], result["inferred"]), ("unknown", []))
        self.assertTrue(result["materialize"]["engine_error"])
        self.assertIn("无结论", (self.work / "result.md").read_text(encoding="utf-8"))
        proc, result = self.cli("quick-test", env=env)
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertEqual((result["consistency"], result["fires"], result["contributed_triples"]),
                         ("unknown", "undetermined", []))

    def test_failed_comparison_cannot_produce_attribution(self):
        line = "<%ssample> <%sstatusCopy> \"已提交\" ." % (NS, NS)
        scenarios = (
            ("reason", sr, "attribution_errors", "norules"),
            ("reason", sr, "attribution_errors", "no_ruleR1"),
            ("quick-test", qt, "comparison_errors", "drop-R"),
            ("quick-test", qt, "comparison_errors", "isolate-rerun"),
        )
        for command, module, error_field, failed_tag in scenarios:
            with self.subTest(command=command, failed_tag=failed_tag):
                def materialize(_base, _case, _java, tag):
                    rows = [line] if tag in ("full", "isolate") else []
                    return {"tag": tag, "inconsistent": None,
                            "engine_error": "fixture error" if tag == failed_tag else None,
                            "_diff_set": rows, "diff_inferred": len(rows), "retracted": 0}

                out = self.work / (failed_tag + "-mock-result.json")
                args = self.args(command, "--instance", str(self.work / "instance.json"),
                                 "--json-output", str(out))
                if failed_tag == "isolate-rerun":
                    args.append("--isolate")
                with patch.object(module, "materialize", side_effect=materialize), \
                        patch.object(sys, "argv", [command] + args), self.assertRaises(SystemExit) as exited:
                    module.main()
                result = json.loads(out.read_text(encoding="utf-8"))
                self.assertEqual(exited.exception.code, 2)
                self.assertEqual(result["consistency"], "consistent")
                self.assertEqual(result[error_field][0]["tag"], failed_tag)
                if command == "reason":
                    self.assertEqual([row["attribution"] for row in result["inferred"]], [[]])
                    self.assertIsNone(result["attribution_summary"])
                else:
                    self.assertEqual((result["fires"], result["contributed_triples"]),
                                     ("undetermined", []))

    def test_utf8_probe_failure_blocks_materialization(self):
        sr.verify_pellet_utf8.cache_clear()
        try:
            with patch.object(sr, "sync_pellet"):
                run = sr.materialize("", "# 已提交\n", "mock-java", "full")
            self.assertEqual(sr.reasoning_status(run), "unknown")
            self.assertIn("UTF-8", run["engine_error"])
            self.assertEqual(run["_diff_set"], [])
        finally:
            sr.verify_pellet_utf8.cache_clear()

    @unittest.skipUnless(shutil.which("node"), "需要 Node.js")
    def test_review_readback_blocks_failed_evidence(self):
        template = SUITE / "skills/ontology-review/assets/review-page-template.html"
        proc = subprocess.run(["node", "-e", r"""
const fs = require("fs");
const vm = require("vm");
const assert = require("assert");
const source = fs.readFileSync(process.argv[1], "utf8");
const start = source.indexOf("function qtCanAttach(");
const end = source.indexOf('document.addEventListener("click"', start);
const view = {innerHTML:""};
const attach = {style:{}};
const context = {
  FileReader: class { readAsText(data) {this.result = JSON.stringify(data); this.onload();} },
  document: {getElementById: id => id === "qt-result-view" ? view : attach},
  esc: String, QT: {rule:{}, readToken:0}, qtResultMatches: () => true,
  alert: () => { context.blocked = true; }
};
vm.createContext(context);
vm.runInContext(source.slice(start, end), context);
for (const failure of [{engine_error:"fixture"}, {inconsistent:"conflict"},
                       {comparison_errors:[{detail:"fixture"}]}, {consistency:"unknown"}]) {
  context.qtReadResult({fires:"undetermined", ...failure});
  assert.equal(attach.style.display, "none");
  assert.match(view.innerHTML, /未形成有效快测证据/);
  context.blocked = false;
  context.qtAttachEvidence();
  assert.equal(context.blocked, true);
}
context.qtReadResult({fires:"fires-redundant", consistency:"consistent", verdict_basis:"R 匹配但冗余"});
assert.equal(context.QT.result.fires, "head-present-unattributed");
assert.doesNotMatch(view.innerHTML, /R 匹配但冗余/);
assert.equal(attach.style.display, "");
""", str(template)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    @unittest.skipUnless(HAS_JAVA, "需要 Pellet")
    def test_actual_inconsistency_keeps_its_verdict(self):
        self.inst["individuals"][0]["classes"].append("Never")
        self.write_instance()
        for cmd in ("reason", "quick-test"):
            proc, result = self.cli(cmd, "--signature", "sig.json")
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertEqual(result["consistency"], "inconsistent")
            if cmd == "reason":
                self.assertEqual(result["inferred"], [])
            else:
                self.assertEqual((result["fires"], result["contributed_triples"]),
                                 ("undetermined", []))

    @unittest.skipUnless(HAS_JAVA, "需要 Pellet")
    def test_same_head_does_not_confirm_target_rule(self):
        proc, result = self.cli("quick-test", "--signature", "sig.json")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual((result["fires"], result["contributed_triples"]),
                         ("head-present-unattributed", []))
        proc, result = self.cli("quick-test", "--isolate")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(result["fires"], "not-fires")

    @unittest.skipUnless(HAS_JAVA, "需要 Pellet")
    def test_chinese_inferred_value_survives_both_locales(self):
        snapshots = []
        for locale in ("C", "en_US.UTF-8"):
            proc, result = self.cli("reason", "--attribution", "none",
                                    env=dict(os.environ, LC_ALL=locale, LANG=locale))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(result["consistency"], "consistent")
            copies = [t["object"] for t in result["inferred"] if t["predicate"] == "statusCopy"]
            self.assertEqual(copies, ["已提交"])
            self.assertFalse(any("???" in t["object"] for t in result["inferred"]))
            snapshots.append(result["inferred"])
        self.assertEqual(*snapshots)


if __name__ == "__main__":
    if "--skip-java" in sys.argv:
        sys.argv.remove("--skip-java")
    unittest.main()
