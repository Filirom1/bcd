// @ts-check
import { apiClient } from '../api/client.js';
import { getLocalizedErrorMessage } from '../models/error.js';
import { reportConstraintErrors, useRequestConstraints } from './useRequestConstraints.js';

/** @typedef {import('../models/item.js').BibliographicRecord} BibliographicRecord */
/** @typedef {import('../models/item.js').Item} Item */
/** @typedef {import('../models/borrower.js').Borrower} Borrower */

const { ref } = Vue;

/** @param {string} key @param {Record<string, unknown>} [params] */
const identityTranslate = (key, params) => params ? `${key} ${JSON.stringify(params)}` : key;

/**
 * useBulkOperations - Bulk edit/delete API calls composable (DRY component)
 *
 * Provides reusable bulk operation logic with progress tracking.
 * Used by BorrowerList, SearchResults, and other components with bulk actions.
 *
 * @param {string} resourceType - Type of resource ('borrowers' or 'catalog')
 * @returns {Object} Bulk operation methods and state
 */
export function useBulkOperations(resourceType, t = identityTranslate) {
    const catalogBulkConstraints = useRequestConstraints('POST', '/admin/catalog/bulk-edit');
    const catalogMergeConstraints = useRequestConstraints('POST', '/admin/catalog/merge');
    const loading = ref(false);
    /** @type {import('vue').Ref<string|null>} */
    const error = ref(null);
    const progress = ref(0);
    const showProgress = ref(false);

    /**
     * Determine if operation should show progress bar (≥100 items threshold)
     * @param {number} count - Number of items
     * @returns {boolean}
     */
    const shouldShowProgress = (count) => count >= 100;

    /**
     * Bulk change class for borrowers
     * @param {Array<number>} borrowerIds - IDs of borrowers
     * @param {number} targetClassId - Target class ID
     * @returns {Promise<any>} Operation result
     */
    const bulkChangeClass = async (borrowerIds, targetClassId) => {
        loading.value = true;
        error.value = null;
        showProgress.value = shouldShowProgress(borrowerIds.length);
        progress.value = 0;

        try {
            const result = await apiClient.post('/admin/borrowers/bulk-edit', {
                operation: 'change_class',
                borrower_ids: borrowerIds,
                target_class_id: targetClassId
            });

            progress.value = 100;
            return result;
        } catch (err) {
            error.value = getLocalizedErrorMessage(err, t);
            throw err;
        } finally {
            loading.value = false;
            setTimeout(() => {
                showProgress.value = false;
                progress.value = 0;
            }, 500);
        }
    };

    /**
     * Bulk change role for borrowers
     * @param {Array<number>} borrowerIds - IDs of borrowers
     * @param {string} targetRole - Target role (student/teacher/staff)
     * @returns {Promise<any>} Operation result
     */
    const bulkChangeRole = async (borrowerIds, targetRole) => {
        loading.value = true;
        error.value = null;
        showProgress.value = shouldShowProgress(borrowerIds.length);
        progress.value = 0;

        try {
            const result = await apiClient.post('/admin/borrowers/bulk-edit', {
                operation: 'change_role',
                borrower_ids: borrowerIds,
                target_role: targetRole
            });

            progress.value = 100;
            return result;
        } catch (err) {
            error.value = getLocalizedErrorMessage(err, t);
            throw err;
        } finally {
            loading.value = false;
            setTimeout(() => {
                showProgress.value = false;
                progress.value = 0;
            }, 500);
        }
    };

    /**
     * Bulk delete borrowers
     * @param {Array<number>} borrowerIds - IDs of borrowers to delete
     * @returns {Promise<any>} Operation result
     */
    const bulkDeleteBorrowers = async (borrowerIds) => {
        loading.value = true;
        error.value = null;
        showProgress.value = shouldShowProgress(borrowerIds.length);
        progress.value = 0;

        try {
            const result = await apiClient.post('/admin/borrowers/bulk-delete', {
                borrower_ids: borrowerIds
            });

            progress.value = 100;
            return result;
        } catch (err) {
            error.value = getLocalizedErrorMessage(err, t);
            throw err;
        } finally {
            loading.value = false;
            setTimeout(() => {
                showProgress.value = false;
                progress.value = 0;
            }, 500);
        }
    };

    /**
     * Bulk edit catalog records
     * @param {Array<number>} recordIds - IDs of records to edit
     * @param {Object} fields - Fields to update (target_audience, language, medium_type)
     * @returns {Promise<any>} Operation result
     */
    const bulkEditRecords = async (recordIds, fields) => {
        loading.value = true;
        error.value = null;
        showProgress.value = shouldShowProgress(recordIds.length);
        progress.value = 0;

        try {
            if (!catalogBulkConstraints) throw new Error('Catalog bulk constraints are unavailable.');
            const payload = { record_ids: recordIds, ...fields };
            const validation = await catalogBulkConstraints.validatePayload(payload);
            if (!validation.valid) {
                reportConstraintErrors(validation, t);
                const { fieldPath, maximum, actual } = validation.errors[0];
                throw new Error(`${fieldPath}: ${t('validation.max_length', { maximum, actual })}`);
            }
            const result = await apiClient.post('/admin/catalog/bulk-edit', payload);

            progress.value = 100;
            return result;
        } catch (err) {
            error.value = getLocalizedErrorMessage(err, t);
            throw err;
        } finally {
            loading.value = false;
            setTimeout(() => {
                showProgress.value = false;
                progress.value = 0;
            }, 500);
        }
    };

    /**
     * Bulk delete catalog records
     * @param {Array<number>} recordIds - IDs of records to delete
     * @returns {Promise<any>} Operation result
     */
    const bulkDeleteRecords = async (recordIds) => {
        loading.value = true;
        error.value = null;
        showProgress.value = shouldShowProgress(recordIds.length);
        progress.value = 0;

        try {
            const result = await apiClient.post('/admin/catalog/bulk-delete', {
                record_ids: recordIds
            });

            progress.value = 100;
            return result;
        } catch (err) {
            error.value = getLocalizedErrorMessage(err, t);
            throw err;
        } finally {
            loading.value = false;
            setTimeout(() => {
                showProgress.value = false;
                progress.value = 0;
            }, 500);
        }
    };

    /**
     * Merge catalog records into a target record
     * @param {Array<number>} sourceIds - IDs of records to merge
     * @param {number} targetId - ID of the record to keep
     * @param {Array<{item_id: number, shelf_location: string|null, call_number: string|null}>} itemUpdates - Values for each physical copy
     * @returns {Promise<any>} Operation result
     */
    const mergeRecords = async (sourceIds, targetId, itemUpdates = []) => {
        loading.value = true;
        error.value = null;
        showProgress.value = shouldShowProgress(sourceIds.length);
        progress.value = 0;

        try {
            /** @type {{source_ids: number[], target_id: number, item_updates?: Array<Object>}} */
            const payload = {
                source_ids: sourceIds,
                target_id: targetId
            };
            if (itemUpdates.length) {
                payload.item_updates = itemUpdates;
            }
            if (!catalogMergeConstraints) throw new Error('Catalog merge constraints are unavailable.');
            const validation = await catalogMergeConstraints.validatePayload(payload);
            if (!validation.valid) {
                reportConstraintErrors(validation, t);
                const { fieldPath, maximum, actual } = validation.errors[0];
                throw new Error(`${fieldPath}: ${t('validation.max_length', { maximum, actual })}`);
            }

            const result = await apiClient.post('/admin/catalog/merge', payload);

            progress.value = 100;
            return result;
        } catch (err) {
            error.value = getLocalizedErrorMessage(err, t);
            throw err;
        } finally {
            loading.value = false;
            setTimeout(() => {
                showProgress.value = false;
                progress.value = 0;
            }, 500);
        }
    };

    /**
     * Update single record
     * @param {number} recordId - Record ID
     * @param {Partial<BibliographicRecord>} data - Update data
     * @returns {Promise<BibliographicRecord>} Updated record
     */
    const updateRecord = async (recordId, data) => {
        loading.value = true;
        error.value = null;

        try {
            return await apiClient.patch(`/catalog/records/${recordId}`, data);
        } catch (err) {
            error.value = getLocalizedErrorMessage(err, t);
            throw err;
        } finally {
            loading.value = false;
        }
    };

    /**
     * Update single item
     * @param {number} itemId - Item ID
     * @param {Partial<Item>} data - Update data
     * @returns {Promise<Item>} Updated item
     */
    const updateItem = async (itemId, data) => {
        loading.value = true;
        error.value = null;

        try {
            return await apiClient.patch(`/catalog/items/${itemId}`, data);
        } catch (err) {
            error.value = getLocalizedErrorMessage(err, t);
            throw err;
        } finally {
            loading.value = false;
        }
    };

    return {
        loading,
        error,
        progress,
        showProgress,
        // Borrower operations
        bulkChangeClass,
        bulkChangeRole,
        bulkDeleteBorrowers,
        // Catalog operations
        bulkEditRecords,
        bulkDeleteRecords,
        mergeRecords,
        catalogFieldMaxLength: catalogBulkConstraints?.fieldMaxLength || (() => null),
        mergeFieldMaxLength: catalogMergeConstraints?.fieldMaxLength || (() => null),
        updateRecord,
        updateItem
    };
}
