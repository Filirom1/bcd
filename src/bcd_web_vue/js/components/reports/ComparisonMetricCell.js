/** Compact period A / period B / B − A display for a usage metric. */

const { defineComponent } = Vue;

export default defineComponent({
    name: 'ComparisonMetricCell',
    props: {
        currentValue: { type: String, required: true },
        previousValue: { type: String, required: true },
        differenceValue: { type: String, required: true },
        currentLabel: { type: String, required: true },
        previousLabel: { type: String, required: true },
        differenceLabel: { type: String, required: true },
    },
    template: `
        <div class="usage-comparison-cell">
            <span class="usage-comparison-cell__period" :title="currentLabel">A</span>
            <span class="usage-comparison-cell__value">{{ currentValue }}</span>
            <span class="usage-comparison-cell__period" :title="previousLabel">B</span>
            <span class="usage-comparison-cell__value">{{ previousValue }}</span>
            <span class="usage-comparison-cell__period" :title="differenceLabel">Δ</span>
            <span class="usage-comparison-cell__value">{{ differenceValue }}</span>
        </div>
    `,
});
