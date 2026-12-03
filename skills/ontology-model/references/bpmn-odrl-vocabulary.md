# BPMN/ODRL 词表权威（D3a/b 流程/权限形式化）

> D3a/b 形式化的词汇权威 + 标准对齐表。编译指令见 `assets/prompt-generator.md` 输出格式 6/7；机械校验见 `scripts/validate_ontology.py` L2-PROCESS/L2-PERMISSION + `scripts/derive_shacl.py` derive_odrl_policies。
> **落地裁定**：BPMN 取本地最小核心词汇（TTL 自包含声明，零 imports 零许可风险，FIBO 先例）；ODRL 取 W3C 标准词汇直接 IRI。蓝图字面 sBPMN imports 机械层不可行（L3 剥离 imports 语义缺席 / S6 无 imports 处理 / 离线纪律 / IT-14 许可未澄清），故本地词汇 + 对齐表登记标准映射，将来许可澄清可升捆绑。

## 一、BPMN 本地核心词汇（D3a）

命名空间：`@prefix bpmn: <http://www.omg.org/spec/BPMN/20100524/MODEL#> .`（OMG BPMN 2.0 规范命名空间对齐；TTL 内自包含声明用到的类/属性，rdfs:comment 引 BPMN 2.0 规范语义）。

| 词项 | 类型 | 语义 |
|---|---|---|
| bpmn:Process | owl:Class | 业务流程（含一组活动 + 时序） |
| bpmn:Activity / bpmn:Task / bpmn:UserTask | owl:Class | 流程活动/任务（UserTask=人工任务）；Activity 为抽象上位 |
| bpmn:SequenceFlow | owl:Class | 时序流（连接活动，表达先后） |
| bpmn:Gateway / bpmn:ExclusiveGateway / bpmn:ParallelGateway | owl:Class | 网关（分支/并行） |
| bpmn:Event / bpmn:StartEvent / bpmn:EndEvent | owl:Class | 事件（开始/结束） |
| bpmn:Lane | owl:Class | 泳道（角色归属） |
| bpmn:sourceRef / bpmn:targetRef | owl:ObjectProperty | SequenceFlow 的源/目标活动（domain SequenceFlow，range Activity） |
| bpmn:hasInput / hasOutput / hasPrecondition / hasEffect | owl:ObjectProperty | IOPE 四要素（OWL-S 对齐；domain Activity；**前提+效果必填**，时序动态核心） |

**IOPE 纪律**（methodology-core §2.1）：活动四要素必全，关键在补全前提+效果。L2-PROCESS 校验缺项（warning）+ sequenceFlow 悬挂（error）。

**时序约束编译**：「活动 A 完成前 B 不可启动」/状态机封闭（禁跳跃/回退）编为 SWRL——**编为状态/顺序属性上的 ClassAtom/PropertyAtom，不押未实测 temporal builtin（before/after 零实测证据）**；须过 SWRL 形态硬约束（head 单原子化限制⑪ / 多时序规则 body 双通道差异化避免同构限制⑫ / 状态字面量 body 安全通道）；含数值 builtin 须配多规则并发压力用例（限制⑭）。

## 二、ODRL W3C 标准词汇（D3b）

命名空间：`@prefix odrl: <http://www.w3.org/ns/odrl/2/> .`（W3C 标准 RDF 词汇，直接 IRI 无需 imports，无 IT-14 许可问题）。

| 词项 | 语义 | 三档映射 |
|---|---|---|
| odrl:Policy | 权限策略（含规则集） | — |
| odrl:Permission | 许可（自主执行） | 自主档 |
| odrl:Duty | 义务（须履行确认） | 确认档 |
| odrl:Prohibition | 禁止 | 禁止档 |
| odrl:permission / prohibition / duty | Policy→规则关系 | — |
| odrl:action | 规则的动作（必填） | — |
| odrl:assignee | 规则的角色（必填） | — |
| odrl:assigner / constraint | 授权方 / 条件（可选） | — |

**权限纪律**（methodology-core §8.1/§8.3）：三档逐动作定权限；每规则 action+assignee 必填；**同角色同动作不得同时 Permission∧Prohibition**（L2-PERMISSION error）。ODRL 无推理机——运行时校验靠应用层（D1 RBAC 联动）或 SHACL 辅助实例缺项校验（derive_odrl_policies，封闭世界）。

## 三、标准对齐表（升级接口）

| 本地词项 | sBPMN 映射 | BBO 映射 | BPMN 2.0 规范 |
|---|---|---|---|
| bpmn:Process | sBPMN:Process | bbo:Process | BPMN Process |
| bpmn:Task | sBPMN:Task | bbo:Task | BPMN Task |
| bpmn:SequenceFlow | sBPMN:SequenceFlow | bbo:SequenceFlow | BPMN SequenceFlow |
| bpmn:Gateway | sBPMN:Gateway | bbo:Gateway | BPMN Gateway |
| bpmn:hasInput/Output/Precondition/Effect | OWL-S hasInput/Output/Precondition/Effect | — | IOPE（OWL-S） |

> 将来 sBPMN/BBO 许可书面澄清（IT-14）后，可升捆绑核心 TTL（加载并入基底图）或 owl:imports（须先补 run_golden_cases imports 剥离 + check_consistency 镜像）；本对齐表即升级接口。当前本地词汇语义等价标准 BPMN，机械校验全绿。

## 四、机械校验落点

- **L2-PROCESS**（validate_ontology）：sequenceFlow sourceRef/targetRef 悬挂=error；Activity/Task IOPE 缺项=warning。无 BPMN 素材零 finding。
- **L2-PERMISSION**（validate_ontology）：同 assignee+action Permission∧Prohibition=error；规则缺 action/assignee、Policy 无规则=warning。无 ODRL 素材零 finding。
- **SHACL 辅助**（derive_shacl derive_odrl_policies）：Policy 必有规则、三档规则必有 action+assignee（封闭世界缺项，minCount）；validate_shacl 实例校验。
- **VOCAB_NS / precheck STD 豁免表**已扩 odrl/bpmn（标准词项不触发悬挂误报）。
- **R2/D4**：BPMN/ODRL 实例=ABox 个体，本在 D4 编辑 scope 外，MVP 不扩 target 白名单。