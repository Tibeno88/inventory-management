<template>
  <div class="reports">
    <div class="page-header">
      <h2>{{ t('reports.title') }}</h2>
      <p>{{ t('reports.description') }}</p>
    </div>

    <div v-if="loading" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="error" class="error" role="alert">{{ error }}</div>
    <div v-else-if="monthlyData.length === 0" class="loading">{{ t('common.noData') }}</div>
    <div v-else>
      <!-- Quarterly Performance -->
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('reports.quarterly.title') }}</h3>
        </div>
        <div class="table-container">
          <table>
            <thead>
              <tr>
                <th scope="col">{{ t('reports.quarterly.quarter') }}</th>
                <th scope="col">{{ t('reports.quarterly.totalOrders') }}</th>
                <th scope="col">{{ t('reports.quarterly.totalRevenue') }}</th>
                <th scope="col">{{ t('reports.quarterly.avgOrderValue') }}</th>
                <th scope="col">{{ t('reports.quarterly.fulfillmentRate') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="q in quarterlyData" :key="q.quarter">
                <td><strong>{{ q.quarter }}</strong></td>
                <td>{{ q.total_orders }}</td>
                <td>{{ formatMoney(q.total_revenue) }}</td>
                <td>{{ formatMoney(q.avg_order_value, 2) }}</td>
                <td>
                  <span :class="['badge', getFulfillmentClass(q.fulfillment_rate)]">
                    {{ q.fulfillment_rate.toFixed(1) }}%
                  </span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <!-- Monthly Trends Chart -->
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('reports.trend.title') }}</h3>
        </div>
        <div class="chart-container">
          <div class="bar-chart" role="group" :aria-label="t('reports.trend.title')">
            <div v-for="month in monthlyData" :key="month.month" class="bar-wrapper">
              <div class="bar-container">
                <div
                  class="bar"
                  role="img"
                  :style="{ height: getBarHeight(month.revenue) + 'px' }"
                  :title="formatMoney(month.revenue)"
                  :aria-label="formatMonth(month.month) + ': ' + formatMoney(month.revenue)"
                ></div>
              </div>
              <div class="bar-label">{{ formatMonth(month.month) }}</div>
            </div>
          </div>
        </div>
      </div>

      <!-- Month-over-Month Comparison -->
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('reports.mom.title') }}</h3>
        </div>
        <div class="table-container">
          <table>
            <thead>
              <tr>
                <th scope="col">{{ t('reports.mom.month') }}</th>
                <th scope="col">{{ t('reports.mom.orders') }}</th>
                <th scope="col">{{ t('reports.mom.revenue') }}</th>
                <th scope="col">{{ t('reports.mom.change') }}</th>
                <th scope="col">{{ t('reports.mom.growthRate') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(month, index) in monthlyData" :key="month.month">
                <td><strong>{{ formatMonth(month.month) }}</strong></td>
                <td>{{ month.order_count }}</td>
                <td>{{ formatMoney(month.revenue) }}</td>
                <td>
                  <span v-if="index > 0" :class="getChangeClass(month.revenue, monthlyData[index - 1].revenue)">
                    {{ getChangeValue(month.revenue, monthlyData[index - 1].revenue) }}
                  </span>
                  <span v-else>-</span>
                </td>
                <td>
                  <span v-if="index > 0" :class="getChangeClass(month.revenue, monthlyData[index - 1].revenue)">
                    {{ getGrowthRate(month.revenue, monthlyData[index - 1].revenue) }}
                  </span>
                  <span v-else>-</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <!-- Summary Stats -->
      <div class="stats-grid">
        <div class="stat-card">
          <div class="stat-label">{{ t('reports.stats.totalRevenue') }}</div>
          <div class="stat-value">{{ formatMoney(totalRevenue) }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('reports.stats.avgMonthlyRevenue') }}</div>
          <div class="stat-value">{{ formatMoney(avgMonthlyRevenue) }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('reports.stats.totalOrders') }}</div>
          <div class="stat-value">{{ totalOrders }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('reports.stats.bestQuarter') }}</div>
          <div class="stat-value">{{ bestQuarter }}</div>
        </div>
      </div>
    </div>
  </div>
