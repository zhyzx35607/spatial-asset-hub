import type {
  AuditLog,
  Building,
  DashboardOverview,
  Department,
  Floor,
  OwnershipType,
  QuotaSummary,
  Room,
  RoomStatus,
  WorkflowOrder,
} from '../types/spatial'

export const DEMO_SAMPLE_DXF = [
  '0', 'SECTION', '2', 'ENTITIES',
  '0', 'LWPOLYLINE', '8', 'LAB', '70', '1',
  '10', '0', '20', '12', '10', '18', '20', '12', '10', '18', '20', '22', '10', '0', '20', '22',
  '0', 'TEXT', '8', 'LABEL', '10', '9', '20', '17', '1', 'N401 具身视觉标定舱',
  '0', 'LWPOLYLINE', '8', 'OFFICE', '70', '1',
  '10', '18', '20', '12', '10', '36', '20', '12', '10', '36', '20', '22', '10', '18', '20', '22',
  '0', 'TEXT', '8', 'LABEL', '10', '27', '20', '17', '1', 'N402 大模型推理算力室',
  '0', 'LWPOLYLINE', '8', 'MEETING', '70', '1',
  '10', '36', '20', '12', '10', '48', '20', '12', '10', '48', '20', '22', '10', '36', '20', '22',
  '0', 'TEXT', '8', 'LABEL', '10', '42', '20', '17', '1', 'N403 架构评审室',
  '0', 'LWPOLYLINE', '8', 'CORRIDOR', '70', '1',
  '10', '0', '20', '8', '10', '48', '20', '8', '10', '48', '20', '12', '10', '0', '20', '12',
  '0', 'TEXT', '8', 'LABEL', '10', '24', '20', '10', '1', 'N400 四层贯通连廊',
  '0', 'LWPOLYLINE', '8', 'OFFICE', '70', '1',
  '10', '0', '20', '0', '10', '24', '20', '0', '10', '24', '20', '8', '10', '0', '20', '8',
  '0', 'TEXT', '8', 'LABEL', '10', '12', '20', '4', '1', 'N405 开源生态协作区',
  '0', 'LWPOLYLINE', '8', 'OFFICE', '70', '1',
  '10', '24', '20', '0', '10', '48', '20', '0', '10', '48', '20', '8', '10', '24', '20', '8',
  '0', 'TEXT', '8', 'LABEL', '10', '36', '20', '4', '1', 'N406 弹性预留创新工坊',
  '0', 'ENDSEC', '0', 'EOF',
].join('\n')

export const DEMO_BUILDINGS: Building[] = [
  {
    id: 1,
    campus_id: 1,
    code: 'BLD-A',
    name: 'A栋研发中心',
    structure_type: '钢框架-玻璃幕墙结构',
    total_floors: 3,
    built_year: 2022,
    gross_area_sqm: 3456,
  },
  {
    id: 2,
    campus_id: 1,
    code: 'BLD-B',
    name: 'B栋实验楼',
    structure_type: '装配式钢筋混凝土结构',
    total_floors: 2,
    built_year: 2023,
    gross_area_sqm: 2304,
  },
]

export const DEMO_FLOORS: Floor[] = [
  {
    id: 1,
    building_id: 1,
    building_code: 'BLD-A',
    building_name: 'A栋研发中心',
    floor_number: 1,
    floor_label: '1F 创新展示与公共服务层',
    elevation_m: 0,
    dxf_source_name: 'nebula_a_1f.dxf',
    svg_view_box: '0 0 1000 540',
    room_count: 7,
    total_usable_area_sqm: 944.64,
  },
  {
    id: 2,
    building_id: 1,
    building_code: 'BLD-A',
    building_name: 'A栋研发中心',
    floor_number: 2,
    floor_label: '2F 核心研发与平台工程层',
    elevation_m: 4.5,
    dxf_source_name: 'nebula_a_2f.dxf',
    svg_view_box: '0 0 1000 540',
    room_count: 7,
    total_usable_area_sqm: 944.64,
  },
  {
    id: 3,
    building_id: 1,
    building_code: 'BLD-A',
    building_name: 'A栋研发中心',
    floor_number: 3,
    floor_label: '3F AI大模型与产品设计层',
    elevation_m: 9.0,
    dxf_source_name: 'nebula_a_3f.dxf',
    svg_view_box: '0 0 1000 540',
    room_count: 7,
    total_usable_area_sqm: 944.64,
  },
  {
    id: 4,
    building_id: 2,
    building_code: 'BLD-B',
    building_name: 'B栋实验楼',
    floor_number: 1,
    floor_label: '1F 硬件中试与精密测试层',
    elevation_m: 0,
    dxf_source_name: 'nebula_b_1f.dxf',
    svg_view_box: '0 0 1000 540',
    room_count: 7,
    total_usable_area_sqm: 944.64,
  },
  {
    id: 5,
    building_id: 2,
    building_code: 'BLD-B',
    building_name: 'B栋实验楼',
    floor_number: 2,
    floor_label: '2F 芯片验证与生态合作层',
    elevation_m: 4.8,
    dxf_source_name: 'nebula_b_2f.dxf',
    svg_view_box: '0 0 1000 540',
    room_count: 7,
    total_usable_area_sqm: 944.64,
  },
]

