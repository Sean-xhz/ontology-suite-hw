"""T11 回归用例：从两个 CLI 入口核对 S6 判据和 R2 放行结果。"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SUITE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUITE / "skills/ontology-model/scripts"))
from run_golden_cases import find_java

ONTOLOGY = """@prefix : <http://example.org/t11#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix swrl: <http://www.w3.org/2003/11/swrl#> .
<http://example.org/t11> a owl:Ontology .
:Top a owl:Class .
:MidB a owl:Class ; rdfs:subClassOf :Top .
:MidA a owl:Class ; rdfs:subClassOf :MidB .
:Leaf a owl:Class ; rdfs:subClassOf :MidA .
:Eligible a owl:Class .
:Other a owl:Class .
:v a swrl:Variable .
:ruleR1 a swrl:Imp ;
    swrl:body ( [ a swrl:ClassAtom ; swrl:classPredicate :Top ; swrl:argument1 :v ] ) ;
    swrl:head ( [ a swrl:ClassAtom ; swrl:classPredicate :Eligible ; swrl:argument1 :v ] ) .
"""
REMOVE_EDGE = {"op": "remove_triple", "s": "MidA", "p": "rdfs:subClassOf", "o": "MidB"}
REMOVE_RULE = {"op": "remove_rule", "rule": "ruleR1"}
HAS_JAVA = "--skip-java" not in sys.argv and find_java() is not None


def case(cid, asserted, expected):
    return {"id": cid, "kind": "expert_seed", "desc": cid,
            "ttl": ":ind a :%s ." % asserted, "expect": expected}


class PatchRegressionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        (self.work / "ontology.ttl").write_text(ONTOLOGY, encoding="utf-8")
        self.business = case("business", "Leaf", [["in_class", "ind", "Eligible"]])
        self.control = case("control", "Other", [["in_class", "ind", "Other"]])

    def write_cases(self, cases):
        data = {"meta": {"scenario": "T11", "source": "fixture", "schema_version": "1.0"},
                "cases": cases}
        (self.work / "cases.json").write_text(json.dumps(data), encoding="utf-8")

    def cli(self, *args, env=None):
        return subprocess.run([sys.executable, str(SUITE / "scripts/ontology_cli.py"), "model", *args],
                              cwd=self.work, env=env, capture_output=True, text=True)

    def patch(self, op, cases=None, *, bump="auto", full=False, env=None, cli_bump=None):
        args = ["patch", "ontology.ttl", "patch.json", "--output-draft", "draft.ttl",
                "--report", "report.json"]
        data = {"schema_version": "1.0", "baseline": {"path": "ontology.ttl",
                "sha256": hashlib.sha256(ONTOLOGY.encode()).hexdigest()},
                "source": {"channel": "manual"}, "operations": [op], "bump": bump}
        (self.work / "patch.json").write_text(json.dumps(data), encoding="utf-8")
        if cases is not None:
            self.write_cases(cases)
            args.extend(["--golden", "cases.json"])
        if full:
            args.append("--regression-full")
        if cli_bump:
            args.extend(["--bump", cli_bump])
        report = self.work / "report.json"
        report.unlink(missing_ok=True)
        proc = self.cli(*args, env=env)
        self.assertTrue(report.is_file(), proc.stdout + proc.stderr)
        return proc.returncode, json.loads(report.read_text(encoding="utf-8"))

    def test_rule_guard_requires_executable_cases(self):
        for label, cases, full in (("lower-bump", None, False),
                                   ("all-exempt", [dict(self.business, exempt=True)], False),
                                   ("all-exempt-full", [dict(self.business, exempt=True)], True)):
            with self.subTest(label=label):
                rc, rep = self.patch(REMOVE_RULE, cases, bump="minor", full=full)
                self.assertTrue(rep["version"]["rule_touched"])
                self.assertEqual((rc, rep["verdict"], rep["regression"]["verdict"]),
                                 (1, "blocked", "blocked"))

    def test_cli_version_override_preserves_rule_guard(self):
        rc, rep = self.patch(REMOVE_RULE, cli_bump="patch")
        self.assertEqual(rep["version"]["bump_applied"], "patch")
        self.assertEqual((rc, rep["regression"]["verdict"]), (1, "blocked"))

    def test_engine_errors_are_not_a_comparison(self):
        # Python is executable but rejects the JVM options, on every supported platform.
        env = dict(os.environ, OWL_JAVA_EXE=sys.executable)
        rc, rep = self.patch(REMOVE_RULE, [self.business], full=True, env=env)
        reg = rep["regression"]
        self.assertEqual((reg["baseline"]["error"], reg["draft"]["error"]), (1, 1))
        self.assertEqual(reg["comparable"], 0)
        self.assertEqual((rc, rep["verdict"], reg["verdict"]), (1, "blocked", "fail"))

    @unittest.skipUnless(HAS_JAVA, "需要 Pellet")
    def test_bad_targets_are_not_comparable_even_when_both_sides_fail(self):
        bad = case("typo", "Leaf", [["no_prop_value", "ind", "misspelling", "ind"]])
        rc, report = self.patch(REMOVE_RULE, [bad], full=True)
        reg = report["regression"]
        self.assertEqual((rc, report["verdict"], reg["comparable"]), (1, "blocked", 0))
        self.assertIn("misspelling", reg["per_case"][0]["baseline_error"])

    @unittest.skipUnless(HAS_JAVA, "需要 Pellet")
    def test_golden_property_targets(self):
        ttl = ONTOLOGY + """
