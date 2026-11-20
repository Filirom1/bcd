/**
 * Progressive multi-provider cover chooser for editing a catalog notice.
 */
const { defineComponent, ref, computed, watch, nextTick, onUnmounted } = Vue;
const { useI18n } = VueI18n;
import { apiClient } from '../../api/client.js';

const PROVIDER_ORDER = [
    'custom_url', 'amazon', 'openlibrary', 'google_books', 'geobib', 'bnf'
];

function emptyProvider(source) {
    return {
        source,
        status: 'pending',
        imageStatus: null,
        imageUrls: [],
        imageIndex: 0
    };
}

export default defineComponent({
    name: 'CoverPickerModal',
    props: {
        open: { type: Boolean, default: false },
        recordId: { type: [Number, String], required: true }
    },
    emits: ['close', 'select'],
    setup(props, { emit }) {
        const { t, locale } = useI18n();
        const providers = ref(PROVIDER_ORDER.map(emptyProvider));
        const visibleProviders = computed(() => providers.value.filter(provider => provider.status !== 'disabled'));
        const identifier = ref('');
        const loading = ref(false);
        const lookupFailed = ref(false);
        const dialog = ref(null);
        const abortController = ref(null);

        const resetProviders = () => {
            providers.value = PROVIDER_ORDER.map(emptyProvider);
            identifier.value = '';
            lookupFailed.value = false;
        };

        const applyProvider = event => {
            if (event.identifier) identifier.value = event.identifier;
            const index = providers.value.findIndex(provider => provider.source === event.source);
            if (index < 0) return;
            const previous = providers.value[index];
            const imageUrls = event.status === 'candidate'
                ? [event.cover_url, ...(event.fallback_urls || [])].filter(Boolean)
                : [];
            const unchangedImages = previous.imageUrls.length === imageUrls.length
                && previous.imageUrls.every((url, urlIndex) => url === imageUrls[urlIndex]);
            providers.value[index] = {
                ...previous,
                status: event.status,
                imageUrls,
                imageIndex: unchangedImages ? previous.imageIndex : 0,
                imageStatus: imageUrls.length
                    ? (unchangedImages ? previous.imageStatus : 'loading')
                    : null
            };
        };

        const startLookup = async () => {
            resetProviders();
            loading.value = true;
            abortController.value?.abort();
            const controller = new AbortController();
            abortController.value = controller;
            try {
                const result = await apiClient.postEventStream(
                    `/catalog/records/${props.recordId}/cover-options/stream`,
                    {},
                    {},
                    {
                        signal: controller.signal,
                        skipGlobalLoading: true,
                        onEvent: applyProvider
                    }
                );
                identifier.value = result.identifier;
                for (const provider of result.providers || []) applyProvider(provider);
            } catch (error) {
                if (error?.name !== 'AbortError') {
                    lookupFailed.value = true;
                    providers.value.forEach(provider => {
                        if (provider.status === 'pending') provider.status = 'error';
                    });
                }
            } finally {
                if (abortController.value === controller) {
                    loading.value = false;
                    abortController.value = null;
                }
            }
        };

        const close = () => {
            abortController.value?.abort();
            emit('close');
        };

        const markImageLoaded = provider => {
            provider.imageStatus = 'loaded';
        };

        const markImageFailed = provider => {
            if (provider.imageIndex + 1 < provider.imageUrls.length) {
                provider.imageIndex += 1;
                provider.imageStatus = 'loading';
                return;
            }
            provider.imageStatus = 'failed';
            provider.status = 'error';
        };

        const select = provider => {
            if (provider.imageStatus !== 'loaded' || !identifier.value) return;
            emit('select', {
                source: provider.source,
                identifier: identifier.value,
                cover_url: provider.imageUrls[provider.imageIndex],
                retrieved_at: provider.source === 'bnf' ? new Date().toISOString() : null
            });
            close();
        };

        watch(() => props.open, async isOpen => {
            if (!isOpen) {
                abortController.value?.abort();
                return;
            }
            await nextTick();
            dialog.value?.focus();
            startLookup();
        }, { immediate: true });

        onUnmounted(() => abortController.value?.abort());

        return {
            providers,
            visibleProviders,
            identifier,
            loading,
            lookupFailed,
            dialog,
            close,
            markImageLoaded,
            markImageFailed,
            select,
            imageUrl: provider => provider.imageUrls[provider.imageIndex] || '',
            providerLabel: source => t(`cataloging.cover_provider_${source}`),
            providerAttribution: provider => {
                if (provider.source !== 'bnf' || provider.imageStatus !== 'loaded') return '';
                const date = new Intl.DateTimeFormat(locale.value || undefined, {
                    dateStyle: 'medium'
                }).format(new Date());
                return t('cataloging.bnf_cover_attribution', { date });
            },
            statusLabel: provider => {
                if (provider.imageStatus === 'loaded') return t('cataloging.cover_provider_available');
                if (provider.imageStatus === 'loading') return t('cataloging.cover_provider_loading_image');
                if (provider.imageStatus === 'failed') return t('cataloging.cover_provider_image_error');
                return t(`cataloging.cover_provider_${provider.status}`);
            }
        };
    },
    template: `
        <teleport to="body">
        <div v-if="open" class="cover-picker-overlay" @keydown.esc.stop.prevent="close">
            <div class="modal-backdrop show modal-priority-backdrop" @click="close"></div>
            <div class="modal d-block modal-priority" role="dialog" aria-modal="true"
                aria-labelledby="cover-picker-title" tabindex="-1" ref="dialog">
                <div class="modal-dialog modal-dialog-centered modal-lg modal-dialog-scrollable">
                    <div class="modal-content">
                        <div class="modal-header">
                            <h2 id="cover-picker-title" class="modal-title fs-5">
                                {{ $t('cataloging.choose_cover_title') }}
                            </h2>
                            <button type="button" class="btn-close" :aria-label="$t('common.close')"
                                data-testid="cover-picker-close" @click="close"></button>
                        </div>
                        <div class="modal-body" aria-live="polite">
                            <p class="text-muted small">{{ $t('cataloging.choose_cover_help') }}</p>
                            <div v-if="lookupFailed" class="alert alert-warning" role="status">
                                {{ $t('cataloging.cover_lookup_failed') }}
                            </div>
                            <div class="list-group" data-testid="cover-provider-list">
                                <div v-for="provider in visibleProviders" :key="provider.source"
                                    class="list-group-item d-flex align-items-center gap-3"
                                    :data-provider="provider.source"
                                    :data-testid="'cover-provider-' + provider.source">
                                    <div class="border rounded bg-light flex-shrink-0 d-flex align-items-center justify-content-center"
                                        style="width:5rem;height:6.5rem;">
                                        <img v-if="imageUrl(provider)" :src="imageUrl(provider)"
                                            :alt="$t('cataloging.cover_provider_preview_alt', { provider: providerLabel(provider.source) })"
                                            class="w-100 h-100 rounded" style="object-fit:contain;"
                                            @load="markImageLoaded(provider)"
                                            @error="markImageFailed(provider)" />
                                        <i v-else class="bi bi-book-half fs-2 text-muted" aria-hidden="true"></i>
                                    </div>
                                    <div class="flex-grow-1 min-w-0">
                                        <div class="fw-semibold">{{ providerLabel(provider.source) }}</div>
                                        <div class="small text-muted" :data-testid="'cover-provider-status-' + provider.source">
                                            {{ statusLabel(provider) }}
                                        </div>
                                        <div v-if="providerAttribution(provider)" class="small text-muted"
                                            data-testid="bnf-cover-attribution">
                                            {{ providerAttribution(provider) }}
                                        </div>
                                    </div>
                                    <button type="button" class="btn btn-sm btn-outline-primary flex-shrink-0"
                                        :disabled="provider.imageStatus !== 'loaded'"
                                        :data-testid="'select-cover-' + provider.source"
                                        @click="select(provider)">
                                        {{ $t('cataloging.use_this_cover') }}
                                    </button>
                                </div>
                            </div>
                            <div v-if="loading" class="small text-muted mt-3" role="status">
                                <span class="spinner-border spinner-border-sm me-2" aria-hidden="true"></span>
                                {{ $t('cataloging.cover_providers_searching') }}
                            </div>
                        </div>
                        <div class="modal-footer">
                            <button type="button" class="btn btn-secondary" @click="close">
                                {{ $t('common.cancel') }}
                            </button>
                        </div>
                    </div>
                </div>
            </div>
        </div>
        </teleport>
    `
});
