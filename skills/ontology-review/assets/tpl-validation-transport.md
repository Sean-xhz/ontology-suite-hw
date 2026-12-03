# D4-乙 校验适配器传输契约（validation transport schema 1.0）

> 本文件是 D4-乙「校验适配器双模」（C 方案）的传输无关契约。设计提案见 `01 课题文档/课题1-开源发布与融合/课题1后续-D4-乙浏览器内执行设计_v0.1.md`。
> **核心**：页面产校验请求 → 传输适配器执行 R2 → 回 patch-report 渲染。R2 引擎单一事实源不动（浏览器不重实现 R2）；报告渲染 `renderPatchReport` 各传输共享。

## 一、三档传输（transport）

| 传输 | 部署形态 | 执行方 | 全校验(含 Java 回归) | 铁律 |
|---|---|---|---|---|
| **FileCli**（默认） | 独立单文件 | 外接编排器跑 `ontology_cli.py model patch` | ✓（编排器侧） | 单文件零依赖离线，路径甲原样 |
| **LocalHttp**（可选） | 本地配套服务 | localhost helper 跑真 R2 CLI | ✓ | 放宽「无服务」保本地离线，一次性跑 helper |
| **RemoteHttp**（集成态） | OntoMind/AgentOS 专家台 | 后端 R2 API | ✓ | 需平台后端；专家零摩擦不离页 |

**独立态默认 FileCli，零网络调用**（单文件零依赖离线铁律不动）。HTTP 传输 opt-in，仅指向**显式配置**的后端 endpoint（非 CDN）。**禁 pyodide/WASM/CDN 不变；浏览器不跑 CLI**（CLI 在编排器/后端侧跑）。

## 二、校验请求 schema（页面 `d4BuildRequest`，transport schema 1.0）

```json
{
  "channel": "d4",
  "run_id": "本体 run 目录标识（DATA.meta.run_dir，basename）",
  "baseline_sha256": "ontology.ttl sha256_full（64hex，基线漂移守卫）",
  "patch": { "…d4-patch.json schema 1.0（见 tpl-d4-patch-schema §2）…" },
  "mode": "full",
  "regression_full": true
}
```

- 页面**不携带 TTL/golden 原文**——执行方按 `run_id` 解析 run 目录取 ontology.ttl/golden-cases.json（执行方须有 run 访问权）。
- `baseline_sha256` 守卫：执行方校验 run 当前 TTL sha == 请求基线，错配→exit 2 重审（铁律 5 同口径）。

## 三、校验响应 schema（= patch-report，权威定义 ontology-model `assets/tpl-patch-schema.md` §report）

```json
{ "verdict":"released|blocked|downgraded", "version":{…}, "diff":{…},
  "validation":{…}, "regression":{…}, "zero_writeback":{…}, "entry_c":{…}, "notes":[…] }
```

页面 `renderPatchReport(rep, box)` 渲染（FileCli 回读 / HTTP 响应**共用**）。响应缺 `verdict` 字符串→非报告，HTTP 传输报错引导切回文件模式。

## 四、后端 R2 API 规格（RemoteHttp，融合后端实现）

- **端点**：`POST {endpoint}/r2/validate`，Content-Type application/json，body=§二请求。
- **后端职责**：解析 run_id→run 目录 → 校验 baseline_sha256 → 跑 `model patch`（**含 Java 回归**，--regression-full）→ 返回 §三 report JSON。
- **回包**保留 R2 报告的 `patch_id`、`baseline.sha256`、`source.channel` 与 `source.ref`。
- **错误**：HTTP 非 2xx / 响应非 report → 页面渲染失败 banner + 切回文件模式引导。
- **敏感**：真实载体 run 的 patch/报告含字面量值——后端侧受控区处理，不出本地（同意见/D4 分级）。
- **状态**：本规格为融合后端（OntoMind/AgentOS）的接口需求；**集成态端到端待融合路线裁定 + 后端落地**（Phase 1）。

## 五、页面适配器实现（review-page-template.html）

- `D4_TRANSPORT={mode:"file",endpoint:""}`（localStorage `D4_STORE_KEY+"-transport"` 持久化）。
- 已发待确认的编辑会锁定。未配置 endpoint 时保持待发送，断线或回包不匹配时保留失败批次，重试或转文件导出沿用原 `patch_id`。恢复页面时将未确认批次归入可重试。
- `d4Export`：mode=http→`d4ValidateHttp(patch)`（fetch POST→校验报告身份→渲染）；mode=file→Blob 导出+CLI 指引（**路径甲原样**）。
- 文件与 HTTP 共用 `d4ShowReport`。页面只在匹配当前 `patch_id`、完整基线及 D4 会话时应用报告。
- D4 抽屉「校验传输」折叠配置（mode select + endpoint input），默认 file，独立态专家不触碰。

## 六、纪律边界（presentation-discipline D4-乙 条款）

- 独立单文件态：**单文件零依赖离线铁律不动**（禁 pyodide/WASM/CDN），FileCli 路径甲，零网络。
- 集成态：HTTP 传输 opt-in 指向显式后端，浏览器仍不跑 CLI（后端跑）；R2 引擎零改动（浏览器只请求/渲染，不重实现）。
- **pyodide 浏览器内预检（选项 A）非本契约路径**——若启动须另行修订禁 pyodide 条款（纪律 owner 裁定），与本适配器正交。

## 七、分期

- **Phase 0（已落地）**：本契约冻结 + 页面适配器（FileCli 默认零回归 + RemoteHttp opt-in 接线）+ 后端 API 规格。
- **Phase 1（待融合后端）**：RemoteHttp 端到端（OntoMind/AgentOS 后端 R2 API）+ 专家台页内全校验闭环。
- **LocalHttp**（localhost helper）：可选中间态，复用真 R2 CLI 零漂移，按需另行设计。