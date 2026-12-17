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

    def test_literal_range_and_calendar(self):
        prop = next(p for p in self.sig["data_properties"] if p["id"] == "status")
        facts = self.inst["individuals"][0]["facts"]
        for rng, bad in [
            ("integer", [1.5, True, "4.5", "9\n"]),
            ("decimal", [float("inf"), "1.2e3", False]),
            ("double", [float("nan"), "NaN"]),
            ("date", ["2026-02-29", "2026-02-30", "2026-24-01"]),
            ("dateTime", ["2024-04-31T00:00:00", "2026-01-01T24:30:00",
                          "2026-01-01T00:00:00oops", "2026-01-01T00:00:00+14:30"]),
            ("string", [None, [], {}, True, 9]),
        ]:
            prop["range"] = rng
            for value in bad:
                with self.subTest(rng=rng, value=value):
                    facts["status"] = value
                    self.assertEqual([e["code"] for e in check_instance(self.inst, self.sig)[0]], ["E08"])
        for rng, value in [("decimal", 2), ("decimal", 1e-8), ("double", 2.5), ("double", 5),
                           ("integer", 2), ("date", "2024-02-29"),
                           ("dateTime", "2024-02-29T01:02:03.123+08:00")]:
            with self.subTest(rng=rng, value=value):
                prop["range"], facts["status"] = rng, value
                self.assertEqual(check_instance(self.inst, self.sig), ([], []))
                header = sr._prefix_header(TTL)
                code = sr.compile_instance_ttl(self.inst, self.sig, header)
                graph = Graph().parse(data=header + code, format="turtle")
                actual = graph.value(URIRef(NS + "sample"), URIRef(NS + "status"))
                self.assertEqual(actual.datatype, XSD[rng])
                self.assertIsNotNone(actual.toPython())
                self.assertEqual(actual, Literal(str(value), datatype=XSD[rng]))

    def test_enum_terms_roundtrip_and_namespace(self):
        source = TTL + """
:choice a owl:DatatypeProperty ; rdfs:range [ a rdfs:Datatype ; owl:oneOf (2 "2" false 3.75 "A"@fr) ] .
:code a owl:DatatypeProperty ; rdfs:range <https://units.example/#integer> .
:ambiguous a owl:DatatypeProperty ; rdfs:range [ a rdfs:Datatype ; owl:oneOf (1 1.0) ] .
"""
        self.ttl.write_text(source, encoding="utf-8")
        sig = build_signature(self.ttl)
        facts = self.inst["individuals"][0]["facts"]
        header = sr._prefix_header(source)
        for val, expected in [(2, Literal(2)), ("2", Literal("2")), (False, Literal(False)),
                              (3.75, Literal("3.75", datatype=XSD.decimal)), ("A", Literal("A", lang="fr"))]:
            with self.subTest(val=val):
                facts["choice"] = val
                self.assertEqual(check_instance(self.inst, sig), ([], []))
                graph = Graph().parse(data=header + sr.compile_instance_ttl(self.inst, sig, header),
                                      format="turtle")
                self.assertEqual(graph.value(URIRef(NS+"sample"), URIRef(NS+"choice")), expected)
        del facts["choice"]
        for key, val in [("choice", 0), ("choice", "false"), ("choice", True), ("ambiguous", 1)]:
            facts[key] = val
            self.assertEqual([e["code"] for e in check_instance(self.inst, sig)[0]], ["E07"])
            del facts[key]
        facts["code"] = "X"
        errors, warnings = check_instance(self.inst, sig)
        self.assertFalse(errors)
        self.assertEqual([w["code"] for w in warnings], ["W08"])
        self.assertIn("https://units.example/#integer", warnings[0]["message"])

    @unittest.skipUnless(HAS_JAVA, "需要 Pellet")
    def test_numeric_enum_with_legacy_signature(self):
        self.ttl.write_text(TTL + """
:level a owl:DatatypeProperty ; rdfs:range [ a rdfs:Datatype ; owl:oneOf (1 2 3) ] .
""", encoding="utf-8")
        sig = build_signature(self.ttl)
        prop = next(p for p in sig["data_properties"] if p["id"] == "level")
        self.assertEqual(prop["oneOf_enum"], ["1", "2", "3"])
        del prop["oneOf_terms"]
        (self.work / "sig.json").write_text(json.dumps(sig), encoding="utf-8")
        for val, rc in [(2, 0), ("2", 1), (4, 1)]:
            self.inst["individuals"][0]["facts"]["level"] = val
            self.write_instance()
            for action in ("reason", "quick-test"):
                with self.subTest(action=action, val=val):
                    proc, result = self.cli(action, "--signature", "sig.json")
                    self.assertEqual(proc.returncode, rc, proc.stdout + proc.stderr)
                    if rc:
                        self.assertIn("E07", proc.stdout)
                        self.assertIsNone(result)
                    else:
                        self.assertEqual(result["consistency"], "consistent")

    def test_bad_shapes_fail_before_reasoning(self):
        for changes in [dict(query=[]), dict(scenario=" "), dict(individuals="x"), dict(individuals=[None]),
                        dict(individuals=[dict(name="x", classes=["Input"], facts=[])]),
                        dict(relations=[{}]), dict(relations={"prop":"test"})]:
            with self.subTest(changes=changes):
                self.assertTrue(check_instance(dict(self.inst, **changes), self.sig)[0])
        self.inst["individuals"][0]["facts"]["status"] = None
        self.write_instance()
        for action in ("reason", "quick-test"):
            proc, result = self.cli(action)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("E08", proc.stdout)
            self.assertIsNone(result)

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
