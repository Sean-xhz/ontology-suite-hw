#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_instance.py —— 实例 JSON 机械校验（拦臆造的硬门禁，SG1 的机器侧）。

校验项（全部对照 signature.json）：
  E01 实例 JSON 结构（顶层字段/individuals 列表）
  E02 个体 name 唯一且为合法标识符（camelCase，映射为 :name）
  E03 类引用存在性——classes[] 中每个 id 必须在签名 classes
  E04 结论越权——derived 类不得出现在实例输入（结论由推理器物化产出）
  E05 数据属性存在性——facts 的 key 必须是签名 data_properties
  E06 数据属性 domain 兼容——实例某 class 须为属性 domain 或其后代
  E07 受控值——oneOf_enum 属性的值必须在枚举内
  E08 字面量类型——xsd 基型形态校验（integer/decimal/boolean/date）；具名
      datatype（pattern 类，如 ApplicationNumberFormat）只 WARN 不 FAIL
      （facet 校验由 ontology-model SHACL 层〔R4，derive_shacl+validate_shacl〕承接，
      模拟侧不做——限制⑩对偶登记）
  E09 对象属性存在性+domain/range 兼容+个体引用存在性
  E10 推导属性越权——规则 head 的 propertyPredicate（如 isUpstreamOf）是推导结论，
      不得出现在 relations 输入（与 E04 同语义：结论由推理器物化产出）

输出：校验报告（stdout + 可选 --json-output violations.json）
exit 0 = 无 error（warning 允许）；exit 1 = 存在 error；exit 2 = 参数/IO 错。

用法：
  python3 check_instance.py <instance.json> <signature.json> [--json-output FILE]