:owner a owl:ObjectProperty .
:text a owl:DatatypeProperty .
<https://other.example/owner> a owl:ObjectProperty .
"""
        (self.work / "ontology.ttl").write_text(ttl, encoding="utf-8")
        row = case("props", "Leaf", [
            ["prop_value", "ind", "owner", "a"], ["no_prop_value", "ind", "owner", "b"],
            ["no_prop_value", "ind", "ownr", "b"], ["no_prop_value", "ind", "owner", "typo"],
            ["prop_value", "ind", "text", "hello"], ["no_prop_value", "ind", "text", "hello"],
        ])
        row["ttl"] += ' :ind :owner :a ; :text "hello" ; <https://other.example/owner> :b . :a a :Top . :b a :Top .'
        self.write_cases([row])
        proc = self.cli("golden", "ontology.ttl", "cases.json", "--json-output", "result.json")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        result = json.loads((self.work / "result.json").read_text(encoding="utf-8"))["results"][0]
        self.assertIsNone(result["error"])
        self.assertEqual([a["ok"] for a in result["asserts"]], [True, True, False, False, True, False])

    @unittest.skipUnless(HAS_JAVA, "需要 Pellet")
    def test_golden_values_preserve_scalar_category(self):
        source = ONTOLOGY + """
:flag a owl:DatatypeProperty ; rdfs:range <http://www.w3.org/2001/XMLSchema#boolean> .
:count a owl:DatatypeProperty ; rdfs:range <http://www.w3.org/2001/XMLSchema#integer> .
:free a owl:DatatypeProperty .
"""
        (self.work / "ontology.ttl").write_text(source, encoding="utf-8")
        row = case("typed", "Leaf", [
            ["prop_value", "ind", "flag", True], ["prop_value", "ind", "count", 42],
            ["no_prop_value", "ind", "flag", "true"], ["no_prop_value", "ind", "count", "042"],
            ["no_prop_value", "ind", "count", True], ["prop_value", "ind", "free", "42"],
            ["no_prop_value", "ind", "free", 42], ["prop_value", "ind", "free", True],
        ])
        row["ttl"] += ' :ind :flag true ; :count 42 ; :free 42 .'
        self.write_cases([row])
        proc = self.cli("golden", "ontology.ttl", "cases.json", "--json-output", "result.json")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        data = json.loads((self.work / "result.json").read_text(encoding="utf-8"))["results"][0]
        self.assertIsNone(data["error"])
        self.assertEqual([a["ok"] for a in data["asserts"]], [True, True] + [False] * 6)
        self.assertEqual(len(data["invalid_targets"]), 3)

    @unittest.skipUnless(HAS_JAVA, "需要 Pellet")
    def test_positive_and_negative_class_membership(self):
        checks = [["in_class", "ind", "Leaf"], ["in_class", "ind", "Top"],
                  ["not_in_class", "ind", "Top"], ["not_in_class", "ind", "Other"],
                  ["not_in_class", "ind", "MissingClass"]]
        self.write_cases([case("membership", "Leaf", checks)])
        proc = self.cli("golden", "ontology.ttl", "cases.json", "--json-output", "result.json")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        result = json.loads((self.work / "result.json").read_text(encoding="utf-8"))
        row = result["results"][0]
        self.assertIsNone(row["error"])
        self.assertEqual([a["ok"] for a in row["asserts"]], [True, True, False, True, False])

    @unittest.skipUnless(HAS_JAVA, "需要 Pellet")
    def test_indirect_regression_matches_full_run(self):
        for full in (False, True):
            with self.subTest(full=full):
                rc, rep = self.patch(REMOVE_EDGE, [self.business, self.control], full=full)
                self.assertEqual((rc, rep["verdict"]), (1, "blocked"))
                reg = rep["regression"]
                self.assertEqual(reg["newly_failed"], ["business"])
                self.assertEqual([c["id"] for c in reg["selected"]],
                                 ["business", "control"] if full else ["business"])

    @unittest.skipUnless(HAS_JAVA, "需要 Pellet")
    def test_rule_edit_releases_with_passing_guard(self):
        rc, rep = self.patch(REMOVE_RULE, [self.control])
        reg = rep["regression"]
        self.assertEqual((rc, rep["verdict"], reg["verdict"]), (0, "released", "pass"))
        self.assertEqual((reg["baseline"]["pass"], reg["draft"]["pass"]), (1, 1))


if __name__ == "__main__":
    if "--skip-java" in sys.argv:
        sys.argv.remove("--skip-java")
    unittest.main()
