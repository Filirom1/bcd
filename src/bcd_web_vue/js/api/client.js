/**
 * Centralized API client for BCD REST API
 * Handles all HTTP requests with loading state, error handling, and i18n headers
 */

import { ApiError, ERROR_CODES } from '../models/error.js';
import { downloadBlob } from '../utils/download.js';

/**
 * @typedef {Object} HealthStatus
 * @property {string} status - App status
 * @property {string} version - App version
 * @property {boolean} database_connected - Database status
 */

/**
 * @typedef {Object} ShelfLocation
 * @property {string} label - Shelf location label
 * @property {string|null} [color] - Shelf location badge color (hex)
 */

/**
 * @typedef {Object} CallNumberRule
 * @property {string|null} [medium_type] - Target medium type for this rule
 * @property {string|null} [shelf_location] - Target shelf location for this rule
 * @property {string} pattern - Call number pattern template
 */

/**
 * @typedef {Object} SystemSettings
 * @property {number} id - Database auto-increment ID
 * @property {string} id_format - ID Format: numeric or alphanumeric
 * @property {string} id_validation_regex - Regex for validation
 * @property {number} id_length_min - Minimum ID length
 * @property {number} id_length_max - Maximum ID length
 * @property {string} barcode_type - Barcode type (e.g. code39)
 * @property {string} borrower_barcode_prefix - Borrower barcode prefix (e.g. %)
 * @property {string} item_barcode_prefix - Space or line break separated item barcode prefixes
 * @property {number} loan_limit_default - Default loan limit
 * @property {number} loan_limit_warning - Warning threshold
 * @property {number} loan_limit_teacher - Teacher loan limit
 * @property {number} loan_duration_days - Loan duration in days
 * @property {number} renewal_limit - Renewal limit
 * @property {number} hold_expiration_days - Hold expiration in days
 * @property {boolean} hold_queue_enabled - Hold queue status
 * @property {number} max_holds_per_borrower - Maximum holds per borrower
 * @property {string} language - Interface language: fr or en
 * @property {string} date_format - Date format: DD/MM/YYYY
 * @property {number} academic_year_start_month - Academic year start month
 * @property {string} academic_year_current - Current academic year
 * @property {string} library_name - Library name
 * @property {string|null} library_code - Library code
 * @property {string|null} [catalog_medium_types] - Comma separated medium types
 * @property {string|null} [catalog_genres] - Comma separated genres
 * @property {string|null} [catalog_languages] - Comma separated languages
 * @property {string|null} [catalog_levels] - Comma separated levels
 * @property {Object<string, {enabled: boolean, timeout: number}>} [catalog_provider_settings] - Enabled state and timeout by catalog provider
 * @property {number} [inventory_search_result_limit] - Inventory search limit
 * @property {string[]|null} [dewey_colors] - List of 10 hex colors for Dewey classes
 * @property {ShelfLocation[]|null} [catalog_shelf_locations] - List of configured shelf locations
 * @property {CallNumberRule[]|null} [catalog_call_number_rules] - List of configured call number pattern rules
 */

/**
 * @typedef {Object} RequestOptions
 * @property {'json'|'blob'|'text'|'arraybuffer'} [responseType]
 * @property {boolean} [returnHeaders] - Include response headers with binary response data
 * @property {boolean} [skipGlobalLoading]
 * @property {HeadersInit} [headers]
 */

/**
 * API Client class
 */
export class ApiClient {
    /**
     * @param {string} baseURL - Base URL for API (default: /api/v1 - proxied through web server)
     * @param {Object} options - Configuration options
     * @param {Function} [options.onLoadingChange] - Callback when loading state changes
     * @param {Function} [options.getLocale] - Function to get current locale
     */
    constructor(baseURL = '/api/v1', options = {}) {
        this.baseURL = baseURL;
        this.onLoadingChange = options.onLoadingChange || (() => {});
        this.getLocale = options.getLocale || (() => 'fr');
        this.activeRequests = 0;
    }

