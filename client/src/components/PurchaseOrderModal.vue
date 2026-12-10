<template>
  <Teleport to="body">
    <Transition name="modal">
      <div v-if="isOpen && backlogItem" class="modal-overlay" @click="close">
        <div
          class="modal-container"
          role="dialog"
          aria-modal="true"
          aria-labelledby="po-modal-title"
          @click.stop
        >
          <div class="modal-header">
            <h3 id="po-modal-title" class="modal-title">
              {{ mode === 'view' ? t('purchaseOrder.viewTitle') : t('purchaseOrder.createTitle') }}
            </h3>
            <button
              ref="closeButton"
              type="button"
              class="close-button"
              :aria-label="t('common.close')"
              @click="close"
            >
              <svg width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden="true">
                <path d="M15 5L5 15M5 5L15 15" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>
              </svg>
            </button>
          </div>

          <div class="modal-body">
            <div class="item-context">
              <div class="item-name">{{ translateProductName(backlogItem.item_name) }}</div>
              <div class="item-meta">
                <span>{{ t('purchaseOrder.sku') }}: <span class="mono">{{ backlogItem.item_sku }}</span></span>
                <span>{{ t('purchaseOrder.orderId') }}: <span class="mono">{{ backlogItem.order_id }}</span></span>
                <span>{{ t('purchaseOrder.shortage') }}: {{ shortage }}</span>
              </div>
            </div>

            <!-- View mode -->
            <template v-if="mode === 'view'">
              <div v-if="loading" class="state-message">{{ t('purchaseOrder.loading') }}</div>
              <div v-else-if="loadError" class="form-error" role="alert">{{ loadError }}</div>
              <div v-else-if="purchaseOrder" class="info-grid">
                <div class="info-item">
                  <div class="info-label">{{ t('purchaseOrder.supplierName') }}</div>
                  <div class="info-value">{{ purchaseOrder.supplier_name }}</div>
                </div>
                <div class="info-item">
                  <div class="info-label">{{ t('purchaseOrder.status') }}</div>
                  <div class="info-value">
                    <span class="badge info">{{ statusLabel }}</span>
                  </div>
                </div>
                <div class="info-item">
                  <div class="info-label">{{ t('purchaseOrder.quantity') }}</div>
                  <div class="info-value">{{ purchaseOrder.quantity }}</div>
                </div>
                <div class="info-item">
                  <div class="info-label">{{ t('purchaseOrder.unitCost') }}</div>
                  <div class="info-value">{{ formatMoney(purchaseOrder.unit_cost) }}</div>
                </div>
                <div class="info-item">
                  <div class="info-label">{{ t('purchaseOrder.total') }}</div>
                  <div class="info-value strong">{{ formatMoney(viewTotal) }}</div>
                </div>
                <div class="info-item">
                  <div class="info-label">{{ t('purchaseOrder.expectedDelivery') }}</div>
                  <div class="info-value">{{ formatDate(purchaseOrder.expected_delivery_date) }}</div>
                </div>
                <div class="info-item">
                  <div class="info-label">{{ t('purchaseOrder.createdDate') }}</div>
                  <div class="info-value">{{ formatDate(purchaseOrder.created_date) }}</div>
                </div>
                <div class="info-item full">
                  <div class="info-label">{{ t('purchaseOrder.notes') }}</div>
                  <div class="info-value">{{ purchaseOrder.notes || t('purchaseOrder.noNotes') }}</div>
                </div>
              </div>
            </template>

            <!-- Create mode -->
            <form v-else id="po-form" class="po-form" novalidate @submit.prevent="submit">
              <div class="form-field">
                <label for="po-supplier">{{ t('purchaseOrder.supplierName') }}</label>
                <input
                  id="po-supplier"
                  ref="firstField"
                  v-model="form.supplier_name"
                  type="text"
                  maxlength="200"
                  required
                  :aria-invalid="showErrors && !!fieldErrors.supplier_name"
                  aria-describedby="po-supplier-error"
                />
                <div v-if="showErrors && fieldErrors.supplier_name" id="po-supplier-error" class="field-error">
                  {{ fieldErrors.supplier_name }}
                </div>
              </div>

              <div class="form-row">
                <div class="form-field">
                  <label for="po-quantity">{{ t('purchaseOrder.quantity') }}</label>
                  <input
                    id="po-quantity"
                    v-model="form.quantity"
                    type="number"
                    min="1"
                    step="1"
                    required
                    :aria-invalid="showErrors && !!fieldErrors.quantity"
                    aria-describedby="po-quantity-error"
                  />
                  <div v-if="showErrors && fieldErrors.quantity" id="po-quantity-error" class="field-error">
                    {{ fieldErrors.quantity }}
                  </div>
                </div>

                <div class="form-field">
                  <label for="po-unit-cost">{{ t('purchaseOrder.unitCost') }}</label>
                  <input
                    id="po-unit-cost"
                    v-model="form.unit_cost"
                    type="number"
                    min="0"
                    step="0.01"
                    required
                    :aria-invalid="showErrors && !!fieldErrors.unit_cost"
                    aria-describedby="po-unit-cost-error"
                  />
                  <div v-if="showErrors && fieldErrors.unit_cost" id="po-unit-cost-error" class="field-error">
                    {{ fieldErrors.unit_cost }}
                  </div>
                </div>
              </div>

              <div class="form-field">
                <label for="po-delivery">{{ t('purchaseOrder.expectedDelivery') }}</label>
                <input
                  id="po-delivery"
                  v-model="form.expected_delivery_date"
                  type="date"
                  :min="today"
                  required
                  :aria-invalid="showErrors && !!fieldErrors.expected_delivery_date"
                  aria-describedby="po-delivery-error"
                />
                <div v-if="showErrors && fieldErrors.expected_delivery_date" id="po-delivery-error" class="field-error">
                  {{ fieldErrors.expected_delivery_date }}
                </div>
              </div>

              <div class="form-field">
                <label for="po-notes">{{ t('purchaseOrder.notes') }}</label>
                <textarea id="po-notes" v-model="form.notes" rows="3" maxlength="1000"></textarea>
              </div>

              <div v-if="submitError" class="form-error" role="alert">{{ submitError }}</div>
            </form>
          </div>

          <div class="modal-footer">
            <button type="button" class="btn-secondary" @click="close">{{ t('common.close') }}</button>
            <button
              v-if="mode !== 'view'"
              type="submit"
              form="po-form"
              class="btn-primary"
              :disabled="submitting"
            >
              {{ submitting ? t('purchaseOrder.submitting') : t('purchaseOrder.submit') }}
            </button>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<script setup>
