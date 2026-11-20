/**
 * Reusable breakdown bar panel for reports.
 * Displays a ranked list of values with proportional bars.
 * Clicking a row toggles a cross-filter.
 */

const { defineComponent, computed } = Vue;

export default defineComponent({
    name: 'BreakdownPanel',

    props: {
        title:       { type: String,   required: true },
        subtitle:    { type: String,   default: '' },
        rows:        { type: Array,    required: true },  // [{ value, count }]
        activeValue: { type: String,   default: null },
        activeValues:{ type: Array,    default: () => [] },
        colors:      { type: Array,    default: () => [
            'var(--bcd-chart-1)', 'var(--bcd-chart-2)', 'var(--bcd-chart-3)',
            'var(--bcd-chart-4)', 'var(--bcd-chart-5)', 'var(--bcd-chart-6)',
            'var(--bcd-chart-muted)'
        ] },
        labelFn:     { type: Function, default: null },
        formatCount: { type: Function, default: value => value },
    },

    emits: ['toggle'],

    setup(props) {
        const max = computed(() => Math.max(...props.rows.map(r => r.count), 1));
        const label = val => props.labelFn ? props.labelFn(val) : val;
        const formatCount = value => props.formatCount(value);
        const color = i => props.colors[i % props.colors.length];
        const isActive = value => props.activeValue === value || props.activeValues.includes(value);
        return { max, label, formatCount, color, isActive };
    },

    template: `
        <div class="card h-100">
            <div class="card-body p-3">
                <div class="text-uppercase fw-bold mb-2" style="font-size:var(--bcd-font-size-xs);letter-spacing:.8px;color:var(--bcd-text-muted);">
                    {{ title }}
                    <span v-if="subtitle" class="fw-normal text-muted ms-1" style="text-transform:none;letter-spacing:0;">· {{ subtitle }}</span>
                </div>
                <div v-if="!rows.length" class="text-muted small">—</div>
                <button
                    v-for="(row, i) in rows" :key="row.value"
                    type="button"
                    :disabled="row.disabled"
                    @click="$emit('toggle', row.value)"
                    class="d-flex align-items-center gap-2 mb-1 px-1 py-1 rounded w-100 text-start"
                    :aria-pressed="isActive(row.value)"
                    :style="{
                        background: isActive(row.value) ? 'var(--bcd-selection)' : 'transparent',
                        outline: isActive(row.value) ? '2px solid var(--bcd-primary)' : 'none',
                        border: isActive(row.value) ? '0' : '0',
                        opacity: row.disabled ? 0.55 : 1,
                        cursor: row.disabled ? 'not-allowed' : 'pointer',
                    }"
                >
                    <span style="min-width:90px;font-size:var(--bcd-font-size-xs);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" :title="row.value">
                        {{ label(row.value) }}
                    </span>
                    <div style="flex:1;background:var(--bcd-chart-track);border-radius:var(--bcd-radius-sm);height:7px;overflow:hidden;">
                        <div :style="{ width: Math.round(row.count / max * 100) + '%', background: color(i), height: '100%', borderRadius: 'var(--bcd-radius-sm)' }"></div>
                    </div>
                    <span style="min-width:28px;font-size:var(--bcd-font-size-xs);font-weight:600;text-align:right;">{{ formatCount(row.count) }}</span>
                </button>
                <slot></slot>
            </div>
        </div>
    `
});
