<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'

const { t, currentLocale, currentCurrency, translateProductName } = useI18n()

const SLIDER_STEP = 50
const DEBOUNCE_MS = 200

// Same convention as other views: symbol prefix only
const currencySymbol = computed(() => (currentCurrency.value === 'JPY' ? '¥' : '$'))
const formatMoney = (value) =>
  `${currencySymbol.value}${Number(value || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`

const loading = ref(true)
const error = ref(null)
const maxBudget = ref(0)
const budget = ref(0)
const recommendation = ref({ items: [], total_cost: 0, remaining_budget: 0 })

const submitting = ref(false)
const submitError = ref(null)
const confirmation = ref(null)

let debounceTimer = null
// Monotonic id so a slow, older response can never overwrite a newer one
let requestSeq = 0

const items = computed(() => recommendation.value.items || [])

// True while the table still shows the result for an older slider position
// (debounce pending or request in flight). Ordering then would submit items
// the user hasn't seen, so the Place Order button is disabled.
const isStale = computed(() => recommendation.value.budget !== budget.value)

// A range input only reaches min + k*step, so round the max up to a whole step;
// otherwise the thumb stops short of max_budget and full restock is unreachable.
const sliderMax = computed(() => Math.ceil(maxBudget.value / SLIDER_STEP) * SLIDER_STEP)

const fetchRecommendations = async (value) => {
  const seq = ++requestSeq
  try {
    const data = await api.getRestockRecommendations(value)
    if (seq !== requestSeq) return
    recommendation.value = data
    maxBudget.value = data.max_budget
    error.value = null
  } catch (err) {
    if (seq !== requestSeq) return
    error.value = t('restocking.loadFailed')
    console.error('Restock load error:', err)
  }
}

// Initial load: budget 0 is only used to learn max_budget, then default to ~50% of it
const init = async () => {
  loading.value = true
  try {
    const probe = await api.getRestockRecommendations(0)
    maxBudget.value = probe.max_budget
    const defaultBudget = Math.round((probe.max_budget * 0.5) / SLIDER_STEP) * SLIDER_STEP
    budget.value = defaultBudget
    await fetchRecommendations(defaultBudget)
  } catch (err) {
    error.value = t('restocking.loadFailed')
    console.error('Restock init error:', err)
  } finally {
    loading.value = false
  }
}

// Debounce slider-driven fetches
watch(budget, (value) => {
  if (loading.value) return
  // The previous order's banner no longer describes what's on screen
  confirmation.value = null
  submitError.value = null
  clearTimeout(debounceTimer)
  debounceTimer = setTimeout(() => fetchRecommendations(value), DEBOUNCE_MS)
})

const placeOrder = async () => {
  if (submitting.value || isStale.value || items.value.length === 0) return
  submitting.value = true
  submitError.value = null
  confirmation.value = null
  try {
    // Server recomputes the items from the budget, so only the budget is sent.
    // Send the budget behind the displayed recommendation, not the live slider value.
    confirmation.value = await api.createRestockOrder(recommendation.value.budget)
  } catch (err) {
    submitError.value = err.response?.data?.detail || t('restocking.failed')
  } finally {
    submitting.value = false
  }
}

const formatDate = (dateString) => {
  const date = new Date(dateString)
  if (isNaN(date.getTime())) return '-'
  return date.toLocaleDateString(currentLocale.value === 'ja' ? 'ja-JP' : 'en-US', {
    year: 'numeric',
    month: 'short',
    day: 'numeric'
  })
}

const confirmationText = computed(() => {
  if (!confirmation.value) return ''
  return t('restocking.confirmDetail', {
    orderNumber: confirmation.value.order_number,
    total: formatMoney(confirmation.value.total_cost),
    date: formatDate(confirmation.value.expected_delivery)
  })
})

onMounted(init)
onBeforeUnmount(() => {
  clearTimeout(debounceTimer)
  requestSeq++ // ignore any in-flight response after unmount
})
</script>

