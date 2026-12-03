#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""quick_test.py —— IT-08 单规则快测（ontology-simulate）。

规则 ID + 最小实例 → 物化 → 三元组 diff，跳过 T2 编译 / T5 解读全链。专家即时
验证「这条规则对这个个体 fires 吗」。复用 simulate_reason 内核（禁分叉）。

两档语义（限制⑭纪律继承，见 ontology-model references/reasoner-limits.md ⑭）：
- 默认 **全语境边际贡献**：gain_R = full_diff − diff(drop_rule(base,R))，天然运行在
  多规则并发语境（⑭安全区）。回答「R 在此画像下的边际贡献」，不承诺隔离因果。
- --isolate **真隔离档**：keep-only-R（删其余全部规则），入⑭危险区；零贡献时同输入
  双跑确认确定性，⑭形态嫌疑登记 undetermined（exempt 第四类「执行环境限制」口径，
  未推出≠否定，禁解读为「规则不成立」）。

用法: python3 quick_test.py --rule ruleR3 --instance inst.json --ttl ontology.ttl
        [--signature sig.json] [--json-output out.json] [--isolate] [--cache-dir DIR]
      python3 quick_test.py --request qt-request.json --ttl ontology.ttl
exit 0=判定完成 / 1=实例校验失败或检出冲突 / 2=输入、执行环境或对照错误。
"""
import argparse
import hashlib
import json
import os
import re
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(_HERE, "../../ontology-model/scripts"),
           os.path.join(_HERE, "../../ontology-review/scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from simulate_reason import (  # noqa: E402
    canonical_with_cache, comparison_issue, compile_instance_ttl, load_validated_signature,
    materialize, reasoning_status, drop_rule, list_rules, humanize_diff,
    check_output_paths, write_results)
from run_golden_cases import _prefix_header, find_java  # noqa: E402
from review_extract import file_sha, file_sha_full  # noqa: E402
from check_instance import check_instance  # noqa: E402

SCHEMA = "1.1"


def read_request(path, baseline_sha):
    with open(path, encoding="utf-8") as fh:
        req = json.load(fh)
    if not isinstance(req, dict) or req.get("schema_version") != SCHEMA or req.get("channel") != "quick-test":
        raise ValueError("需要审阅页导出的快测请求 schema 1.1")
    baseline = req.get("baseline")
    if not isinstance(baseline, dict) or baseline.get("sha256") != baseline_sha:
        raise ValueError("请求完整基线 SHA-256 与当前本体不符")
    run_id, rule_id, md_key, instance_json = (
        req.get(key) for key in ("run_id", "rule_id", "md_key", "instance_json"))
    if not all(isinstance(item, str) and item for item in (run_id, rule_id, md_key, instance_json)):
        raise ValueError("快测请求缺 run_id、rule_id、md_key 或 instance_json")
    instance_sha = hashlib.sha256(instance_json.encode("utf-8")).hexdigest()
    if req.get("instance_sha256") != instance_sha:
        raise ValueError("快测请求实例 SHA-256 不符")
    identity = json.dumps([run_id, baseline_sha, rule_id, md_key, instance_sha],
                          ensure_ascii=False, separators=(",", ":"))
    request_id = "QT-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()
    if req.get("request_id") != request_id:
        raise ValueError("快测 request_id 与请求内容不符")
    return json.loads(instance_json), {"run_id": run_id, "rule_id": rule_id, "md_key": md_key,
                                      "request_id": request_id, "instance_sha256": instance_sha}


def md_key_of(rule_id):
    """ruleR3 → R3（⑫双通道：专家口中的 R3 可能对应 ruleR3+ruleR3c，md_key 辨）。"""
    m = re.search(r"[Rr]([0-9]+)", rule_id)
    return "R" + m.group(1) if m else rule_id


def limit14_suspect(sig, rule_id, ttl_path):
    """⑭形态检测器：~10 原子 body + swrlb builtin + 定义类原子（equivalentClass）。
    signature 无 equivalentClass 信息，补一次 TTL 级 rdflib 查询；保守启发式如实登记。"""
    rule = next((r for r in sig.get("rules", []) if r["id"] == rule_id), None)
    if not rule:
        return {"suspect": False, "reason": "规则不在签名"}
    body = rule.get("body_atoms", [])
    n = len(body)
    has_builtin = any(str(a.get("predicate", "")).startswith("swrlb:") for a in body)
    eq_classes = set()
    try:
        import rdflib
        from rdflib import OWL
        g = rdflib.Graph()
        g.parse(ttl_path, format="turtle")
        eq_classes = {str(s).rsplit("#", 1)[-1].rsplit("/", 1)[-1]
                      for s in g.subjects(OWL.equivalentClass, None)}
    except Exception:
        pass
    has_defclass = any(a.get("atom_type") == "ClassAtom"
                       and a.get("predicate") in eq_classes for a in body)
    return {"suspect": bool(n >= 9 and has_builtin and has_defclass),
            "body_atoms": n, "has_builtin": has_builtin,
            "has_defclass_atom": has_defclass}


def sufficiency_hints(sig, rule_id, inst):
    """最小实例充分性 advisory（对照 body_atoms；CI 只查词汇表封闭不查激活充分性）。"""
    rule = next((r for r in sig.get("rules", []) if r["id"] == rule_id), None)
    if not rule:
        return []
    hints = []
    classes_asserted = {c for ind in inst.get("individuals", [])
                        for c in ind.get("classes", [])}
    facts_keys = {k for ind in inst.get("individuals", [])
                  for k in (ind.get("facts") or {})}
    rel_props = {r["prop"] for r in inst.get("relations", [])}
    for a in rule.get("body_atoms", []):
        at, pred = a.get("atom_type"), a.get("predicate", "")
        args = a.get("arguments", [])
        if at == "ClassAtom" and pred not in classes_asserted:
            hints.append("body 类原子 %s 未在实例 classes 断言（或靠 DL 公理推）" % pred)
        elif at == "IndividualPropertyAtom" and pred not in rel_props:
            hints.append("body 关系原子 %s 未在实例 relations 提供" % pred)
        elif at == "DatavaluedPropertyAtom":
            lits = [x for x in args if not str(x).startswith("?")]
            if pred not in facts_keys and lits:
                hints.append("body 数据属性 %s 字面量 %s 需 facts 提供" % (pred, lits))
    return hints


def keep_only_rule(base_nt, rule_local):
    """真隔离：删其余全部规则，只留目标（drop_rule 循环反向）。"""
    nt = base_nt
    for r in list_rules(base_nt):
        if r != rule_local:
            nt = drop_rule(nt, r)
    return nt


def drop_all_rules(base_nt):
    """无规则基线（DL schema 传播层），隔离档扣除用。"""
    nt = base_nt
    for r in list_rules(base_nt):
        nt = drop_rule(nt, r)
    return nt


def head_matcher(rule):
    """head 三元组匹配器：ClassAtom head 经 rdf:type 的 object 匹配；
    属性原子 head 经 predicate 匹配（ClassAtom 推断为 <ind> rdf:type <HeadClass>）。"""
    head_atoms = rule.get("head_atoms", [])
    head_classes = {a.get("predicate") for a in head_atoms
                    if a.get("atom_type") == "ClassAtom"}
    head_props = {a.get("predicate") for a in head_atoms
                  if a.get("atom_type") in ("IndividualPropertyAtom",
                                            "DatavaluedPropertyAtom")}

    def match(diff_set, ind_names):
        out = []
        for t in humanize_diff(diff_set, ind_names):
            if not t["instance_level"]:
                continue
            if t["predicate"] == "type" and t["object"] in head_classes:
                out.append(t)
            elif t["predicate"] in head_props:
                out.append(t)
        return out
    return match


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rule")
    inputs = ap.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--instance")
    inputs.add_argument("--request", help="审阅页导出的快测请求（含规则、基线及实例）")
    ap.add_argument("--ttl", required=True)
    ap.add_argument("--signature", default=None)
    ap.add_argument("--json-output", default=None)
    ap.add_argument("--isolate", action="store_true",
                    help="真隔离档（keep-only-R，⑭危险区，零贡献双跑确认）")
    ap.add_argument("--cache-dir", default=None)
    args = ap.parse_args()

    if bool(args.rule) == bool(args.request):
        ap.error("用 --request 或 --instance + --rule 指定快测输入")
    input_path = args.request if args.request else args.instance
    out = args.json_output or os.path.join(
        os.path.dirname(os.path.abspath(input_path)), "quick-test-result.json")
    cache_dir = args.cache_dir or os.path.join(
        os.path.dirname(os.path.abspath(input_path)), ".sim-cache")
    try:
        check_output_paths([input_path, args.ttl, args.signature], [out], args.ttl, cache_dir)
        baseline_sha = file_sha_full(args.ttl)
        if args.request:
            inst, binding = read_request(input_path, baseline_sha)
            args.rule = binding["rule_id"]
        else:
            with open(input_path, "rb") as fh:
                payload = fh.read()
            inst = json.loads(payload)
            binding = {"run_id": None, "rule_id": args.rule, "md_key": md_key_of(args.rule),
                       "request_id": None, "instance_sha256": hashlib.sha256(payload).hexdigest()}
        sig = load_validated_signature(args.ttl, args.signature)
    except (OSError, ValueError) as exc:
        ap.exit(2, "exit 2: 快测输入错误：%s\n" % exc)

    rule_ids = {r["id"] for r in sig.get("rules", [])}
    if args.rule not in rule_ids:
        sys.stderr.write("exit 2: 规则 %s 不在签名（可用: %s）\n"
                         % (args.rule, sorted(rule_ids)))
        sys.exit(2)

    errors, warnings = check_instance(inst, sig)
    if errors:
        print("实例校验不通过（error %d）——先修实例：" % len(errors))
        for v in errors:
            print("  [%s] %s" % (v["code"], v["message"]))
        sys.exit(1)

    java = find_java()

    # 零回写基线
    ttl_sha_before = baseline_sha[:12]
    golden = os.path.join(os.path.dirname(os.path.abspath(args.ttl)), "golden-cases.json")
    golden_sha_before = file_sha(golden) if os.path.exists(golden) else None

    try:
        base_nt, sha, cached = canonical_with_cache(args.ttl, cache_dir)
    except (OSError, ValueError) as exc:
        ap.exit(2, "exit 2: canonical 缓存失败：%s\n" % exc)
    if sig["ttl_sha"] != sha or ttl_sha_before != sha or file_sha_full(args.ttl) != baseline_sha:
        ap.exit(2, "exit 2: 本体在签名校验后发生变更，请重试\n")
    with open(args.ttl, encoding="utf-8") as fh:
        base_text = fh.read()
    case_ttl = compile_instance_ttl(inst, sig, _prefix_header(base_text))
    import rdflib
    cg = rdflib.Graph()
    cg.parse(data=_prefix_header(base_text) + "\n" + case_ttl, format="turtle")
    case_nt = cg.serialize(format="nt")
    ind_names = {ind["name"] for ind in inst.get("individuals", [])}
    rule = next(r for r in sig["rules"] if r["id"] == args.rule)
    match_head = head_matcher(rule)

    l14 = limit14_suspect(sig, args.rule, args.ttl)
    hints = sufficiency_hints(sig, args.rule, inst)
    notes = list(warnings)
    if cached:
        notes.append("canonical 缓存命中（sha=%s）" % sha)

    double_run_consistent = None
    comparison_errors = []
    fired, full_head = [], []
    if args.isolate:
        mode = "isolate"
        primary_nt = keep_only_rule(base_nt, args.rule)
    else:
        mode = "full-context"
        primary_nt = base_nt
    primary = materialize(primary_nt, case_nt, java, "isolate" if args.isolate else "full")
    status = reasoning_status(primary)
    if status == "consistent":
        control_nt = drop_all_rules(base_nt) if args.isolate else drop_rule(base_nt, args.rule)
        control = materialize(control_nt, case_nt, java, "norules" if args.isolate else "drop-R")
        issue = comparison_issue(control)
        if issue:
            comparison_errors.append(issue)
        else:
            gain = sorted(set(primary["_diff_set"]) - set(control["_diff_set"]))
            fired = match_head(gain, ind_names)
            if not args.isolate:
                full_head = match_head(primary["_diff_set"], ind_names)
            elif not fired:
                rerun = materialize(primary_nt, case_nt, java, "isolate-rerun")
                issue = comparison_issue(rerun)
                if issue:
                    comparison_errors.append(issue)
                else:
                    double_run_consistent = primary["_diff_set"] == rerun["_diff_set"]
                    notes.append("隔离零贡献双跑确认：%s"
                                 % ("一致" if double_run_consistent else "不一致"))

    if status != "consistent" or comparison_errors:
        fires = "undetermined"
        failed = comparison_errors[0] if comparison_errors else comparison_issue(primary)
        basis = "快测无结论，执行 %s 未完成有效推理（%s）" % (failed["tag"], failed["detail"])
    elif double_run_consistent is False:
        fires = "undetermined"
        basis = "隔离复跑的推断结果不一致"
    elif fired:
        fires = "fires"
        basis = ("全语境边际贡献含目标个体 head 三元组" if mode == "full-context"
                 else "隔离物化含目标个体 head 三元组")
    elif full_head and mode == "full-context":
        fires = "head-present-unattributed"
        basis = "全语境观测到目标规则同类结论，移除目标规则后仍可推出，前提是否满足尚未确认"
    elif l14["suspect"] and args.isolate and double_run_consistent:
        fires = "undetermined"
        basis = "⑭形态嫌疑+隔离零贡献双跑确认（exempt 第四类执行环境限制，未推出≠否定）"
    elif l14["suspect"]:
        fires = "undetermined"
        basis = "⑭形态嫌疑（建议 --isolate 双跑确认或最小多规则语境复测）"
    else:
        fires = "not-fires"
        basis = "开放世界：未推出≠否定（该画像下无 R 的 head 贡献）"

    result = {
        "schema_version": SCHEMA,
        **binding,
        "individuals": sorted(ind_names),
        "fires": fires, "verdict_basis": basis,
        "contributed_triples": fired,
        "observed_head_triples": full_head,
        "attribution_mode": mode,
        "limit_14_suspect": l14,
        "double_run_consistent": double_run_consistent,
        "sufficiency_hints": hints,
        "consistency": status,
        "inconsistent": primary["inconsistent"],
        "engine_error": primary["engine_error"] or next(
            (issue["detail"] for issue in comparison_errors if issue["consistency"] == "unknown"), None),
        "comparison_errors": comparison_errors,
        "baseline_sha": sha, "baseline_sha256": baseline_sha, "ttl_sha": ttl_sha_before,
        "notes": notes,
    }
    # 零回写断言
    if file_sha_full(args.ttl) != baseline_sha:
        ap.exit(2, "exit 2: 快测期间本体发生变更，请重新生成请求\n")
    if golden_sha_before is not None:
        assert file_sha(golden) == golden_sha_before, "golden-cases 被回写！"
    result["zero_writeback"] = True

    try:
        written = write_results([(out, json.dumps(result, ensure_ascii=False, indent=2))],
                                replace=(status != "unknown" and not comparison_errors))
    except OSError as exc:
        ap.exit(2, "exit 2: 结果写入失败：%s\n" % exc)
    print("快测 %s（%s）→ %s：%s" % (args.rule, mode, fires, basis))
    print(("结果 → " if written else "保留上次报告 → ") + out)
    sys.exit(2 if status == "unknown" or comparison_errors else int(status == "inconsistent"))


if __name__ == "__main__":
    main()