import { ref, reactive, computed, watch, nextTick, onBeforeUnmount } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'
import { formatCurrencyWithDecimals } from '../utils/currency'

const { t, currentLocale, currentCurrency, translateProductName } = useI18n()

const props = defineProps({
  isOpen: { type: Boolean, default: false },
  backlogItem: { type: Object, default: null },
  mode: {
    type: String,
    default: 'create',
    validator: (value) => ['create', 'view'].includes(value)
  }
})

const emit = defineEmits(['close', 'po-created'])

const closeButton = ref(null)
const firstField = ref(null)

// Create-mode state
const form = reactive({
  supplier_name: '',
  quantity: 1,
  unit_cost: '',
  expected_delivery_date: '',
  notes: ''
})
const showErrors = ref(false)
const submitting = ref(false)
const submitError = ref('')

// View-mode state
const purchaseOrder = ref(null)
const loading = ref(false)
const loadError = ref('')
// Guards against a slow response for a previous item overwriting the current one
let loadToken = 0

const shortage = computed(() => {
  if (!props.backlogItem) return 0
  return Math.max(0, props.backlogItem.quantity_needed - props.backlogItem.quantity_available)
})

// Local calendar date as YYYY-MM-DD (toISOString would shift to UTC and can be off by a day)
const toLocalIso = (date) => {
  const pad = (n) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}
const today = computed(() => toLocalIso(new Date()))

const isValidIsoDate = (value) => {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false
  const parsed = new Date(`${value}T00:00:00`)
  return !isNaN(parsed.getTime()) && toLocalIso(parsed) === value
}

const fieldErrors = computed(() => {
  const errors = {}
  if (!form.supplier_name.trim()) {
    errors.supplier_name = t('purchaseOrder.errors.supplierRequired')
  }
  const quantity = Number(form.quantity)
  if (form.quantity === '' || !Number.isInteger(quantity) || quantity <= 0) {
    errors.quantity = t('purchaseOrder.errors.quantityInvalid')
  }
  const unitCost = Number(form.unit_cost)
  if (form.unit_cost === '' || !Number.isFinite(unitCost) || unitCost < 0) {
    errors.unit_cost = t('purchaseOrder.errors.unitCostInvalid')
  }
  if (!isValidIsoDate(form.expected_delivery_date)) {
    errors.expected_delivery_date = t('purchaseOrder.errors.dateRequired')
  } else if (form.expected_delivery_date < today.value) {
    // ISO dates compare correctly as strings
    errors.expected_delivery_date = t('purchaseOrder.errors.datePast')
  }
  return errors
})