"""
import argparse
import math
from datetime import date, datetime
from decimal import Decimal
import json
import os
import re
import sys

NAME_RE = re.compile(r"^[a-z][A-Za-z0-9_]*$")
XSD_PATTERNS = {
    "integer": r"[+-]?[0-9]+",
    "decimal": r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)",
    "double": r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?",
    "date": r"[0-9]{4}-[0-9]{2}-[0-9]{2}",
    "dateTime": (r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
                 r"(?:\.[0-9]+)?(?:Z|[+-](?:(?:0[0-9]|1[0-3]):[0-5][0-9]|14:00))?"),
    "string": None,
}


def valid_literal(rng, value):
    if rng == "string":
        return isinstance(value, str)
    if rng == "decimal" and isinstance(value, float):
        return math.isfinite(value)
    if not re.fullmatch(XSD_PATTERNS[rng], str(value)):
        return False
    try:
        if rng == "date":
            date.fromisoformat(value)
        elif rng == "dateTime":
            # Python 3.9 对小数秒长度有限制。这里只校验日期和时间，保留原词法编译。
            datetime.fromisoformat(value[:19])
        elif rng == "double":
            return math.isfinite(float(value))
    except (ValueError, OverflowError):
        return False
    return True


def boolean_lexical(value):
    """返回声明为 xsd:boolean 的输入对应的 Turtle 字面量。"""
    if isinstance(value, bool):
        return "true" if value else "false"
    if value in ("true", "false"):
        return value
    raise ValueError("布尔值须为 true/false 或对应字符串")


XSD_NS = "http://www.w3.org/2001/XMLSchema#"
BASIC_TYPES = set(XSD_PATTERNS) | {"boolean"}


def compact_range_iri(name, base):
    return (XSD_NS if name in BASIC_TYPES else base) + name


class EnumError(ValueError):
    pass


def enum_literal(prop, value):
    """按 JSON 标量的类别匹配枚举。只允许唯一的 RDF 项，禁止按顺序猜测。"""
    from rdflib import Literal, URIRef
    matches = set()
    for term in prop["oneOf_terms"]:
        iri, text = term.get("datatype"), term["value"]
        literal = Literal(text, datatype=URIRef(iri) if iri else None,
                          lang=term.get("lang"), normalize=False)
        parsed = literal.toPython()
        if isinstance(parsed, bool):
            same = isinstance(value, bool) and parsed == value
        elif isinstance(parsed, (int, float, Decimal)):
            same = type(value) in (int, float) and Decimal(str(value)) == Decimal(str(parsed))
        else:
            same = isinstance(value, str) and text == value
        if same:
            matches.add(literal)
    if len(matches) != 1:
        raise EnumError("枚举中没有唯一匹配的值和类型")
    return matches.pop().n3()


def resolve_literal(prop, value):
    """校验和编译共用，返回 Turtle 字面量和可选的未验证类型。"""
    if value is None or isinstance(value, (list, dict)) or (
            isinstance(value, float) and not math.isfinite(value)):
        raise ValueError("须为非空标量，数值须有限")
    if "oneOf_terms" in prop:
        return enum_literal(prop, value), None
    enum = prop.get("oneOf_enum")
    if enum is not None:
        if not isinstance(value, str) or value not in enum:
            raise EnumError("不在文本枚举内")
        return json.dumps(value, ensure_ascii=False), None

    name = prop.get("range") or "string"
    iri = prop.get("range_iri") or compact_range_iri(name, "")
    unverified = None
    if name not in BASIC_TYPES or iri != XSD_NS + name:
        # 具名约束仍交给 SHACL。按实际 JSON 标量编译，不套用碰巧同名的 XSD 类型。
        unverified = prop.get("range_iri") or name
        name = {int: "integer", float: "decimal", bool: "boolean"}.get(type(value), "string")
    if name == "boolean":
        return boolean_lexical(value), unverified
    if not valid_literal(name, value):
        raise ValueError("类型 %s 不符" % name)
    if name == "string":
        return json.dumps(value, ensure_ascii=False), unverified
    if name == "integer":
        return str(value), unverified
    if name == "decimal" and isinstance(value, float):
        value = format(Decimal(str(value)), "f")
    return '"%s"^^<%s%s>' % (value, XSD_NS, name), unverified


def load_json(path, code="E00"):
    if not os.path.exists(path):
        sys.stderr.write("exit 2: 文件不存在：%s" % path + "\n"); sys.exit(2)
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except json.JSONDecodeError as exc:
        sys.stderr.write("exit 2: JSON 解析失败（%s）：%s" % (path, exc) + "\n"); sys.exit(2)


def ancestors(sig, class_id):
    """class_id 的祖先闭包（含自身）——用 superclasses 逐级上溯。"""
    by_id = {c["id"]: c for c in sig["classes"]}
    seen, stack = {class_id}, [class_id]
    while stack:
        cur = by_id.get(stack.pop())
        if not cur:
            continue
        for sup in cur.get("superclasses") or []:
            if sup and sup not in seen:
                seen.add(sup)
                stack.append(sup)
    return seen


def domain_ok(sig, class_ids, domain, union=None):
    """实例的任一类 ∈ domain 或其后代。domain 空视为不限。
    union 非空 = domain/range 为匿名 owl:unionOf 类表达式（bnode ID 不可
    直接判定）——按「实例任一类 ∈ 任一联合成员或其后代」判定。"""
    if union:
        # F01：实例类 cid ∈ 联合成员 m 或其后代 ⟺ m ∈ ancestors(cid)（对实例类上溯）
        return any(any(m in ancestors(sig, cid) for m in union) for cid in class_ids)
    if not domain:
        return True
    # F01：实例类 cid ∈ domain 或其后代 ⟺ domain ∈ ancestors(cid)（原误算 domain 祖先，方向反置）
    return any(domain in ancestors(sig, cid) for cid in class_ids)


def check_instance(inst, sig):
    """返回 (errors, warnings)——违反项列表。"""
    errors, warnings = [], []

    def err(code, msg):
        errors.append({"level": "error", "code": code, "message": msg})

    def warn(code, msg):
        warnings.append({"level": "warning", "code": code, "message": msg})

    # ---- 结构
    if not isinstance(inst, dict):
        err("E01", "实例顶层必须是 JSON 对象")
        return errors, warnings
    for field in ("scenario", "individuals", "query"):
        if field not in inst:
            err("E01", "缺顶层字段 %s" % field)
        elif field in ("scenario", "query") and (not isinstance(inst[field], str) or not inst[field].strip()):
            err("E01", "%s 须为非空文字" % field)
    individuals = inst.get("individuals", [])
    relations = inst.get("relations", [])
    if not isinstance(individuals, list) or not isinstance(relations, list):
        err("E01", "individuals 与 relations 须为数组")
        return errors, warnings
    for i, ind in enumerate(individuals):
        if (not isinstance(ind, dict) or not isinstance(ind.get("name", ""), str)
                or not isinstance(ind.get("classes", []), list)
                or not all(isinstance(c, str) for c in ind.get("classes", []))
                or not isinstance(ind.get("facts", {}), dict)):
            err("E01", "individuals[%d] 的对象、name、classes 或 facts 格式错误" % i)
    for i, rel in enumerate(relations):
        if not isinstance(rel, dict) or not all(isinstance(rel.get(k), str) for k in ("prop", "from", "to")):
            err("E01", "relations[%d] 须含 prop、from、to 字符串" % i)
    if errors:
        return errors, warnings
    if not individuals:
        err("E01", "individuals 为空——what-if 至少需要一个个体")
        return errors, warnings

    cls_by_id = {c["id"]: c for c in sig["classes"]}
    dp_by_id = {p["id"]: p for p in sig["data_properties"]}
    op_by_id = {p["id"]: p for p in sig["object_properties"]}
    derived_props = set(sig.get("derived_properties") or [])  # F28：facts/relations 共用

    # ---- 个体
    seen_names = {}
    for ind in individuals:
        name = ind.get("name", "")
        if not NAME_RE.fullmatch(name or ""):
            err("E02", "个体名非法（须 camelCase 英文）：%r" % name)
            continue
        if name in seen_names:
            err("E02", "个体名重复：%s" % name)
            continue
        seen_names[name] = ind

        class_ids = ind.get("classes") or []
        if not class_ids:
            err("E03", "个体 %s 未声明任何类" % name)
        for cid in class_ids:
            if cid not in cls_by_id:
                err("E03", "个体 %s 引用不存在的类：%s（臆造拦截）" % (name, cid))
            elif cls_by_id[cid].get("derived"):
                err("E04", "个体 %s 断言了 derived 结论类 %s（%s）——结论类由推理器物化产出，"
                           "不得进入实例输入" % (name, cid, cls_by_id[cid].get("label", "")))

        # ---- facts
        for key, val in (ind.get("facts") or {}).items():
            prop = dp_by_id.get(key)
            if prop is None:
                err("E05", "个体 %s 引用不存在的数据属性：%s（臆造拦截）" % (name, key))
                continue
            if key in derived_props:  # F28：推导数据属性越权（规则 head DatavaluedPropertyAtom）
                err("E10", "数据属性 %r 是推导结论属性（规则 head）——由推理器物化产出，"
                           "不得进入实例输入" % key)
                continue
            if not domain_ok(sig, class_ids, prop.get("domain"),
                             prop.get("domain_union")):
                err("E06", "属性 %s 的 domain=%s，个体 %s 的类 %s 不兼容"
                           % (key, prop.get("domain"), name, class_ids))
            try:
                _, unverified = resolve_literal(prop, val)
            except EnumError as exc:
                err("E07", "属性 %s 的值 %r %s" % (key, val, exc))
            except ValueError as exc:
                err("E08", "属性 %s %s：%r" % (key, exc, val))
            else:
                if unverified:
                    warn("W08", "属性 %s 的类型 %s 未验证，约束需另行核查" % (key, unverified))

    # ---- 关系
    derived_props = set(sig.get("derived_properties") or [])
    for rel in relations:
        prop = op_by_id.get(rel.get("prop", ""))
        if rel.get("prop") in derived_props:
            err("E10", "关系 %r 是推导结论属性（规则 head）——由推理器物化产出，"
                       "不得进入实例输入（写业务数据让规则自推）" % rel.get("prop"))
            continue
        if prop is None:
            # 受控值型对象属性误用也在此拦截（如把数据属性写进 relations）
            err("E09", "关系引用不存在的对象属性：%r（臆造拦截）" % rel.get("prop"))
            continue
        src, dst = rel.get("from"), rel.get("to")
        if src not in seen_names:
            err("E09", "关系 %s 的 from 个体不存在：%r" % (rel.get("prop"), src))
            continue
        if dst not in seen_names:
            err("E09", "关系 %s 的 to 个体不存在：%r" % (rel.get("prop"), dst))
            continue
        src_classes = seen_names[src].get("classes") or []
        if not domain_ok(sig, src_classes, prop.get("domain"),
                         prop.get("domain_union")):
            err("E09", "关系 %s 的 domain=%s，个体 %s 的类 %s 不兼容"
                       % (rel.get("prop"), prop.get("domain"), src, src_classes))
        dst_classes = seen_names[dst].get("classes") or []
        if not domain_ok(sig, dst_classes, prop.get("range"),
                         prop.get("range_union")):
            err("E09", "关系 %s 的 range=%s，个体 %s 的类 %s 不兼容"
                       % (rel.get("prop"), prop.get("range"), dst, dst_classes))

    return errors, warnings


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("instance_json")
    ap.add_argument("signature_json")
    ap.add_argument("--json-output", default=None)
    args = ap.parse_args()

    inst = load_json(args.instance_json)
    sig = load_json(args.signature_json)

    errors, warnings = check_instance(inst, sig)
    def count(key):
        rows = inst.get(key) if isinstance(inst, dict) else None
        return len(rows) if isinstance(rows, list) else 0

    report = {
        "instance": os.path.basename(args.instance_json),
        "signature_sha": sig.get("ttl_sha"),
        "pass": not errors,
        "errors": errors,
        "warnings": warnings,
        "counts": {"individuals": count("individuals"),
                   "relations": count("relations"),
                   "error": len(errors), "warning": len(warnings)},
    }

    if args.json_output:
        with open(args.json_output, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=1)

    print("校验结果：%s（error %d / warning %d / 个体 %d / 关系 %d）" % (
        "通过" if not errors else "不通过",
        len(errors), len(warnings),
        report["counts"]["individuals"], report["counts"]["relations"]))
    for v in errors:
        print("  [error %s] %s" % (v["code"], v["message"]))
    for v in warnings:
        print("  [warn  %s] %s" % (v["code"], v["message"]))

    sys.exit(0 if not errors else 1)


if __name__ == "__main__":
    main()
