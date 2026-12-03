import {
    loadOpenApiDocument,
    resetOpenApiDocumentCache,
    getMaxLengthForField,
    validateRequestParameters,
    validateRequestPayload
} from '../api/openapiConstraints.js';
import { apiClient } from '../api/client.js';

const { onMounted, ref } = Vue;

function basePathFor(client) {
    const baseURL = client.baseURL || '/api/v1';
    if (/^https?:\/\//i.test(baseURL)) return new URL(baseURL).pathname;
    return baseURL;
}

/**
 * Load constraints for one OpenAPI write operation and validate its payloads.
 * A write must await validatePayload; failed/missing metadata is fail-closed.
 */
export function formatConstraintErrors(validation, t) {
    return Object.fromEntries(validation.errors.map(error => {
        const field = error.derivedField === 'full_name'
            ? 'last_name'
            : String(error.fieldPath).replace(/\[\d+\]/g, '').split('.').at(-1);
        return [field, t('validation.max_length', { maximum: error.maximum, actual: error.actual })];
    }));
}

export function constraintUnavailableMessage(t) {
    return t('validation.constraints_unavailable');
}

const validityClearListeners = new WeakSet();

function normalizeControlIdentifier(value) {
    return String(value || '').toLowerCase().replace(/[^a-z0-9]/g, '');
}

/** Display request-boundary failures with native constraint-validation UI where a field exists. */
export function reportConstraintErrors(validation, t, formElement = undefined) {
    const active = typeof document !== 'undefined' ? document.activeElement : null;
    const form = formElement === undefined
        ? (active?.form || active?.closest?.('form') || null)
        : formElement;
    if (!form || !validation.errors.length) return formatConstraintErrors(validation, t);

    const controls = Array.from(form.querySelectorAll('input, textarea, select'))
        .filter(control => typeof control.setCustomValidity === 'function');
    controls.forEach(control => {
        control.setCustomValidity('');
        control.removeAttribute('aria-invalid');
        if (!validityClearListeners.has(control)) {
            const clear = () => {
                control.setCustomValidity('');
                control.removeAttribute('aria-invalid');
            };
            control.addEventListener('input', clear);
            control.addEventListener('change', clear);
            validityClearListeners.add(control);
        }
    });

    const fallbackErrors = {};
    for (const error of validation.errors) {
        const field = error.derivedField === 'full_name'
            ? 'last_name'
            : String(error.fieldPath).replace(/\[\d+\]/g, '').split('.').at(-1);
        const normalizedField = normalizeControlIdentifier(field);
        const matchingControls = controls.filter(control => {
            if (!control.willValidate) return false;
            const identifiers = [control.name, control.id, control.dataset.constraintField];
            const testId = control.closest('[data-testid]')?.dataset.testid;
            if (testId) identifiers.push(testId);
            return identifiers.some(identifier => {
                const normalized = normalizeControlIdentifier(identifier);
                return normalized === normalizedField || normalized.endsWith(normalizedField);
            });
        });
        const message = t('validation.max_length', {
            maximum: error.maximum,
            actual: error.actual
        });
        if (!matchingControls.length) {
            fallbackErrors[field] = message;
            continue;
        }
        matchingControls.forEach(control => {
            control.setCustomValidity(message);
            control.setAttribute('aria-invalid', 'true');
        });
    }

    if (controls.some(control => !control.validity.valid)) {
        form.classList.add('was-validated');
        form.reportValidity();
    }
    return fallbackErrors;
}

export function useRequestConstraints(method, endpoint, { client = apiClient } = {}) {
    const document = ref(null);
    const loading = ref(true);
    const error = ref(null);
    const basePath = basePathFor(client);
    const getEndpoint = () => (typeof endpoint === 'function' ? endpoint() : endpoint);

    const ensureLoaded = async () => {
        if (document.value) return document.value;
        loading.value = true;
        error.value = null;
        try {
            const loaded = await loadOpenApiDocument(client);
            // Resolve the operation now so a missing route is not treated as success.
            getMaxLengthForField(loaded, method, getEndpoint(), '__contract_check__', basePath);
            document.value = loaded;
            return loaded;
        } catch (loadError) {
            error.value = loadError;
            throw loadError;
        } finally {
            loading.value = false;
        }
    };

    const fieldMaxLength = (fieldPath) => {
        if (!document.value) return null;
        try {
            return getMaxLengthForField(
                document.value,
                method,
                getEndpoint(),
                fieldPath,
                basePath
            );
        } catch (lookupError) {
            error.value = lookupError;
            return null;
        }
    };

    const validatePayload = async (payload) => {
        const loaded = await ensureLoaded();
        return validateRequestPayload(
            loaded,
            method,
            getEndpoint(),
            payload,
            { basePath }
        );
    };

    const validateParameters = async (parameters) => {
        const loaded = await ensureLoaded();
        return validateRequestParameters(
            loaded,
            method,
            getEndpoint(),
            parameters,
            { basePath }
        );
    };

    const retry = async () => {
        resetOpenApiDocumentCache();
        document.value = null;
        return ensureLoaded();
    };

    onMounted(() => {
        ensureLoaded().catch(() => {});
    });

    return { loading, error, fieldMaxLength, validatePayload, validateParameters, retry };
}
