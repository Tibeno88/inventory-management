<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
    </div>

    <div v-if="initializing" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="error && fullCost === null" class="error">{{ error }}</div>
    <div v-else>
      <div class="stats-grid">
        <div class="stat-card info">
          <div class="stat-label">{{ t('restocking.budget') }}</div>
          <div class="stat-value">{{ formatMoney(budget) }}</div>
        </div>
        <div class="stat-card success">
          <div class="stat-label">{{ t('restocking.recommendedTotal') }}</div>
          <div class="stat-value">{{ formatMoney(totalCost, 2) }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('restocking.remaining') }}</div>
          <div class="stat-value">{{ formatMoney(remaining, 2) }}</div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.budget') }}</h3>
        </div>
        <div class="budget-control">
          <label for="restocking-budget" class="budget-label">{{ t('restocking.budgetLabel') }}</label>
          <input
            id="restocking-budget"
            v-model.number="budget"
            type="range"
            class="budget-slider"
            min="0"
            :max="sliderMax"
            :step="BUDGET_STEP"
            :aria-valuetext="formatMoney(budget)"
          />
          <output for="restocking-budget" class="budget-value">{{ formatMoney(budget) }}</output>
        </div>
        <p class="budget-hint">
          {{ t('restocking.fullCost') }}: {{ formatMoney(fullCost, 2) }}
        </p>
      </div>

      <div v-if="orderResult" class="success-message" role="status">
        {{ t('restocking.success', { id: orderResult.id, days: orderResult.lead_time_days }) }}
        <router-link to="/orders" class="success-link">{{ t('restocking.viewOrders') }}</router-link>
      </div>
      <div v-if="submitError" class="error" role="alert">{{ submitError }}</div>
      <div v-if="error" class="error" role="alert">{{ error }}</div>

      <div class="card" :class="{ refreshing: refreshing }">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.recommendations') }} ({{ items.length }})</h3>
          <button
            type="button"
            class="place-order-btn"
            :disabled="items.length === 0 || submitting || isStale"
            @click="placeOrder"
          >
            {{ submitting ? t('restocking.submitting') : t('restocking.placeOrder') }}
          </button>
        </div>

        <div v-if="items.length === 0" class="empty-state">{{ t('restocking.empty') }}</div>
        <div v-else class="table-container">
          <table>
            <thead>
              <tr>
                <th>{{ t('restocking.table.sku') }}</th>
                <th>{{ t('restocking.table.name') }}</th>
                <th>{{ t('restocking.table.category') }}</th>
                <th>{{ t('restocking.table.trend') }}</th>
                <th class="num">{{ t('restocking.table.onHand') }}</th>
                <th class="num">{{ t('restocking.table.forecast') }}</th>
                <th class="num">{{ t('restocking.table.quantity') }}</th>
                <th class="num">{{ t('restocking.table.unitCost') }}</th>
                <th class="num">{{ t('restocking.table.lineCost') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in items" :key="item.sku">
                <td><strong>{{ item.sku }}</strong></td>
                <td>{{ translateProductName(item.name) }}</td>
                <td>{{ translateCategory(item.category) }}</td>
                <td>
                  <span :class="['badge', item.trend]">{{ t(`trends.${item.trend}`) }}</span>
                </td>
                <td class="num">{{ item.quantity_on_hand }}</td>
                <td class="num">{{ item.forecasted_demand }}</td>
                <td class="num"><strong>{{ item.quantity }}</strong></td>
                <td class="num">{{ formatMoney(item.unit_cost, 2) }}</td>
                <td class="num">{{ formatMoney(item.line_cost, 2) }}</td>
              </tr>
            </tbody>
            <tfoot>
              <tr class="totals-row">
                <td colspan="6">{{ t('restocking.totals') }}</td>
                <td class="num">{{ totalQuantity }}</td>
                <td></td>
                <td class="num">{{ formatMoney(totalCost, 2) }}</td>
              </tr>
            </tfoot>
          </table>
        </div>
      </div>
    </div>
  </div>
</template>

<script>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'
import { formatCurrency, formatCurrencyWithDecimals } from '../utils/currency'

const BUDGET_STEP = 100
const DEBOUNCE_MS = 250

// Server returns a string detail, or an array of validation errors
const extractErrorMessage = (err, fallback) => {
  const detail = err?.response?.data?.detail
  if (typeof detail === 'string' && detail) return detail
  if (Array.isArray(detail) && detail.length > 0) {
    return detail.map((d) => d?.msg || JSON.stringify(d)).join('; ')
  }
  return err?.message ? `${fallback}: ${err.message}` : fallback
}

export default {
  name: 'Restocking',
  setup() {
    const { t, currentCurrency, translateProductName } = useI18n()

    const initializing = ref(true)
    const refreshing = ref(false)
    const submitting = ref(false)
    const error = ref(null)
    const submitError = ref(null)
    const orderResult = ref(null)

    const budget = ref(0)
    const fullCost = ref(null)
    const items = ref([])
    const totalCost = ref(0)
    const remaining = ref(0)

    // Slider max is rounded up to the step so the full cost is reachable
    const sliderMax = computed(() => Math.ceil((fullCost.value || 0) / BUDGET_STEP) * BUDGET_STEP)
    const totalQuantity = computed(() => items.value.reduce((sum, item) => sum + item.quantity, 0))

    const formatMoney = (amount, decimals = 0) => {
      const value = Number(amount) || 0
      return decimals > 0
        ? formatCurrencyWithDecimals(value, currentCurrency.value, decimals)
        : formatCurrency(value, currentCurrency.value)
    }

    const translateCategory = (category) => {
      const categoryMap = {
        'Circuit Boards': t('categories.circuitBoards'),
        Sensors: t('categories.sensors'),
        Actuators: t('categories.actuators'),
        Controllers: t('categories.controllers'),
        'Power Supplies': t('categories.powerSupplies')
      }
      return categoryMap[category] || category
    }

    // Only the latest request may update state
    let requestId = 0
    // Budget the displayed lines were computed for; the slider can be ahead of it
    // (debounce/in-flight request), so orders must be placed against this value
    let appliedBudget = 0
    const applyRecommendations = (data, amount) => {
      appliedBudget = amount
      items.value = data.items
      totalCost.value = data.total_cost
      remaining.value = data.remaining
      fullCost.value = data.full_cost
    }

    const loadRecommendations = async (amount) => {
      const myId = ++requestId
      refreshing.value = true
      try {
        const data = await api.getRestockingRecommendations(amount)
        if (myId !== requestId) return
        error.value = null
        applyRecommendations(data, amount)
      } catch (err) {
        if (myId !== requestId) return
        error.value = extractErrorMessage(err, t('restocking.loadError'))
        console.error('Restocking load error:', err)
      } finally {
        if (myId === requestId) refreshing.value = false
      }
    }

    let debounceTimer = null
    // True between a slider move and the debounced fetch starting (then `refreshing` takes over)
    const debouncePending = ref(false)
    const isStale = computed(() => debouncePending.value || refreshing.value)
    watch(budget, (value) => {
      submitError.value = null
      clearTimeout(debounceTimer)
      debouncePending.value = true
      debounceTimer = setTimeout(() => {
        debouncePending.value = false
        loadRecommendations(value)
      }, DEBOUNCE_MS)
    })

    // budget=0 yields no items but returns full_cost, which sizes the slider
    const initialize = async () => {
      try {
        const data = await api.getRestockingRecommendations(0)
        applyRecommendations(data, 0)
        const half = Math.round(data.full_cost / 2 / BUDGET_STEP) * BUDGET_STEP
        budget.value = Math.min(half, sliderMax.value)
      } catch (err) {
        error.value = extractErrorMessage(err, t('restocking.loadError'))
        console.error('Restocking init error:', err)
      } finally {
        initializing.value = false
      }
    }

    const placeOrder = async () => {
      if (items.value.length === 0 || submitting.value || isStale.value) return
      submitting.value = true
      submitError.value = null
      orderResult.value = null
      try {
        orderResult.value = await api.createRestockingOrder({
          items: items.value.map(({ sku, quantity }) => ({ sku, quantity })),
          // Budget of the displayed lines, not the (possibly newer) slider value
          budget: appliedBudget
        })
        await loadRecommendations(budget.value)
      } catch (err) {
        submitError.value = extractErrorMessage(err, t('restocking.submitError'))
        console.error('Restocking order error:', err)
      } finally {
        submitting.value = false
      }
    }

    onMounted(initialize)
    onBeforeUnmount(() => clearTimeout(debounceTimer))
    return {
      t,
      BUDGET_STEP,
      initializing,
      refreshing,
      isStale,
      submitting,
      error,
      submitError,
      orderResult,
      budget,
      fullCost,
      sliderMax,
      items,
      totalCost,
      remaining,
      totalQuantity,
      formatMoney,
      translateCategory,
      translateProductName,
      placeOrder
    }
  }
}
</script>

<style scoped>
.budget-control {
  display: flex;
  align-items: center;
  gap: 1rem;
}

.budget-label {
  font-size: 0.875rem;
  font-weight: 600;
  color: #64748b;
  white-space: nowrap;
}

.budget-slider {
  flex: 1;
  min-width: 120px;
  accent-color: #2563eb;
}

.budget-value {
  min-width: 7rem;
  text-align: right;
  font-size: 1.125rem;
  font-weight: 700;
  color: #0f172a;
}

.budget-hint {
  margin-top: 0.75rem;
  font-size: 0.813rem;
  color: #64748b;
}

.place-order-btn {
  background: #0f172a;
  color: white;
  border: none;
  border-radius: 6px;
  padding: 0.5rem 1.25rem;
  font-size: 0.875rem;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.15s ease;
}

.place-order-btn:hover:not(:disabled) {
  background: #1e293b;
}

.place-order-btn:focus-visible {
  outline: 2px solid #2563eb;
  outline-offset: 2px;
}

.place-order-btn:disabled {
  background: #cbd5e1;
  color: #64748b;
  cursor: not-allowed;
}

.success-message {
  background: #d1fae5;
  border: 1px solid #a7f3d0;
  color: #065f46;
  padding: 1rem;
  border-radius: 8px;
  margin: 1rem 0;
  font-size: 0.938rem;
}

.success-link {
  margin-left: 0.5rem;
  color: #065f46;
  font-weight: 600;
  text-decoration: underline;
}

.refreshing .table-container {
  opacity: 0.6;
  transition: opacity 0.15s ease;
}

.empty-state {
  text-align: center;
  padding: 2.5rem 1.5rem;
  color: #64748b;
  font-size: 0.938rem;
}

.num {
  text-align: right;
}

.totals-row td {
  font-weight: 700;
  color: #0f172a;
  background: #f8fafc;
  border-top: 2px solid #e2e8f0;
}
</style>
