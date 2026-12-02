import { computed, onMounted, ref, watch, type Ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  moduleMeta,
  runAction as applyAction,
  fetchCrossSummary,
  fetchCrossChain,
  fetchVisaTrace,
  fetchOldVisaTrace,
} from '@/api/backend-service'
import type { ActionResult, EntryRow } from '@/data/types'

export function useWorkbench(moduleKey: Ref<string>) {
  const meta = moduleMeta(moduleKey.value)
  const rows = ref<EntryRow[]>([])
  const total = ref(0)
  const errorMessage = ref('')
  const lastMessage = ref('')
  const filters = ref<Record<string, string>>({})
  const filterFields = meta.fields.slice(0, 3)
  const showCreate = ref(false)
  const creating = ref(false)
  const createValues = ref<Record<string, string>>({})

  // 详情面板：动作参数表单、回执与关联追溯（移交给定 / 签证 / 物探处理）。
  const actionForms = ref<Record<string, Record<string, string>>>({})
  const lastResult = ref<ActionResult | null>(null)
  const visaTrace = ref<any>(null)
  const handoverTrace = ref<any>(null)
  const oldVisaNo = ref('')
  const oldVisaTrace = ref<any>(null)

  const createExtras = computed(() => meta.createExtras ?? [])
  const detailActions = computed(() => meta.detailActions ?? {})

  const showCrossFeatures = computed(() =>
    ['borehole_record', 'stratum_layer', 'soil_sample', 'lab_test',
     'in_situ_test', 'bearing_capacity', 'survey_report', 'project_register',
     'profile_section', 'parameter_stat', 'quality_check', 'data_archive']
     .includes(meta.key),
  )

  const crossSummary = ref<any>(null)
  const selectedRow = ref<EntryRow | null>(null)
  const rowCrossChain = ref<any>(null)

  const stats = computed(() => [
    { label: meta.metrics[0], value: total.value },
    { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
    {
      label: meta.metrics[2],
      value: rows.value.filter(
        (row) => row.status === (meta.statuses.includes('已确认')
          ? '已确认' : meta.statuses[meta.statuses.length - 1])
      ).length,
    },
  ])

  const statusSummary = computed(() =>
    meta.statuses.map((status) => ({
      status,
      count: rows.value.filter((row) => String(row.status) === status).length,
    })),
  )

  const boreholeProgress = computed(() => {
    if (meta.key !== 'borehole_record') return []
    return rows.value.map((row) => {
      const statusIdx = meta.statuses.indexOf(String(row.status))
      const pct = Math.max(statusIdx * 33, 10)
      const colors = ['#9ca3af', '#3b82f6', '#22c55e', '#8b5cf6']
      return {
        id: String(row['钻孔编号'] || ''),
        status: String(row.status || ''),
        depth: String(row['钻孔深度'] || ''),
        pct: Math.min(pct, 100),
        color: colors[statusIdx] || '#9ca3af',
      }
    })
  })

  const stratumVisualData = computed(() => {
    if (meta.key !== 'stratum_layer') return []
    const soilColors: Record<string, string> = {
      '填土': '#d4a574', '粉质粘土': '#c9a96e', '粘土': '#b8860b',
      '砂土': '#f4a460', '卵石': '#808080', '基岩': '#2f4f4f',
      '粉土': '#deb887', '淤泥': '#2e4057', '圆砾': '#a0a0a0',
    }
    return rows.value.map((row) => {
      const depth = parseFloat(String(row['层底深度'] || '0').replace('m', '')) || 10
      const soil = String(row['岩土名称'] || '')
      const color = soilColors[soil] || '#c9a96e'
      return { name: soil, depth: String(row['层底深度'] || ''), height: Math.max(depth * 6, 40), color }
    })
  })

  const testLinkageData = computed(() => {
    if (meta.key !== 'lab_test') return []
    return rows.value.map((row) => ({
      id: String(row['试验编号'] || ''),
      sampleId: String(row['样品编号'] || ''),
      project: String(row['试验项目'] || ''),
      result: String(row['试验结果'] || ''),
      status: String(row.status || ''),
      statusClass:
        String(row.status) === '已报告'
          ? 'done'
          : String(row.status) === '试验中'
            ? 'in-progress'
            : 'pending',
    }))
  })

  function statusBadge(status: string): string {
    const map: Record<string, string> = {
      '待立项': 'badge-pending', '已立项': 'badge-active', '勘察中': 'badge-progress', '已结题': 'badge-done',
      '待开孔': 'badge-pending', '钻进中': 'badge-progress', '已终孔': 'badge-active', '已封孔': 'badge-done',
      '已报告': 'badge-done', '已通过': 'badge-done', '已发布': 'badge-done',
      '已归档': 'badge-done', '已备份': 'badge-done',
    }
    return map[status] || ''
  }

  function resetFilters() {
    filters.value = {}
    void reload()
  }

  async function exportRows() {
    errorMessage.value = ''
    try {
      await downloadEntries(meta.key, filters.value)
    } catch (error) {
      errorMessage.value = error instanceof Error ? error.message : '导出失败'
    }
  }

  function openCreate() {
    createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
    errorMessage.value = ''
    showCreate.value = true
  }

  async function submitCreate() {
    creating.value = true
    errorMessage.value = ''
    try {
      const result = await createEntry(meta.key, createValues.value)
      if (!result.ok) throw new Error(result.message)
      showCreate.value = false
      lastMessage.value = result.message
      lastResult.value = result
      await reload()
    } catch (error) {
      errorMessage.value = error instanceof Error ? error.message : '登记失败'
    } finally {
      creating.value = false
    }
  }

  function formFor(action: string): Record<string, string> {
    if (!actionForms.value[action]) actionForms.value[action] = {}
    return actionForms.value[action]
  }

  async function runAction(action: string, row: EntryRow) {
    errorMessage.value = ''
    lastMessage.value = ''
    try {
      const values = actionForms.value[action] ?? {}
      const result = await applyAction(meta.key, Number(row.id), action, values)
      // 失败也保留回执：处理被拒时要先把原签证号和剩余工作展示给现场人员。
      lastResult.value = result
      if (!result.ok) throw new Error(result.message)
      lastMessage.value = result.message
      await reload()
      selectedRow.value = rows.value.find((item) => Number(item.id) === Number(row.id)) ?? row
      await refreshTrace()
    } catch (error) {
      errorMessage.value = error instanceof Error ? error.message : '操作失败'
      await refreshTrace()
    }
  }

  async function refreshTrace() {
    visaTrace.value = null
    handoverTrace.value = null
    if (!selectedRow.value) return
    const id = Number(selectedRow.value.id)
    try {
      if (meta.detailMode === 'visa' || meta.key === 'equipment_calib') {
        visaTrace.value = await fetchVisaTrace(id)
      } else if (meta.detailMode === 'handover') {
        // 移交单详情走通用链路摘要 + 动作回执即可，不额外请求签证详情。
        handoverTrace.value = lastResult.value?.detail ?? null
      }
    } catch {
      // 追溯属于附加信息，读不到不影响主流程。
    }
  }

  async function lookupOldVisa() {
    errorMessage.value = ''
    oldVisaTrace.value = null
    if (!oldVisaNo.value.trim()) return
    try {
      oldVisaTrace.value = await fetchOldVisaTrace(oldVisaNo.value.trim())
    } catch (error) {
      errorMessage.value = error instanceof Error ? error.message : '旧证回查失败'
    }
  }

  async function loadCrossSummary() {
    errorMessage.value = ''
    try {
      crossSummary.value = await fetchCrossSummary(meta.key)
    } catch (error) {
      errorMessage.value = error instanceof Error ? error.message : '链路摘要加载失败'
    }
  }

  async function rowClick(row: EntryRow) {
    selectedRow.value = row
    errorMessage.value = ''
    lastMessage.value = ''
    lastResult.value = null
    oldVisaTrace.value = null
    try {
      rowCrossChain.value = await fetchCrossChain(meta.key, Number(row.id))
    } catch {
      rowCrossChain.value = null
    }
    await refreshTrace()
  }

  let requestNumber = 0
  async function reload() {
    const current = ++requestNumber
    errorMessage.value = ''
    try {
      const payload = await listEntries(meta.key, filters.value)
      if (current !== requestNumber) return
      rows.value = payload.items
      total.value = payload.total
    } catch (error) {
      if (current === requestNumber)
        errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
    }
  }

  onMounted(() => {
    void reload()
    void loadCrossSummary()
  })
  watch(moduleKey, () => {
    void reload()
    void loadCrossSummary()
  })

  return {
    meta,
    rows,
    total,
    errorMessage,
    lastMessage,
    lastResult,
    filters,
    filterFields,
    showCreate,
    creating,
    createValues,
    createExtras,
    detailActions,
    actionForms,
    visaTrace,
    handoverTrace,
    oldVisaNo,
    oldVisaTrace,
    showCrossFeatures,
    crossSummary,
    selectedRow,
    rowCrossChain,
    stats,
    statusSummary,
    boreholeProgress,
    stratumVisualData,
    testLinkageData,
    statusBadge,
    resetFilters,
    exportRows,
    openCreate,
    submitCreate,
    formFor,
    runAction,
    loadCrossSummary,
    rowClick,
    lookupOldVisa,
    refreshTrace,
    reload,
  }
}