<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
    </div>

    <div v-if="loading" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="error && maxBudget === 0" class="error">{{ error }}</div>
    <div v-else>
      <div v-if="confirmation" class="banner banner-success" role="status">
        <div>
          <strong>{{ t('restocking.confirmTitle') }}</strong>
          <p>{{ confirmationText }}</p>
        </div>
        <router-link to="/orders" class="banner-link">{{ t('restocking.viewOrders') }}</router-link>
      </div>
      <div v-if="submitError" class="banner banner-error" role="alert">{{ submitError }}</div>
      <div v-if="error" class="banner banner-error" role="alert">{{ error }}</div>

      <div class="card budget-card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.budgetTitle') }}</h3>
          <span class="budget-value">{{ formatMoney(budget) }}</span>
        </div>
        <input
          v-model.number="budget"
          class="budget-slider"
          type="range"
          min="0"
          :max="sliderMax"
          :step="SLIDER_STEP"
          :aria-label="t('restocking.budget')"
        />
        <div class="slider-scale">
          <span>{{ formatMoney(0) }}</span>
          <span>{{ formatMoney(maxBudget) }}</span>
        </div>
      </div>

      <div class="stats-grid">
        <div class="stat-card info">
          <div class="stat-label">{{ t('restocking.budget') }}</div>
          <div class="stat-value">{{ formatMoney(budget) }}</div>
        </div>
        <div class="stat-card success">
          <div class="stat-label">{{ t('restocking.recommendedTotal') }}</div>
          <div class="stat-value">{{ formatMoney(recommendation.total_cost) }}</div>
        </div>
        <div class="stat-card warning">
          <div class="stat-label">{{ t('restocking.remaining') }}</div>
          <div class="stat-value">{{ formatMoney(recommendation.remaining_budget) }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('restocking.itemsCount') }}</div>
          <div class="stat-value">{{ items.length }}</div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.recommendations') }} ({{ items.length }})</h3>
          <button class="place-order-btn" :disabled="items.length === 0 || submitting || isStale" @click="placeOrder">
            {{ submitting ? t('restocking.submitting') : t('restocking.placeOrder') }}
          </button>
        </div>

        <div v-if="items.length === 0" class="empty-state">{{ t('restocking.empty') }}</div>
        <div v-else class="table-container">
          <table>
            <thead>
              <tr>
                <th>{{ t('restocking.table.sku') }}</th>
                <th>{{ t('restocking.table.item') }}</th>
                <th>{{ t('restocking.table.trend') }}</th>
                <th class="num">{{ t('restocking.table.demandGap') }}</th>
                <th class="num">{{ t('restocking.table.quantity') }}</th>
                <th class="num">{{ t('restocking.table.unitCost') }}</th>
                <th class="num">{{ t('restocking.table.lineTotal') }}</th>
                <th class="num">{{ t('restocking.table.leadTime') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in items" :key="item.sku">
                <td><strong>{{ item.sku }}</strong></td>
                <td>{{ translateProductName(item.name) }}</td>
                <td>
                  <span :class="['badge', item.trend]">{{ t(`trends.${item.trend}`) }}</span>
                </td>
                <td class="num">{{ item.demand_gap.toLocaleString() }}</td>
                <td class="num">{{ item.quantity.toLocaleString() }}</td>
                <td class="num">{{ formatMoney(item.unit_cost) }}</td>
                <td class="num"><strong>{{ formatMoney(item.line_total) }}</strong></td>
                <td class="num">{{ item.lead_time_days }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.budget-card {
  margin-bottom: 1.5rem;
}

.budget-value {
  font-size: 1.25rem;
  font-weight: 600;
  color: #0f172a;
}

.budget-slider {
  -webkit-appearance: none;
  appearance: none;
  width: 100%;
  height: 6px;
  border-radius: 3px;
  background: #e2e8f0;
  outline: none;
  margin: 0.75rem 0 0.5rem;
}

.budget-slider::-webkit-slider-thumb {
  -webkit-appearance: none;
  appearance: none;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: #0f172a;
  border: 2px solid #fff;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.3);
  cursor: pointer;
}

.budget-slider::-moz-range-thumb {
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: #0f172a;
  border: 2px solid #fff;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.3);
  cursor: pointer;
}

.budget-slider:focus-visible::-webkit-slider-thumb {
  outline: 2px solid #3b82f6;
  outline-offset: 2px;
}

.slider-scale {
  display: flex;
  justify-content: space-between;
  font-size: 0.813rem;
  color: #64748b;
}

.num {
  text-align: right;
}

.place-order-btn {
  background: #0f172a;
  color: #fff;
  border: none;
  border-radius: 6px;
  padding: 0.5rem 1rem;
  font-size: 0.875rem;
  font-weight: 500;
  cursor: pointer;
  transition: background-color 0.15s ease;
}

.place-order-btn:hover:not(:disabled) {
  background: #1e293b;
}

.place-order-btn:disabled {
  background: #cbd5e1;
  cursor: not-allowed;
}

.empty-state {
  padding: 2rem;
  text-align: center;
  color: #64748b;
  font-size: 0.938rem;
}

.banner {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 1rem;
  padding: 0.875rem 1rem;
  margin-bottom: 1.25rem;
  border-radius: 8px;
  border: 1px solid;
  font-size: 0.875rem;
}

.banner p {
  margin: 0.25rem 0 0;
}

.banner-success {
  background: #f0fdf4;
  border-color: #bbf7d0;
  color: #166534;
}

.banner-error {
  background: #fef2f2;
  border-color: #fecaca;
  color: #991b1b;
}

.banner-link {
  color: #166534;
  font-weight: 600;
  text-decoration: underline;
  white-space: nowrap;
}
</style>