    /**
     * Update loading state
     * @private
     * @param {boolean} isLoading
     */
    _setLoading(isLoading) {
        if (isLoading) {
            this.activeRequests++;
        } else {
            this.activeRequests = Math.max(0, this.activeRequests - 1);
        }
        this.onLoadingChange(this.activeRequests > 0);
    }

    /**
     * Build full URL with query parameters
     * @private
     * @param {string} endpoint - API endpoint path (e.g., '/admin/settings')
     * @param {Object} [params] - Query parameters
     * @returns {string} Full URL
     */
    _buildURL(endpoint, params = {}) {
        // Build the full path by concatenating baseURL + endpoint
        // Remove leading slash from endpoint if present to avoid double slashes
        const cleanEndpoint = endpoint.startsWith('/') ? endpoint.slice(1) : endpoint;
        const fullPath = `${this.baseURL}/${cleanEndpoint}`;

        // Handle relative URLs by using window.location as base
        const baseUrl = this.baseURL.startsWith('http')
            ? this.baseURL
            : window.location.origin;

        // Create URL with full path
        const url = new URL(fullPath, window.location.origin);

        // Add query parameters
        Object.entries(params).forEach(([key, value]) => {
            if (value === null || value === undefined) return;
            const values = Array.isArray(value) ? value : [value];
            values.forEach(entry => {
                if (entry !== null && entry !== undefined) url.searchParams.append(key, entry);
            });
        });

        return url.toString();
    }

    /**
     * Get default headers
     * @private
     * @param {boolean} isFormData - Whether the request body is FormData
     * @returns {Headers}
     */
    _getHeaders(isFormData = false) {
        const headers = new Headers();
        // Don't set Content-Type for FormData - browser will set it with boundary
        if (!isFormData) {
            headers.append('Content-Type', 'application/json');
        }
        headers.append('Accept', 'application/json');
        headers.append('Accept-Language', this.getLocale());
        return headers;
    }

    /**
     * Make HTTP request
     * @private
     * @template T
     * @param {string} url - Full URL
     * @param {RequestOptions & RequestInit} options - Fetch options
     * @param {boolean} isFormData - Whether the request body is FormData
     * @returns {Promise<T>} Response data
     * @throws {ApiError}
     */
    async _request(url, options = {}, isFormData = false) {
        const skipGlobalLoading = options.skipGlobalLoading === true;
        if (!skipGlobalLoading) {
            this._setLoading(true);
        }

        try {
            // Extract custom fetch options, excluding client-specific options
            const {
                responseType = 'json',
                returnHeaders = false,
                skipGlobalLoading: _,
                ...fetchOptions
            } = options;

            // Merge default headers with any custom headers
            const requestHeaders = this._getHeaders(isFormData);
            if (options.headers) {
                if (options.headers instanceof Headers) {
                    for (const [key, value] of options.headers.entries()) {
                        requestHeaders.set(key, value);
                    }
                } else {
                    Object.entries(options.headers).forEach(([key, value]) => {
                        requestHeaders.set(key, value);
                    });
                }
            }

            const response = await fetch(url, {
                ...fetchOptions,
                headers: requestHeaders
            });

            if (!response.ok) {
                throw await ApiError.fromResponse(response);
            }

            // Handle 204 No Content
            if (response.status === 204) {
                return null;
            }

            // Parse response based on requested responseType
            if (responseType === 'blob') {
                const blob = await response.blob();
                return returnHeaders ? { blob, headers: response.headers } : blob;
            }
            if (responseType === 'text') {
                return await response.text();
            }
            if (responseType === 'arraybuffer') {
                return await response.arrayBuffer();
            }

            return await response.json();
        } catch (error) {
            if (error instanceof ApiError) {
                throw error;
            }
            if (error && error.name === 'AbortError') {
                throw error;
            }

            // Network error or other fetch failure
            throw ApiError.networkError(error instanceof Error ? error : new Error(String(error)));
        } finally {
            if (!skipGlobalLoading) {
                this._setLoading(false);
            }
        }
    }

