/** Context-driven CQL editor with schema-aware autocomplete. */

import HelpPanel from '../ui/HelpPanel.js';

const { defineComponent, ref, nextTick, onBeforeUnmount } = Vue;
const { useI18n } = VueI18n;

export default defineComponent({
    name: 'CqlQueryEditor',
    components: { HelpPanel },
    props: {
        modelValue: { type: String, default: '' },
        schema: { type: Object, default: () => ({ indexes: [], aliases: {} }) },
        valueLoader: { type: Function, default: null },
        placeholder: { type: String, default: '' },
        inputId: { type: String, default: 'usage-cql-query' },
        testId: { type: String, default: 'usage-cql-query' },
        enableSort: { type: Boolean, default: true },
    },
    emits: ['update:modelValue', 'apply'],
    setup(props, { emit }) {
        const { t } = useI18n();
        const editor = ref(null);
        const cursor = ref(0);
        const open = ref(false);
        const suggestions = ref([]);
        const activeSuggestion = ref(0);
        const multilineMode = ref(false);
        let optionRequestId = 0;
        let optionRequestTimer = null;
        let loadedOptionKey = '';
        let loadedOptionValues = [];
        const indexes = () => props.schema?.indexes || [];
        const aliases = () => props.schema?.aliases || {};
        const getBarcodeLines = value => {
            const barcodes = String(value || '').split(/\r?\n/).map(line => line.trim()).filter(Boolean);
            const prefixes = [...new Set(props.schema?.barcodePrefixes || [])]
                .sort((left, right) => String(right).length - String(left).length);
            if (!barcodes.length || !prefixes.length) return null;
            const matchesPrefix = barcode => prefixes.some(prefix => {
                const escapedPrefix = String(prefix).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
                return new RegExp(`^${escapedPrefix}[A-Za-z0-9]+$`).test(barcode);
            });
            return barcodes.every(matchesPrefix) ? barcodes : null;
        };
        const toggleMultilineMode = async () => {
            const currentEditor = editor.value;
            const start = currentEditor?.selectionStart ?? String(props.modelValue).length;
            const end = currentEditor?.selectionEnd ?? start;
            multilineMode.value = !multilineMode.value;
            await nextTick();
            const nextEditor = editor.value;
            if (!nextEditor) return;
            nextEditor.focus();
            nextEditor.setSelectionRange(start, end);
            cursor.value = end;
        };
        const applyQuery = () => {
            let query = props.modelValue;
            if (multilineMode.value) {
                const barcodes = getBarcodeLines(query);
                if (barcodes) query = `bcd.barcode any ${JSON.stringify(barcodes.join(' '))}`;
            }
            if (query !== props.modelValue) emit('update:modelValue', query);
            emit('apply', query);
        };
        const relationDescription = relation => ({
            '=': t('cql.relation.equals'),
            '==': t('cql.relation.exact'),
            exact: t('cql.relation.exact'),
            all: t('cql.relation.all'),
            any: t('cql.relation.any'),
            '<>': t('cql.relation.notEqual'),
            '>': t('cql.relation.greaterThan'),
            '>=': t('cql.relation.greaterThanOrEqual'),
            '<': t('cql.relation.lessThan'),
            '<=': t('cql.relation.lessThanOrEqual'),
            within: t('cql.relation.within'),
        }[relation] || '');
        const indexDescriptionKeys = {
            'cql.serverChoice': 'reports.usage.cqlSuggestion.fields.serverChoice',
            'dc.type': 'reports.usage.filter_medium_type',
            'dc.title': 'reports.usage.titleSearch',
            'dc.subtitle': 'reports.usage.cqlSuggestion.fields.subtitle',
            'dc.language': 'reports.usage.language',
            'dc.creator': 'reports.usage.filter_author',
            'dc.identifier': 'reports.usage.cqlSuggestion.fields.identifier',
            'dc.contributor': 'reports.usage.cqlSuggestion.fields.contributor',
            'dc.publisher': 'reports.usage.cqlSuggestion.fields.publisher',
            'dc.subject': 'reports.usage.cqlSuggestion.fields.subject',
            'dc.description': 'reports.usage.cqlSuggestion.fields.description',
            'dc.coverage': 'reports.usage.cqlSuggestion.fields.coverage',
            'dc.date': 'reports.usage.publicationYear',
            'bcd.shelf': 'reports.usage.filter_shelf',
            'bcd.level': 'reports.usage.filter_level',
            'bcd.targetAudience': 'reports.usage.filter_target_audience',
            'bcd.collection': 'reports.usage.filter_collection',
            'bcd.condition': 'reports.usage.condition',
            'bcd.bindingType': 'reports.usage.cqlSuggestion.fields.bindingType',
            'bcd.deweyNumber': 'reports.usage.cqlSuggestion.fields.deweyNumber',
            'bcd.dimensions': 'reports.usage.cqlSuggestion.fields.dimensions',
            'bcd.physicalSize': 'reports.usage.cqlSuggestion.fields.physicalSize',
            'bcd.seriesNumber': 'reports.usage.cqlSuggestion.fields.seriesNumber',
            'bcd.status': 'reports.usage.cqlSuggestion.fields.status',
            'bcd.callNumber': 'reports.usage.cqlSuggestion.fields.callNumber',
            'bcd.fundingSource': 'reports.usage.cqlSuggestion.fields.fundingSource',
            'bcd.readerAge': 'reports.usage.filter_reader_age',
            'bcd.acquired': 'reports.usage.columnHelp.acquisition_date',
            'bcd.barcode': 'reports.usage.cqlSuggestion.fields.barcode',
            'bcd.crewScore': 'reports.usage.columnHelp.crew_score',
            'bcd.lastInventoried': 'reports.usage.columnHelp.last_inventoried_at',
            'bcd.missingPublicationYear': 'reports.usage.cqlSuggestion.fields.missingPublicationYear',
            'bcd.missingAcquisitionDate': 'reports.usage.missingAcquisitionWarningLabel',
            'bcd.missingLastInventoried': 'reports.usage.lastInventoryMissing',
            'stats.copyCount': 'reports.usage.columnHelp.copy_count',
            'stats.loanCount': 'reports.usage.columnHelp.loan_count',
            'stats.loanCount730d': 'reports.usage.loans730d',
            'stats.loanCountAll': 'reports.usage.loansAllTime',
            'stats.rotation': 'reports.usage.columnHelp.rotation',
            'stats.rotation730d': 'reports.usage.rotation730d',
            'stats.loanShare': 'reports.usage.columnHelp.loan_share',
            'stats.holdingsShare': 'reports.usage.columnHelp.holdings_share',
            'stats.inactiveProportion': 'reports.usage.columnHelp.inactive_proportion',
        };
        const fieldDescription = field => {
            if (field?.descriptionKey) return t(field.descriptionKey);
            const key = indexDescriptionKeys[field?.index];
            return key ? t(key) : t(`reports.usage.cqlSuggestion.${field?.type || 'text'}Field`);
        };
        const indexByName = () => {
            const result = new Map(indexes().map(field => [field.index.toLowerCase(), field]));
            Object.entries(aliases()).forEach(([alias, canonical]) => {
                const field = result.get(String(canonical).toLowerCase());
                if (field) result.set(alias.toLowerCase(), field);
            });
            return result;
        };
        const relationPattern = () => [...new Set(indexes().flatMap(field => field.relations || []))]
            .sort((left, right) => right.length - left.length)
            .map(relation => relation.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
            .join('|');
        const currentClauseStart = text => {
            let clauseStart = 0;
            let inQuotes = false;
            let escaped = false;
            for (let index = 0; index < text.length; index += 1) {
                const character = text[index];
                if (inQuotes) {
                    if (escaped) escaped = false;
                    else if (character === '\\') escaped = true;
                    else if (character === '"') inQuotes = false;
                    continue;
                }
                if (character === '"') {
                    inQuotes = true;
                    continue;
                }
                if (index > 0 && !/\s/.test(text[index - 1])) continue;
                const operator = text.slice(index).match(/^(?:AND|OR|NOT)\b\s+/i);
                if (operator) {
                    clauseStart = index + operator[0].length;
                    index = clauseStart - 1;
                }
            }
            return clauseStart;
        };
        const cancelOptionValueRequest = () => {
            optionRequestId += 1;
            if (optionRequestTimer !== null) clearTimeout(optionRequestTimer);
            optionRequestTimer = null;
            loadedOptionKey = '';
            loadedOptionValues = [];
        };
        const loadOptionValues = (fieldName, typedValue, contextCql) => {
            const key = JSON.stringify([fieldName, typedValue, contextCql]);
            if (loadedOptionKey === key) return;
            optionRequestId += 1;
            const requestId = optionRequestId;
            if (optionRequestTimer !== null) clearTimeout(optionRequestTimer);
            loadedOptionKey = '';
            loadedOptionValues = [];
            optionRequestTimer = setTimeout(async () => {
                optionRequestTimer = null;
                try {
                    const values = contextCql
                        ? await props.valueLoader(fieldName, typedValue, contextCql)
                        : await props.valueLoader(fieldName, typedValue);
                    if (requestId !== optionRequestId) return;
                    loadedOptionKey = key;
                    loadedOptionValues = Array.isArray(values) ? values : [];
                    if (editor.value && document.activeElement === editor.value) {
                        updateAutocomplete({ target: editor.value });
                    }
                } catch (error) {
                    if (requestId === optionRequestId) {
                        console.error('CQL value suggestions failed', error);
                    }
                }
            }, 120);
        };
        const updateAutocomplete = event => {
            const textarea = event?.target || editor.value;
            if (!textarea) return;
            const text = textarea.value;
            const fieldsByName = indexByName();
            const before = text.slice(0, textarea.selectionStart);
            const canSuggest = before.length >= 3;
            cursor.value = textarea.selectionStart;
            const nextSuggestions = [];
            const relations = relationPattern();
            const fieldMatch = before.match(/(?:^|[\s(])([\w.]*)$/);
            const fieldPrefix = fieldMatch?.[1] || '';
            const isFieldPrefix = fieldPrefix
                && [...fieldsByName.keys()].some(name => name.startsWith(fieldPrefix.toLowerCase()));
            const clauseStart = currentClauseStart(before);
            const relationClause = before.slice(clauseStart);
            const relationMatch = relations
                ? relationClause.match(new RegExp(`(?:^|[\\s(])([\\w.]+)\\s*(${relations})\\s*("(?:\\\\.|[^"\\\\])*"?|[^()]*)$`, 'i'))
                : null;
            const append = (label, insert, start, description = '') => {
                if (nextSuggestions.length < 16) nextSuggestions.push({ label, insert, start, description });
            };

            if (relationMatch) {
                const field = fieldsByName.get(relationMatch[1].toLowerCase());
                const typedValue = (relationMatch[3] || '').replace(/^"|"$/g, '');
                const typed = typedValue.toLocaleLowerCase();
                const start = textarea.selectionStart - (relationMatch[3] || '').length;
                if (canSuggest && field?.optionField && props.valueLoader) {
                    const contextCql = before.slice(0, clauseStart)
                        .replace(/\s+(?:AND|OR|NOT)\s*$/i, '')
                        .trim();
                    const key = JSON.stringify([field.optionField, typedValue, contextCql]);
                    if (loadedOptionKey === key) {
                        loadedOptionValues
                            .slice(0, 12)
                            .forEach(option => append(
                                option.label ?? option.key,
                                `${JSON.stringify(String(option.label ?? option.key))} `,
                                start,
                            ));
                    } else {
                        loadOptionValues(
                            field.optionField,
                            typedValue,
                            contextCql,
                        );
                    }
                } else if (canSuggest && field?.type === 'boolean') {
                    cancelOptionValueRequest();
                    ['true', 'false'].filter(value => value.startsWith(typed)).forEach(value =>
                        append(value, `${value} `, start,
                            t(`reports.usage.cqlSuggestion.boolean${value === 'true' ? 'True' : 'False'}`)));
                } else {
                    cancelOptionValueRequest();
                }
            } else {
                cancelOptionValueRequest();
            }

            const sortModifierMatch = before.match(/\/sort\.([\w.]*)$/i);
            if (!nextSuggestions.length) {
                const booleanMatch = before.match(/(?:^|\s)([A-Za-z]*)$/);
                const booleanWord = booleanMatch?.[1] || '';
                const fieldAtEnd = before.match(/(?:^|[\s(])([\w.]+)\s*$/);
                const fieldAwaitingRelation = fieldAtEnd && fieldsByName.has(fieldAtEnd[1].toLowerCase());
                const partialRelation = /(?:^|[\s(])[\w.]+\s+[A-Za-z<>=]*$/.test(before);
                const completedFieldValue = relations
                    ? before.match(new RegExp(`(?:^|[\\s(])([\\w.]+)\\s*(?:${relations})\\s*(?:"(?:\\\\.|[^"\\\\])*"|[^\\s()]+)\\s+$`, 'i'))
                    : null;
                const completedFieldIsKnown = completedFieldValue
                    && fieldsByName.has(completedFieldValue[1].toLowerCase());
                if (canSuggest && !sortModifierMatch && !fieldAwaitingRelation
                    && !partialRelation && !isFieldPrefix && (!relationMatch || completedFieldIsKnown)) {
                    ['AND', 'OR', 'NOT'].filter(value => value.startsWith(booleanWord.toUpperCase()))
                        .forEach(value => append(value, `${value} `,
                            textarea.selectionStart - booleanWord.length,
                            t(`cql.boolean.${value.toLowerCase()}Description`)));
                    if (props.enableSort && 'sortby'.startsWith(booleanWord.toLowerCase())) {
                        append('sortBy', 'sortBy ', textarea.selectionStart - booleanWord.length,
                            t('reports.usage.sortBy'));
                    }
                }
            }
            if (props.enableSort && sortModifierMatch) {
                const typed = sortModifierMatch[1].toLowerCase();
                ['ascending', 'descending'].filter(value => value.startsWith(typed)).forEach(value =>
                    append(value, value, textarea.selectionStart - sortModifierMatch[1].length,
                        t(`reports.usage.cqlSuggestion.${value}`)));
            }
            if (!relationMatch && !nextSuggestions.length) {
                const partialOperator = before.match(/(?:^|[\s(])([\w.]+)\s+([A-Za-z<>=]*)$/);
                const field = partialOperator && fieldsByName.get(partialOperator[1].toLowerCase());
                if (field) {
                    const typed = partialOperator[2].toLowerCase();
                    const start = textarea.selectionStart - partialOperator[2].length;
                    (field.relations || []).filter(value =>
                        canSuggest && value.startsWith(typed),
                    ).forEach(value => append(value, `${value} `, start, relationDescription(value)));
                }
            }
            if (!nextSuggestions.length) {
                const typed = fieldPrefix;
                const start = fieldMatch ? textarea.selectionStart - typed.length : textarea.selectionStart;
                const sorting = /(?:^|\s)sortBy\s+/i.test(before);
                const fieldSuggestions = [
                    ...indexes().filter(field => !sorting || field.sortable)
                        .map(field => ({ search: field.index, insert: field.index, field })),
                    ...(!sorting ? Object.entries(aliases()).map(([alias, canonical]) => ({
                        search: alias, insert: alias,
                        field: fieldsByName.get(String(canonical).toLowerCase()),
                    })) : []),
                ];
                if (canSuggest && typed) {
                    fieldSuggestions.filter(item => item.search.toLowerCase().startsWith(typed.toLowerCase()))
                        .slice(0, 14).forEach(item => append(
                            item.insert, `${item.insert} `, start, fieldDescription(item.field),
                        ));
                }
            }
            suggestions.value = nextSuggestions;
            activeSuggestion.value = 0;
            open.value = nextSuggestions.length > 0;
        };
        const onInput = event => {
            emit('update:modelValue', event.target.value);
            updateAutocomplete(event);
        };
        const onPaste = async event => {
            const pastedText = event.clipboardData?.getData('text/plain') || '';
            const barcodes = getBarcodeLines(pastedText);
            if (!barcodes || barcodes.length < 2) return;

            event.preventDefault();
            const textarea = editor.value;
            if (!textarea) return;
            const start = textarea.selectionStart;
            const end = textarea.selectionEnd;
            const insertion = `bcd.barcode any ${JSON.stringify(barcodes.join(' '))}`;
            const nextValue = `${textarea.value.slice(0, start)}${insertion}${textarea.value.slice(end)}`;
            emit('update:modelValue', nextValue);
            await nextTick();
            textarea.focus();
            const nextCursor = start + insertion.length;
            textarea.setSelectionRange(nextCursor, nextCursor);
            cursor.value = nextCursor;
            updateAutocomplete({ target: textarea });
        };
        const closeAutocomplete = () => {
            open.value = false;
            cancelOptionValueRequest();
        };
        const insertNewline = event => {
            const textarea = editor.value;
            if (!textarea) return;
            event.preventDefault();
            const start = textarea.selectionStart;
            const end = textarea.selectionEnd;
            const nextValue = `${textarea.value.slice(0, start)}\n${textarea.value.slice(end)}`;
            emit('update:modelValue', nextValue);
            const nextCursor = start + 1;
            nextTick(() => {
                textarea.focus();
                textarea.setSelectionRange(nextCursor, nextCursor);
                cursor.value = nextCursor;
                updateAutocomplete({ target: textarea });
            });
        };
        const chooseSuggestion = async suggestion => {
            const textarea = editor.value;
            if (!textarea) return;
            const value = textarea.value;
            const nextValue = `${value.slice(0, suggestion.start)}${suggestion.insert}${value.slice(cursor.value)}`;
            emit('update:modelValue', nextValue);
            open.value = false;
            await nextTick();
            textarea.focus();
            const nextCursor = suggestion.start + suggestion.insert.length;
            textarea.setSelectionRange(nextCursor, nextCursor);
            cursor.value = nextCursor;
            updateAutocomplete({ target: textarea });
        };
        const onKeydown = event => {
            if (event.key === 'Enter' && !event.isComposing && multilineMode.value) {
                insertNewline(event);
                return;
            }
            if (event.key === 'Enter' && !event.isComposing) {
                event.preventDefault();
                applyQuery();
                return;
            }
            if ((event.ctrlKey || event.metaKey) && event.code === 'Space') {
                event.preventDefault();
                updateAutocomplete(event);
                return;
            }
            if (['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) {
                setTimeout(() => updateAutocomplete({ target: event.target }), 0);
                return;
            }
            if (!open.value || !suggestions.value.length) return;
            if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
                event.preventDefault();
                const delta = event.key === 'ArrowDown' ? 1 : -1;
                activeSuggestion.value = (activeSuggestion.value + delta + suggestions.value.length)
                    % suggestions.value.length;
            } else if (event.key === 'Tab') {
                event.preventDefault();
                chooseSuggestion(suggestions.value[activeSuggestion.value]);
            } else if (event.key === 'Escape') closeAutocomplete();
        };

        onBeforeUnmount(cancelOptionValueRequest);

        return {
            t, editor, open, suggestions, activeSuggestion, multilineMode,
            toggleMultilineMode, applyQuery,
            onInput, onPaste, onKeydown, updateAutocomplete, closeAutocomplete, chooseSuggestion,
        };
    },
    template: `
        <div class="cql-query-editor d-flex flex-grow-1" style="min-width: 0">
            <div class="position-relative flex-grow-1" style="min-width: 0">
                <input v-if="!multilineMode" :id="inputId" ref="editor" type="text"
                    class="form-control font-monospace"
                    maxlength="100000" :data-testid="testId" :value="modelValue"
                    style="height: 100%; min-width: 0; border-top-right-radius: 0; border-bottom-right-radius: 0"
                    :placeholder="placeholder" @keydown="onKeydown"
                    @input="onInput" @paste="onPaste" @click="updateAutocomplete" @blur="closeAutocomplete"
                    autocomplete="off" spellcheck="false">
                <textarea v-else :id="inputId" ref="editor" class="form-control font-monospace" rows="3"
                    maxlength="100000" :data-testid="testId" :value="modelValue"
                    style="height: auto; min-width: 0; resize: vertical; border-top-right-radius: 0; border-bottom-right-radius: 0"
                    :placeholder="placeholder" @keydown="onKeydown"
                    @input="onInput" @paste="onPaste" @click="updateAutocomplete" @blur="closeAutocomplete"
                    autocomplete="off" spellcheck="false"></textarea>
                <div v-if="open" class="position-absolute bg-white border rounded shadow-sm"
                    role="listbox" style="z-index: 1050; top: 100%; left: 0; right: 0; max-height: 16rem; overflow-y: auto">
                    <button v-for="(suggestion, index) in suggestions" :key="suggestion.label + index"
                        type="button" role="option" :aria-selected="index === activeSuggestion"
                        class="w-100 text-start border-0 px-2 py-1 small"
                        :class="index === activeSuggestion ? 'bg-primary text-white' : 'bg-white text-body'"
                        @mousedown.prevent="chooseSuggestion(suggestion)">
                        <span class="font-monospace fw-semibold">{{ suggestion.label }}</span>
                        <span v-if="suggestion.description" class="ms-2 opacity-75">{{ suggestion.description }}</span>
                    </button>
                </div>
            </div>
            <help-panel
                class="cql-help-panel"
                section="cql"
                :button-title="t('cql.helpButton')"
                icon-only
            />
            <button type="button" class="btn cql-multiline-mode-toggle"
                :class="multilineMode ? 'btn-primary' : 'btn-outline-secondary'"
                :aria-pressed="multilineMode"
                :aria-label="t('cql.multilineMode')"
                :title="t('cql.multilineModeHelp')"
                data-testid="cql-multiline-mode-toggle"
                @click="toggleMultilineMode">
                {{ t('cql.multilineMode') }}
            </button>
        </div>
    `,
});