export const DEMO_DEPARTMENTS: Department[] = [
  { id: 1, code: 'DEPT-RD', name: '核心研发部', category: '研发序列', authorized_headcount: 40, per_capita_quota_sqm: 9.0, shared_allowance_sqm: 50, cost_center: 'CC-1010' },
  { id: 2, code: 'DEPT-PE', name: '平台工程部', category: '基础架构', authorized_headcount: 52, per_capita_quota_sqm: 9.0, shared_allowance_sqm: 80, cost_center: 'CC-1020' },
  { id: 3, code: 'DEPT-AI', name: 'AI实验室', category: '前沿研究', authorized_headcount: 45, per_capita_quota_sqm: 11.0, shared_allowance_sqm: 125, cost_center: 'CC-1030' },
  { id: 4, code: 'DEPT-UX', name: '体验与产品设计部', category: '产品设计', authorized_headcount: 26, per_capita_quota_sqm: 8.5, shared_allowance_sqm: 40, cost_center: 'CC-1040' },
  { id: 5, code: 'DEPT-HW', name: '智能硬件中试部', category: '工程实验', authorized_headcount: 28, per_capita_quota_sqm: 12.0, shared_allowance_sqm: 110, cost_center: 'CC-1050' },
  { id: 6, code: 'DEPT-OPS', name: '园区综合运营部', category: '公共服务', authorized_headcount: 38, per_capita_quota_sqm: 10.0, shared_allowance_sqm: 260, cost_center: 'CC-1090' },
]

function makeRectRoom(
  id: number,
  floorId: number,
  buildingId: number,
  code: string,
  name: string,
  roomType: string,
  x0: number,
  y0: number,
  x1: number,
  y1: number,
  status: RoomStatus,
  deptId: number | null,
  deptName: string | null,
  ownership: OwnershipType,
  ws: number,
  origVal: number,
): Room {
  const gross = Number(((x1 - x0) * (y1 - y0)).toFixed(2))
  const usable = Number((gross * 0.82).toFixed(2))
  const scale = 920 / 48
  const sx0 = Number((40 + x0 * scale).toFixed(2))
  const sx1 = Number((40 + x1 * scale).toFixed(2))
  const sy0 = Number((40 + (24 - y1) * scale).toFixed(2))
  const sy1 = Number((40 + (24 - y0) * scale).toFixed(2))
  const dep = Number((origVal * 0.16).toFixed(2))

  return {
    id,
    floor_id: floorId,
    building_id: buildingId,
    campus_id: 1,
    room_code: code,
    room_name: name,
    room_type: roomType,
    layer_name: roomType.toUpperCase(),
    gross_area_sqm: gross,
    usable_area_sqm: usable,
    ownership_type: ownership,
    certificate_no: `CERT-NEB-${code}`,
    status,
    department_id: deptId,
    department_name: deptName,
    workstation_capacity: ws,
    asset_original_value: origVal,
    accumulated_depreciation: dep,
    net_book_value: Number((origVal - dep).toFixed(2)),
    polygon_json: [
      { x: x0, y: y0 },
      { x: x1, y: y0 },
      { x: x1, y: y1 },
      { x: x0, y: y1 },
    ],
    svg_path: `M ${sx0} ${sy1} L ${sx1} ${sy1} L ${sx1} ${sy0} L ${sx0} ${sy0} Z`,
    centroid_x: Number(((sx0 + sx1) / 2).toFixed(2)),
    centroid_y: Number(((sy0 + sy1) / 2).toFixed(2)),
    version: 1,
  }
}