    /**
     * GET request
     * @template T
     * @param {string} endpoint - API endpoint (e.g., '/borrowers/101')
     * @param {Object} [params] - Query parameters
     * @param {RequestOptions & RequestInit} [options] - Optional fetch options
     * @returns {Promise<T>}
     */
    async get(endpoint, params = {}, options = {}) {
        const url = this._buildURL(endpoint, params);
        return this._request(url, { method: 'GET', ...options });
    }

    /**
     * POST request
     * @template T
     * @param {string} endpoint - API endpoint
     * @param {Object|FormData} data - Request body (Object for JSON, FormData for file uploads)
     * @param {Object} [params] - Query parameters
     * @param {RequestOptions & RequestInit} [options] - Optional fetch options
     * @returns {Promise<T>}
     */
    async post(endpoint, data, params = {}, options = {}) {
        const url = this._buildURL(endpoint, params);
        const isFormData = data instanceof FormData;

        return this._request(url, {
            method: 'POST',
            body: isFormData ? data : JSON.stringify(data),
            ...options
        }, isFormData);
    }

    /**
     * POST JSON data and consume a Server-Sent Events response.
     * Progress payloads are passed to onEvent; the final `result` event is returned.
     * @param {string} endpoint
     * @param {Object} data
     * @param {Object} [params]
     * @param {RequestOptions & RequestInit & {onEvent?: Function}} [options]
     * @returns {Promise<any>}
     */
    async postEventStream(endpoint, data, params = {}, options = {}) {
        const url = this._buildURL(endpoint, params);
        const {
            onEvent = () => {},
            skipGlobalLoading = false,
            headers: customHeaders,
            ...fetchOptions
        } = options;
        if (!skipGlobalLoading) this._setLoading(true);

        try {
            const headers = this._getHeaders();
            headers.set('Accept', 'text/event-stream');
            if (customHeaders) {
                if (customHeaders instanceof Headers) {
                    for (const [key, value] of customHeaders.entries()) headers.set(key, value);
                } else {
                    Object.entries(customHeaders).forEach(([key, value]) => headers.set(key, value));
                }
            }
            const response = await fetch(url, {
                method: 'POST',
                body: JSON.stringify(data),
                ...fetchOptions,
                headers
            });
            if (!response.ok) throw await ApiError.fromResponse(response);
            if (!response.body) throw new Error('Streaming response body is unavailable');

            const reader = response.body.getReader();
            const decoder = new TextDecoder();
            let buffer = '';
            let result;
            const dispatchFrame = frame => {
                let eventName = 'message';
                const dataLines = [];
                frame.replace(/\r\n/g, '\n').replace(/\r/g, '\n').split('\n').forEach(line => {
                    if (line.startsWith('event:')) eventName = line.slice(6).trim();
                    else if (line.startsWith('data:')) dataLines.push(line.slice(5).trimStart());
                });
                if (!dataLines.length) return;
                const payload = JSON.parse(dataLines.join('\n'));
                if (eventName === 'progress') onEvent(payload);
                else if (eventName === 'result') result = payload;
                else if (eventName === 'error') {
                    throw new ApiError(
                        payload.error_code || ERROR_CODES.UNKNOWN_ERROR,
                        payload.detail || payload.message || 'Stream request failed',
                        payload.context || payload.details || {},
                        payload.status_code || 500
                    );
                }
            };

            try {
                while (true) {
                    const { value, done } = await reader.read();
                    buffer += decoder.decode(value, { stream: !done });
                    let boundary;
                    const delimiter = /\r\n\r\n|\n\n|\r\r/;
                    while ((boundary = delimiter.exec(buffer))) {
                        dispatchFrame(buffer.slice(0, boundary.index));
                        buffer = buffer.slice(boundary.index + boundary[0].length);
                    }
                    if (done) break;
                }
                if (buffer.trim()) dispatchFrame(buffer);
            } catch (error) {
                await reader.cancel().catch(() => {});
                throw error;
            } finally {
                reader.releaseLock();
            }
            if (result === undefined) throw new Error('Stream ended without a result event');
            return result;
        } catch (error) {
            if (error instanceof ApiError || error?.name === 'AbortError') throw error;
            throw ApiError.networkError(error instanceof Error ? error : new Error(String(error)));
        } finally {
            if (!skipGlobalLoading) this._setLoading(false);
        }
    }

