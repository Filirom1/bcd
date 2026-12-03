import { vi } from 'vitest';

import { apiClient } from '../../../src/bcd_web_vue/js/api/client.js';
import {
    loadOpenApiDocument,
    resetOpenApiDocumentCache
} from '../../../src/bcd_web_vue/js/api/openapiConstraints.js';

const ref = name => ({ $ref: `#/components/schemas/${name}` });
const body = schema => ({
    requestBody: { content: { 'application/json': { schema: ref(schema) } } }
});
const string = maxLength => ({ type: 'string', maxLength });
const nullable = maxLength => ({ anyOf: [string(maxLength), { type: 'null' }] });

export const OPENAPI_CONSTRAINT_FIXTURE = {
    openapi: '3.1.0',
    paths: {
        '/api/v1/borrowers': { post: body('BorrowerCreate') },
        '/api/v1/borrowers/{borrower_id}': { patch: body('BorrowerUpdate') },
        '/api/v1/borrowers/{borrower_id}/block': {
            post: { parameters: [{ name: 'reason', in: 'query', schema: string(200) }] }
        },
        '/api/v1/classes': { post: body('ClassCreate') },
        '/api/v1/classes/{class_id}': { patch: body('ClassUpdate') },
        '/api/v1/admin/settings': { put: body('SettingsUpdate') },
        '/api/v1/admin/catalog/bulk-edit': { post: body('BulkEditRecordsRequest') },
        '/api/v1/admin/catalog/merge': { post: body('MergeRecordsRequest') },
        '/api/v1/inventory/items/bulk-update': { post: body('BulkUpdateRequest') },
        '/api/v1/catalog/bibliographic': { post: body('BibliographicRecordCreate') },
        '/api/v1/catalog/records/{record_id}': { patch: body('BibliographicRecordUpdate') },
        '/api/v1/catalog/items': { post: body('ItemCreate') },
        '/api/v1/catalog/items/{item_id}': { patch: body('ItemUpdate') }
    },
    components: {
        schemas: {
            BorrowerCreate: {
                type: 'object',
                properties: {
                    borrower_id: string(20), external_id: nullable(100), first_name: string(100),
                    last_name: string(100), grade_level: nullable(20), email: nullable(100), phone: nullable(20)
                },
                'x-bcd-derived-string-constraints': [{
                    field: 'full_name', fields: ['first_name', 'last_name'], separator: ' ', maxLength: 200
                }]
            },
            BorrowerUpdate: {
                type: 'object',
                properties: {
                    borrower_id: string(20), external_id: nullable(100), first_name: string(100),
                    last_name: string(100), grade_level: nullable(20), email: nullable(100), phone: nullable(20),
                    blocked_reason: nullable(200)
                },
                'x-bcd-derived-string-constraints': [{
                    field: 'full_name', fields: ['first_name', 'last_name'], separator: ' ', maxLength: 200
                }]
            },
            ClassCreate: { type: 'object', properties: { name: string(50), homeroom_teacher: nullable(100) } },
            ClassUpdate: { type: 'object', properties: { name: string(50), homeroom_teacher: nullable(100) } },
            SettingsUpdate: { type: 'object', properties: { updates: ref('SystemSettingsUpdate') } },
            SystemSettingsUpdate: {
                type: 'object',
                properties: {
                    library_name: nullable(200), library_code: nullable(50), academic_year_current: nullable(9),
                    borrower_barcode_prefix: nullable(10), item_barcode_prefix: nullable(10),
                    id_validation_regex: nullable(200), date_format: nullable(20),
                    cover_image_url_pattern: nullable(2000)
                }
            },
            BulkEditRecordsRequest: {
                type: 'object',
                properties: {
                    record_ids: { type: 'array', items: { type: 'integer' } }, level: nullable(50),
                    language: nullable(10), medium_type: nullable(50), publisher: nullable(200), collection: nullable(200)
                }
            },
            MergeItemUpdate: {
                type: 'object',
                properties: { item_id: { type: 'integer' }, shelf_location: nullable(100), call_number: nullable(50) }
            },
            MergeRecordsRequest: {
                type: 'object',
                properties: {
                    source_ids: { type: 'array', items: { type: 'integer' } },
                    target_id: { type: 'integer' },
                    item_updates: { type: 'array', items: ref('MergeItemUpdate') }
                }
            },
            ItemUpdates: {
                type: 'object',
                properties: { shelf_location: nullable(100), call_number: nullable(50) }
            },
            RecordUpdates: {
                type: 'object',
                properties: { level: nullable(50), language: nullable(10), medium_type: nullable(50) }
            },
            BulkUpdateRequest: {
                type: 'object',
                properties: {
                    item_ids: { type: 'array', items: string(20) }, item_updates: ref('ItemUpdates'),
                    record_updates: ref('RecordUpdates'), auto_call_number: { type: 'boolean' }
                }
            },
            BibliographicRecordCreate: {
                type: 'object',
                properties: {
                    isbn: nullable(22), title: string(500), subtitle: nullable(500), publisher: nullable(200),
                    collection: nullable(200), series_number: nullable(50), language: nullable(10),
                    country_code: nullable(5), level: nullable(50), medium_type: nullable(50),
                    dimensions: nullable(50), physical_size: nullable(100), cover_image: nullable(50)
                }
            },
            BibliographicRecordUpdate: {
                type: 'object',
                properties: {
                    isbn: nullable(22), title: nullable(500), subtitle: nullable(500), publisher: nullable(200),
                    collection: nullable(200), series_number: nullable(50), language: nullable(10),
                    country_code: nullable(5), level: nullable(50), medium_type: nullable(50),
                    dimensions: nullable(50), physical_size: nullable(100), cover_image: nullable(50)
                }
            },
            ItemCreate: {
                type: 'object',
                properties: {
                    item_id: string(20), call_number: nullable(50), shelf_location: nullable(100), funding_source: nullable(100)
                }
            },
            ItemUpdate: {
                type: 'object',
                properties: {
                    item_id: nullable(20), call_number: nullable(50), shelf_location: nullable(100), funding_source: nullable(100)
                }
            }
        }
    }
};

export async function primeOpenApiCache(document = OPENAPI_CONSTRAINT_FIXTURE) {
    resetOpenApiDocumentCache();
    const get = vi.spyOn(apiClient, 'get').mockResolvedValue(document);
    try {
        await loadOpenApiDocument(apiClient);
    } finally {
        get.mockRestore();
    }
}

export { resetOpenApiDocumentCache };
