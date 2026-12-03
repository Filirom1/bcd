/**
 * BibliographicFields Component
 *
 * Single source of truth for the bibliographic record field layout, used by:
 *   - RecordDetail.js  (book detail view + inline edit)
 *   - BibliographicForm.js (cataloging: new record + edit)
 *
 * Layout: clear sections, each field is a horizontal row with the label aligned
 * left and the control aligned right (Bootstrap grid, no custom CSS).
 *
 * Binding: v-model on a plain object holding the 21 editable fields. Array fields
 * (authors, illustrators, keywords) are stored as arrays in the model and edited
 * as comma-separated text here, so both callers can pass/receive arrays.
 */

const { defineComponent, computed, nextTick, onMounted, ref, watch } = Vue;
const { useI18n } = VueI18n;
import { AUDIENCE_VALUES, BINDING_TYPE_VALUES, parseCsv } from '../../utils/domain.js';
import SuggestionInput from '../ui/SuggestionInput.js';

export default defineComponent({
    name: 'BibliographicFields',
    components: { SuggestionInput },

    props: {
        // The bibliographic form object (mutated in place via v-model).
        modelValue: { type: Object, required: true },
        // Edit mode -> real controls; otherwise read-only plaintext.
        editMode: { type: Boolean, default: true },
        // { field: message } for edit-mode validation feedback.
        errors: { type: Object, default: () => ({}) },
        fieldMaxLength: { type: Function, default: () => null },
        // App settings, used for medium_type / language suggestions.
        settings: { type: Object, default: null },
        // Hide series_number (periodicals in view mode).
        hideSeriesNumber: { type: Boolean, default: false },
        // Focus the ISBN/ISSN field when cataloging advances to this form.
        focusIsbn: { type: Boolean, default: false }
    },

    emits: ['update:modelValue'],

    setup(props, { emit, slots }) {
        const { t } = useI18n();

        const form = computed(() => props.modelValue);
        const isbnInput = ref(null);
        const hasBasicInfoAside = computed(() => Boolean(slots['basic-info-aside']));
        const set = (key, value) => emit('update:modelValue', { ...props.modelValue, [key]: value });


        // Keep the unparsed text while editing; parsing on each keystroke removes
        // trailing spaces and commas needed to enter the next value.
        const csvKeys = ['authors', 'illustrators', 'keywords'];
        const csvText = (value) => Array.isArray(value) ? value.join(', ') : (value || '');
        const csvDrafts = Object.fromEntries(csvKeys.map(key => [key, ref(csvText(props.modelValue[key]))]));
        const csvFocused = Object.fromEntries(csvKeys.map(key => [key, ref(false)]));
        csvKeys.forEach(key => watch(
            () => props.modelValue[key],
            value => {
                if (!csvFocused[key].value) csvDrafts[key].value = csvText(value);
            }
        ));
        const csvField = (key) => computed({
            get: () => csvDrafts[key].value,
            set: (value) => {
                csvDrafts[key].value = value;
                set(key, parseCsv(value));
            }
        });
        const handleCsvBlur = (key) => {
            const values = parseCsv(csvDrafts[key].value);
            csvDrafts[key].value = values.join(', ');
            csvFocused[key].value = false;
            set(key, values);
        };
        const handleCsvFocus = (key) => {
            csvFocused[key].value = true;
        };
        const authorsText = csvField('authors');
        const illustratorsText = csvField('illustrators');
        const keywordsText = csvField('keywords');

        const audienceOptions = AUDIENCE_VALUES.map(value => ({ value, label: t(`bibliographic.audience_${value}`) }));
        const bindingTypeOptions = BINDING_TYPE_VALUES.map(value => ({ value, label: t(`bibliographic.binding_${value}`) }));
        const mediumTypeSuggestions = computed(() => parseCsv(props.settings?.catalog_medium_types));
        const levelSuggestions = computed(() => parseCsv(props.settings?.catalog_levels));
        const languageSuggestions = computed(() => parseCsv(props.settings?.catalog_languages));

        const hasValue = (key) => {
            const value = form.value[key];
            return Array.isArray(value) ? value.length > 0 : value !== null && value !== undefined && value !== '';
        };

        const labelFor = (opts, value) => {
            const found = opts.find(o => o.value === value);
            return found ? found.label : (value || '');
        };
        const getLanguageDisplay = computed(() => {
            return form.value.language || ''; 
        });

        onMounted(() => {
            if (props.focusIsbn) nextTick(() => isbnInput.value?.focus());
        });

        return {
            form, set, authorsText, illustratorsText, keywordsText, handleCsvFocus, handleCsvBlur,
            audienceOptions, bindingTypeOptions, mediumTypeSuggestions, levelSuggestions, languageSuggestions,
            hasValue, labelFor, getLanguageDisplay, hasBasicInfoAside, isbnInput, t
        };
    },

    // A horizontal row: label left (col-sm-3), control right (col-sm-9).
    // Read-only mode uses .form-control-plaintext so alignment matches edit mode.
    template: `
        <div class="biblio-fields">
          <!-- Basic Information -->
          <h6 class="border-bottom pb-2 mb-3">
            <i class="bi bi-info-circle me-2"></i>{{ t('bibliographic.section_basic_info') }}
          </h6>

          <div class="row g-3" data-testid="basic-information-layout">
            <div :class="hasBasicInfoAside ? 'col-lg-9' : 'col-12'">
              <slot name="basic-info-message"></slot>

              <div class="row mb-2 align-items-center" v-if="editMode || hasValue('title')">
                <label class="col-sm-3 col-form-label fw-bold">
                  {{ t('bibliographic.title') }} <span v-if="editMode" class="text-danger">*</span>
                </label>
                <div class="col-sm-9">
                  <input type="text" name="title" v-model="form.title"
                    :maxlength="fieldMaxLength('title') || undefined"
                    :class="editMode ? 'form-control' : 'form-control-plaintext fw-bold'"
                    :readonly="!editMode" :placeholder="!editMode ? '—' : ''" @input="set('title', form.title)" />
                  <div v-if="editMode && errors.title" class="invalid-feedback d-block" data-testid="error-title">{{ errors.title }}</div>
                </div>
              </div>

              <div class="row mb-2 align-items-center" v-if="editMode || hasValue('subtitle')">
                <label class="col-sm-3 col-form-label fw-bold">{{ t('bibliographic.subtitle') }}</label>
                <div class="col-sm-9">
                  <input type="text" name="subtitle" v-model="form.subtitle"
                    :maxlength="fieldMaxLength('subtitle') || undefined"
                    :class="editMode ? 'form-control' : 'form-control-plaintext fst-italic'"
                    :readonly="!editMode" :placeholder="!editMode ? '—' : ''" @input="set('subtitle', form.subtitle)" />
                  <div v-if="editMode && errors.subtitle" class="invalid-feedback d-block">{{ errors.subtitle }}</div>
                </div>
              </div>

              <div class="row mb-2 align-items-center" v-if="editMode || hasValue('isbn')">
                <label class="col-sm-3 col-form-label fw-bold">{{ t('bibliographic.isbn') }}</label>
                <div class="col-sm-9">
                  <input ref="isbnInput" data-testid="isbn-input" type="text" v-model="form.isbn" maxlength="17"
                    :class="editMode ? 'form-control font-monospace' : 'form-control-plaintext font-monospace'"
                    :readonly="!editMode" :placeholder="!editMode ? '—' : t('bibliographic.placeholder_isbn')" @input="set('isbn', form.isbn)" />
                </div>
              </div>
            </div>

            <aside v-if="hasBasicInfoAside" class="col-lg-3 align-self-start pt-0" data-testid="basic-info-aside">
              <slot name="basic-info-aside"></slot>
            </aside>
          </div>

          <!-- Authors & Contributors -->
          <h6 class="border-bottom pb-2 mb-3 mt-4">
            <i class="bi bi-people me-2"></i>{{ t('bibliographic.section_authors') }}
          </h6>

          <div class="row mb-2 align-items-center" v-if="editMode || hasValue('authors')">
            <label class="col-sm-3 col-form-label fw-bold">{{ t('bibliographic.authors') }}</label>
            <div class="col-sm-9">
              <input type="text" v-model="authorsText" @focus="handleCsvFocus('authors')" @blur="handleCsvBlur('authors')"
                :class="editMode ? 'form-control' : 'form-control-plaintext'"
                :readonly="!editMode" :placeholder="!editMode ? '—' : t('bibliographic.placeholder_authors')" />
              <small v-if="editMode" class="form-text text-muted">{{ t('bibliographic.help_authors') }}</small>
            </div>
          </div>

          <div class="row mb-2 align-items-center" v-if="editMode || hasValue('illustrators')">
            <label class="col-sm-3 col-form-label fw-bold">{{ t('bibliographic.illustrators') }}</label>
            <div class="col-sm-9">
              <input type="text" v-model="illustratorsText" @focus="handleCsvFocus('illustrators')" @blur="handleCsvBlur('illustrators')"
                :class="editMode ? 'form-control' : 'form-control-plaintext'"
                :readonly="!editMode" :placeholder="!editMode ? '—' : t('bibliographic.placeholder_illustrators')" />
              <small v-if="editMode" class="form-text text-muted">{{ t('bibliographic.help_illustrators') }}</small>
            </div>
          </div>

          <!-- Publication -->
          <h6 class="border-bottom pb-2 mb-3 mt-4">
            <i class="bi bi-building me-2"></i>{{ t('bibliographic.section_publication') }}
          </h6>

          <div class="row mb-2 align-items-center" v-if="editMode || hasValue('publisher')">
            <label class="col-sm-3 col-form-label fw-bold">{{ t('bibliographic.publisher') }}</label>
            <div class="col-sm-9">
              <input type="text" name="publisher" v-model="form.publisher"
                :maxlength="fieldMaxLength('publisher') || undefined"
                :class="editMode ? 'form-control' : 'form-control-plaintext'"
                :readonly="!editMode" :placeholder="!editMode ? '—' : ''" @input="set('publisher', form.publisher)" />
              <div v-if="editMode && errors.publisher" class="invalid-feedback d-block">{{ errors.publisher }}</div>
            </div>
          </div>

          <div class="row mb-2 align-items-center" v-if="editMode || hasValue('publication_year')">
            <label class="col-sm-3 col-form-label fw-bold">{{ t('bibliographic.publication_year') }}</label>
            <div class="col-sm-9">
              <input type="number" v-model="form.publication_year" min="1000" max="2100"
                :class="editMode ? 'form-control' : 'form-control-plaintext'"
                :readonly="!editMode" :placeholder="!editMode ? '—' : ''" @input="set('publication_year', form.publication_year)" />
              <div v-if="editMode && errors.publication_year" class="invalid-feedback d-block" data-testid="error-publication-year">{{ errors.publication_year }}</div>
            </div>
          </div>

          <div class="row mb-2 align-items-center" v-if="editMode || hasValue('collection')">
            <label class="col-sm-3 col-form-label fw-bold">{{ t('bibliographic.collection') }}</label>
            <div class="col-sm-9">
              <input type="text" name="collection" v-model="form.collection"
                :maxlength="fieldMaxLength('collection') || undefined"
                :class="editMode ? 'form-control' : 'form-control-plaintext'"
                :readonly="!editMode" :placeholder="!editMode ? '—' : ''" @input="set('collection', form.collection)" />
              <div v-if="editMode && errors.collection" class="invalid-feedback d-block">{{ errors.collection }}</div>
            </div>
          </div>

          <div class="row mb-2 align-items-center" v-if="editMode || (!hideSeriesNumber && hasValue('series_number'))">
            <label class="col-sm-3 col-form-label fw-bold">{{ t('bibliographic.series_number') }}</label>
            <div class="col-sm-9">
              <input type="text" name="series_number" v-model="form.series_number"
                :maxlength="fieldMaxLength('series_number') || undefined"
                :class="editMode ? 'form-control' : 'form-control-plaintext'"
                :readonly="!editMode" :placeholder="!editMode ? '—' : t('bibliographic.placeholder_series_number')" @input="set('series_number', form.series_number)" />
              <div v-if="editMode && errors.series_number" class="invalid-feedback d-block">{{ errors.series_number }}</div>
            </div>
          </div>

          <!-- Classification -->
          <h6 class="border-bottom pb-2 mb-3 mt-4">
            <i class="bi bi-tags me-2"></i>{{ t('bibliographic.section_classification') }}
          </h6>

          <div class="row mb-2 align-items-center" v-if="editMode || hasValue('medium_type')">
            <label class="col-sm-3 col-form-label fw-bold">{{ t('bibliographic.medium_type') }}</label>
            <div class="col-sm-9">
              <suggestion-input v-if="editMode" name="medium_type" :model-value="form.medium_type" :options="mediumTypeSuggestions"
                class="form-control" :maxlength="fieldMaxLength('medium_type') || undefined" :placeholder="t('bibliographic.placeholder_medium_type')"
                @update:model-value="set('medium_type', $event)" />
              <div v-if="editMode && errors.medium_type" class="invalid-feedback d-block">{{ errors.medium_type }}</div>
              <input v-else type="text" :value="form.medium_type"
                class="form-control-plaintext" readonly placeholder="—" />
            </div>
          </div>

          <div class="row mb-2 align-items-center" v-if="editMode || hasValue('target_audience')">
            <label class="col-sm-3 col-form-label fw-bold">{{ t('bibliographic.target_audience') }}</label>
            <div class="col-sm-9">
              <div v-if="!editMode" class="form-control-plaintext">
                <span v-if="form.target_audience" class="badge bg-info">{{ labelFor(audienceOptions, form.target_audience) }}</span>
                <span v-else class="text-muted">—</span>
              </div>
              <select v-else name="target_audience" class="form-select" :value="form.target_audience" @change="set('target_audience', $event.target.value)">
                <option value="">— {{ t('common.select') }} —</option>
                <option v-for="a in audienceOptions" :key="a.value" :value="a.value">{{ a.label }}</option>
              </select>
            </div>
          </div>

          <div class="row mb-2 align-items-center" v-if="editMode || hasValue('level')">
            <label class="col-sm-3 col-form-label fw-bold">{{ t('bibliographic.level') }}</label>
            <div class="col-sm-9">
              <suggestion-input v-if="editMode" name="level" :model-value="form.level" :options="levelSuggestions"
                class="form-control" :maxlength="fieldMaxLength('level') || undefined" :placeholder="t('bibliographic.placeholder_level')"
                @update:model-value="set('level', $event)" />
              <div v-if="editMode && errors.level" class="invalid-feedback d-block">{{ errors.level }}</div>
              <input v-else type="text" :value="form.level"
                class="form-control-plaintext" readonly placeholder="—" />
            </div>
          </div>

          <div class="row mb-2 align-items-center" v-if="editMode || hasValue('language')">
            <label class="col-sm-3 col-form-label fw-bold">{{ t('bibliographic.language') }}</label>
            <div class="col-sm-9">
              <div v-if="!editMode" class="form-control-plaintext">{{ getLanguageDisplay || '—' }}</div>
              <suggestion-input v-else name="language" :model-value="form.language" :options="languageSuggestions"
                class="form-control" :maxlength="fieldMaxLength('language') || undefined" :placeholder="t('bibliographic.placeholder_language')"
                @update:model-value="set('language', $event)" />
              <div v-if="editMode && errors.language" class="invalid-feedback d-block">{{ errors.language }}</div>
            </div>
          </div>

          <div class="row mb-2 align-items-center" v-if="editMode || hasValue('country_code')">
            <label class="col-sm-3 col-form-label fw-bold">{{ t('bibliographic.country_code') }}</label>
            <div class="col-sm-9">
              <input type="text" name="country_code" v-model="form.country_code"
                :maxlength="fieldMaxLength('country_code') || undefined"
                :class="editMode ? 'form-control text-uppercase' : 'form-control-plaintext text-uppercase'"
                :readonly="!editMode" :placeholder="!editMode ? '—' : t('bibliographic.placeholder_country_code')" @input="set('country_code', form.country_code)" />
              <div v-if="editMode && errors.country_code" class="invalid-feedback d-block">{{ errors.country_code }}</div>
            </div>
          </div>

          <!-- Physical description -->
          <h6 class="border-bottom pb-2 mb-3 mt-4">
            <i class="bi bi-book me-2"></i>{{ t('bibliographic.section_physical') }}
          </h6>

          <div class="row mb-2 align-items-center" v-if="editMode || hasValue('binding_type')">
            <label class="col-sm-3 col-form-label fw-bold">{{ t('bibliographic.binding_type') }}</label>
            <div class="col-sm-9">
              <div v-if="!editMode" class="form-control-plaintext">{{ labelFor(bindingTypeOptions, form.binding_type) || '—' }}</div>
              <select v-else name="binding_type" class="form-select" :value="form.binding_type" @change="set('binding_type', $event.target.value)">
                <option value="">— {{ t('common.select') }} —</option>
                <option v-for="b in bindingTypeOptions" :key="b.value" :value="b.value">{{ b.label }}</option>
              </select>
            </div>
          </div>

          <div class="row mb-2 align-items-center" v-if="editMode || hasValue('page_count')">
            <label class="col-sm-3 col-form-label fw-bold">{{ t('bibliographic.page_count') }}</label>
            <div class="col-sm-9">
              <input type="number" v-model="form.page_count" min="0"
                :class="editMode ? 'form-control' : 'form-control-plaintext'"
                :readonly="!editMode" :placeholder="!editMode ? '—' : ''" @input="set('page_count', form.page_count)" />
              <div v-if="editMode && errors.page_count" class="invalid-feedback d-block" data-testid="error-page-count">{{ errors.page_count }}</div>
            </div>
          </div>

          <div class="row mb-2 align-items-center" v-if="editMode || hasValue('has_illustrations')">
            <label class="col-sm-3 col-form-label fw-bold">{{ t('bibliographic.has_illustrations') }}</label>
            <div class="col-sm-9">
              <div v-if="!editMode" class="form-control-plaintext">
                <span v-if="form.has_illustrations"><i class="bi bi-check-circle text-success me-1"></i>{{ t('common.yes') }}</span>
                <span v-else><i class="bi bi-x-circle text-muted me-1"></i>{{ t('common.no') }}</span>
              </div>
              <div v-else class="form-check">
                <input type="checkbox" class="form-check-input" id="bf-has-illustrations"
                  :checked="form.has_illustrations" @change="set('has_illustrations', $event.target.checked)" />
                <label class="form-check-label" for="bf-has-illustrations">{{ t('common.yes') }}</label>
              </div>
            </div>
          </div>

          <div class="row mb-2 align-items-center" v-if="editMode || hasValue('dimensions')">
            <label class="col-sm-3 col-form-label fw-bold">{{ t('bibliographic.dimensions') }}</label>
            <div class="col-sm-9">
              <input type="text" name="dimensions" v-model="form.dimensions"
                :maxlength="fieldMaxLength('dimensions') || undefined"
                :class="editMode ? 'form-control' : 'form-control-plaintext'"
                :readonly="!editMode" :placeholder="!editMode ? '—' : t('bibliographic.placeholder_dimensions')" @input="set('dimensions', form.dimensions)" />
              <div v-if="editMode && errors.dimensions" class="invalid-feedback d-block">{{ errors.dimensions }}</div>
            </div>
          </div>

          <div class="row mb-2 align-items-center" v-if="'physical_size' in form && (editMode || hasValue('physical_size'))">
            <label class="col-sm-3 col-form-label fw-bold">{{ t('bibliographic.physical_size') }}</label>
            <div class="col-sm-9">
              <input type="text" name="physical_size" v-model="form.physical_size"
                :maxlength="fieldMaxLength('physical_size') || undefined"
                :class="editMode ? 'form-control' : 'form-control-plaintext'"
                :readonly="!editMode" :placeholder="!editMode ? '—' : t('bibliographic.placeholder_physical_description')" @input="set('physical_size', form.physical_size)" />
              <div v-if="editMode && errors.physical_size" class="invalid-feedback d-block">{{ errors.physical_size }}</div>
            </div>
          </div>

          <!-- Content -->
          <h6 class="border-bottom pb-2 mb-3 mt-4">
            <i class="bi bi-card-text me-2"></i>{{ t('bibliographic.section_content') }}
          </h6>

          <div class="row mb-2 align-items-center" v-if="editMode || hasValue('keywords')">
            <label class="col-sm-3 col-form-label fw-bold">{{ t('bibliographic.keywords') }}</label>
            <div class="col-sm-9">
              <input type="text" v-model="keywordsText" @focus="handleCsvFocus('keywords')" @blur="handleCsvBlur('keywords')"
                :class="editMode ? 'form-control' : 'form-control-plaintext'"
                :readonly="!editMode" :placeholder="!editMode ? '—' : t('bibliographic.placeholder_keywords')" />
              <small v-if="editMode" class="form-text text-muted">{{ t('bibliographic.help_keywords') }}</small>
            </div>
          </div>

          <div class="row mb-2" v-if="editMode || hasValue('description')">
            <label class="col-sm-3 col-form-label fw-bold">{{ t('bibliographic.description') }}</label>
            <div class="col-sm-9">
              <textarea rows="4" v-model="form.description"
                :class="editMode ? 'form-control' : 'form-control-plaintext'"
                :readonly="!editMode" :placeholder="!editMode ? '—' : t('bibliographic.placeholder_description')" @input="set('description', form.description)"></textarea>
            </div>
          </div>
        </div>
    `
});