    /**
     * PUT request
     * @template T
     * @param {string} endpoint - API endpoint
     * @param {Object|FormData} data - Request body (Object for JSON, FormData for file uploads)
     * @param {Object} [params] - Query parameters
     * @param {RequestOptions & RequestInit} [options] - Optional fetch options
     * @returns {Promise<T>}
     */
    async put(endpoint, data, params = {}, options = {}) {
        const url = this._buildURL(endpoint, params);
        const isFormData = data instanceof FormData;

        return this._request(url, {
            method: 'PUT',
            body: isFormData ? data : JSON.stringify(data),
            ...options
        }, isFormData);
    }

    /**
     * PATCH request
     * @template T
     * @param {string} endpoint - API endpoint
     * @param {Object|FormData} data - Request body (Object for JSON, FormData for file uploads)
     * @param {Object} [params] - Query parameters
     * @param {RequestOptions & RequestInit} [options] - Optional fetch options
     * @returns {Promise<T>}
     */
    async patch(endpoint, data, params = {}, options = {}) {
        const url = this._buildURL(endpoint, params);
        const isFormData = data instanceof FormData;

        return this._request(url, {
            method: 'PATCH',
            body: isFormData ? data : JSON.stringify(data),
            ...options
        }, isFormData);
    }

    /**
     * DELETE request
     * @template T
     * @param {string} endpoint - API endpoint
     * @param {any} [data] - Optional request body
     * @param {Object} [params] - Query parameters
     * @param {RequestOptions & RequestInit} [options] - Optional fetch options
     * @returns {Promise<T>}
     */
    async delete(endpoint, data = null, params = {}, options = {}) {
        const url = this._buildURL(endpoint, params);
        /** @type {any} */
        const requestOptions = { method: 'DELETE', ...options };
        if (data !== null) {
            requestOptions.body = JSON.stringify(data);
        }
        return this._request(url, requestOptions);
    }

    /**
     * Download a file from a GET endpoint
     * @param {string} endpoint - API endpoint
     * @param {string} filename - Filename for download
     * @param {Object} [params] - Query parameters
     * @param {RequestOptions & RequestInit} [options] - Optional fetch options
     * @returns {Promise<void>}
     */
    async download(endpoint, filename, params = {}, options = {}) {
        const { returnHeaders = false, ...requestOptions } = options;
        const response = await this.get(endpoint, params, {
            ...requestOptions,
            responseType: 'blob',
            returnHeaders
        });
        const blob = returnHeaders ? response.blob : response;
        downloadBlob(blob, filename);
        return returnHeaders ? response.headers : undefined;
    }

    /**
     * Download a file from a POST endpoint
     * @param {string} endpoint - API endpoint
     * @param {any} data - Request body
     * @param {string} filename - Filename for download
     * @param {Object} [params] - Query parameters
     * @param {RequestOptions & RequestInit} [options] - Optional fetch options
     * @returns {Promise<void>}
     */
    async downloadPost(endpoint, data, filename, params = {}, options = {}) {
        const { returnHeaders = false, ...requestOptions } = options;
        const response = await this.post(endpoint, data, params, {
            ...requestOptions,
            responseType: 'blob',
            returnHeaders
        });
        const blob = returnHeaders ? response.blob : response;
        downloadBlob(blob, filename);
        return returnHeaders ? response.headers : undefined;
    }
}

// Create singleton instance (will be configured in app.js)
export const apiClient = new ApiClient();
