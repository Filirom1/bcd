/** Shared segmented status stepper used by multi-stage workflows. */

const { defineComponent } = Vue;

export default defineComponent({
    name: 'WorkflowStatusStepper',
    props: {
        steps: { type: Array, default: () => [] },
        groupLabel: { type: String, required: true },
        compact: { type: Boolean, default: false }
    },
    emits: ['step-action'],
    methods: {
        stepClass(status) {
            return ['active', 'searching'].includes(status) ? 'btn-primary' : 'btn-outline-secondary';
        },
        compactClass(status) {
            return {
                active: 'border-primary text-primary',
                searching: 'border-primary text-primary',
                complete: 'border-success text-success',
                found: 'border-success text-success',
                error: 'border-danger text-danger',
                disabled: 'border-danger text-danger',
                not_found: 'border-warning text-warning'
            }[status] || 'border-secondary text-secondary';
        },
        statusIcon(status) {
            return {
                found: 'bi-check-circle-fill',
                complete: 'bi-check-circle-fill',
                error: 'bi-exclamation-circle-fill',
                disabled: 'bi-exclamation-triangle-fill',
                not_found: 'bi-search',
                waiting: 'bi-hourglass-split',
                skipped: 'bi-dash-circle'
            }[status] || 'bi-dash-circle';
        }
    },
    template: `
        <div v-if="compact" class="d-flex flex-wrap align-items-center gap-1" role="group" :aria-label="groupLabel">
            <span v-for="step in steps" :key="step.id" data-testid="workflow-step"
                :class="['d-inline-flex align-items-center gap-1 rounded-pill border bg-white px-2 py-1 small', compactClass(step.status)]"
                :title="step.detail || step.label"
                :aria-label="step.detail ? step.label + ': ' + step.detail : step.label">
                <span v-if="step.status === 'searching'" class="spinner-border spinner-border-sm" style="width:.7rem;height:.7rem" aria-hidden="true"></span>
                <i v-else :class="['bi', statusIcon(step.status)]" aria-hidden="true"></i>
                <span>{{ step.label }}</span>
                <span v-if="step.count !== undefined" class="opacity-75" data-testid="workflow-step-count">({{ step.count }})</span>
                <button v-if="step.actionLabel" type="button" class="btn btn-sm btn-link p-0 ms-1"
                    :aria-label="step.actionLabel" :title="step.actionLabel"
                    @click="$emit('step-action', step.id)">
                    <i :class="['bi', step.actionIcon || 'bi-skip-forward']" aria-hidden="true"></i>
                </button>
            </span>
        </div>
        <div v-else class="cataloging-stepper btn-group btn-group-sm d-flex w-100" role="group" :aria-label="groupLabel">
            <button v-for="step in steps" :key="step.id" type="button"
                :class="['btn flex-fill', stepClass(step.status)]"
                :title="step.detail || step.label"
                :aria-label="step.detail ? step.label + ': ' + step.detail : step.label"
                :disabled="step.disabled !== false"
                @click="$emit('step-action', step.id)">
                <i v-if="step.status !== 'searching'" :class="['bi', step.icon || 'bi-circle', 'me-1']" aria-hidden="true"></i>
                <span v-else class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>
                {{ step.label }}
            </button>
        </div>
    `
});
