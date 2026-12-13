/** Shared, accessible presentation for a selectable local or external notice. */

const { defineComponent, computed, ref, watch } = Vue;
const { useI18n } = VueI18n;

export default defineComponent({
    name: 'NoticeCandidateOption',
    props: {
        candidate: { type: Object, required: true },
        mode: { type: String, default: 'button' },
        selected: { type: Boolean, default: false },
        disabled: { type: Boolean, default: false },
        inputName: { type: String, default: 'notice-candidate' },
        actionLabel: { type: String, default: '' }
    },
    emits: ['select'],
    setup(props, { emit }) {
        const { t, te, locale } = useI18n();
        const coverFailed = ref(false);
        const coverLoaded = ref(false);
        const coverIndex = ref(0);

        const data = computed(() => props.candidate.cataloging_data
            || props.candidate.record
            || props.candidate);
        const authors = computed(() => {
            const value = props.candidate.authors ?? data.value.authors;
            if (Array.isArray(value)) return value.filter(Boolean).join(', ');
            return typeof value === 'string' ? value : '';
        });
        const coverUrls = computed(() => {
            const urls = [];
            const coverImage = data.value.cover_image || props.candidate.cover_image;
            if (coverImage) {
                urls.push(/^(?:https?:|\/)/i.test(coverImage) ? coverImage : `/covers/${coverImage}`);
            }
            const remoteCover = data.value.cover_url || props.candidate.cover_url;
            if (remoteCover) urls.push(remoteCover);
            if (data.value.identifier_type !== 'issn' && !data.value.issn) {
                const isbn = String(data.value.isbn || data.value.identifier || '')
                    .replace(/^isbn:/i, '').replace(/[\s-]/g, '');
                if (/^(?:\d{9}[\dXx]|\d{13})$/.test(isbn)) {
                    urls.push(`https://covers.openlibrary.org/b/isbn/${isbn}-M.jpg?default=false`);
                }
            }
            return [...new Set(urls)];
        });
        const coverUrl = computed(() => coverFailed.value ? null : coverUrls.value[coverIndex.value] || null);
        const candidateSource = computed(() => props.candidate.source || props.candidate._source);
        const bnfCoverUrl = computed(() => candidateSource.value === 'bnf'
            ? data.value.cover_url || props.candidate.cover_url || null
            : null);
        const coverAttribution = computed(() => {
            if (!bnfCoverUrl.value || !coverLoaded.value || coverUrl.value !== bnfCoverUrl.value) return '';
            const date = new Intl.DateTimeFormat(locale.value || undefined, { dateStyle: 'medium' })
                .format(new Date());
            return t('cataloging.bnf_cover_attribution', { date });
        });
        watch(() => props.candidate.candidate_id, () => {
            coverIndex.value = 0;
            coverFailed.value = false;
            coverLoaded.value = false;
        });
        const sourceName = computed(() => {
            if (props.candidate.candidate_type === 'local') return t('cataloging.candidate_local');
            const protocol = props.candidate.catalog_protocol
                || props.candidate._catalog_protocol
                || data.value.catalog_protocol
                || data.value._catalog_protocol;
            if (candidateSource.value === 'bnf' && protocol === 'sru') {
                return t('cataloging.source_bnf_sru');
            }
            if (candidateSource.value === 'bnf' && protocol === 'z3950-intermarc') {
                return t('cataloging.source_bnf_z3950');
            }
            if (candidateSource.value === 'bnf' && protocol === 'z3950-unimarc') {
                return t('cataloging.source_bnf_z3950_unimarc');
            }
            if (candidateSource.value === 'sudoc' && protocol === 'z3950-sudoc') {
                return t('cataloging.source_sudoc_z3950');
            }
            if (candidateSource.value === 'sudoc' && protocol === 'sru') {
                return t('cataloging.source_sudoc_sru');
            }
            if (protocol && protocol.startsWith('z3950-') && candidateSource.value) {
                const z3950LabelKey = `cataloging.source_${candidateSource.value}_z3950`;
                return typeof te === 'function' && te(z3950LabelKey)
                    ? t(z3950LabelKey)
                    : t(`cataloging.source_${candidateSource.value}`);
            }
            return candidateSource.value ? t(`cataloging.source_${candidateSource.value}`) : '';
        });
        const matchedSources = computed(() => (props.candidate.matched_sources || [])
            .map(source => t(`cataloging.source_${source}`))
            .filter(Boolean));
        const handleImageLoad = () => { coverLoaded.value = true; };
        const handleImageError = () => {
            coverLoaded.value = false;
            if (coverIndex.value + 1 < coverUrls.value.length) {
                coverIndex.value += 1;
                return;
            }
            coverFailed.value = true;
        };
        const select = () => emit('select', props.candidate);

        return {
            t, data, authors, coverUrl, coverLoaded, coverAttribution, sourceName, matchedSources,
            handleImageLoad, handleImageError, select
        };
    },
    template: `
        <label v-if="mode === 'radio'"
            :class="['border rounded p-2 d-flex gap-2 align-items-start', selected ? 'border-primary bg-light' : '']">
            <input class="form-check-input mt-1 flex-shrink-0" type="radio"
                :name="inputName" :value="candidate.candidate_id" :checked="selected"
                :disabled="disabled" @change="select" />
            <span class="d-inline-block position-relative overflow-hidden rounded bg-light flex-shrink-0"
                style="width:3rem;aspect-ratio:3 / 4" data-testid="candidate-cover-frame">
                <span v-if="!coverLoaded" class="position-absolute top-0 start-0 w-100 h-100 d-flex align-items-center justify-content-center text-muted"
                    data-testid="candidate-cover-placeholder" role="img" :aria-label="t('cataloging.cover_preview')">
                    <i class="bi bi-book-half" aria-hidden="true"></i>
                </span>
                <img v-if="coverUrl" :src="coverUrl" :alt="''"
                    class="position-absolute top-0 start-0 w-100 h-100 rounded object-fit-contain"
                    :class="{ invisible: !coverLoaded }"
                    data-testid="candidate-cover-image" @load="handleImageLoad" @error="handleImageError" />
            </span>
            <span class="flex-grow-1">
                <span class="fw-semibold">{{ candidate.title || data.title }}</span>
                <span v-if="authors" class="text-muted"> · {{ authors }}</span>
                <span v-if="candidate.publication_year || data.publication_year" class="text-muted">
                    · {{ candidate.publication_year || data.publication_year }}
                </span>
                <span class="small d-block text-muted">
                    <span>{{ sourceName }}</span>
                    <span v-if="candidate.local_copies !== undefined"> · {{ t('cataloging.copies_count', { count: candidate.local_copies }) }}</span>
                    <span v-if="matchedSources.length"> · {{ matchedSources.join(', ') }}</span>
                    <slot name="details" :candidate="candidate" />
                </span>
                <span v-if="coverAttribution" class="small d-block text-muted" data-testid="bnf-cover-attribution">
                    {{ coverAttribution }}
                </span>
            </span>
            <slot name="trailing" :candidate="candidate" />
        </label>
        <button v-else type="button"
            :class="['btn text-start p-2', selected ? 'btn-primary' : 'btn-outline-secondary']"
            :disabled="disabled" @click="select">
            <span class="d-flex align-items-center gap-3">
                <span class="d-inline-block position-relative overflow-hidden rounded bg-light flex-shrink-0"
                    style="width:3rem;aspect-ratio:3 / 4" data-testid="candidate-cover-frame">
                    <span v-if="!coverLoaded" class="position-absolute top-0 start-0 w-100 h-100 d-flex align-items-center justify-content-center text-muted"
                        data-testid="candidate-cover-placeholder" role="img" :aria-label="t('cataloging.cover_preview')">
                        <i class="bi bi-book-half" aria-hidden="true"></i>
                    </span>
                    <img v-if="coverUrl" :src="coverUrl" :alt="''"
                        class="position-absolute top-0 start-0 w-100 h-100 rounded object-fit-contain"
                        :class="{ invisible: !coverLoaded }"
                        data-testid="candidate-cover-image" @load="handleImageLoad" @error="handleImageError" />
                </span>
                <span class="flex-grow-1">
                    <span class="d-block fw-semibold">{{ candidate.title || data.title }}</span>
                    <span v-if="authors" class="d-block small text-muted">{{ authors }}</span>
                    <span v-if="candidate.publisher || data.publisher || candidate.publication_year || data.publication_year"
                        class="d-block small text-muted">
                        {{ [candidate.publisher || data.publisher, candidate.publication_year || data.publication_year].filter(Boolean).join(' · ') }}
                    </span>
                    <span class="d-block small text-muted">
                        {{ sourceName }}
                        <span v-if="candidate.local_copies !== undefined"> · {{ t('cataloging.copies_count', { count: candidate.local_copies }) }}</span>
                        <span v-if="matchedSources.length"> · {{ matchedSources.join(', ') }}</span>
                        <slot name="details" :candidate="candidate" />
                    </span>
                    <span v-if="coverAttribution" class="small d-block text-muted" data-testid="bnf-cover-attribution">
                        {{ coverAttribution }}
                    </span>
                </span>
                <span class="btn btn-sm" :class="selected ? 'btn-light' : 'btn-primary'">
                    {{ actionLabel || t('cataloging.select_candidate') }}
                </span>
            </span>
        </button>
    `
});
