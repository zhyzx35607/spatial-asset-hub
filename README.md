# SpatialAssetHub · 园区与办公空间资产全生命周期管理平台

[![CI](https://github.com/zhyzx35607/spatial-asset-hub/actions/workflows/ci.yml/badge.svg)](https://github.com/zhyzx35607/spatial-asset-hub/actions)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](backend/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)](backend/app/main.py)
[![Vue 3 + TypeScript](https://img.shields.io/badge/Vue_3-TypeScript-4FC08D?logo=vuedotjs&logoColor=white)](frontend/)

> **Full-Lifecycle Campus & Workplace Spatial Asset Management Platform**  
> 集 **纯 Python CAD/ASCII DXF 建筑平面几何解析引擎**、**园区-楼栋-楼层-房间四级空间资产台账**、**部门面积定额超标预警模型** 与 **五态乐观锁审批工作流** 于一体的现代化数字孪生管理平台。

---

## 核心特性 / Key Highlights

- **零外部重依赖的纯 Python CAD/DXF 空间解析引擎 (`dxf_parser.py`)**  
  原生解析标准 AutoCAD ASCII `.dxf` 图纸中的 `LWPOLYLINE` 与传统 `POLYLINE + VERTEX + SEQEND` 闭合多边形图元；内置 **Shoelace（鞋带公式）** 精确计算任意凹凸多边形建筑面积、面积加权质心定位、**Ray-Casting（奇偶射线法）** 自动匹配落入房间内部的 `TEXT / MTEXT` 房间编号标签，并自动完成 CAD 世界坐标系（Y 轴向上）到前端响应式 SVG 视口（Y 轴向下）的归一化投影。
- **交互式楼层数字孪生平面图 (`FloorplanTwin.vue`)**  
  支持楼栋/楼层快速切换，支持 **使用状态 / 所属部门 / 定额超标热力 / 权属类型** 四维图层动态着色；悬停实时浮现空间面积与定额指标，点击任意房间多边形呼出右侧详情抽屉，直接查看历史工单或一键发起调配/报修；支持在浏览器内直接上传或粘贴 `.dxf` 图纸实时渲染解析并一键入库。
- **四级空间台账与部门定额超标预警引擎 (`quota_engine.py`)**  
  建立 `园区 (Campus) -> 楼栋 (Building) -> 楼层 (Floor) -> 房间 (Room)` 四级空间拓扑与财务折旧台账（原值、累计折旧、账面净值、权属证号、核定工位）；按部门编制人数、人均标准与公共辅房补贴自动计算核定定额面积，实时给出 `compliant (≤90%)`、`warning (90%~100%)`、`over_quota (100%~115%)`、`critical (>115%)` 四级预警。
- **五类全生命周期状态机、RBAC 与乐观锁审计 (`workflows.py`)**  
  完整覆盖 **权属登记变更 (`ownership_registration`)**、**空间配置核定 (`space_configuration`)**、**部门调配使用 (`usage_allocation`)**、**设施维修工单 (`maintenance_order`)**、**资产处置利用 (`asset_disposal`)** 五大核心生命周期：
  - 严格状态转换：`draft -> submitted -> approved / rejected -> executed`；`execute` 阶段在同一 SQLite 事务内原子更新目标房间台账并递增房间版本号。
  - 四级 RBAC 权限控制：`admin`、`manager`、`requester`、`auditor`（只读审计）。
  - 整数 `version` 乐观锁：并发审批或过期版本号提交立即返回 `HTTP 409 Conflict`，杜绝脏写覆盖。
  - 不可篡改审计轨迹（`audit_logs`）：全量记录状态迁移前后快照、操作人、角色与台账字段 Diff。
- **双模开箱即用体验（Live FastAPI + Offline Sandbox Fallback）**  
  前端工作台启动时自动探测后端健康状态：连接 FastAPI 时读写 SQLite 实时引擎；无后端静态部署时自动切换内置 **星云科创园 (Nebula Tech Park)** 35 间合成空间数据与浏览器端 DXF 解析沙盒，零配置即可完整交互演示。

---

## 系统架构 / System Architecture

```mermaid
flowchart TB
    subgraph Client["Frontend · Vue 3 + TypeScript + Vite"]
        Twin["CAD/SVG 楼层数字孪生画布\n(4维分色 / 悬停提示 / 在线DXF预览)"]
        Drawer["房间空间台账抽屉\n(面积净值 / 关联工单 / 快捷流转)"]
        WFCenter["五类全生命周期审批中心\n(RBAC视角切换 / 审计时间轴回放)"]
        QuotaUI["部门定额核算预警大盘\n(双条形对比图 / UTF-8 CSV导出)"]
    end

    subgraph Server["Backend · Python 3.11+ & FastAPI"]
        API["RESTful API Router & RBAC Guard\n(X-Actor / X-Role)"]
        DXF["Pure-Python DXF Spatial Parser\n(LWPOLYLINE + Shoelace + Ray-Casting)"]
        Quota["Department Quota Engine\n(编制×人均标准+辅房补贴)"]
        WF["Lifecycle State Machine\n(Optimistic Lock version CAS + Audit Log)"]
    end

    subgraph Storage["Persistence & CAD Fixtures"]
        DB[("SQLite 3\n(campuses / buildings / floors / rooms\ndepartments / workflow_orders / audit_logs)")]
        Samples["Synthetic ASCII .dxf Floorplans\n(nebula_a_1f..3f / nebula_b_1f..2f)"]
    end

    Twin & Drawer & WFCenter & QuotaUI <-->|"JSON / Multipart DXF / CSV"| API
    API --> DXF & Quota & WF
    DXF & Quota & WF <--> DB
    Samples -.->|"Seed & Live Import"| DXF
```

---

## 核心算法与状态机设计 / Core Algorithms & State Machine

### 1. CAD/DXF 房间多边形解析与标签空间匹配

1. **图元提取**：流式扫描 ASCII DXF 组码对 `(code, value)`，提取 `ENTITIES` 段中闭合的 `LWPOLYLINE`（组码 `70` 位标志 `& 1` 或首尾顶点重合）及 `POLYLINE -> VERTEX -> SEQEND` 顶点序列，自动剥离 `MTEXT` 富文本控制符（如 `{\fArial;A201}\P核心研发部`）。
2. **鞋带公式（Shoelace Formula）精确面积计算**：
   $$A = \frac{1}{2} \left| \sum_{i=0}^{n-1} (x_i y_{i+1} - x_{i+1} y_i) \right|$$
   对顶点顺时针/逆时针缠绕方向保持严格不变性，并自动过滤柱网等面积 `< 0.25 ㎡` 的噪声闭合图元。
3. **内外嵌套多边形标签匹配**：使用奇偶射线法（Even-Odd Ray Casting，含边界线段投影容差）判定文本插入点 `(tx, ty)` 落入的闭合多边形；当存在大厅内嵌静音舱等嵌套拓扑时，优先绑定**最小包含面积**多边形，保证内外空间标签精确归属。
4. **SVG 视口归一化**：将 CAD 笛卡尔坐标按外包络框等比缩放并翻转 Y 轴，直接输出 `<path d="M ... L ... Z" />` 与质心锚点。

### 2. 五态审批工作流状态机

```mermaid
stateDiagram-v2
    [*] --> draft : create (auto_submit=false)
    [*] --> submitted : create (auto_submit=true)
    draft --> submitted : submit [requester / manager / admin]
    submitted --> approved : approve [manager / admin]
    submitted --> rejected : reject [manager / admin]
    approved --> executed : execute [manager / admin]\n(原子更新房间状态/权属/部门并递增 room.version)
    rejected --> [*]
    executed --> [*]
```

---

## 目录结构 / Repository Layout

```text
spatial-asset-hub/
├── .github/workflows/ci.yml      # GitHub Actions 自动化测试与构建流水线
├── backend/
│   ├── app/
│   │   ├── main.py               # FastAPI 路由、RBAC 校验、DXF 上传与 CSV 流式导出
│   │   ├── dxf_parser.py         # 纯 Python ASCII DXF 几何解析与 SVG 归一化引擎
│   │   ├── quota_engine.py       # 部门办公面积定额核算与四级预警分类器
│   │   ├── workflows.py          # 五类生命周期状态机、乐观锁 CAS 与不可篡改审计日志
│   │   ├── database.py           # SQLite 外键关系模型与事务会话管理
│   │   ├── schemas.py            # Pydantic v2 强类型请求/响应契约
│   │   └── seed.py               # 星云科创园 (Nebula Tech Park) 合成演示数据与 DXF 生成器
│   ├── sample_data/              # 5 份标准 ASCII .dxf 示例楼层平面图 (A栋 1F-3F, B栋 1F-2F)
│   ├── tests/                    # 45 项 pytest 单元与端到端 API 集成测试
│   ├── pyproject.toml
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── components/           # FloorplanTwin / RoomDrawer / WorkflowCenter / QuotaDashboard
│   │   ├── utils/                # 四维图层配色映射器与浏览器端 DXF 离线解析兜底引擎
│   │   ├── data/demoFallback.ts  # 离线沙盒演示数据集
│   │   ├── services/api.ts       # Typed REST API 客户端
│   │   └── App.vue               # 主工作台容器
│   ├── tests/spatial.spec.ts     # 13 项 Vitest 组件与几何算法单测
│   ├── package.json
│   └── vite.config.ts
├── LICENSE                       # MIT License
└── README.md
```

---

## 快速启动 / Quick Start

### 1. 启动后端 API 服务 (`http://127.0.0.1:8000`)

```bash
cd backend
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

- 交互式 OpenAPI 文档：`http://127.0.0.1:8000/docs`
- 首次启动会自动在 `backend/sample_data/` 生成 5 份合成 `.dxf` 平面图纸，并自动解析入库构建 **星云科创园 Nebula Tech Park**（A栋研发中心 1F-3F、B栋实验楼 1F-2F，共 35 间空间与 6 个部门台账）。

### 2. 启动前端数字孪生工作台 (`http://127.0.0.1:5173`)

```bash
cd frontend
npm install
npm run dev
```

---

## 测试矩阵 / Verification & Test Matrix

| 模块层级 | 测试命令 | 用例数 | 核心覆盖范围 |
| :--- | :--- | :---: | :--- |
| **DXF 空间几何引擎** | `cd backend && pytest tests/test_dxf_parser.py` | **19** | 鞋带公式凹凸多边形面积、奇偶射线包含判定、MTEXT 控制符清洗、嵌套多边形内层优先绑定、毫米制缩放、开敞线/噪点过滤、异常格式容错 |
| **定额核算引擎** | `cd backend && pytest tests/test_quota_engine.py` | **10** | 90% / 100% / 115% 四级预警精确边界值、对外出租与报废房间剔除核算、零定额边界防护 |
| **工作流、乐观锁与 API** | `cd backend && pytest tests/test_workflows_and_api.py` | **16** | 五类工作流全链路流转与房间台账联动更新、非法跨态拦截、并发过期版本号 `409 Conflict`、`auditor/requester` 越权 `403` 拦截、DXF Multipart 上传导入、CSV 对账单导出 |
| **前端组件与构建验证** | `cd frontend && npm run test && npm run build` | **13** | 四维图层色彩解析、SVG 房间点击与模式切换事件、详情抽屉快捷发起工单、定额大盘渲染、`vue-tsc --noEmit` 严格类型检查与 Vite 生产打包 |

---

## 数据安全声明 / Synthetic Data Statement

本仓库所有空间图纸（`backend/sample_data/*.dxf`）、园区楼宇名称（`星云科创园 Nebula Tech Park`）、部门编制、不动产权证编号及业务工单均为 **100% 程序合成的虚构演示数据**，专用于架构设计与空间算法研究演示。

## License

Released under the [MIT License](LICENSE).
