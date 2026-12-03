#!/usr/bin/env python3
"""ontology-ingest I3 机械组装：每源件单一清洁合并 md（assemble_pack）。

定位（机械/LLM 分界，铁律 4）：I2 LLM 逐单元整页转录（语义层）回填 manifest.sections[].text；
本脚本是 I3 **机械组装层**——从 canonical manifest 按 sections 顺序确定性组装每源件单一
`<doc_id>.md`（落 pack 目录，与 attachments/ 同级），**机械保证按序/不丢弃/图嵌守恒**，
不依赖 LLM 合并纪律（LLM 合并有注意力遗漏/上下文截断/顺手改写风险，且全文进上下文不可持续）。

合并形态（一份资料一份解析文档，tpl-extract-pack §三）：
- 唯一 H1 = doc_id（文档标题）；各单元标题层级压实为 H2 起连续（保内部相对结构，去层级跳空，fence 感知）。
- 单元间 `---` 分页节（清洁，非机器锚）；空单元（text 空）诚实占位「## md_heading + （空单元…）」。
- 图嵌规范化：转录中间态 `![[attachments/x]]` → 最终 `![[x]]` 裸文件名（Obsidian 全局解析约定）。
- 机器元数据全在 manifest，md 正文清洁无机器锚。

机械门禁（exit 1）：转录正文、源 inventory、图样附件及个人信息位置，以及输出顺序和图嵌守恒。
全部检查通过后原子替换 MD。组装期间校验 manifest 未被改动。

用法：
    python3 assemble_pack.py PACK_DIR...          # 一个或多个 pack 目录（各含 manifest.json）
    python3 assemble_pack.py --pack-root DIR      # glob DIR/*/manifest.json 批量
exit 0=组装+自校验全过 / 1=完整性失败 / 2=输入错（缺 manifest/有 prepared 残留未转录）。
确定性：同 manifest → 同 md（零时间戳）；合并 md 是从转录层派生的可再生非 canonical 产物，幂等覆盖。
"""
import argparse
import glob
import hashlib
import json
import os
import re
import sys
import tempfile
import unicodedata

HEAD_RE = re.compile(r"^(#{1,6}) (.*)$")
EMBED_RE = re.compile(r"!\[\[attachments/([^\]]+)\]\]")
WIKI_EMBED_RE = re.compile(r"!\[\[([^\]\r\n]+)\]\]")
INLINE_HTML_RE = re.compile(r"</?(?:br|b|i|u|em|strong|sub|sup|p|span)\b[^<>]*>", re.I)
DIAGRAM_TYPES = {"flow-diagram", "ui-interaction", "architecture-diagram", "chart"}
UNIT_TYPES = DIAGRAM_TYPES | {"text-prose", "table", "decoration", "mixed", "other"}
ANCHOR_RE = re.compile(
    r"\[s\d{3}\]|<!--\s*(locator|extraction|sensitive)|\btext_sha256\b|"
    r"\bextraction\s*[:=]\s*(prepared|transcribed)|\bsensitive_flags\b"
)


def compact_headings(md):
    """单元内标题层级压实：唯一层级集合 → 从 H2 起连续映射（保内部相对结构）；代码 fence 内不动。"""
    lines = md.splitlines()
    # F13：levels 计算加 fence 感知（代码块内 # 注释行不计入标题层级，防合法包误拒/层级错位）
    levels = set()
    _in_fence = False
    for l in lines:
        if l.lstrip().startswith("```"):
            _in_fence = not _in_fence
            continue
        m = HEAD_RE.match(l)
        if m and not _in_fence:
            levels.add(len(m.group(1)))
    levels = sorted(levels)
    mapping = {old: min(2 + i, 6) for i, old in enumerate(levels)}
    out = []
    in_fence = False
    for l in lines:
        if l.lstrip().startswith("```"):
            in_fence = not in_fence
            out.append(l)
            continue
        m = HEAD_RE.match(l)
        if m and not in_fence:
            out.append("#" * mapping[len(m.group(1))] + " " + m.group(2))
        else:
            out.append(l)
    return "\n".join(out)