export const DEMO_ROOMS: Room[] = [
  // Floor 1 (A-1F)
  makeRectRoom(1, 1, 1, 'A101', '星云数字展厅', 'exhibition', 0, 14, 18, 24, 'occupied', 6, '园区综合运营部', 'self_owned', 8, 980000),
  makeRectRoom(2, 1, 1, 'A102', '园区综合服务中心', 'service', 18, 14, 32, 24, 'occupied', 6, '园区综合运营部', 'self_owned', 16, 720000),
  makeRectRoom(3, 1, 1, 'A103', '路演报告厅', 'auditorium', 32, 14, 48, 24, 'occupied', 6, '园区综合运营部', 'self_owned', 60, 1150000),
  makeRectRoom(4, 1, 1, 'A100', '一层主走廊', 'corridor', 0, 10, 48, 14, 'occupied', null, null, 'self_owned', 0, 320000),
  makeRectRoom(5, 1, 1, 'A105', '边缘计算联调室', 'lab', 0, 0, 16, 10, 'occupied', 2, '平台工程部', 'self_owned', 18, 940000),
  makeRectRoom(6, 1, 1, 'A106', '创客咖啡与轻食吧', 'commercial', 16, 0, 30, 10, 'leased_out', null, null, 'self_owned', 12, 680000),
  makeRectRoom(7, 1, 1, 'A107', '智能配电与环控机房', 'utility', 30, 0, 48, 10, 'occupied', 6, '园区综合运营部', 'self_owned', 2, 860000),
  // Floor 2 (A-2F)
  makeRectRoom(8, 2, 1, 'A201', '核心研发一部工位区', 'office', 0, 14, 22, 24, 'occupied', 1, '核心研发部', 'self_owned', 36, 1350000),
  makeRectRoom(9, 2, 1, 'A202', '核心研发二部工位区', 'office', 22, 14, 38, 24, 'occupied', 1, '核心研发部', 'self_owned', 28, 1020000),
  makeRectRoom(10, 2, 1, 'A203', '敏捷评审会议室', 'meeting', 38, 14, 48, 24, 'occupied', 1, '核心研发部', 'self_owned', 14, 520000),
  makeRectRoom(11, 2, 1, 'A200', '二层协作连廊', 'corridor', 0, 10, 48, 14, 'occupied', null, null, 'self_owned', 0, 310000),
  makeRectRoom(12, 2, 1, 'A205', '平台工程SRE作战室', 'office', 0, 0, 20, 10, 'occupied', 2, '平台工程部', 'self_owned', 26, 1100000),
  makeRectRoom(13, 2, 1, 'A206', '云原生架构组办公区', 'office', 20, 0, 36, 10, 'occupied', 2, '平台工程部', 'self_owned', 22, 920000),
  makeRectRoom(14, 2, 1, 'A207', '静音电话亭与茶水间', 'pantry', 36, 0, 48, 10, 'occupied', 6, '园区综合运营部', 'self_owned', 6, 410000),
  // Floor 3 (A-3F)
  makeRectRoom(15, 3, 1, 'A301', '多模态AI训练实验室', 'lab', 0, 14, 24, 24, 'occupied', 3, 'AI实验室', 'self_owned', 28, 1850000),
  makeRectRoom(16, 3, 1, 'A302', '具身智能算法评测室', 'lab', 24, 14, 40, 24, 'occupied', 3, 'AI实验室', 'self_owned', 20, 1420000),
  makeRectRoom(17, 3, 1, 'A303', '学术研讨室', 'meeting', 40, 14, 48, 24, 'occupied', 3, 'AI实验室', 'self_owned', 12, 460000),
  makeRectRoom(18, 3, 1, 'A300', '三层空中走廊', 'corridor', 0, 10, 48, 14, 'occupied', null, null, 'self_owned', 0, 310000),
  makeRectRoom(19, 3, 1, 'A305', '智能体验设计工坊', 'office', 0, 0, 18, 10, 'occupied', 4, '体验与产品设计部', 'self_owned', 24, 880000),
  makeRectRoom(20, 3, 1, 'A306', '预留弹性扩编空间', 'office', 18, 0, 34, 10, 'vacant', null, null, 'self_owned', 24, 860000),
  makeRectRoom(21, 3, 1, 'A307', '战略孵化项目室', 'office', 34, 0, 48, 10, 'reserved', 3, 'AI实验室', 'shared_equity', 16, 815000),
  // Floor 4 (B-1F)
  makeRectRoom(22, 4, 2, 'B101', '光学传感标定暗室', 'lab', 0, 13, 20, 24, 'occupied', 5, '智能硬件中试部', 'leased_in', 12, 1560000),
  makeRectRoom(23, 4, 2, 'B102', '高低温可靠性实验室', 'lab', 20, 13, 36, 24, 'occupied', 5, '智能硬件中试部', 'leased_in', 10, 1340000),
  makeRectRoom(24, 4, 2, 'B103', '精密仪器暂存库', 'storage', 36, 13, 48, 24, 'occupied', 5, '智能硬件中试部', 'leased_in', 4, 540000),
  makeRectRoom(25, 4, 2, 'B100', '实验楼防静电通道', 'corridor', 0, 9, 48, 13, 'occupied', null, null, 'leased_in', 0, 290000),
  makeRectRoom(26, 4, 2, 'B105', '机器人动力学测试场', 'lab', 0, 0, 26, 9, 'occupied', 3, 'AI实验室', 'leased_in', 16, 1680000),
  makeRectRoom(27, 4, 2, 'B106', '空调新风检修间', 'utility', 26, 0, 38, 9, 'maintenance', 6, '园区综合运营部', 'leased_in', 2, 620000),
  makeRectRoom(28, 4, 2, 'B107', '待招租联合实验单元', 'lab', 38, 0, 48, 9, 'vacant', null, null, 'leased_in', 10, 580000),
  // Floor 5 (B-2F)
  makeRectRoom(29, 5, 2, 'B201', '异构算力验证实验室', 'lab', 0, 13, 22, 24, 'occupied', 3, 'AI实验室', 'leased_in', 20, 1740000),
  makeRectRoom(30, 5, 2, 'B202', '平台工程硬件支持组', 'office', 22, 13, 38, 24, 'occupied', 2, '平台工程部', 'leased_in', 20, 890000),
  makeRectRoom(31, 5, 2, 'B203', '生态伙伴洽谈室', 'meeting', 38, 13, 48, 24, 'occupied', 4, '体验与产品设计部', 'leased_in', 12, 480000),
  makeRectRoom(32, 5, 2, 'B200', '二层洁净走廊', 'corridor', 0, 9, 48, 13, 'occupied', null, null, 'leased_in', 0, 290000),
  makeRectRoom(33, 5, 2, 'B205', '外部联合创新租户舱', 'office', 0, 0, 20, 9, 'leased_out', null, null, 'shared_equity', 18, 820000),
  makeRectRoom(34, 5, 2, 'B206', '研发测试备用工位区', 'office', 20, 0, 36, 9, 'vacant', null, null, 'leased_in', 20, 760000),
  makeRectRoom(35, 5, 2, 'B207', '封存旧设备库房', 'storage', 36, 0, 48, 9, 'retired', null, null, 'leased_in', 0, 390000),
]

