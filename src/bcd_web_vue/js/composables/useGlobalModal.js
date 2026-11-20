// @ts-check
/**
 * Global Modal Composable
 *
 * Provides a shared singleton state for opening record and borrower detail modals
 * from any page without changing the URL. Modals are rendered once in App.js.
 *
 * Usage:
 *   const { openRecord, openBorrower } = useGlobalModal();
 *   openRecord(42);      // opens RecordDetail modal from anywhere
 *   openBorrower('E01'); // opens BorrowerDetail modal from anywhere
 */

const { ref } = Vue;

// Module-level singletons — shared across all component instances
/** @type {import('vue').Ref<number|null>} */
const globalRecordId = ref(null);
/** @type {import('vue').Ref<string|null>} */
const globalBorrowerId = ref(null);
/** @typedef {{ recordId: number, sequence: number }} NoticeEnrichmentRequest */
/** @type {import('vue').Ref<NoticeEnrichmentRequest|null>} */
const pendingNoticeEnrichment = ref(null);
let noticeEnrichmentSequence = 0;

export function useGlobalModal() {
    /**
     * @param {number|string|null|undefined} id
     */
    const openRecord = (id) => {
        globalRecordId.value = id !== null && id !== undefined ? parseInt(String(id)) : null;
    };

    const closeRecord = () => {
        globalRecordId.value = null;
    };

    /**
     * @param {string|number|null|undefined} id
     */
    const openBorrower = (id) => {
        globalBorrowerId.value = id !== null && id !== undefined ? String(id) : null;
    };

    const closeBorrower = () => {
        globalBorrowerId.value = null;
    };

    /** @param {number|string|null|undefined} recordId */
    const requestNoticeEnrichment = recordId => {
        const id = Number(recordId);
        if (!Number.isInteger(id) || id <= 0) return null;
        const request = { recordId: id, sequence: ++noticeEnrichmentSequence };
        pendingNoticeEnrichment.value = request;
        return request;
    };

    /** @param {NoticeEnrichmentRequest|null|undefined} request */
    const consumeNoticeEnrichment = request => {
        if (pendingNoticeEnrichment.value?.sequence !== request?.sequence) return false;
        pendingNoticeEnrichment.value = null;
        return true;
    };

    return {
        globalRecordId,
        globalBorrowerId,
        openRecord,
        closeRecord,
        openBorrower,
        closeBorrower,
        pendingNoticeEnrichment,
        requestNoticeEnrichment,
        consumeNoticeEnrichment,
    };
}
