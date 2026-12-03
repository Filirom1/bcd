import { afterEach, describe, expect, it, vi } from 'vitest';

import {
    getMaxLengthForField,
    loadOpenApiDocument,
    resetOpenApiDocumentCache,
    validateRequestParameters,
    validateRequestPayload
} from '../../../src/bcd_web_vue/js/api/openapiConstraints.js';

const apiSchema = {
    openapi: '3.1.0',
    paths: {
        '/api/v1/catalog/items/{item_id}': {
            patch: {
                requestBody: {
                    content: {
                        'application/json': { schema: { $ref: '#/components/schemas/ItemUpdate' } }
                    }
                }
            }
        },
        '/api/v1/inventory/items/bulk-update': {
            post: {
                requestBody: {
                    content: {
                        'application/json': { schema: { $ref: '#/components/schemas/BulkUpdate' } }
                    }
                }
            }
        },
        '/api/v1/borrowers/{borrower_id}/block': {
            post: {
                parameters: [
                    {
                        name: 'reason',
                        in: 'query',
                        schema: { type: 'string', maxLength: 200 }
                    }
                ]
            }
        },
        '/api/v1/borrowers': {
            post: {
                requestBody: {
                    content: {
                        'application/json': { schema: { $ref: '#/components/schemas/BorrowerCreate' } }
                    }
                }
            }
        }
    },
    components: {
        schemas: {
            ItemUpdate: {
                type: 'object',
                properties: {
                    call_number: {
                        anyOf: [
                            { type: 'string', maxLength: 5 },
                            { type: 'null' }
                        ]
                    },
                    location: { $ref: '#/components/schemas/NullableLocation' }
                }
            },
            NullableLocation: {
                anyOf: [
                    { type: 'string', maxLength: 12 },
                    { type: 'null' }
                ]
            },
            BulkUpdate: {
                type: 'object',
                properties: {
                    item_ids: { type: 'array', items: { type: 'string', maxLength: 20 } },
                    item_updates: { $ref: '#/components/schemas/ItemUpdate' }
                }
            },
            BorrowerCreate: {
                type: 'object',
                properties: {
                    first_name: { type: 'string', maxLength: 100 },
                    last_name: { type: 'string', maxLength: 100 }
                },
                'x-bcd-derived-string-constraints': [
                    {
                        field: 'full_name',
                        fields: ['first_name', 'last_name'],
                        separator: ' ',
                        maxLength: 200
                    }
                ]
            }
        }
    }
};

afterEach(() => resetOpenApiDocumentCache());

describe('OpenAPI request constraints', () => {
    it('matches concrete endpoint paths to templated OpenAPI operations', () => {
        expect(getMaxLengthForField(
            apiSchema,
            'PATCH',
            '/catalog/items/BC-123',
            'call_number'
        )).toBe(5);
    });

    it('resolves referenced and nullable nested fields', () => {
        expect(getMaxLengthForField(
            apiSchema,
            'PATCH',
            '/catalog/items/BC-123',
            'location'
        )).toBe(12);
    });

    it('resolves array item limits in bulk payloads', () => {
        expect(getMaxLengthForField(
            apiSchema,
            'POST',
            '/inventory/items/bulk-update',
            'item_ids[]'
        )).toBe(20);
        expect(getMaxLengthForField(
            apiSchema,
            'POST',
            '/inventory/items/bulk-update',
            'item_updates.call_number'
        )).toBe(5);
    });

    it('accepts the exact maximum and blocks longer direct and generated values', () => {
        expect(validateRequestPayload(
            apiSchema,
            'PATCH',
            '/catalog/items/BC-123',
            { call_number: '12345' }
        )).toEqual({ valid: true, errors: [] });

        const result = validateRequestPayload(
            apiSchema,
            'PATCH',
            '/catalog/items/BC-123',
            { call_number: '123456' }
        );
        expect(result).toEqual({
            valid: false,
            errors: [{ fieldPath: 'call_number', code: 'max_length', maximum: 5, actual: 6 }]
        });
    });

    it('counts Unicode code points consistently with Pydantic', () => {
        expect(validateRequestPayload(
            apiSchema,
            'PATCH',
            '/catalog/items/BC-123',
            { call_number: 'é😀é😀é' }
        )).toMatchObject({ valid: true, errors: [] });
        expect(validateRequestPayload(
            apiSchema,
            'PATCH',
            '/catalog/items/BC-123',
            { call_number: 'é😀é😀éx' }
        ).errors[0]).toMatchObject({ maximum: 5, actual: 6 });
    });

    it('reads and validates bounded query parameters on bodyless write operations', () => {
        expect(getMaxLengthForField(
            apiSchema,
            'POST',
            '/borrowers/101/block',
            'query.reason'
        )).toBe(200);
        expect(validateRequestParameters(
            apiSchema,
            'POST',
            '/borrowers/101/block',
            { reason: 'x'.repeat(201) }
        )).toEqual({
            valid: false,
            errors: [{ fieldPath: 'query.reason', code: 'max_length', maximum: 200, actual: 201 }]
        });
    });

    it('validates derived persisted names from the OpenAPI extension', () => {
        const result = validateRequestPayload(
            apiSchema,
            'POST',
            '/borrowers',
            { first_name: 'a'.repeat(100), last_name: 'b'.repeat(100) }
        );
        expect(result).toEqual({
            valid: false,
            errors: [{
                fieldPath: 'last_name',
                derivedField: 'full_name',
                code: 'max_length',
                maximum: 200,
                actual: 201
            }]
        });
    });

    it('fails closed when an operation or JSON request schema is missing', () => {
        expect(() => getMaxLengthForField(apiSchema, 'PUT', '/catalog/items/BC-123', 'call_number'))
            .toThrow(/OpenAPI operation/);
    });

    it('fetches the OpenAPI document once through the API client', async () => {
        const client = { get: vi.fn().mockResolvedValue(apiSchema) };

        await expect(loadOpenApiDocument(client)).resolves.toBe(apiSchema);
        await expect(loadOpenApiDocument(client)).resolves.toBe(apiSchema);

        expect(client.get).toHaveBeenCalledTimes(1);
        expect(client.get).toHaveBeenCalledWith('/openapi.json', {}, { skipGlobalLoading: true });
    });

    it('allows retry after a failed OpenAPI request', async () => {
        const client = {
            get: vi.fn()
                .mockRejectedValueOnce(new Error('offline'))
                .mockResolvedValueOnce(apiSchema)
        };

        await expect(loadOpenApiDocument(client)).rejects.toThrow('offline');
        await expect(loadOpenApiDocument(client)).resolves.toBe(apiSchema);
        expect(client.get).toHaveBeenCalledTimes(2);
    });
});
