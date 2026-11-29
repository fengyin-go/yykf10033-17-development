# 信贷审批协作台

客户经理、风控专员和审批主管协同受理贷款申请、执行风险评估、多层审批放款并跟踪贷后管理。

这是一个前后端分离的管理平台：前端 Vue 3 + Vite + TypeScript，后端 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 贷款申请 | `application` | 申请单 | 申请人、身份证号、贷款金额 |
| 风险评估 | `risk_assess` | 评估单 | 关联申请、信用评分、收入负债比 |
| 审批流程 | `approval` | 审批单 | 关联申请、审批节点、审批人员 |
| 合同签订 | `contract` | 合同 | 关联申请、合同编号、借款金额 |
| 放款管理 | `disburse` | 放款单 | 关联合同、放款金额、收款账户 |
| 还款记录 | `repayment` | 还款记录 | 关联合同、应还日期、应还金额 |
| 催收管理 | `collection` | 催收单 | 关联合同、逾期金额、逾期天数 |
| 抵押物管理 | `collateral` | 抵押物 | 关联申请、抵押物类型、评估价值 |
| 客户档案 | `customer_profile` | 客户 | 客户姓名、身份证号、联系电话 |
| 授信额度 | `credit_line` | 额度单 | 关联客户、授信金额、已用额度 |
| 贷后检查 | `review_report` | 检查单 | 关联合同、检查类型、检查结论 |
| 费用管理 | `fee_mgmt` | 费用单 | 关联合同、费用类型、费用金额 |
| 担保管理 | `guarantee` | 担保单 | 关联申请、担保人、担保方式 |
| 渠道管理 | `channel_mgmt` | 渠道单 | 渠道名称、合作类型、引流数量 |
| 产品配置 | `product` | 产品单 | 产品名称、利率区间、期限范围 |
| 提前还款 | `early_settle` | 提前还款单 | 关联合同、剩余本金、申请日期 |
| 罚息管理 | `overdue_penalty` | 罚息单 | 关联合同、逾期本金、罚息天数 |
| 黑名单管理 | `blacklist` | 黑名单 | 人员姓名、身份证号、列入原因 |
| 报表统计 | `report` | 报表 | 报表名称、统计周期、放款总额 |
| 内审稽核 | `internal_audit` | 审计单 | 审计范围、审计日期、抽样笔数 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 每个模块仍保留独立`backend/app/services/<模块>.py`；纯前端保留
  `frontend/src/domain/<模块>.ts`，用于承载各模块的业务规则。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 签约材料交付包（合同签订 → 放款核验）

合同签订除普通清单导出外，还提供按**签约批次**导出材料的交付包，供放款经办核验
签约材料并确认哪些合同可拨款。领域逻辑在 `app/services/signing.py`，接口在
`app/routers/signing.py`（前缀 `/api/signing`），前端面板挂在合同签订与放款管理两个模块下。

核心规则：

- **附件版次与核准**：合同附件按版次登记；更换附件只生成“待核准”新版，不覆盖旧版。
  重新核准后同类型旧版置为“已失效”，核准结果实时同步到放款待办的拨款资格。
- **材料包固化**：登记签约批次时把交付清单（合同号、附件编号、版次、签字号）固化进
  材料包并支持 ZIP 打包下载。旧材料包不能替代更换后的核准；附件换版后必须登记
  新签字号材料包才能拨款。
- **下载幂等**：刷新、重复下载、下载失败重试只改材料包自身的下载/失败计数，
  绝不新增放款指令、不改变拨款资格（可用 `?fail=true` 模拟失败验证）。
- **付款请求**：经办用实际合同号 + 当前核准附件版次发起；版次与材料包快照不一致即拒绝。
  拨款成功后把采用的附件编号、版次、签字号、回执号固化到放款单。
- **历史凭据**：已办理成功的放款永远可通过回执查到办理时的附件编号与签字号，
  后续附件更换不改写历史凭据。

| 接口 | 说明 |
| --- | --- |
| `GET /api/signing/attachments` | 合同附件版次与核准结果（可按 `contract_no` 过滤） |
| `POST /api/signing/attachments/replace` | 更换附件，登记待核准新版 |
| `POST /api/signing/attachments/{id}/approve` | 核准附件版次，旧版失效并同步放款待办 |
| `GET/POST /api/signing/batches` | 查询/登记签约批次（登记即生成材料包） |
| `GET /api/signing/packages` | 材料包与固化交付清单 |
| `GET /api/signing/packages/{id}/download` | 打包下载 ZIP（`fail=true` 模拟失败） |
| `GET /api/signing/disburse-todos` | 放款待办：实时拨款资格与材料包快照 |
| `POST /api/signing/disburse/{id}/payment-request` | 用合同号+附件版次发起付款请求 |
| `GET /api/signing/disburse/{id}/receipt` | 查询办理时采用的核准证明回执 |

验收测试：`backend/tests/test_signing_package.py`（服务与 HTTP 层）、
`backend/tests/e2e_signing_http.py`（起服务后的完整业务链路，30 项断言）。