def bare_embeds(md):
    """图嵌中间态 ![[attachments/x]] → 最终裸文件名 ![[x]]（Obsidian 全局解析）。"""
    return EMBED_RE.sub(r"![[\1]]", md)


def norm(md):
    """完备性归一化：去标题 # 标记 / 图嵌 attachments 前缀 / --- 分隔 / 折叠空白（判内容在场非语义）。"""
    md = EMBED_RE.sub(r"![[\1]]", md)
    md = re.sub(r"^#{1,6} ", "", md, flags=re.M)
    md = re.sub(r"^---\s*$", "", md, flags=re.M)
    return re.sub(r"\s+", "", md)


def norm_inventory(text):
    text = INLINE_HTML_RE.sub("", unicodedata.normalize("NFKC", text).lower())
    return "".join(ch for ch in text if ch.isalnum() or ch in "%.")


def pending_for_section(section, gap):
    if (gap.get("kind") not in {"uncertain-reading", "inventory-miss"}
            or gap.get("resolution", "pending") == "resolved"):
        return False
    locator = gap.get("locator") or {}
    section_id = gap.get("section_id") or locator.get("section_id")
    if section_id:
        return section_id == section["section_id"]
    own = section.get("locator") or {}
    shared = own.keys() & locator.keys()
    return all(own[key] == locator[key] for key in shared)


