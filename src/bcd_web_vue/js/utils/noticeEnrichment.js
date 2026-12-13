/** Helpers for catalog notice enrichment with bounded review lots. */

export const NOTICE_ENRICHMENT_LOT_SIZE = 10;
export const NOTICE_ENRICHMENT_FIELDS = Object.freeze([
    'subtitle', 'authors', 'illustrators', 'publisher', 'publication_year',
    'collection', 'series_number', 'language', 'country_code', 'binding_type',
    'page_count', 'has_illustrations', 'dimensions', 'physical_size', 'keywords',
    'description', 'cover_image', 'external_links'
]);

const LIST_FIELDS = new Set(['authors', 'illustrators', 'keywords']);

function isEmpty(value) {
    if (value === null || value === undefined) return true;
    if (typeof value === 'string') return value.trim() === '';
    if (Array.isArray(value)) return value.length === 0;
    return false;
}

function areEqual(left, right) {
    return JSON.stringify(left) === JSON.stringify(right);
}

export function formatEditableValue(value) {
    if (Array.isArray(value)) return value.join('; ');
    if (value === null || value === undefined) return '';
    return String(value);
}

export function parseEditedValue(field, text) {
    if (field === 'has_illustrations') {
        if (text === 'true') return true;
        if (text === 'false') return false;
        return null;
    }
    if (LIST_FIELDS.has(field)) {
        return text.split(';').map(value => value.trim()).filter(Boolean);
    }
    if (['publication_year', 'page_count'].includes(field) && text.trim() !== '') {
        const number = Number(text);
        return Number.isFinite(number) ? number : text;
    }
    return text;
}

/** Resolve one field's display and apply state consistently for review and payloads. */
export function resolveNoticeEnrichmentField(
    recordId,
    candidate,
    field,
    policy = 'fill_missing',
    fieldChoices = {},
    fieldEdits = {}
) {
    const change = candidate?.fields?.[field];
    if (!change) return null;

    const fieldChoiceKey = `${recordId}:${candidate.candidate_id}:${field}`;
    const defaultChoice = policy === 'overwrite' || isEmpty(change.current)
        ? 'use_proposed'
        : 'keep_current';
    const choice = fieldChoices[fieldChoiceKey] || defaultChoice;
    const currentEditKey = `${fieldChoiceKey}:keep_current`;
    const proposedEditKey = `${fieldChoiceKey}:use_proposed`;
    const selectedValue = choice === 'keep_current' ? change.current : change.proposed;
    const selectedEditKey = choice === 'keep_current' ? currentEditKey : proposedEditKey;
    const editedText = fieldEdits[selectedEditKey];
    const hasManualEdit = editedText !== undefined && editedText !== formatEditableValue(selectedValue);
    const value = hasManualEdit ? parseEditedValue(field, editedText) : selectedValue;
    const sameValue = areEqual(change.current, value);

    return {
        ...change,
        field,
        fieldChoiceKey,
        currentEditKey,
        proposedEditKey,
        selectedEditKey,
        selectedValue,
        value,
        hasManualEdit,
        choice,
        sameValue,
        willApply: !sameValue && (choice === 'use_proposed' || hasManualEdit),
        action: choice,
        applyMode: !isEmpty(change.current) ? 'overwrite' : 'fill_missing',
    };
}

export function splitRecordIdsIntoLots(recordIds) {
    const uniqueIds = [...new Set(recordIds.map(Number).filter(id => Number.isInteger(id) && id > 0))];
    const lots = [];
    for (let offset = 0; offset < uniqueIds.length; offset += NOTICE_ENRICHMENT_LOT_SIZE) {
        lots.push(uniqueIds.slice(offset, offset + NOTICE_ENRICHMENT_LOT_SIZE));
    }
    return lots;
}

export function buildNoticeEnrichmentApplyPayload(
    preview,
    fields,
    policy = 'fill_missing',
    candidateSelections = {},
    fieldChoices = {},
    fieldEdits = {}
) {
    const records = [];
    for (const record of preview?.records || []) {
        const candidateId = candidateSelections[record.record_id] || record.selected_candidate_id;
        const candidate = (record.candidates || []).find(item => item.candidate_id === candidateId);
        if (!candidate) continue;
        const values = {};
        for (const field of fields) {
            const decision = resolveNoticeEnrichmentField(
                record.record_id, candidate, field, policy, fieldChoices, fieldEdits
            );
            if (!decision?.willApply) continue;
            values[field] = {
                value: decision.value,
                expected_current: decision.current,
                source: decision.source,
                identifier_type: decision.identifier_type,
                match_score: decision.match_score,
                apply_mode: decision.applyMode,
                ...(field === 'cover_image' ? {
                    cover_selection: {
                        source: candidate.source,
                        identifier_type: decision.identifier_type,
                        identifier: candidate.external_identifier,
                        cover_url: candidate.cover_url
                    }
                } : {}),
                ...(decision.hasManualEdit ? { manual_edit: true } : {})
            };
        }
        if (Object.keys(values).length) {
            records.push({
                record_id: record.record_id,
                candidate_id: candidate.candidate_id,
                values
            });
        }
    }
    return { fields: [...fields], records };
}
