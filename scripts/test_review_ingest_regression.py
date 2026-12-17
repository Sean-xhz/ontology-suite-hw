"""P1 09–11：审阅会话、回读绑定与 I3 组装回归。"""
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from test_simulation_regression import HAS_JAVA, TTL

SUITE = Path(__file__).resolve().parents[1]
CLI = SUITE / "scripts/ontology_cli.py"
TEMPLATE = SUITE / "skills/ontology-review/assets/review-page-template.html"

# 直接执行生产模板的对应代码。DOM、FileReader、fetch 和 localStorage 使用测试替身。
BROWSER = r"""
const fs = require("fs"), vm = require("vm"), assert = require("assert");
const src = fs.readFileSync(process.argv[1], "utf8");
const cmd = process.argv[2];
const storage = new Map();
const part = (a,b) => {
  const i=src.indexOf(a), j=src.indexOf(b,i);
  assert(i>=0 && j>i, a);
  return src.slice(i,j);
};
function page(run, baseline) {
  const nodes = new Map(), alerts = [];
  const ui=id=>{if(!nodes.has(id)) nodes.set(id,{style:{}}); return nodes.get(id);};
  const ctx = {
    DATA:{meta:{run_dir:run, sources:{ttl:{sha256_full:baseline}}}},
    TextEncoder, alerts, decision:false, confirmation:"", GRAPHS:{}, SUPPLY_META:{},
    Blob:class {constructor(parts){ctx.download=JSON.parse(parts.join(""));}},
    URL:{createObjectURL:()=>""},
    alert:x=>alerts.push(x), confirm:x=>{ctx.confirmation=x; return ctx.decision;},
    localStorage:{
      getItem:k=>storage.get(k)||null,
      setItem:(k,v)=>storage.set(k,v)
    },
    document:{getElementById:ui, createElement:()=>({click:()=>{}})},
    FileReader: class {readAsText(x){this.result=JSON.stringify(x); this.onload();}},
    d4RenderEditList:()=>{}, d4RefreshBadges:()=>{}, d4RefreshEdits:()=>{},
    nowStamps:()=>({ts:"fixture"}),
    window:{_m_ctx:{}}, openModal:()=>{}
  };
  vm.createContext(ctx);
  const runJS=s=>vm.runInContext(s,ctx);
  runJS(part("const TTL_SOURCE=", "// GRAPHS 注册表"));
  runJS(part("const D4 = ", "// ---------- 内容哈希"));
  runJS(part("function canonicalJSON(", "// ---------- 批注图锚点"));
  runJS(part("const esc = ", "// 北京时间"));
  runJS(part("function renderPatchReport(", "\nd4TransportLoad();"));
  runJS(part("const QT = ", 'document.addEventListener("click", e=>{\n  const qt'));
  return {ctx,runJS,ui};
}
const base=process.argv[3]||"a".repeat(64);
const run="票据_20261202";
const current=page(run,base);
const evaluate=current.runJS;
if(cmd==="storage") {
  const legacyKey="onto-review-opinions-20261202";
  storage.set(legacyKey,JSON.stringify([{opinion:"旧数据"}]));
  storage.set(legacyKey+"-d4",JSON.stringify({base_sha:base, edits:[
    {status:"staged",target_id:"Bill",kind:"label",before:"A",after:"B",ops:[]}]}));
  assert.equal(page(run,base).runJS("opinions.length"),0);
  evaluate("d4Load()");
  assert.equal(evaluate("D4.edits.length"),0);
  evaluate("d4ImportLegacy()");
  assert.match(current.ctx.confirmation,/票据_20261202/);
  assert.equal(evaluate("D4.edits.length"),0);
  current.ctx.decision=true;
  evaluate("d4ImportLegacy()");
  assert.equal(evaluate("D4.edits.length"),1);
  evaluate(`localStorage.setItem(STORE_KEY,'[{"opinion":"票据意见"}]');
            D4.pendingPatchId="patch-a"; d4Save();
            D4_TRANSPORT.endpoint="fixture-endpoint"; d4TransportSave();`);
  const same=page(run,base);
  same.runJS("d4Load(); d4TransportLoad();");
  assert.equal(same.runJS("opinions[0].opinion"),"票据意见");
  assert.equal(same.runJS("D4.edits.length"),1);
  assert.equal(same.runJS("D4.pendingPatchId"),"patch-a");
  assert.equal(same.runJS("D4_TRANSPORT.endpoint"),"fixture-endpoint");
  for(const other of [page("供应链_20261202",base),page(run,"b".repeat(64))]){
    other.runJS("d4Load(); d4TransportLoad();");
    assert.equal(other.runJS("opinions.length"),0);
    assert.equal(other.runJS("D4.edits.length"),0);
    assert.equal(other.runJS("D4.pendingPatchId"),null);
    assert.equal(other.runJS("D4_TRANSPORT.endpoint"),"");
  }
  const newVersion=page(run,"b".repeat(64));
  newVersion.ctx.decision=true;
  newVersion.runJS("d4ImportLegacy()");
  assert.equal(newVersion.runJS("D4.edits.length"),0);
  assert.match(newVersion.ctx.alerts.at(-1),/基线与当前页不符/);
} else if(cmd==="d4"){
  evaluate('D4.pendingPatchId="p-new"; D4.session_id="this-session"; D4_TRANSPORT.endpoint="fixture";');
  const rep={verdict:"released",patch_id:"p-new",baseline:{sha256:base},
             source:{channel:"d4",ref:"this-session"}};
  const box=current.ui("d4-report-view");
  current.ctx.d4ReadReport(rep);
  assert.match(box.innerHTML,/exit 0 released/);
  for(const changes of [{patch_id:"p-old"},{baseline:{sha256:"b".repeat(64)}},
                        {source:{channel:"d4",ref:"other-session"}}]){
    current.ctx.d4ReadReport({...rep,...changes});
    assert.match(box.innerHTML,/未与当前补丁和基线匹配/);
    assert.doesNotMatch(box.innerHTML,/exit 0 released/);
  }
  current.ctx.fetch=()=>Promise.resolve({ok:true,json:()=>({...rep,patch_id:"old-http"})});
  current.ctx.d4ValidateHttp({patch_id:"p-new"});
  setImmediate(()=>assert.match(box.innerHTML,/未与当前补丁和基线匹配/));
} else if(cmd==="d4-retry"){
  evaluate(part("function d4Pending(", "// ---------- ⑦e report 渲染"));
  const runChecks = async () => {
    evaluate(`D4_TRANSPORT.mode="http"; D4.session_id=d4SessionId(); D4.edits=[
      {status:"staged",kind:"label",target_id:"one",ops:[{op:"modify_label",target:"one",label:"test"}]}
    ];`);
    current.ctx.d4Export();
    assert.equal(evaluate("D4.edits[0].status"),"staged");
    evaluate('D4_TRANSPORT.endpoint="https://fixture.invalid";');
    const ids=[];
    current.ctx.fetch=(url,opts)=>{
      ids.push(JSON.parse(opts.body).patch.patch_id);
      return Promise.reject(new Error("fixture offline"));
    };
    let pending=current.ctx.d4Export();
    assert.equal(evaluate("D4.edits[0].status"),"sending");
    const reloaded=page(runName,base);
    reloaded.runJS("d4Load()");
    assert.equal(reloaded.runJS("D4.edits[0].status"),"failed");
    await pending;
    assert.equal(evaluate("D4.edits[0].status"),"failed");
    evaluate('D4.edits.push({status:"staged",ops:[{op:"modify_label",target:"two",label:"2"}]})');
    await current.ctx.d4Export();
    assert.equal(ids[0],ids[1]);
    assert.equal(evaluate("D4.edits[1].status"),"staged");
    evaluate('D4_TRANSPORT.mode="file"');
    current.ctx.d4Export();
    assert.equal(current.ctx.download.patch_id,ids[0]);
    assert.equal(evaluate("D4.edits[0].status"),"exported");
    evaluate('D4_TRANSPORT.mode="http"');
    current.ctx.fetch=(url,opts)=>{
      const patch=JSON.parse(opts.body).patch;
      return Promise.resolve({ok:true,json:()=>({...patch,verdict:"blocked"})});
    };
    await current.ctx.d4Export();
    assert.equal(evaluate("D4.edits[1].status"),"confirmed");
  };
  const runName=run;
  runChecks().catch(e=>{console.error(e);process.exitCode=1;});
} else {
  evaluate('QT.rule={ttl:{id:"ruleR1"}}; QT.mdKey="R1";');
  const instance={scenario:"请求绑定",query:"命中？", individuals:[
    {name:"sample",classes:["Input"],facts:{approved:false,status:"已提交"}}]};
  current.ui("qt-instance").value=JSON.stringify(instance);
  const req=current.ctx.qtBuildRequest(instance);
  if(cmd==="request") {
    console.log(JSON.stringify(req));
  } else {
    current.ctx.req=req;
    evaluate("QT.pending=req");
    const good=JSON.parse(fs.readFileSync(process.argv[4],"utf8"));
    const view=current.ui("qt-result-view"), attach=current.ui("qt-attach");
    assert.equal(current.ctx.qtResultMatches(good),true);
    for(const changes of [{rule_id:"ruleR99"},{request_id:"QT-old"},{run_id:"另一项目"},
                          {baseline_sha256:"b".repeat(64)},{instance_sha256:"b".repeat(64)},
                          {md_key:"R99"},{schema_version:"1.0"}]){
      current.ctx.qtReadResult({...good,...changes});
      assert.match(view.innerHTML,/只读预览/);
      assert.equal(attach.style.display,"none");
      current.ctx.qtAttachEvidence();
      assert.equal(current.ctx.window._m_ctx.evidence,undefined);
    }
    current.ctx.qtReadResult(good);
    assert.equal(attach.style.display,"");
    current.ctx.qtAttachEvidence();
    const e=current.ctx.window._m_ctx.evidence;
    for(const key of ["rule_id","md_key","run_id","request_id","baseline_sha256","instance_sha256"]){
      assert.equal(e[key],good[key]);
    }
    current.ui("qt-instance").value=JSON.stringify({...instance,query:"修订后问题"});
    assert.equal(current.ctx.qtCanAttach(good),false);
    current.ctx.qtReadResult(good);
    assert.equal(attach.style.display,"none");
  }
}
"""


class ReviewIngestRegressionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)

    def run_cli(self, *args, env=None):
        return subprocess.run([sys.executable, str(CLI), *args], cwd=self.work, env=env,
                              encoding="utf-8", errors="replace", capture_output=True)

    def browser(self, scenario, *args):
        proc = subprocess.run(["node", "-e", BROWSER, str(TEMPLATE), scenario, *args],
                              encoding="utf-8", capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return proc.stdout

    def write_json(self, name, payload):
        path = self.work / name
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return path

    def test_tables_end_at_heading_even_without_blank_line(self):
        source = "## 三、关系层\n|关系|定义|\n|---|---|\n|:signedBy|签字人|\n"
        (self.work / "ontology.ttl").write_text(
            TTL + "\n:signedBy a owl:ObjectProperty .\n", encoding="utf-8")
        for separator in ("", "\n"):
            (self.work / "建模方案.md").write_text(
                source + separator + "## 4.F\n|编号|名称|\n|---|---|\n|F1|唯一|\n",
                encoding="utf-8")
            proc = self.run_cli("review", "extract", ".")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads((self.work / "review.json").read_text(encoding="utf-8"))
            self.assertEqual(data["object_properties"][0]["md"]["定义"], "签字人")

    def test_table_identity_survives_reordering_and_conflicts(self):
        (self.work / "ontology.ttl").write_text(TTL + "\n:link a owl:ObjectProperty .", encoding="utf-8")
        note = "|编号|备注|\n|---|---|\n|R1|待讨论|\n"
        main = "|自然语言陈述|编号|名称|\n|---|---|---|\n|符合条件|R1|资格|\n|其他|R99|另一类|\n"
        prefix = ("### 2.1 输入（:Input）\n" + note + "|属性|类型|\n|---|---|\n|status|文字|\n"
                  "## 三、关系层\n|逆关系|关系|定义|\n|---|---|---|\n|:foreign|:link|链接|\n"
                  "## 4.R 规则\n")
        for tables, conflict in [(note+main, False), (main+"\n"+note, False),
                                 (main+main, True), (main+"|冲突|R1|另一个|\n", True)]:
            with self.subTest(tables=tables):
                (self.work / "建模方案.md").write_text(prefix+tables, encoding="utf-8")
                proc = self.run_cli("review", "extract", ".")
                self.assertEqual(proc.returncode, 0, proc.stderr)
                data = json.loads((self.work / "review.json").read_text(encoding="utf-8"))
                rules = {r["md_key"]: r["md"] for r in data["rules"]}
                self.assertEqual(data["object_properties"][0]["md"]["定义"], "链接")
                entry = next(c for c in data["classes"] if c["ttl"]["id"] == "Input")
                self.assertEqual(entry["md_props"][0]["prop"], "status")
                if conflict:
                    self.assertIsNone(rules["R1"])
                    self.assertTrue(any("重复标识 R1" in e for e in data["meta"]["md_parse_errors"]))
                    self.assertFalse(data["meta"]["md_parse_ok"])
                else:
                    self.assertEqual(rules["R1"]["自然语言陈述"], "符合条件")

    def test_opinion_batch_keeps_duplicates_and_rejects_partial_transcripts(self):
        item = dict(kind="rule", id="R7", severity="严重", opinion="  逐条保留  ",
                    anchor={"graph":"rules", "element":"R7"}, suggest="第一行\n第二行")
        out = self.work / "op.md"
        for version in ({}, {"schema_version":"1.0"}, {"schema_version":"1.1"}):
            src = self.write_json("op.json", dict(version, opinions=[item, item]))
            proc = self.run_cli("review", "ingest", src, "--output", out)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            body, appendix = out.read_text(encoding="utf-8").split("```json\n")
            self.assertEqual(body.count("**意见**：" + item["opinion"]), 2)
            self.assertEqual(json.loads(appendix.rsplit("```", 1)[0]), [item, item])
        saved = src.read_bytes()
        self.assertEqual(self.run_cli("review", "ingest", src, "--output", src).returncode, 2)
        self.assertEqual(src.read_bytes(), saved)
        previous = out.read_bytes()
        for bad in [None, [], dict(item, severity="紧急"), dict(item, id=" "),
                    dict(item, opinion="  "), dict(item, kind="other"), dict(item, ts=4)]:
            with self.subTest(invalid=bad):
                src = self.write_json("op.json", {"opinions":[item, bad]})
                proc = self.run_cli("review", "ingest", src, "--output", out)
                self.assertEqual(proc.returncode, 1)
                self.assertIn("opinions[1]", proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)
                self.assertEqual(out.read_bytes(), previous)

    @unittest.skipUnless(shutil.which("node"), "需要 Node.js")
    def test_same_origin_keeps_chinese_runs_and_versions_separate(self):
        self.browser("storage")

    @unittest.skipUnless(shutil.which("node"), "需要 Node.js")
    def test_d4_file_and_http_require_current_patch_and_baseline(self):
        self.browser("d4")

    @unittest.skipUnless(shutil.which("node"), "需要 Node.js")
    def test_d4_retries_same_patch_and_can_export_after_network_failure(self):
        self.browser("d4-retry")

    @unittest.skipUnless(shutil.which("node"), "需要 Node.js")
    def test_review_request_roundtrip_and_mismatches(self):
        ttl = self.work / "ontology.ttl"
        ttl.write_text(TTL, encoding="utf-8")
        sha = hashlib.sha256(ttl.read_bytes()).hexdigest()
        req = json.loads(self.browser("request", sha))
        out = self.work / "result.json"
        args = ("simulate", "quick-test", "--request", "request.json", "--ttl", str(ttl),
                "--json-output", str(out))
        fatal_java = dict(os.environ, OWL_JAVA_EXE=sys.executable)
        for changes, error in (
                ({"instance_json": "{}"}, "实例 SHA-256"),
                ({"rule_id": "ruleR99"}, "request_id"),
                ({"request_id": "QT-old"}, "request_id"),
                ({"baseline": {"sha256": "a" * 64}}, "请求完整基线")):
            self.write_json("request.json", dict(req, **changes))
            proc = self.run_cli(*args, env=fatal_java)
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            self.assertIn(error, proc.stderr)
            self.assertFalse(out.exists())
        self.write_json("request.json", req)
        proc = self.run_cli(*args, env=None if HAS_JAVA else fatal_java)
        self.assertEqual(proc.returncode, 0 if HAS_JAVA else 2, proc.stdout + proc.stderr)
        result = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(result["baseline_sha256"], sha)
        self.assertEqual(result["request_id"], req["request_id"])
        self.assertEqual(result["instance_sha256"], req["instance_sha256"])
        if not HAS_JAVA:
            # 执行状态已在 T25 另测。无 JVM 时用测试替身验证成功结果的浏览器绑定。
            result.update(consistency="consistent", engine_error=None, fires="fires")
            self.write_json("result.json", result)
        else:
            self.assertEqual(result["fires"], "fires")
        self.browser("roundtrip", sha, str(out))

    def assemble(self, pack):
        return self.run_cli("ingest", "assemble", str(pack))

    def test_parsed_docx_rejects_missing_or_incomplete_transcript(self):
        try:
            from docx import Document
        except ImportError:
            self.skipTest("需要 python-docx")
        doc = Document()
        doc.add_heading("申请")
        doc.add_paragraph("批准后登记。")
        doc.save(self.work / "虚构制度.docx")
        proc = self.run_cli("ingest", "parse", str(self.work / "虚构制度.docx"),
                            "--out", "packs", "--no-office-render")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        pack = self.work / "packs/虚构制度"
        manifest = pack / "manifest.json"
        original = json.loads(manifest.read_text(encoding="utf-8"))
        amended = original["sections"][0]
        amended.update(extraction="transcribed", unit_type="text-prose",
                       verification_status="substrate-exact", md_heading="申请", text="# 申请\n批准后登记。")
        self.write_json("packs/虚构制度/manifest.json", original)
        proc = self.assemble(pack)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        md = pack / "虚构制度.md"
        before = md.read_bytes()
        self.assertIn("批准后登记。", before.decode("utf-8"))
        for missing, message in ((None, "缺少转录正文"), ("", "空正文"), ("## 申请", "inventory-miss")):
            payload = copy.deepcopy(original)
            payload["sections"][0]["text"] = missing
            if missing is None:
                payload["sections"][0].pop("text")
            self.write_json("packs/虚构制度/manifest.json", payload)
            proc = self.assemble(pack)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertNotIn("ALL_OK", proc.stdout)
            self.assertIn(message, proc.stdout)
            self.assertEqual(md.read_bytes(), before)

    def test_graphical_attachment_and_personal_regions_are_required(self):
        (self.work / "attachments").mkdir()
        asset = self.work / "attachments/图.svg"
        data = '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>'.encode()
        asset.write_bytes(data)
        image = {"name": asset.name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        section = {"section_id": "s001", "extraction": "transcribed", "unit_type": "flow-diagram",
                   "verification_status": "image-only-transcribed", "md_heading": "测试图样",
                   "inventory": {"items": [], "count": 0}, "pictures": [image],
                   "sensitive_flags": ["个人信息"], "text": "测试联系人：甲某。"}
        manifest = {"doc_id": "图样", "source": {"sha256": "a" * 64},
                    "sections": [section], "attachments": [image]}
        self.write_json("manifest.json", manifest)
        proc = self.assemble(self.work)
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("缺原图", proc.stdout)
        self.assertIn("缺少精确区域", proc.stdout)
        self.assertFalse((self.work / "图样.md").exists())
        section["text"] += "\n![[attachments/图.svg]]"
        section["personal_info_regions"] = [{"kind": "人名", "region": "图片左下", "reading": "甲某"}]
        self.write_json("manifest.json", manifest)
        proc = self.assemble(self.work)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        good = (self.work / "图样.md").read_bytes()
        self.assertIn("![[图.svg]]", good.decode("utf-8"))
        for condition in ("missing", "corrupted", "wrong region", "foreign reference"):
            cases = copy.deepcopy(manifest)
            candidate = cases["sections"][0]
            asset.write_bytes(data)
            if condition == "missing":
                asset.unlink()
            elif condition == "corrupted":
                asset.write_bytes(b"x" * len(data))
            elif condition == "wrong region":
                candidate["personal_info_regions"][0]["reading"] = "乙某"
            else:
                candidate["text"] += "\n![[另一份图.svg]]"
            self.write_json("manifest.json", cases)
            proc = self.assemble(self.work)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertEqual((self.work / "图样.md").read_bytes(), good)

    def test_only_verified_empty_sections_get_placeholder(self):
        section = {"section_id": "s001", "extraction": "transcribed", "locator": {"page": 1},
                   "inventory": {"items": [], "count": 0}, "unit_type": "text-prose",
                   "verification_status": "image-only-transcribed", "md_heading": "空白", "text": ""}
        manifest = {"doc_id": "空白", "source": {"sha256": "a" * 64}, "sections": [section]}
        self.write_json("manifest.json", manifest)
        proc = self.assemble(self.work)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        md = self.work / "空白.md"
        before = md.read_bytes()
        self.assertIn("已核对为空", before.decode("utf-8"))
        manifest["gaps"] = [{"kind": "uncertain-reading", "locator": {"page": 1, "region": "页首"}}]
        self.write_json("manifest.json", manifest)
        proc = self.assemble(self.work)
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("待确认", proc.stdout)
        self.assertEqual(md.read_bytes(), before)

        (self.work / "attachments").mkdir()
        visual = b"visual fixture"
        (self.work / "attachments/page.png").write_bytes(visual)
        image = {"name": "page.png", "sha256": hashlib.sha256(visual).hexdigest(), "bytes": len(visual)}
        manifest["gaps"] = []
        manifest["attachments"] = [image]
        section.update(rendered_image=image, unit_type="decoration")
        self.write_json("manifest.json", manifest)
        proc = self.assemble(self.work)
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertEqual(md.read_bytes(), before)
        section["transcribe_meta"] = {"empty_reason": "decoration",
                                      "not_transcribed": [{"region": "整页", "reason": "纯背景"}]}
        self.write_json("manifest.json", manifest)
        proc = self.assemble(self.work)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("装饰内容已登记", md.read_text(encoding="utf-8"))

    def test_native_fidelity_and_seam_contract_reject_first_eval_gaps(self):
        """2.2.6 首评反例：运算符、重复/顺序、接缝字段及新增句分流。"""
        pack = self.work / "native"
        pack.mkdir()
        items = ["展柜交接", "条件：室温 < 25°C。", "备用箱须先登记。",
                 "备用箱须先登记。", "归还限时 12 小时。"]
        substrate = "## 展柜交接\n\n条件：室温 < 25°C。\n\n备用箱须先登记。\n\n备用箱须先登记。\n\n归还限时 12 小时。"
        section = {
            "section_id": "s001", "extraction": "transcribed", "unit_type": "text-prose",
            "verification_status": "substrate-exact", "md_heading": "展柜交接",
            "inventory": {"kind": "docx-paragraph", "items": items, "count": len(items)},
            "substrate": {"text": substrate,
                          "text_sha256": hashlib.sha256(substrate.encode("utf-8")).hexdigest()},
            "pictures": [], "personal_info_regions": [], "sensitive_flags": [], "text": substrate,
        }
        manifest = {"doc_id": "hand", "source": {"sha256": "a" * 64}, "sections": [section]}
        self.write_json("native/manifest.json", manifest)
        proc = self.assemble(pack)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("ALL_OK", proc.stdout)
        md = pack / "hand.md"
        good = md.read_bytes()

        def replace_text(payload, old, new):
            payload["sections"][0]["text"] = payload["sections"][0]["text"].replace(old, new, 1)

        cases = []
        sign = copy.deepcopy(manifest)
        replace_text(sign, "< 25", "> 25")
        cases.append((sign, "比较符"))
        duplicate = copy.deepcopy(manifest)
        replace_text(duplicate, "\n\n备用箱须先登记。", "")
        cases.append((duplicate, "inventory-miss"))
        reordered = copy.deepcopy(manifest)
        replace_text(reordered, "条件：室温 < 25°C。\n\n备用箱须先登记。",
                     "备用箱须先登记。\n\n条件：室温 < 25°C。")
        cases.append((reordered, "inventory-miss"))
        wrong_number = copy.deepcopy(manifest)
        replace_text(wrong_number, "12 小时", "21 小时")
        cases.append((wrong_number, "数值 12"))
        wrong_title = copy.deepcopy(manifest)
        wrong_title["sections"][0]["md_heading"] = "归档规则"
        cases.append((wrong_title, "md_heading"))
        absent_status = copy.deepcopy(manifest)
        absent_status["sections"][0]["verification_status"] = None
        cases.append((absent_status, "verification_status"))
        absent_type = copy.deepcopy(manifest)
        absent_type["sections"][0]["unit_type"] = None
        cases.append((absent_type, "unit_type"))
        bad_substrate = copy.deepcopy(manifest)
        bad_substrate["sections"][0]["substrate"]["text_sha256"] = "0" * 64
        cases.append((bad_substrate, "substrate.text_sha256"))
        for payload, diagnostic in cases:
            self.write_json("native/manifest.json", payload)
            proc = self.assemble(pack)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn(diagnostic, proc.stdout)
            self.assertEqual(md.read_bytes(), good)

        for clause, evidence in (("主管可直接豁免。", "source-addition"),
                                 ("临时限额 99 元。", "数值 99")):
            payload = copy.deepcopy(manifest)
            payload["sections"][0]["text"] += "\n\n" + clause
            self.write_json("native/manifest.json", payload)
            proc = self.assemble(pack)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("[IG1]", proc.stdout)
            self.assertIn(clause, proc.stdout)
            self.assertIn(evidence, proc.stdout)
            self.assertIn("OK_WITH_IG1_REVIEW", proc.stdout)
            self.assertNotIn("ALL_OK", proc.stdout)
            self.assertIn(clause, md.read_text(encoding="utf-8"))


if __name__ == "__main__":
    if "--skip-java" in sys.argv:
        sys.argv.remove("--skip-java")
    unittest.main()
