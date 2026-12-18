/** Metric histogram and dual-range filter, styled like the publication-year facet. */

const { defineComponent, computed, ref, watch } = Vue;

export default defineComponent({
    name: 'MetricDistributionPanel',
    props: {
        metric: { type: String, required: true },
        metricOptions: { type: Array, required: true },
        histogram: { type: Object, default: () => ({ bins: [] }) },
        modelMin: { type: Number, default: null },
        modelMax: { type: Number, default: null },
        step: { type: Number, default: 1 },
        metricLabel: { type: String, required: true },
        minimumLabel: { type: String, required: true },
        maximumLabel: { type: String, required: true },
        valueCountLabel: { type: String, required: true },
        missingLabel: { type: String, default: '' },
        showMissingCount: { type: Boolean, default: true },
        scale: { type: Number, default: 1 },
        suffix: { type: String, default: '' },
    },
    emits: ['update:metric', 'update:modelMin', 'update:modelMax'],
    setup(props, { emit }) {
        const bins = computed(() => props.histogram?.bins || []);
        const maxCount = computed(() => Math.max(...bins.value.map(bin => bin.count), 1));
        const range = computed(() => {
            const minimum = props.histogram?.min_value;
            const maximum = props.histogram?.max_value;
            const bounds = [minimum, maximum, props.modelMin, props.modelMax]
                .filter(value => value != null)
                .map(value => value * props.scale);
            if (!bounds.length) return { min: 0, max: props.step };
            let min = Math.min(...bounds);
            let max = Math.max(...bounds);
            if (min === max) {
                min = Math.max(0, min - props.step);
                max += props.step;
            }
            return { min, max };
        });
        const sliderMin = ref(range.value.min);
        const sliderMax = ref(range.value.max);
        const resetSlider = () => {
            sliderMin.value = props.modelMin == null
                ? range.value.min : props.modelMin * props.scale;
            sliderMax.value = props.modelMax == null
                ? range.value.max : props.modelMax * props.scale;
        };
        watch(
            [range, () => props.modelMin, () => props.modelMax, () => props.scale],
            resetSlider,
            { immediate: true },
        );
        const formatValue = value => Number(value).toLocaleString(undefined, { maximumFractionDigits: 3 });
        const formatBin = bin => bin.start === bin.end
            ? `${formatValue(bin.start * props.scale)}${props.suffix}: ${bin.count}`
            : `${formatValue(bin.start * props.scale)}–${formatValue(bin.end * props.scale)}${props.suffix}: ${bin.count}`;
        const clampMin = () => {
            if (sliderMin.value > sliderMax.value) sliderMin.value = sliderMax.value;
        };
        const clampMax = () => {
            if (sliderMax.value < sliderMin.value) sliderMax.value = sliderMin.value;
        };
        const applyRange = () => {
            emit('update:modelMin', sliderMin.value <= range.value.min ? null : sliderMin.value / props.scale);
            emit('update:modelMax', sliderMax.value >= range.value.max ? null : sliderMax.value / props.scale);
        };
        const fillStyle = computed(() => {
            const total = range.value.max - range.value.min;
            if (total <= 0) return {};
            const percentage = value => Math.min(100, Math.max(0, value / total * 100));
            return {
                left: `${percentage(sliderMin.value - range.value.min)}%`,
                right: `${percentage(range.value.max - sliderMax.value)}%`,
            };
        });
        const isInRange = bin => {
            const min = sliderMin.value / props.scale;
            const max = sliderMax.value / props.scale;
            return bin.end >= min && bin.start <= max;
        };

        return {
            bins, maxCount, range, sliderMin, sliderMax, formatValue, formatBin,
            clampMin, clampMax, applyRange, fillStyle, isInRange,
        };
    },
    template: `
        <section class="card h-100" data-testid="usage-metric-distribution">
            <div class="card-body p-3">
                <div class="text-uppercase fw-bold mb-2" style="font-size:var(--bcd-font-size-xs);letter-spacing:.8px;color:var(--bcd-text-muted);">
                    {{ metricOptions.find(option => option.value === metric)?.label || metricLabel }}
                </div>
                <select class="form-select form-select-sm mb-2" :value="metric"
                    @change="$emit('update:metric', $event.target.value)"
                    :aria-label="metricLabel" data-testid="usage-metric-selector">
                    <option v-for="option in metricOptions" :key="option.value" :value="option.value">
                        {{ option.label }}
                    </option>
                </select>
                <div v-if="!bins.length" class="text-muted small">—</div>
                <template v-else>
                    <div class="d-flex mb-2" role="img" :aria-label="metricOptions.find(option => option.value === metric)?.label"
                        style="height:80px;align-items:flex-end;gap:3px;">
                        <div v-for="(bin, index) in bins" :key="index" class="flex-fill d-flex flex-column justify-content-end"
                            :title="formatBin(bin)" style="height:80px;min-width:0;">
                            <div :style="{
                                height: (bin.count / maxCount * 100) + '%',
                                minHeight: bin.count ? '2px' : '0',
                                background: 'var(--bcd-primary)',
                                borderRadius: 'var(--bcd-radius-sm)',
                                opacity: isInRange(bin) ? 1 : 0.25,
                                transition: 'opacity .2s'
                            }"></div>
                        </div>
                    </div>
                    <div class="range-slider-container">
                        <div class="range-slider-track"></div>
                        <div class="range-slider-fill" :style="fillStyle"></div>
                        <input type="range" class="dual-range-input" :min="range.min" :max="range.max" :step="step"
                            v-model.number="sliderMin" @input="clampMin" @change="applyRange"
                            :aria-label="minimumLabel" data-testid="usage-metric-min">
                        <input type="range" class="dual-range-input" :min="range.min" :max="range.max" :step="step"
                            v-model.number="sliderMax" @input="clampMax" @change="applyRange"
                            :aria-label="maximumLabel" data-testid="usage-metric-max">
                    </div>
                    <div class="d-flex justify-content-between mt-1 small" aria-live="polite">
                        <span>{{ minimumLabel }}: {{ formatValue(sliderMin) }}{{ suffix }}</span>
                        <span>{{ maximumLabel }}: {{ formatValue(sliderMax) }}{{ suffix }}</span>
                    </div>
                    <div class="small text-muted mt-1 text-end">{{ valueCountLabel }}</div>
                </template>
                <div v-if="showMissingCount" class="small text-muted mt-1 text-end" data-testid="usage-metric-missing-count">
                    {{ missingLabel }} ({{ histogram.missing_count || 0 }})
                </div>
            </div>
        </section>
    `,
});
