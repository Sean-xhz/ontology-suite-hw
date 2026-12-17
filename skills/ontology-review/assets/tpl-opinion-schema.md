# 审阅意见单（opinion schema 与消费契约）

> 本文件是 ontology-review 意见回流的数据契约。页面导出的 `审阅意见.json` 机械消费，人读版本由 ingest_opinions.py 生成 `审阅意见单.md`（G1/S2 与入口 (c) 的消费格式）。

## 一、意见 JSON schema（页面导出，唯一数据源；schema_version 1.1）

```json
{
  "schema_version": "1.1",
  "export_date": "ISO8601 时间戳",
  "run_dir": "本体 run 目录（来源基线）",
  "baseline": {"ttl": {"path": "ontology.ttl", "sha": "提取时哈希（12 位）"}},
  "opinions": [
    {
      "target": "kind:id[:locate]",
      "kind": "class|object_property|data_property|axiom|rule|skos",
      "id": "构件标识（类/属性 localname，公理编号如 F3/L6，规则 ruleR1）",
      "label": "构件中文名",
      "locate": "定位补充（如「公理 F 族」「规则」）",
      "opinion": "意见原文（必填）",
      "suggest": "建议修改（选填）",
      "severity": "严重|重要|建议",
      "ts": "提交时间戳（ISO，机器消费）",
      "ts_local": "北京时间字符串（人读，Asia/Shanghai；⑦c）",
      "anchor": {"graph": "classes|props|axioms|rules|skos", "element": "图内元素 id（选填，⑦d）"},
      "evidence": {"rule_id": "ruleR3", "md_key": "R3", "individuals": ["ind_b"], "fires": "fires|head-present-unattributed|not-fires|undetermined", "contributed_triples": [{"subject": "", "predicate": "", "object": ""}], "attribution_mode": "full-context|isolate", "run_id": "完整 run 名", "request_id": "QT-<64hex>", "baseline_sha": "12 位", "baseline_sha256": "64 位", "instance_sha256": "64 位", "ts": "ISO（选填，IT-08 规则快测证据）"}
    }
  ]
}
```

**子协议版本登记（独立不联动 skill 版本）**：`schema_version` 1.0→**1.1**（1.3.0 批次）——新增可选 `anchor`（图锚点，⑦d）+ `ts_local`（双时间戳，⑦c 早已在页面实现，本批补契约登记）。**兼容**：legacy 意见 JSON 无 `schema_version`→按 1.0 消费；无 `anchor`→jumpTo 回退 DOM `cls-`/`rule-`（renderOpinions 保留）；无 `ts_local`→前端 `fmtBJ(ts)` 现算。ingest_opinions 对新字段**自动随附录透传**（零改动，无接收位需求）。`anchor.element` 取图内命名空间 id（类节点 `c:<id>`/prop 边 `e-op-<id>`/atom `a:<atom_id>`/约束 `ax:…`/skos `s:<id>`/变量 `v:<name>`），与 D2 GRAPHS 注册表对齐（presentation-discipline ⑦d）。**IT-08 增补（1.1 内可选字段，不 bump）**：新增可选 `evidence`（规则快测证据，⑤区联动，见 §六）——仿 anchor 先例，ingest_opinions 自动随附录透传零改动；无 evidence→renderOpinions 不显证据块（legacy 兼容）。导出 `schema_version` 字段本批补发（页面 export 原缺，契约早已登记 1.1）。

导入接受无版本、1.0、1.1。每条须有合法 kind、severity、非空 id 和意见正文。整批预检失败时保留旧单并退出 1，位置以 opinions[0] 起算。成功才替换输出，重复条目及附录扩展字段保留。导入不认证证据或来源。

## 二、severity 语义与回流通道

| 级别 | 语义 | 默认回流通道 |
|---|---|---|
| 严重 | 业务错误——结论/约束与业务事实相反 | **入口 (c)**（本轮重编译：generator 修订→机械校验→审计） |
| 重要 | 语义偏差——可运行但偏离业务意图 | 入口 (c) 或下轮 G1/S2（按修订成本裁量） |
| 建议 | 优化——不阻塞交付 | 下轮 G1/S2 消费（下次 run 修订） |

## 三、审阅意见单.md（人读消费格式）

ingest_opinions.py 产出，按 severity 分组倒序（严重→重要→建议），每条含：

- 构件定位（kind/id/label）
- 意见原文
- 建议修改（如有）
- 建议通道（上表映射）

## 四、纪律

