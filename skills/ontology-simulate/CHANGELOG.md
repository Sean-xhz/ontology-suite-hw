# ontology-simulate CHANGELOG

> semver（MAJOR.MINOR.PATCH）：MAJOR=执行契约不兼容变更（T 阶段/闸门/A-B 协议）；MINOR=新增能力或条款；PATCH=措辞与修正。当前版本登记于 SKILL.md frontmatter `metadata.version`。子协议版本（应答契约 / 题库 schema）独立登记，不随 skill 版本联动。

## 1.5.0 (2026-12-17)

数值和混合枚举按 RDF 类型匹配，无法唯一识别时返回 E07。独立 check 请先重新生成签名。推理和快测核对签名摘要后从 TTL 恢复类型。自定义类型与 XSD 同名时单独提示未验证。

## 1.4.5 (2026-12-17)

枚举映射有歧义时保留缺口，影响结论时在 SG1 确认。实例检查、模拟与快测统一拦截错误结构、非法日期和不匹配的基本类型。按声明编译 integer、decimal 和 double，日期时间须完整。

## 1.4.4 (2026-12-02)

- 编译签名说明受控真实和虚构两类画像以及个人标识替换规则。

## 1.4.3 (2026-12-02)

- 盲评校验评分范围和重复提交，汇总有效专家、题数和缺评。模拟与快测检查文件路径并保护已有报告。

## 1.4.2 (2026-12-02)

- 单规则快测可直接执行审阅页导出的请求并回显请求身份。

## 1.4.1 (2026-12-02)

- 统一布尔解析、来源签名校验和 Pellet UTF-8 处理。推理执行错误标为无结论，对照失败时标记归因不可用。

## 1.4.0 (2026-11-26)
- 新增单规则快测（quick_test.py）：规则 ID + 最小实例 → 物化 → 三元组 diff，跳过编译/解读全链。默认全语境边际贡献（限制⑭安全区）；--isolate 真隔离档零贡献双跑确认 + undetermined 诚实登记。三态 fires/not-fires/undetermined + ⑭形态检测 + 最小实例充分性提示。复用物化内核，零回写。
- review ⑤区联动外接本 CLI（规则卡/atom 侧面板「快测」→ 请求 → 回读 → 证据挂意见）。
- 子协议版本不变（quick-test schema 1.0 独立登记）。

## 1.3.2 (2026-11-26)
- materialize 异常三分：引擎运行失败与本体不一致分离（engine_error 标记），不再把引擎崩溃误报不一致。
- 子协议版本不变。

## 1.3.1 (2026-11-26)
- 零臆造闸门 domain_ok 方向修正（对实例类上溯）；drop_rule 精确 localname 匹配；CAMEL 幻觉判据排除 R 记号；E08 按 range 精确类型分派；derived 数据属性闸（extract_signature 收 DatavaluedPropertyAtom + check_instance facts E10）。
- text_of conclusion:null 守卫；COMMON_WORDS 移除 fixture 类名；退出码契约修正（sys.exit(str)→显式码）。
- 子协议版本不变。

## 1.3.0 (2026-11-25)
- A/B 机械判据词汇表补全 SKOS Concept 面（类/属性/规则/Concept 四面），引用真实性/幻觉判据覆盖术语层。
- 修复受控值词汇表键名（oneOf_enum 对齐 parse_ttl 产出），受控值字面量正确进入词汇表。
- 子协议版本不变（应答契约 v1.1 / 题库 schema 1.0）。

## 1.2.4 (2026-11-17)
- facet 实例校验承接方注释口径修正（→ model SHACL 层 R4）；T3 三闸正交组合薄指针（check_instance JSON 零臆造 → validate_shacl TTL 数据完整性 → simulate_reason 物化）。校验/物化/归因逻辑零改动。

## 1.2.3 (2026-11-11)
- 新增 `references/ab-protocol.md`（A/B 三臂实验协议独立成文：三臂定义 / 应答契约 / 题库编制契约 / 执行纪律 / 机械判据 / 专家盲评）。

## 1.2.2 (2026-11-11)
- `extract_signature` 输出确定性（共享解析层 bnode 修复联动）：匿名 union domain/range→空串 + 结构化成员字段；signature 双跑字节一致。本 skill 脚本零改动。

## 1.2.1 (2026-11-11)
- 配套 agents 平台中立指针（`agents/README.md`）；README English Summary。

## 1.2.0 (2026-11-11)
- 三受众拆分；路径参数化（`<skill根>/scripts` 约定）；题库编制契约成文（素材白名单 / 编制分工 / gold 冲突裁定 / 冻结双哈希）；实验参数建议化（题量 10-15 / 盲评 ≥2 人）；编译双路径（自然语言→compiler agent / 结构化→主会话直构，check_instance 统一硬闸门）；frontmatter `metadata.version`。

## 1.1.0 (2026-11-10)
- 画像受控双轨（受控前提三条满足即真实案例可入模拟；个人标识去除为通用红线；对外分发产物一律虚构）；应答契约 v1.1（`simulate_reason --render-md` 业务语言确定性渲染 + 本体臂材料双轨注入 + 三臂统一表述纪律）；交付通道中立；载体中立化。

## 1.0.0 (2026-11-10)
- 首版：what-if 协议 T0-T6（签名提取→实例编译→check_instance 机械闸门→Pellet 物化〔双快照 diff 推断层 + 逐规则归因 + canonical 缓存〕→业务解读）+ SG1/SG2 停等 + 沙箱零回写；A/B 三臂实验协议（本体臂/描述集臂/裸臂 + ab_score 机械判据 + 专家盲评聚合 + AG2 终审）。