export function computeDemoQuotas(rooms: Room[], departments = DEMO_DEPARTMENTS): QuotaSummary {
  const activeStatuses = new Set(['occupied', 'reserved', 'maintenance'])
  const items = departments.map((dept) => {
    const standard = Number(
      (dept.authorized_headcount * dept.per_capita_quota_sqm + dept.shared_allowance_sqm).toFixed(2),
    )
    const assigned = rooms.filter(
      (r) => r.department_id === dept.id && activeStatuses.has(r.status),
    )
    const usable = Number(assigned.reduce((s, r) => s + r.usable_area_sqm, 0).toFixed(2))
    const gross = Number(assigned.reduce((s, r) => s + r.gross_area_sqm, 0).toFixed(2))
    const ws = assigned.reduce((s, r) => s + r.workstation_capacity, 0)
    const delta = Number((usable - standard).toFixed(2))
    const util = Number(((usable / standard) * 100).toFixed(2))
    const overRate = Number(Math.max(0, ((usable - standard) / standard) * 100).toFixed(2))
    let level: 'compliant' | 'warning' | 'over_quota' | 'critical' = 'compliant'
    if (usable > standard * 1.15) level = 'critical'
    else if (usable > standard) level = 'over_quota'
    else if (usable > standard * 0.9) level = 'warning'

    return {
      department_id: dept.id,
      department_code: dept.code,
      department_name: dept.name,
      category: dept.category,
      authorized_headcount: dept.authorized_headcount,
      per_capita_quota_sqm: dept.per_capita_quota_sqm,
      shared_allowance_sqm: dept.shared_allowance_sqm,
      standard_quota_sqm: standard,
      occupied_usable_area_sqm: usable,
      occupied_gross_area_sqm: gross,
      assigned_room_count: assigned.length,
      workstation_count: ws,
      delta_sqm: delta,
      utilization_pct: util,
      over_quota_rate_pct: overRate,
      alert_level: level,
    }
  }).sort((a, b) => b.over_quota_rate_pct - a.over_quota_rate_pct || b.utilization_pct - a.utilization_pct)

  return {
    total_standard_quota_sqm: Number(items.reduce((s, i) => s + i.standard_quota_sqm, 0).toFixed(2)),
    total_occupied_usable_sqm: Number(items.reduce((s, i) => s + i.occupied_usable_area_sqm, 0).toFixed(2)),
    over_quota_department_count: items.filter((i) => i.alert_level === 'over_quota' || i.alert_level === 'critical').length,
    warning_department_count: items.filter((i) => i.alert_level === 'warning').length,
    compliant_department_count: items.filter((i) => i.alert_level === 'compliant').length,
    items,
  }
}

