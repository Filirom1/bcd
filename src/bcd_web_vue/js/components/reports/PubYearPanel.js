/**
 * Publication year histogram + dual range slider.
 * Colors by age: red >10 years, orange 5-10 years, blue <5 years.
 */

const { defineComponent, computed, ref, watch } = Vue;
const { useI18n } = VueI18n;

export default defineComponent({
    name: 'PubYearPanel',

    props: {
        histogramData: { type: Array, required: true },
        title: { type: String, default: '' },
        colorMode: { type: String, default: 'age' },
        missingCount: { type: Number, default: 0 },
        formatCount: { type: Function, default: value => value },
        showMissingWhenEmpty: { type: Boolean, default: false },
        includeMissing: { type: Boolean, default: false },
        modelMin: { type: Number, default: null },
        modelMax: { type: Number, default: null },
    },

    emits: ['update:modelMin', 'update:modelMax', 'update:includeMissing'],

    setup(props, { emit }) {
        const { t } = useI18n();
        const curYear = new Date().getFullYear();

        const maxBars = 60;
        const histogram = computed(() => {
            const counts = {};
            props.histogramData.forEach(row => {
                const year = Number(row.bin);
                if (Number.isInteger(year)) counts[year] = (counts[year] || 0) + Number(row.count || 0);
            });
            const years = Object.keys(counts).map(Number).sort((a, b) => a - b);
            if (!years.length) return [];
            const min = years[0];
            const max = years[years.length - 1];
            const span = max - min + 1;
            if (span <= maxBars) {
                return Array.from({ length: span }, (_, index) => {
                    const bin = min + index;
                    return { bin, count: counts[bin] || 0 };
                });
            }
            const width = Math.ceil(span / maxBars);
            const buckets = Array.from({ length: Math.ceil(span / width) }, (_, index) => ({
                bin: min + index * width,
                from: min + index * width,
                to: Math.min(max, min + (index + 1) * width - 1),
                count: 0,
            }));
            years.forEach(year => {
                const index = Math.min(buckets.length - 1, Math.floor((year - min) / width));
                buckets[index].count += counts[year];
            });
            return buckets;
        });

        const dataRange = computed(() => {
            if (!histogram.value.length) return { min: curYear - 10, max: curYear };
            const min = histogram.value[0].from ?? histogram.value[0].bin;
            const max = histogram.value[histogram.value.length - 1].to ?? histogram.value[histogram.value.length - 1].bin;
            return min === max ? { min: min - 1, max: max + 1 } : { min, max };
        });

        const maxCount = computed(() => Math.max(...histogram.value.map(b => b.count), 1));

        const sliderRange = ref({
            min: Math.min(dataRange.value.min, props.modelMin ?? dataRange.value.min),
            max: Math.max(dataRange.value.max, props.modelMax ?? dataRange.value.max),
        });
        const sliderMin = ref(props.modelMin ?? sliderRange.value.min);
        const sliderMax = ref(props.modelMax ?? sliderRange.value.max);
        let hasLoadedHistogram = histogram.value.length > 0;

        const expandSliderRange = (min, max) => {
            sliderRange.value = {
                min: Math.min(sliderRange.value.min, min),
                max: Math.max(sliderRange.value.max, max),
            };
        };
        const setModelMin = val => {
            if (val !== null) expandSliderRange(val, val);
            sliderMin.value = val ?? sliderRange.value.min;
        };
        const setModelMax = val => {
            if (val !== null) expandSliderRange(val, val);
            sliderMax.value = val ?? sliderRange.value.max;
        };
        watch(() => props.modelMin, setModelMin);
        watch(() => props.modelMax, setModelMax);
        watch(dataRange, r => {
            if (histogram.value.length) {
                if (!hasLoadedHistogram) {
                    sliderRange.value = {
                        min: Math.min(r.min, props.modelMin ?? r.min),
                        max: Math.max(r.max, props.modelMax ?? r.max),
                    };
                    hasLoadedHistogram = true;
                } else {
                    expandSliderRange(r.min, r.max);
                }
            }
            if (props.modelMin === null) sliderMin.value = sliderRange.value.min;
            if (props.modelMax === null) sliderMax.value = sliderRange.value.max;
        });

        const clampMin = () => { if (sliderMin.value >= sliderMax.value) sliderMin.value = sliderMax.value - 1; };
        const clampMax = () => { if (sliderMax.value <= sliderMin.value) sliderMax.value = sliderMin.value + 1; };

        const applyRange = () => {
            const r = sliderRange.value;
            const atDefault = sliderMin.value === r.min && sliderMax.value === r.max;
            emit('update:modelMin', atDefault ? null : sliderMin.value);
            emit('update:modelMax', atDefault ? null : sliderMax.value);
        };

        const isInRange = value => {
            if (props.modelMin === null && props.modelMax === null) return true;
            const from = typeof value === 'number' ? value : value.from ?? value.bin;
            const to = typeof value === 'number' ? value : value.to ?? value.bin;
            if (props.modelMin !== null && to < props.modelMin) return false;
            if (props.modelMax !== null && from > props.modelMax) return false;
            return true;
        };
        const histogramTitle = bin => bin.from == null
            ? `${bin.bin}: ${props.formatCount(bin.count)}`
            : `${bin.from}–${bin.to}: ${props.formatCount(bin.count)}`;
        const barColor = value => {
            const year = typeof value === 'number' ? value : Math.round(((value.from ?? value.bin) + (value.to ?? value.bin)) / 2);
            const age = curYear - year;
            return age > 10 ? 'var(--bcd-danger)' : age > 5 ? 'var(--bcd-warning)' : 'var(--bcd-primary)';
        };
        const toggleMissing = () => emit('update:includeMissing', !props.includeMissing);

        const fillStyle = computed(() => {
            const { min, max } = sliderRange.value;
            const total = max - min;
            if (total <= 0) return {};
            const left  = (sliderMin.value - min) / total * 100;
            const right = (max - sliderMax.value) / total * 100;
            return { left: left + '%', right: right + '%' };
        });

        return { t, histogram, dataRange, sliderRange, maxCount, sliderMin, sliderMax, clampMin, clampMax, applyRange, isInRange, fillStyle, barColor, histogramTitle, formatCount: props.formatCount, toggleMissing };
    },

    template: `
        <div class="card h-100 pub-year-panel">
            <div class="card-body p-3">
                <div class="text-uppercase fw-bold mb-2" style="font-size:var(--bcd-font-size-xs);letter-spacing:.8px;color:var(--bcd-text-muted);">
                    {{ title || t('reports.pubYear.label') }}
                </div>

                <div v-if="!histogram.length" class="text-muted small">—</div>

                <!-- CSS histogram -->
                <div v-if="histogram.length" class="pub-year-histogram mb-2">
                    <div v-for="b in histogram" :key="b.bin" class="pub-year-histogram-bar"
                         :title="histogramTitle(b)">
                        <div :style="{
                            height: (b.count / maxCount * 100) + '%',
                            background: colorMode === 'age' ? barColor(b) : 'var(--bcd-primary)',
                            borderRadius: 'var(--bcd-radius-sm)',
                            opacity: isInRange(b.bin) ? 1 : 0.25,
                            transition: 'opacity 0.2s'
                        }"></div>
                    </div>
                </div>

                <!-- Dual range slider -->
                <div class="range-slider-container" v-if="histogram.length">
                    <div class="range-slider-track"></div>
                    <div class="range-slider-fill" :style="fillStyle"></div>
                    <input type="range" class="dual-range-input"
                           :min="sliderRange.min" :max="sliderRange.max" step="1"
                           v-model.number="sliderMin"
                           @input="clampMin" @change="applyRange">
                    <input type="range" class="dual-range-input"
                           :min="sliderRange.min" :max="sliderRange.max" step="1"
                           v-model.number="sliderMax"
                           @input="clampMax" @change="applyRange">
                </div>
                <div class="d-flex justify-content-between" style="font-size:var(--bcd-font-size-chart);color:var(--bcd-text-muted);margin-top:2px;">
                    <span>{{ sliderMin }}</span>
                    <span>{{ sliderMax }}</span>
                </div>

                <!-- Legend -->
                <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mt-1">
                    <div v-if="colorMode === 'age'" style="font-size:var(--bcd-font-size-chart);color:var(--bcd-text-muted);">
                        <i class="bi bi-square-fill text-danger me-1"></i>{{ t('reports.pubYear.ageOld') }} &nbsp;
                        <i class="bi bi-square-fill text-warning me-1"></i>{{ t('reports.pubYear.ageMid') }} &nbsp;
                        <i class="bi bi-square-fill me-1" style="color:var(--bcd-primary);"></i>{{ t('reports.pubYear.ageNew') }}
                    </div>
                    <button v-if="missingCount > 0 || showMissingWhenEmpty" type="button" class="btn btn-sm"
                        :class="includeMissing ? 'btn-primary' : 'btn-outline-secondary'"
                        :disabled="missingCount <= 0" :aria-pressed="includeMissing" @click="toggleMissing">
                        {{ t('reports.usage.missingValue') }} ({{ formatCount(missingCount) }})
                    </button>
                </div>
                <slot></slot>
            </div>
        </div>
    `
});
