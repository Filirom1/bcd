/**
 * Shared search-progress presentation for cataloging and bulk enrichment.
 * Provider chips and controls remain caller-specific; panel framing is shared.
 */

const { defineComponent } = Vue;
const { useI18n } = VueI18n;
import WorkflowStatusStepper from './WorkflowStatusStepper.js';

export default defineComponent({
    name: 'SearchProgressPanel',
    components: { WorkflowStatusStepper },

    props: {
        busy: { type: Boolean, default: true },
        steps: { type: Array, default: () => [] },
        warning: { type: Boolean, default: false },
        description: { type: String, default: '' },
        stepperTestId: { type: String, default: 'search-progress-stepper' }
    },

    emits: ['step-action'],

    setup() {
        const { t } = useI18n();
        return { t };
    },

    template: `
        <div class="border rounded-3 bg-light px-2 py-2">
            <div class="d-flex flex-wrap align-items-center gap-2">
                <span class="d-inline-flex align-items-center gap-1 small fw-semibold text-nowrap">
                    <i class="bi bi-search text-primary" aria-hidden="true"></i>
                    {{ t('cataloging.search_status_title') }}
                </span>
                <span :class="['badge rounded-pill', busy ? 'text-bg-primary' : 'text-bg-success']">
                    <span v-if="busy" class="spinner-border spinner-border-sm me-1"
                        style="width:.65rem;height:.65rem" aria-hidden="true"></span>
                    <i v-else class="bi bi-check-circle-fill me-1" aria-hidden="true"></i>
                    {{ t(busy ? 'cataloging.external_searching' : 'cataloging.external_search_complete') }}
                </span>
                <WorkflowStatusStepper
                    v-if="steps.length"
                    class="ms-auto"
                    :data-testid="stepperTestId"
                    :steps="steps"
                    :compact="true"
                    :group-label="t('cataloging.search_status_title')"
                    @step-action="$emit('step-action', $event)" />
            </div>

            <p v-if="description" class="small text-muted mb-0 mt-2">{{ description }}</p>

            <div v-if="$slots.providers" class="mt-2" data-testid="search-progress-providers">
                <slot name="providers" />
            </div>

            <div v-if="warning" class="alert alert-warning py-1 px-2 mt-2 mb-0 small"
                role="status" data-testid="search-provider-warning">
                <i class="bi bi-exclamation-triangle me-1" aria-hidden="true"></i>
                {{ t('cataloging.provider_unavailable_warning') }}
            </div>

            <div v-if="$slots.actions" class="d-flex justify-content-end mt-2">
                <slot name="actions" />
            </div>
        </div>
    `
});