export const DEMO_WORKFLOWS: WorkflowOrder[] = [
  {
    id: 1,
    workflow_no: 'WF-ALC-20260001',
    workflow_type: 'usage_allocation',
    title: 'A306 预留空间申请调配给核心研发部扩编组',
    room_id: 20,
    room_code: 'A306',
    room_name: '预留弹性扩编空间',
    target_department_id: 1,
    target_department_name: '核心研发部',
    status: 'submitted',
    applicant: 'lin.wei',
    approver: null,
    reason: 'Q4 云原生编译器研发专项新增 18 名工程师，申请启用 A306 弹性办公区。',
    payload: { allocation_mode: 'assign', workstation_capacity: 24 },
    version: 1,
    created_at: '2026-11-25T09:15:00Z',
    updated_at: '2026-11-25T09:15:00Z',
  },
  {
    id: 2,
    workflow_no: 'WF-MNT-20260002',
    workflow_type: 'maintenance_order',
    title: 'B106 空调新风检修间精密恒温机组维保',
    room_id: 27,
    room_code: 'B106',
    room_name: '空调新风检修间',
    target_department_id: 6,
    target_department_name: '园区综合运营部',
    status: 'approved',
    applicant: 'zhou.ming',
    approver: 'director.su',
    reason: '新风压差传感器告警，需更换滤网模组与变频驱动板。',
    payload: { maintenance_stage: 'in_maintenance', estimated_cost: 18500 },
    version: 2,
    created_at: '2026-11-24T14:20:00Z',
    updated_at: '2026-11-25T10:05:00Z',
  },
  {
    id: 3,
    workflow_no: 'WF-OWN-20260003',
    workflow_type: 'ownership_registration',
    title: 'A307 战略孵化项目室共有产权不动产证号更新',
    room_id: 21,
    room_code: 'A307',
    room_name: '战略孵化项目室',
    target_department_id: null,
    target_department_name: null,
    status: 'executed',
    applicant: 'tang.yue',
    approver: 'admin.root',
    reason: '星云科创基金联合孵化协议完成备案，补充共有产权登记编号。',
    payload: { ownership_type: 'shared_equity', certificate_no: 'CERT-NEB-SHARED-2026-009' },
    version: 3,
    created_at: '2026-11-22T08:30:00Z',
    updated_at: '2026-11-23T16:40:00Z',
  },
  {
    id: 4,
    workflow_no: 'WF-CFG-20260004',
    workflow_type: 'space_configuration',
    title: 'B107 待招租单元改造为具身传感器联调室配置核定',
    room_id: 28,
    room_code: 'B107',
    room_name: '待招租联合实验单元',
    target_department_id: 5,
    target_department_name: '智能硬件中试部',
    status: 'draft',
    applicant: 'he.qian',
    approver: null,
    reason: '拟增加防静电地坪与 12 个测试工位配置标准。',
    payload: { room_type: 'lab', workstation_capacity: 12, reserve_space: true },
    version: 1,
    created_at: '2026-11-26T11:00:00Z',
    updated_at: '2026-11-26T11:00:00Z',
  },
  {
    id: 5,
    workflow_no: 'WF-DSP-20260005',
    workflow_type: 'asset_disposal',
    title: 'B206 研发测试备用工位区对外短租孵化处置申请',
    room_id: 34,
    room_code: 'B206',
    room_name: '研发测试备用工位区',
    target_department_id: null,
    target_department_name: null,
    status: 'submitted',
    applicant: 'wu.hao',
    approver: null,
    reason: '阶段性闲置空间拟面向园区生态初创团队开放 6 个月短租。',
    payload: { disposal_mode: 'lease_out', monthly_rent_estimate: 26800 },
    version: 1,
    created_at: '2026-11-26T15:10:00Z',
    updated_at: '2026-11-26T15:10:00Z',
  },
]

