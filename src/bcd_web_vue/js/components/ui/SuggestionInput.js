/**
 * Free-text input with suggestions matched independently of accents, case and whitespace.
 */
import { normalizeSuggestionText } from '../../utils/domain.js';

const { defineComponent, ref, computed, watch, onMounted, onUnmounted } = Vue;

export default defineComponent({
    name: 'SuggestionInput',
    inheritAttrs: false,
    props: {
        modelValue: { type: [String, Number], default: '' },
        options: { type: Array, default: () => [] },
        optionsLoader: { type: Function, default: null },
        portal: { type: Boolean, default: false }
    },
    emits: ['update:modelValue'],
    setup(props, { emit, expose }) {
        const query = ref(String(props.modelValue ?? ''));
        const open = ref(false);
        const activeIndex = ref(-1);
        const input = ref(null);
        const dropdown = ref(null);
        const dropdownPosition = ref({});
        const remoteOptions = ref([]);
        let optionsRequestId = 0;
        let optionsRequestTimer = null;
        expose({ focus: () => input.value?.focus() });
        const updateDropdownPosition = () => {
            if (!props.portal || !input.value) return;
            const rect = input.value.getBoundingClientRect();
            dropdownPosition.value = {
                position: 'fixed', top: `${rect.bottom + 4}px`, left: `${rect.left}px`,
                width: `${rect.width}px`, zIndex: 1060
            };
        };
        const choices = computed(() => {
            const options = [...props.options, ...remoteOptions.value];
            const seen = new Set();
            return options.map(option => typeof option === 'object' && option !== null
                ? { value: String(option.value ?? option.label ?? option.key ?? ''), label: String(option.label ?? option.value ?? option.key ?? '') }
                : { value: String(option), label: String(option) })
                .filter(option => {
                    if (!option.value || seen.has(option.value)) return false;
                    seen.add(option.value);
                    return true;
                });
        });
        const matches = computed(() => {
            const normalizedQuery = normalizeSuggestionText(query.value);
            if (!normalizedQuery) return choices.value.slice(0, 8);
            return choices.value
                .filter(option => normalizeSuggestionText(option.label).includes(normalizedQuery))
                .slice(0, 8);
        });
        watch(() => props.modelValue, value => { query.value = String(value ?? ''); });
        const loadOptions = value => {
            if (!props.optionsLoader) return;
            optionsRequestId += 1;
            const requestId = optionsRequestId;
            if (optionsRequestTimer !== null) clearTimeout(optionsRequestTimer);
            optionsRequestTimer = setTimeout(async () => {
                optionsRequestTimer = null;
                try {
                    const loaded = await props.optionsLoader(value);
                    if (requestId === optionsRequestId) {
                        remoteOptions.value = Array.isArray(loaded) ? loaded : [];
                    }
                } catch (error) {
                    if (requestId === optionsRequestId) {
                        console.error('Suggestion options failed', error);
                    }
                }
            }, 120);
        };
        const syncModel = (value) => {
            query.value = value;
            emit('update:modelValue', value);
        };
        const select = (option) => {
            syncModel(option.value);
            open.value = false;
            activeIndex.value = -1;
        };
        const onInput = (event) => {
            syncModel(event.target.value);
            open.value = true;
            activeIndex.value = -1;
            updateDropdownPosition();
            loadOptions(event.target.value);
        };
        const onFocus = () => {
            open.value = true;
            updateDropdownPosition();
            loadOptions(query.value);
        };
        const onKeydown = (event) => {
            if (event.key === 'Escape') { open.value = false; activeIndex.value = -1; return; }
            if (event.key === 'ArrowDown' && matches.value.length) {
                event.preventDefault(); open.value = true;
                activeIndex.value = Math.min(activeIndex.value + 1, matches.value.length - 1);
            } else if (event.key === 'ArrowUp' && matches.value.length) {
                event.preventDefault();
                activeIndex.value = Math.max(activeIndex.value - 1, 0);
            } else if (event.key === 'Enter' && open.value && activeIndex.value >= 0) {
                event.preventDefault(); select(matches.value[activeIndex.value]);
            }
        };
        const onDocumentPointerDown = (event) => {
            if (!input.value?.parentElement?.contains(event.target) && !dropdown.value?.contains(event.target)) {
                open.value = false;
            }
        };
        onMounted(() => {
            document.addEventListener('pointerdown', onDocumentPointerDown);
            if (props.portal) {
                window.addEventListener('resize', updateDropdownPosition);
                window.addEventListener('scroll', updateDropdownPosition, true);
            }
        });
        onUnmounted(() => {
            optionsRequestId += 1;
            if (optionsRequestTimer !== null) clearTimeout(optionsRequestTimer);
            document.removeEventListener('pointerdown', onDocumentPointerDown);
            window.removeEventListener('resize', updateDropdownPosition);
            window.removeEventListener('scroll', updateDropdownPosition, true);
        });
        return { query, open, activeIndex, input, dropdown, dropdownPosition, matches, onInput, onFocus, onKeydown, select };
    },
    template: `
        <div class="position-relative suggestion-input flex-grow-1" style="min-width: 0">
            <input ref="input" type="text" v-bind="$attrs" :value="query" autocomplete="off"
                role="combobox" :aria-expanded="open && matches.length > 0" aria-autocomplete="list"
                @input="onInput" @focus="onFocus" @keydown="onKeydown" />
            <teleport v-if="portal" to="body">
                <div v-if="open && matches.length" ref="dropdown" class="w-100 bg-white border rounded shadow-sm"
                    :style="[dropdownPosition, { maxHeight: '16rem', overflowY: 'auto' }]" role="listbox">
                    <button v-for="(option, index) in matches" :key="option.value" type="button"
                        class="btn btn-link text-start text-decoration-none text-body w-100 rounded-0 px-2 py-1"
                        :class="{ 'bg-light': index === activeIndex }" role="option"
                        @click="select(option)" @mouseenter="activeIndex = index">
                        {{ option.label }}
                    </button>
                </div>
            </teleport>
            <div v-if="!portal && open && matches.length" ref="dropdown"
                class="position-absolute w-100 bg-white border rounded shadow-sm mt-1"
                style="max-height: 16rem; overflow-y: auto; z-index: 1060" role="listbox">
                <button v-for="(option, index) in matches" :key="option.value" type="button"
                    class="btn btn-link text-start text-decoration-none text-body w-100 rounded-0 px-2 py-1"
                    :class="{ 'bg-light': index === activeIndex }" role="option"
                    @click="select(option)" @mouseenter="activeIndex = index">
                    {{ option.label }}
                </button>
            </div>
        </div>
    `
});