1. 意见单是**专家意见的忠实转录**——ingest 不改写、不概括、不合并（忠实性优先于可读性）
2. 意见**不改本体文件**——一切形式化修改走入口 (c) 管线（专家做业务裁量、LLM 编译、闸门仲裁，与 ontology-model 哲学一致）。**D4 拖拽编辑同口径**：D4 patch（channel=d4）产 draft 非权威，晋升仍走入口 (c) S4 审计→G2/G3→人工，本纪律对 D4 并行产物**零改动**（见 §五）
3. 导出 JSON 与 md 双载体（JSON 机械消费+md 人读）——schema 先例同 tpl-golden-cases §5
4. 敏感纪律：意见原文若含真实人名/机构/参数，ingest 时如实登记并由用户裁定脱敏（不静默过滤）。**D4 patch JSON 含字面量值→真实载体 patch 不出本地**（同意见分级，R0 敏感判定延伸，tpl-d4-patch-schema §8）

## 五、D4 并行产物（拖拽编辑，1.3.0 新增）

D4 拖拽编辑（L1-L2 TBox）产 **patch JSON**（`source.channel="d4"`），与意见单是**并行的两类产物**：

| 产物 | 性质 | 消费通道 | 契约 |
|---|---|---|---|
| 审阅意见.json | 语义批注（专家业务裁量） | ingest_opinions → 意见单.md → G1/S2/入口 (c) | 本文件 §一-四 |
| D4 patch.json | 结构化编辑意图（label/comment/受控值/继承/域值域） | 编排器跑 R2 CLI（model patch）→ draft + report → 入口 (c) S4 晋升 | `tpl-d4-patch-schema.md` |

- **两类产物互不替代**：意见=「这里业务上不对」（语义层，须 LLM 编译/人工裁量）；D4 patch=「把这个 label 改成 X」（形式层轻量编辑，R2 机械执行）。专家可同页既批注又拖拽编辑。
- **ingest_opinions 零改动**：D4 patch 不经 ingest（无接收位需求）；意见新字段 anchor 自动随附录透传。
- **draft 非权威 + 零回写**：R2 产 draft TTL + patch-report.json，baseline/golden/patch 三文件 sha 断言，输出落工作区 cwd 不进 run 目录；晋升走入口 (c)（纪律 2 同口径）。
- **敏感分级同意见**：真实载体 D4 patch 不出本地（§四.4）；配例全虚构。

## 六、规则快测证据（IT-08，⑤区联动，1.4.0 新增）

⑤区规则卡 / atom 侧面板「快测」按钮 → 页面产最小实例模板 + `qt-request.json`（channel=quick-test，request_id 内容哈希）+ CLI 指引 → 编排器外接 `ontology_cli.py simulate quick-test`（Java/Pellet，浏览器不跑）→ 回读 `qt-result.json` → 可用的快测判定挂意见 `evidence` 可选字段。

| 环节 | 机制 | 契约 |
|---|---|---|
| 快测请求 | qt-request.json（run_id、rule_id、md_key、instance_json、instance_sha256、baseline.sha256） | `quick_test.py --request`（快测 schema 1.1） |
| 快测结果 | qt-result.json（fires/contributed_triples/attribution_mode/limit_14_suspect/double_run_consistent） | quick_test.py 输出 |
| 意见证据 | opinion.evidence（判定与贡献三元组 + 结果端回显的请求身份） | 本文件 §一（1.1 内可选字段） |

- **路径甲同 D4**：浏览器不跑 CLI（presentation-discipline 禁 pyodide/WASM）；页面产请求/回读结果，外接 simulate CLI 执行。文件类型守卫：误选 qt-request.json（有 request_id 和 instance_json，无 fires）→提示+CLI 指引。
- `instance_sha256` 为 `instance_json` 原始 UTF-8 字节的 SHA-256。`request_id` 为前缀 `QT-` 加上 UTF-8 紧凑 JSON 数组 `[run_id, baseline.sha256, rule_id, md_key, instance_sha256]` 的完整 SHA-256。
- 结果须与当前请求及实例编辑框匹配才可附证据。旧版结果、直接实例模式结果和不匹配结果均以只读预览呈现。
- 执行失败、检测到冲突或对照失败的回读结果只显示诊断，界面禁用附证据。旧版 `fires-redundant` 在回读时按 `head-present-unattributed` 呈现。
- **限制⑭纪律继承**：默认全语境边际贡献（⑭安全区）；--isolate 真隔离档零贡献双跑确认；`undetermined` 可由⑭形态嫌疑、执行失败或对照失败产生，具体原因见 `verdict_basis`。
- **ingest_opinions 零改动**：evidence 自动随附录透传（§一）；人读意见单如需显证据另加渲染位（非必须，透传已够 G1/S2 机械消费）。
- **print 信息不丢**：快测抽屉 class=d4-ui（print 隐藏）；fires 证据随⑦区意见列表呈现（print 可见）。
- **敏感分级同意见**：真实载体快测请求/证据含个体名/字面量值→不出本地（§四.4）；配例全虚构。