def validate_section(section, attachments, pack_dir, gaps):
    """核对 I2 回填与 I1 源证据，返回节级诊断。"""
    text = section.get("text")
    if not isinstance(text, str):
        return ["缺少转录正文 text（须为字符串）"]
    errors = []
    meta = section.get("transcribe_meta") or {}
    unit_type = section.get("unit_type")
    inventory = section.get("inventory")
    items = inventory.get("items") if isinstance(inventory, dict) else None
    if inventory is not None and (
            not isinstance(items, list) or not all(isinstance(item, str) for item in items)
            or inventory.get("count", len(items)) != len(items)):
        return ["inventory 无效或计数不符"]
    if inventory and inventory.get("items_sha256"):
        raw_items = json.dumps(items, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        if hashlib.sha256(raw_items.encode("utf-8")).hexdigest() != inventory["items_sha256"]:
            errors.append("inventory.items_sha256 不符")
    substrate = (section.get("substrate") or {}).get("text") or ""
    embedded = section.get("pictures") or []
    pics = list(embedded)
    if section.get("rendered_image"):
        pics.append(section["rendered_image"])
    if (unit_type is not None or pics) and unit_type not in UNIT_TYPES:
        errors.append("unit_type 无效或含图节未标注")
    digest = section.get("text_sha256")
    if digest is not None and digest != hashlib.sha256(text.encode("utf-8")).hexdigest():
        errors.append("text_sha256 与转录正文不符")

    body = WIKI_EMBED_RE.sub("", text)
    normalized = norm_inventory(body)
    if not text.strip():
        dispositions = section.get("not_transcribed") or meta.get("not_transcribed") or []
        reason = meta.get("empty_reason")
        decoration = reason == "decoration" and unit_type == "decoration" and any(
            isinstance(row, dict) and row.get("region") and row.get("reason") for row in dispositions)
        pending = any(pending_for_section(section, gap) for gap in gaps)
        if items or substrate.strip() or pending or meta.get("uncertain") or section.get("uncertain"):
            errors.append("源有内容或待确认读法，空正文不可收卷")
        elif (pics or items is None) and not (decoration or (reason == "blank" and not embedded)):
            errors.append("空正文缺已核对的空白或装饰登记")

    # I1 的 inventory 已包含原生段落、单元格或 shape 文本。无 inventory 时检查原生正文。
    source_items = items or (substrate.splitlines() if substrate.strip() else [])
    missing = sum(1 for item in source_items
                  if norm_inventory(item) and norm_inventory(item) not in normalized)
    if missing:
        errors.append("inventory-miss：%d 项源文本未覆盖" % missing)

    section_images = {}
    root = os.path.realpath(os.path.join(pack_dir, "attachments"))
    for image in pics:
        name = image.get("name") or ""
        path = os.path.realpath(os.path.join(root, name))
        if (not name or name != os.path.basename(name) or os.path.dirname(path) != root
                or name not in attachments or not os.path.isfile(path)):
            errors.append("缺少本节已登记附件或附件文件")
            continue
        with open(path, "rb") as fh:
            data = fh.read()
        sha = hashlib.sha256(data).hexdigest()
        if any(entry.get("sha256") != sha or entry.get("bytes") != len(data)
               for entry in (image, attachments[name])):
            errors.append("本节附件字节数或 sha256 不符")
            continue
        section_images[name] = image

    refs = [ref.removeprefix("attachments/") for ref in WIKI_EMBED_RE.findall(text)]
    if any(ref not in section_images for ref in refs):
        errors.append("正文图嵌未指向本节已校验的附件")
    if (unit_type in DIAGRAM_TYPES or (unit_type in {"mixed", "other"} and pics)) and not refs:
        errors.append("图样单元缺原图嵌入")
    regions = section.get("personal_info_regions") or []
    personal = (section.get("personal_info_present") or meta.get("personal_info_present")
                or "个人信息" in (section.get("sensitive_flags") or []))
    if (personal and not regions) or not isinstance(regions, list):
        errors.append("标记了个人信息但缺少精确区域登记")
    elif any(not isinstance(row, dict) or any(
            not isinstance(row.get(key), str) or not row[key].strip()
            for key in ("region", "kind", "reading"))
            or not norm_inventory(row["reading"])
            or norm_inventory(row["reading"]) not in normalized for row in regions):
        errors.append("个人信息区域须含位置、类别及正文原文")
    return errors


def assemble_one(pack_dir):
    """组装单个 pack → (out_path, checks, embed_count, missing)。"""
    mf = os.path.join(pack_dir, "manifest.json")
    if not os.path.exists(mf):
        raise ValueError("缺 manifest.json：" + pack_dir)
    with open(mf, "rb") as source:
        manifest_bytes = source.read()
    m = json.loads(manifest_bytes)
    doc = m["doc_id"]
    if not doc or doc in (".", "..") or "/" in doc or "\\" in doc or os.path.basename(doc) != doc:
        raise ValueError("manifest.doc_id 须为本地文件名")
    if not re.fullmatch(r"[0-9a-f]{64}", m["source"]["sha256"]):
        raise ValueError("manifest.source.sha256 须为完整 SHA-256")
    secs = m["sections"]
    if not isinstance(secs, list) or not secs:
        raise ValueError("manifest.sections 为空：" + doc)
    prepared = [s["section_id"] for s in secs if s.get("extraction") != "transcribed"]
    if prepared:
        raise ValueError("有未转录单元（extraction!=transcribed），组装过早：" + doc + " " + ",".join(prepared))
    out_p = os.path.join(pack_dir, doc + ".md")
    root = os.path.realpath(pack_dir)
    if os.path.dirname(os.path.realpath(out_p)) != root or os.path.islink(out_p):
        raise ValueError("输出 MD 越界或为符号链接")
    if os.path.lexists(out_p):
        protected = [mf, os.path.join(pack_dir, m["source"].get("name", ""))]
        if not os.path.isfile(out_p) or any(
                os.path.isfile(path) and os.path.samefile(path, out_p) for path in protected):
            raise ValueError("输出 MD 必须是与原件和 manifest 不同的普通文件")
    attachments = {entry["name"]: entry for entry in m.get("attachments", [])}
    gaps = m.get("gaps", [])
    section_errors = [(s["section_id"], validate_section(s, attachments, pack_dir, gaps)) for s in secs]
    failures = [("%s：%s" % (sid, "；".join(errors)), False)
                for sid, errors in section_errors if errors]
    if failures:
        return out_p, failures, 0, []

    parts = ["# " + doc]
    embed_before = 0
    embed_after = 0
    for s in secs:
        heading = s.get("md_heading") or s.get("heading") or s["section_id"]
        text = s["text"]
        if not text.strip():
            placeholder = ("（装饰内容已登记）" if s.get("unit_type") == "decoration"
                           else "（空单元：已核对为空）")
            parts.append("## " + heading + "\n\n" + placeholder)
            continue
        embed_before += len(WIKI_EMBED_RE.findall(text))
        body = bare_embeds(compact_headings(text)).rstrip()
        first_line = body.splitlines()[0] if body.splitlines() else ""
        if not HEAD_RE.match(first_line):
            body = "## " + heading + "\n\n" + body
        embed_after += len(WIKI_EMBED_RE.findall(body))
        parts.append(body)
    merged = "\n\n---\n\n".join(parts) + "\n"
    checks = []

    def chk(name, cond):
        checks.append((name, bool(cond)))

    # F13：唯一 H1 计数加 fence 感知（代码块内 # 注释行不计）
    _h1, _fence = 0, False
    for l in merged.splitlines():
        if l.lstrip().startswith("```"):
            _fence = not _fence
            continue
        if not _fence and re.match(r"^# ", l):
            _h1 += 1
    chk("唯一 H1 文档标题", _h1 == 1)
    chk("清洁 md 无机器锚", not ANCHOR_RE.search(merged))
    chk("图嵌计数守恒（裸文件名转换不丢图）", embed_before == embed_after)
    chk("图嵌全裸文件名（无 ![[attachments/ 残留）", "![[attachments/" not in merged)
    merged_norm = norm(merged)
    cursor = 0
    missing = []
    for s in secs:
        text = s["text"]
        if not text.strip():
            continue
        un = norm(text)
        if not un:
            continue
        idx = merged_norm.find(un, cursor)
        if idx < 0:
            missing.append(s["section_id"])
        else:
            cursor = idx + len(un)
    chk("逐单元内容完备且按 manifest 序拼接", not missing)
    if all(ok for _, ok in checks):
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=pack_dir,
                                             prefix=".assemble-", delete=False) as tmp:
                temp_path = tmp.name
                tmp.write(merged)
            with open(mf, "rb") as source:
                chk("组装期间 manifest 未变更", source.read() == manifest_bytes)
            if checks[-1][1]:
                os.replace(temp_path, out_p)
                temp_path = None
        finally:
            if temp_path is not None:
                os.unlink(temp_path)
    return out_p, checks, embed_after, missing


