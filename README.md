# 岩土工程勘察数据管理系统

岩土工程师、钻探技师和试验员共同管理勘察钻孔数据，记录岩土样品试验结果，核验地层分层后按勘察规范编制报告。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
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
| 项目登记 | `project_register` | 勘察项目 | 项目编号、项目名称、工程地点 |
| 钻孔记录 | `borehole_record` | 钻孔档案 | 钻孔编号、所属项目、钻孔深度 |
| 地层划分 | `stratum_layer` | 地层记录 | 所属钻孔、层序编号、层底深度 |
| 土样采集 | `soil_sample` | 土样档案 | 样品编号、取样钻孔、取样深度 |
| 室内试验 | `lab_test` | 试验记录 | 试验编号、样品编号、试验项目 |
| 原位测试 | `in_situ_test` | 测试记录 | 测试编号、测试钻孔、测试类型 |
| 岩样鉴定 | `rock_sample` | 岩样档案 | 岩样编号、取样钻孔、岩石名称 |
| 水文观测 | `groundwater_obs` | 水文记录 | 钻孔编号、初见水位、稳定水位 |
| 钻探日志 | `drilling_log` | 钻探记录 | 钻孔编号、钻进回次、进尺深度 |
| 测绘布点 | `survey_point` | 测点档案 | 测点编号、所属项目、坐标X |
| 剖面图编绘 | `profile_section` | 剖面资料 | 剖面编号、所属项目、剖面起点 |
| 承载力分析 | `bearing_capacity` | 分析结果 | 分析对象、持力层深度、承载力特征值 |
| 物探测试 | `seismic_survey` | 物探数据 | 测线编号、测试方法、测线长度 |
| 参数统计 | `parameter_stat` | 统计成果 | 统计范围、参数名称、样本数量 |
| 勘察报告 | `survey_report` | 报告编制 | 报告编号、所属项目、报告章节 |
| 质量审查 | `quality_check` | 审查记录 | 审查对象、审查类型、审查标准 |
| 仪器标定 | `equipment_calib` | 标定记录 / 标定签证 | 仪器名称、仪器编号、标定日期、签证编号、测次 |
| 仪器移交 | `equipment_handover` | 移交单 | 移交单号、仪器编号、移交范围、转出/接收机构、签证编号 |
| 标定签发簿 | `calib_register` | 签发簿登记 | 签发簿、签证编号、经办人、适用设备、测次、登记类型 |
| 数据归档 | `data_archive` | 归档档案 | 归档对象、归档类型、数据量 |

## 仪器标定签证与移交（D6 测次）

标定记录里带 `测次 / 签证编号` 的才是签证，普通设备标定记录不参与物探核验。

- 签证状态：`待接管`（甲现场检定草稿占甲簿、未签字）→ `已签发`（乙接管复核或复测后生效）；
  乙要求独立复测时为 `待复测`；甲从先前页面重送的 `旧补件` 只登记，永远不生效。
- 移交单 `待交接` 时甲仍可发起当月签证；`确认生效` 后经办机构转为接收机构，甲不能再发起新签证，
  也不能用移交单发起新证。移交生效时若原签证仍 `待接管`，移交单上会记录这处时间冲突。
- 从移交单 `发起接续`：默认沿用已交付的见证读数，乙在原签证上签署接管复核；
  方式选「独立复测」则原签证 `待复测`，须乙完成复测后才生效。可同时提交 D6 原测线处理。
- 物探 `处理数据` 只接受：本测次、本仪器、`已签发 + 生效 + 未被取代` 的签证；
  否则返回原签证号和仍要做的剩余工作。已办结旧证可用
  `GET /api/equipment_handover/old-visa/{visa_no}` 回查实际经办人与适用设备。

样例场景：移交单 `HO-D6-01`、签证 `V-D6-01`、测线 `SEIS-D6`（首次启动即为待接管状态）。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
