/** Chronological endpoints, a shared-scale sparkline, and the change value. */

const { computed, defineComponent, ref } = Vue;

export default defineComponent({
    name: 'ComparisonMetricCell',
    props: {
        olderValue: { type: String, required: true },
        newerValue: { type: String, required: true },
        differenceValue: { type: String, required: true },
        differenceLabel: { type: String, required: true },
        trendPoints: { type: Array, default: () => [] },
        trendLabel: { type: String, default: '' },
        trendScaleMax: { type: Number, default: 1 },
    },
    setup(props) {
        const hoveredPointIndex = ref(-1);
        const sparkline = computed(() => {
            const values = props.trendPoints.filter(point => Number.isFinite(point.value));
            if (values.length < 2) return [];
            const maximum = Math.max(props.trendScaleMax, 1);
            return values.map((point, index) => ({
                ...point,
                x: 2 + index * 60 / (values.length - 1),
                y: 21 - Math.min(1, Math.max(0, point.value / maximum)) * 18,
            }));
        });
        const sparklinePoints = computed(() => sparkline.value.map(point => `${point.x},${point.y}`).join(' '));
        const hoveredPoint = computed(() => sparkline.value[hoveredPointIndex.value] || null);
        const updateHoveredPoint = event => {
            const bounds = event.currentTarget.getBoundingClientRect();
            if (!bounds.width) return;
            const pointerX = ((event.clientX - bounds.left) / bounds.width) * 64;
            hoveredPointIndex.value = sparkline.value.reduce(
                (nearestIndex, point, index, points) =>
                    Math.abs(point.x - pointerX) < Math.abs(points[nearestIndex].x - pointerX)
                        ? index : nearestIndex,
                0,
            );
        };
        const clearHoveredPoint = () => { hoveredPointIndex.value = -1; };
        const focusSparkline = () => {
            if (hoveredPointIndex.value < 0) hoveredPointIndex.value = 0;
        };
        const moveFocusedPoint = event => {
            if (!['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
            event.preventDefault();
            const delta = event.key === 'ArrowRight' ? 1 : -1;
            hoveredPointIndex.value = Math.min(
                sparkline.value.length - 1,
                Math.max(0, (hoveredPointIndex.value < 0 ? 0 : hoveredPointIndex.value) + delta),
            );
        };
        return {
            sparkline,
            sparklinePoints,
            hoveredPoint,
            updateHoveredPoint,
            clearHoveredPoint,
            focusSparkline,
            moveFocusedPoint,
        };
    },
    template: `
        <div class="usage-comparison-cell">
            <div class="usage-comparison-cell__timeline">
                <span class="usage-comparison-cell__value">{{ olderValue }}</span>
                <div v-if="sparkline.length" class="usage-comparison-cell__trend-wrap">
                    <svg class="usage-comparison-cell__trend" viewBox="0 0 64 24" preserveAspectRatio="none"
                        role="img" :aria-label="trendLabel" tabindex="0"
                        @pointermove="updateHoveredPoint" @pointerleave="clearHoveredPoint"
                        @focus="focusSparkline" @blur="clearHoveredPoint" @keydown="moveFocusedPoint">
                        <rect class="usage-comparison-cell__trend-hit-area" width="64" height="24" />
                        <polyline :points="sparklinePoints" />
                        <line v-if="hoveredPoint" class="usage-comparison-cell__trend-cursor"
                            :x1="hoveredPoint.x" y1="0" :x2="hoveredPoint.x" y2="24" />
                        <circle v-for="(point, index) in sparkline" :key="index"
                            :cx="point.x" :cy="point.y" r="0.3" pointer-events="none">
                            <title>{{ point.label }}</title>
                        </circle>
                        <circle v-if="hoveredPoint" class="usage-comparison-cell__trend-highlight"
                            :cx="hoveredPoint.x" :cy="hoveredPoint.y" r="0.45" pointer-events="none" />
                    </svg>
                    <span v-if="hoveredPoint" class="usage-comparison-cell__trend-tooltip" role="tooltip">
                        {{ hoveredPoint.label }}
                    </span>
                </div>
                <span class="usage-comparison-cell__value">{{ newerValue }}</span>
                <div class="usage-comparison-cell__delta">
                    <span class="usage-comparison-cell__period" :title="differenceLabel">Δ</span>
                    <span class="usage-comparison-cell__value">{{ differenceValue }}</span>
                </div>
            </div>
        </div>
    `,
});