export const DEMO_AUDITS: AuditLog[] = [
  {
    id: 1,
    entity_type: 'workflow_order',
    entity_id: 3,
    workflow_no: 'WF-OWN-20260003',
    action: 'create_and_submit',
    from_status: null,
    to_status: 'submitted',
    actor: 'tang.yue',
    actor_role: 'manager',
    version_snapshot: 1,
    comment: '提交共有产权证号备案',
    diff_json: {},
    created_at: '2026-11-22T08:30:00Z',
  },
  {
    id: 2,
    entity_type: 'workflow_order',
    entity_id: 3,
    workflow_no: 'WF-OWN-20260003',
    action: 'approve',
    from_status: 'submitted',
    to_status: 'approved',
    actor: 'admin.root',
    actor_role: 'admin',
    version_snapshot: 2,
    comment: '产权登记材料核验无误，准予入账。',
    diff_json: {},
    created_at: '2026-11-23T11:10:00Z',
  },
  {
    id: 3,
    entity_type: 'workflow_order',
    entity_id: 3,
    workflow_no: 'WF-OWN-20260003',
    action: 'execute',
    from_status: 'approved',
    to_status: 'executed',
    actor: 'admin.root',
    actor_role: 'admin',
    version_snapshot: 3,
    comment: '已同步更新空间资产台账权属与原值。',
    diff_json: { after: { ownership_type: 'shared_equity' } },
    created_at: '2026-11-23T16:40:00Z',
  },
]

export function computeDemoOverview(rooms: Room[], workflows: WorkflowOrder[]): DashboardOverview {
  const quotas = computeDemoQuotas(rooms)
  const totalGross = Number(rooms.reduce((s, r) => s + r.gross_area_sqm, 0).toFixed(2))
  const totalUsable = Number(rooms.reduce((s, r) => s + r.usable_area_sqm, 0).toFixed(2))
  const activeSet = new Set(['occupied', 'reserved', 'leased_out'])
  const occupiedUsable = Number(
    rooms.filter((r) => activeSet.has(r.status)).reduce((s, r) => s + r.usable_area_sqm, 0).toFixed(2),
  )
  const vacantUsable = Number(
    rooms.filter((r) => r.status === 'vacant').reduce((s, r) => s + r.usable_area_sqm, 0).toFixed(2),
  )
  const breakdown: Record<string, number> = {}
  for (const r of rooms) {
    breakdown[r.status] = (breakdown[r.status] ?? 0) + 1
  }

  return {
    campus_count: 1,
    building_count: DEMO_BUILDINGS.length,
    floor_count: DEMO_FLOORS.length,
    room_count: rooms.length,
    total_gross_area_sqm: totalGross,
    total_usable_area_sqm: totalUsable,
    occupied_usable_area_sqm: occupiedUsable,
    vacant_usable_area_sqm: vacantUsable,
    overall_occupancy_rate_pct: Number(((occupiedUsable / totalUsable) * 100).toFixed(2)),
    total_workstations: rooms.reduce((s, r) => s + r.workstation_capacity, 0),
    total_original_value: Number(rooms.reduce((s, r) => s + r.asset_original_value, 0).toFixed(2)),
    total_net_book_value: Number(rooms.reduce((s, r) => s + r.net_book_value, 0).toFixed(2)),
    pending_approval_count: workflows.filter((w) => w.status === 'submitted' || w.status === 'approved').length,
    over_quota_dept_count: quotas.over_quota_department_count,
    status_breakdown: breakdown,
    floor_utilization: DEMO_FLOORS.map((f) => {
      const fRooms = rooms.filter((r) => r.floor_id === f.id)
      const u = Number(fRooms.reduce((s, r) => s + r.usable_area_sqm, 0).toFixed(2))
      const a = Number(
        fRooms.filter((r) => activeSet.has(r.status)).reduce((s, r) => s + r.usable_area_sqm, 0).toFixed(2),
      )
      return {
        floor_id: f.id,
        building_name: f.building_name,
        floor_label: f.floor_label,
        room_count: fRooms.length,
        usable_sqm: u,
        active_sqm: a,
        utilization_pct: u > 0 ? Number(((a / u) * 100).toFixed(2)) : 0,
      }
    }),
  }
}