const formatMoney = (amount) => formatCurrencyWithDecimals(Number(amount) || 0, currentCurrency.value, 2)

const formatDate = (value) => {
  if (!value) return '-'
  // Date-only strings (YYYY-MM-DD) parse as UTC midnight, which shows the previous day in
  // negative time zones: force local midnight instead
  const date = new Date(String(value).length === 10 ? `${value}T00:00:00` : value)
  if (isNaN(date.getTime())) return '-'
  return date.toLocaleDateString(currentLocale.value === 'ja' ? 'ja-JP' : 'en-US', {
    year: 'numeric',
    month: 'short',
    day: 'numeric'
  })
}

const viewTotal = computed(() =>
  purchaseOrder.value ? Number(purchaseOrder.value.quantity) * Number(purchaseOrder.value.unit_cost) : 0
)

const statusLabel = computed(() => {
  const status = purchaseOrder.value?.status || ''
  const key = `purchaseOrder.statuses.${status}`
  // t() returns the key itself when missing: fall back to the raw status
  return t(key) === key ? status : t(key)
})

// FastAPI `detail` is a string for HTTPException and an array of {msg} for 422 validation errors
const extractServerError = (err) => {
  const status = err.response?.status
  if (status === 409) return t('purchaseOrder.alreadyExists')
  const detail = err.response?.data?.detail
  if (typeof detail === 'string' && detail) return detail
  if (Array.isArray(detail) && detail.length > 0) {
    return detail.map((d) => d?.msg).filter(Boolean).join(' ') || t('purchaseOrder.saveError')
  }
  return t('purchaseOrder.saveError')
}

const resetForm = () => {
  form.supplier_name = ''
  form.quantity = Math.max(1, shortage.value)
  form.unit_cost = ''
  form.expected_delivery_date = ''
  form.notes = ''
  showErrors.value = false
  submitting.value = false
  submitError.value = ''
}

const loadPurchaseOrder = async () => {
  const token = ++loadToken
  purchaseOrder.value = null
  loadError.value = ''
  loading.value = true
  try {
    const result = await api.getPurchaseOrderByBacklogItem(props.backlogItem.id)
    if (token !== loadToken) return
    purchaseOrder.value = result
  } catch (err) {
    if (token !== loadToken) return
    loadError.value = err.response?.status === 404
      ? t('purchaseOrder.notFound')
      : t('purchaseOrder.loadError')
    if (err.response?.status !== 404) console.error('Failed to load purchase order:', err)
  } finally {
    if (token === loadToken) loading.value = false
  }
}

const submit = async () => {
  if (submitting.value) return
  showErrors.value = true
  submitError.value = ''
  if (Object.keys(fieldErrors.value).length > 0) return

  submitting.value = true
  try {
    const created = await api.createPurchaseOrder({
      backlog_item_id: props.backlogItem.id,
      supplier_name: form.supplier_name.trim(),
      quantity: Number(form.quantity),
      unit_cost: Number(form.unit_cost),
      expected_delivery_date: form.expected_delivery_date,
      notes: form.notes.trim()
    })
    emit('po-created', created)
  } catch (err) {
    submitError.value = extractServerError(err)
    console.error('Failed to create purchase order:', err)
  } finally {
    submitting.value = false
  }
}

const close = () => {
  emit('close')
}

const onKeydown = (event) => {
  if (event.key === 'Escape') close()
}

// (Re)initialise whenever the modal opens or the target item/mode changes
watch(
  () => [props.isOpen, props.backlogItem, props.mode],
  async ([isOpen, item, mode]) => {
    if (!isOpen || !item) {
      document.removeEventListener('keydown', onKeydown)
      loadToken++ // discard any in-flight view request
      return
    }
    document.addEventListener('keydown', onKeydown)
    if (mode === 'view') {
      loadPurchaseOrder()
    } else {
      resetForm()
    }
    await nextTick()
    const target = mode === 'view' ? closeButton.value : firstField.value
    target?.focus()
  },
  { immediate: true }
)

onBeforeUnmount(() => {
  document.removeEventListener('keydown', onKeydown)
  loadToken++
})
</script>

<style scoped>
.modal-overlay {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  background: rgba(0, 0, 0, 0.5);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 2000;
  padding: 1rem;
}

.modal-container {
  background: white;
  border-radius: 12px;
  box-shadow: 0 20px 50px rgba(0, 0, 0, 0.15);
  max-width: 640px;
  width: 100%;
  max-height: 90vh;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}