def main():
    ap = argparse.ArgumentParser(description="ontology-ingest I3 机械组装：每源件单一清洁合并 md（保证按序/不丢弃）")
    ap.add_argument("pack_dirs", nargs="*", help="pack 目录（各含 manifest.json）")
    ap.add_argument("--pack-root", help="批量：glob DIR/*/manifest.json")
    args = ap.parse_args()

    packs = list(args.pack_dirs)
    if args.pack_root:
        root = os.path.realpath(args.pack_root)
        discovered = [os.path.dirname(p) for p in sorted(glob.glob(os.path.join(args.pack_root, "*", "manifest.json")))]
        if any(os.path.dirname(os.path.realpath(pack)) != root for pack in discovered):
            print("输入错：--pack-root 下的包目录越界", file=sys.stderr)
            return 2
        packs += discovered
    packs = sorted(set(packs))
    if not packs:
        print("输入错：未指定 pack 目录（PACK_DIR... 或 --pack-root DIR）", file=sys.stderr)
        return 2

    all_ok = True
    total_embed = 0
    for pd in packs:
        try:
            out_p, checks, embed, missing = assemble_one(pd)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            print("[输入错] " + str(e), file=sys.stderr)
            return 2
        ok = all(c for _, c in checks)
        all_ok = all_ok and ok
        total_embed += embed
        fails = [n for n, c in checks if not c]
        print("[" + ("OK" if ok else "FAIL") + "] " + os.path.basename(out_p) + " | 图嵌 " + str(embed) +
              ((" | 缺失单元 " + ",".join(missing)) if missing else "") +
              ((" | " + "; ".join(fails)) if fails else ""))
    print("机械组装：" + ("ALL_OK" if all_ok else "FAIL") + "｜pack " + str(len(packs)) + "｜图嵌守恒合计 " + str(total_embed))
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