</template>

<script>
import { ref, computed, watch, onMounted } from 'vue'
import { api } from '../api'
import { useFilters } from '../composables/useFilters'
import { useI18n } from '../composables/useI18n'
import { formatCurrencyWithDecimals } from '../utils/currency'

const MONTH_KEYS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec']
const FULFILLMENT_GOOD = 90
const FULFILLMENT_OK = 75
const MAX_BAR_HEIGHT_PX = 200

// Extract { year, month } from a YYYY-MM-DD string; null when the date is missing or invalid
const parseYearMonth = (dateString) => {
  const match = /^(\d{4})-(\d{2})-\d{2}/.exec(String(dateString || ''))
  if (!match) return null
  const month = Number(match[2])
  return month >= 1 && month <= 12 ? { year: match[1], month } : null
}

export default {
  name: 'Reports',
  setup() {
    const { t, currentLocale, currentCurrency } = useI18n()
    const {
      selectedPeriod,
      selectedLocation,
      selectedCategory,
      selectedStatus,
      getCurrentFilters
    } = useFilters()

    const loading = ref(true)
    const error = ref(null)
    // Raw orders already filtered server-side by the global filter bar
    const orders = ref([])

    // The /api/reports/* endpoints accept no filter, so the aggregates are built here from
    // /api/orders, which honors warehouse, category, status and month.
    const monthlyData = computed(() => {
      const months = new Map()
      for (const order of orders.value) {
        const ym = parseYearMonth(order.order_date)
        if (!ym) continue
        const key = `${ym.year}-${String(ym.month).padStart(2, '0')}`
        const entry = months.get(key) || { month: key, order_count: 0, revenue: 0 }
        entry.order_count += 1
        entry.revenue += Number(order.total_value) || 0
        months.set(key, entry)
      }
      // YYYY-MM sorts chronologically as a plain string
      return [...months.values()].sort((a, b) => a.month.localeCompare(b.month))
    })

    const quarterlyData = computed(() => {
      const quarters = new Map()
      for (const order of orders.value) {
        const ym = parseYearMonth(order.order_date)
        if (!ym) continue
        const key = `Q${Math.ceil(ym.month / 3)}-${ym.year}`
        const entry = quarters.get(key) ||
          { quarter: key, total_orders: 0, total_revenue: 0, delivered_orders: 0 }
        entry.total_orders += 1
        entry.total_revenue += Number(order.total_value) || 0
        if (order.status === 'Delivered') entry.delivered_orders += 1
        quarters.set(key, entry)
      }
      return [...quarters.values()]
        .map(q => ({
          ...q,
          avg_order_value: q.total_revenue / q.total_orders,
          fulfillment_rate: (q.delivered_orders / q.total_orders) * 100
        }))
        .sort((a, b) => a.quarter.slice(3).localeCompare(b.quarter.slice(3)) ||
          a.quarter.localeCompare(b.quarter))
    })

    const totalRevenue = computed(() =>
      monthlyData.value.reduce((sum, m) => sum + m.revenue, 0))
    const totalOrders = computed(() =>
      monthlyData.value.reduce((sum, m) => sum + m.order_count, 0))
    const avgMonthlyRevenue = computed(() =>
      monthlyData.value.length ? totalRevenue.value / monthlyData.value.length : 0)
    const bestQuarter = computed(() => {
      let best = null
      for (const q of quarterlyData.value) {
        if (!best || q.total_revenue > best.total_revenue) best = q
      }
      return best ? best.quarter : '-'
    })
    const maxMonthlyRevenue = computed(() =>
      Math.max(0, ...monthlyData.value.map(m => m.revenue)))

    // Request counter: ignore the response of a request superseded by a newer filter change
    let latestRequest = 0

    const loadData = async () => {
      const requestId = ++latestRequest
      loading.value = true
      error.value = null
      try {
        const result = await api.getOrders(getCurrentFilters())
        if (requestId !== latestRequest) return
        orders.value = Array.isArray(result) ? result : []
      } catch (err) {
        if (requestId !== latestRequest) return
        console.error('Error loading reports:', err)
        error.value = t('reports.loadError')
      } finally {
        if (requestId === latestRequest) loading.value = false
      }
    }

    watch([selectedPeriod, selectedLocation, selectedCategory, selectedStatus], loadData)
    onMounted(loadData)

    // Amounts are stored in USD; formatCurrencyWithDecimals converts to JPY when the locale is ja
    const formatMoney = (amount, decimals = 0) =>
      formatCurrencyWithDecimals(amount, currentCurrency.value, decimals)

    const formatMonth = (monthStr) => {
      const ym = parseYearMonth(`${monthStr}-01`)
      if (!ym) return monthStr
      const name = t(`months.${MONTH_KEYS[ym.month - 1]}`)
      return currentLocale.value === 'ja' ? `${ym.year}年${name}` : `${name} ${ym.year}`
    }

    const getBarHeight = (revenue) =>
      maxMonthlyRevenue.value === 0 ? 0 : (revenue / maxMonthlyRevenue.value) * MAX_BAR_HEIGHT_PX

    const getFulfillmentClass = (rate) => {
      if (rate >= FULFILLMENT_GOOD) return 'success'
      if (rate >= FULFILLMENT_OK) return 'warning'
      return 'danger'
    }

    const getChangeValue = (current, previous) => {
      const change = current - previous
      if (change === 0) return formatMoney(0)
      return (change > 0 ? '+' : '-') + formatMoney(Math.abs(change))
    }

    const getChangeClass = (current, previous) => {
      const change = current - previous
      if (change > 0) return 'positive-change'
      if (change < 0) return 'negative-change'
      return ''
    }

    const getGrowthRate = (current, previous) => {
      if (previous === 0) return t('reports.mom.notAvailable')
      const rate = ((current - previous) / previous) * 100
      return (rate > 0 ? '+' : '') + rate.toFixed(1) + '%'
    }

    return {
      t,
      loading,
      error,
      quarterlyData,
      monthlyData,
      totalRevenue,
      avgMonthlyRevenue,
      totalOrders,
      bestQuarter,
      formatMoney,
      formatMonth,
      getBarHeight,
      getFulfillmentClass,
      getChangeValue,
      getChangeClass,
      getGrowthRate
    }
  }
}
</script>

<style scoped>
/* Cards, tables, badges, stat cards and loading/error states come from the global styles in App.vue */
.chart-container {
  padding: 2rem 1rem;
  min-height: 300px;
}

.bar-chart {
  display: flex;
  align-items: flex-end;
  justify-content: space-around;
  height: 250px;
  gap: 0.5rem;
}

.bar-wrapper {
  display: flex;
  flex-direction: column;
  align-items: center;
  flex: 1;
  max-width: 80px;
}

.bar-container {
  height: 200px;
  display: flex;
  align-items: flex-end;
  width: 100%;
}

.bar {
  width: 100%;
  background: linear-gradient(to top, #3b82f6, #60a5fa);
  border-radius: 4px 4px 0 0;
  transition: all 0.3s;
  cursor: pointer;
}

.bar:hover {
  background: linear-gradient(to top, #2563eb, #3b82f6);
}

.bar-label {
  font-size: 0.75rem;
  color: #64748b;
  text-align: center;
  transform: rotate(-45deg);
  white-space: nowrap;
  margin-top: 1.5rem;
}

.positive-change {
  color: #16a34a;
  font-weight: 600;
}

.negative-change {
  color: #dc2626;
  font-weight: 600;
}
</style>