.modal-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 1.5rem;
  border-bottom: 1px solid #e2e8f0;
}

.modal-title {
  font-size: 1.25rem;
  font-weight: 700;
  color: #0f172a;
  letter-spacing: -0.025em;
}

.close-button {
  background: none;
  border: none;
  color: #64748b;
  cursor: pointer;
  padding: 0.5rem;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 6px;
  transition: all 0.15s ease;
}

.close-button:hover {
  background: #f1f5f9;
  color: #0f172a;
}

.modal-body {
  flex: 1;
  overflow-y: auto;
  padding: 2rem;
}

.item-context {
  padding-bottom: 1.25rem;
  margin-bottom: 1.5rem;
  border-bottom: 1px solid #e2e8f0;
}

.item-name {
  font-size: 1.125rem;
  font-weight: 700;
  color: #0f172a;
  margin-bottom: 0.5rem;
}

.item-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem 1.5rem;
  font-size: 0.875rem;
  color: #64748b;
}

.mono {
  font-family: 'Monaco', 'Courier New', monospace;
  color: #2563eb;
}

.info-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 1.5rem;
}

.info-item {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}

.info-item.full {
  grid-column: 1 / -1;
}

.info-label {
  font-size: 0.813rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: #64748b;
}

.info-value {
  font-size: 0.938rem;
  color: #0f172a;
  font-weight: 500;
  overflow-wrap: anywhere;
}

.info-value.strong {
  font-weight: 700;
}

.badge.info {
  display: inline-block;
  padding: 0.25rem 0.75rem;
  border-radius: 6px;
  font-size: 0.813rem;
  font-weight: 600;
  background: #dbeafe;
  color: #1e40af;
}

.state-message {
  color: #64748b;
  font-size: 0.938rem;
}

.po-form {
  display: flex;
  flex-direction: column;
  gap: 1.25rem;
}

.form-row {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 1.25rem;
}

.form-field {
  display: flex;
  flex-direction: column;
  gap: 0.375rem;
}

.form-field label {
  font-size: 0.813rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: #64748b;
}

.form-field input,
.form-field textarea {
  padding: 0.625rem 0.75rem;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  font-size: 0.938rem;
  font-family: inherit;
  color: #0f172a;
  background: white;
  transition: border-color 0.15s ease, box-shadow 0.15s ease;
}

.form-field textarea {
  resize: vertical;
}

.form-field input:focus,
.form-field textarea:focus {
  outline: none;
  border-color: #3b82f6;
  box-shadow: 0 0 0 3px rgba(59, 130, 246, 0.15);
}

.form-field input[aria-invalid='true'] {
  border-color: #ef4444;
}

.field-error {
  font-size: 0.813rem;
  color: #dc2626;
}

.form-error {
  padding: 0.75rem 1rem;
  border: 1px solid #fecaca;
  border-radius: 8px;
  background: #fef2f2;
  color: #991b1b;
  font-size: 0.875rem;
}

.modal-footer {
  padding: 1.5rem;
  border-top: 1px solid #e2e8f0;
  display: flex;
  justify-content: flex-end;
  gap: 0.75rem;
}

.btn-secondary,
.btn-primary {
  padding: 0.625rem 1.25rem;
  border-radius: 8px;
  font-weight: 500;
  font-size: 0.875rem;
  cursor: pointer;
  transition: all 0.15s ease;
  font-family: inherit;
}

.btn-secondary {
  background: #f1f5f9;
  border: 1px solid #e2e8f0;
  color: #334155;
}

.btn-secondary:hover {
  background: #e2e8f0;
  border-color: #cbd5e1;
}

.btn-primary {
  background: #0f172a;
  border: 1px solid #0f172a;
  color: white;
}

.btn-primary:hover:not(:disabled) {
  background: #1e293b;
}

.btn-primary:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.btn-secondary:focus-visible,
.btn-primary:focus-visible,
.close-button:focus-visible {
  outline: 2px solid #3b82f6;
  outline-offset: 2px;
}

/* Modal transition animations */
.modal-enter-active,
.modal-leave-active {
  transition: opacity 0.2s ease;
}

.modal-enter-from,
.modal-leave-to {
  opacity: 0;
}

.modal-enter-active .modal-container,
.modal-leave-active .modal-container {
  transition: transform 0.2s ease;
}

.modal-enter-from .modal-container,
.modal-leave-to .modal-container {
  transform: scale(0.95);
}
</style>
