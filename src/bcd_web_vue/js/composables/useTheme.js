// @ts-check
/**
 * Browser-local visual theme preference for the web UI.
 * Theme IDs are applied to the document root; components remain theme-agnostic.
 */

import { getItem, setItem } from '../utils/storage.js';

export const DEFAULT_THEME = 'default';
export const AUTO_THEME_ID = 'auto';
export const THEME_STORAGE_KEY = 'theme';
export const THEME_MODE_STORAGE_KEY = 'theme_mode';

export const WEB_THEMES = Object.freeze([
    Object.freeze({ id: AUTO_THEME_ID, labelKey: 'settings.themes.auto' }),
    Object.freeze({ id: DEFAULT_THEME, labelKey: 'settings.themes.default' }),
    Object.freeze({ id: 'noel', labelKey: 'settings.themes.noel' }),
    Object.freeze({ id: 'halloween', labelKey: 'settings.themes.halloween' }),
    Object.freeze({ id: 'spring', labelKey: 'settings.themes.spring' }),
    Object.freeze({ id: 'carnival', labelKey: 'settings.themes.carnival' }),
    Object.freeze({ id: 'back-to-school', labelKey: 'settings.themes.backToSchool' }),
    Object.freeze({ id: 'summer-holidays', labelKey: 'settings.themes.summerHolidays' })
]);

/** @type {Set<string>} */
const supportedThemeIds = new Set(WEB_THEMES
    .filter(({ id }) => id !== AUTO_THEME_ID)
    .map(({ id }) => id));
const savedTheme = getItem(THEME_STORAGE_KEY, DEFAULT_THEME);
const migratedTheme = savedTheme === 'noel-rouge' ? 'halloween' : savedTheme;
const initialManualTheme = supportedThemeIds.has(migratedTheme) ? migratedTheme : DEFAULT_THEME;
const savedMode = getItem(THEME_MODE_STORAGE_KEY, 'manual');

/** The saved manual choice, retained while automatic mode is active. */
export const selectedTheme = Vue.ref(initialManualTheme);
/** @type {import('vue').Ref<string>} */
export const themeMode = Vue.ref(savedMode === AUTO_THEME_ID ? AUTO_THEME_ID : 'manual');
export const currentTheme = Vue.ref(
    themeMode.value === AUTO_THEME_ID ? getAutomaticTheme() : selectedTheme.value
);

if (migratedTheme !== savedTheme && supportedThemeIds.has(migratedTheme)) {
    setItem(THEME_STORAGE_KEY, migratedTheme);
}

/** @param {string} themeId */
function applyTheme(themeId) {
    if (typeof document !== 'undefined') {
        document.documentElement.dataset.bcdTheme = themeId;
    }
}

function updateAppliedTheme() {
    currentTheme.value = themeMode.value === AUTO_THEME_ID
        ? getAutomaticTheme()
        : selectedTheme.value;
    applyTheme(currentTheme.value);
}

/**
 * Return the date-driven theme for a browser-local calendar month.
 * @param {Date} [date]
 * @returns {string}
 */
export function getAutomaticTheme(date = new Date()) {
    if (!(date instanceof Date) || Number.isNaN(date.getTime())) return DEFAULT_THEME;

    switch (date.getMonth() + 1) {
        case 2: return 'carnival';
        case 4: return 'spring';
        case 6:
        case 7:
        case 8: return 'summer-holidays';
        case 9: return 'back-to-school';
        case 10: return 'halloween';
        case 12: return 'noel';
        default: return DEFAULT_THEME;
    }
}

// Apply the browser preference before the app mounts, including safe fallback
// when an older/unknown theme identifier is found in localStorage.
updateAppliedTheme();

/**
 * Select and persist a supported manual theme. Selecting one exits automatic mode.
 * @param {string} themeId
 * @returns {boolean} Whether the requested theme was supported.
 */
export function setTheme(themeId) {
    if (!supportedThemeIds.has(themeId)) return false;

    selectedTheme.value = themeId;
    setItem(THEME_STORAGE_KEY, themeId);
    themeMode.value = 'manual';
    setItem(THEME_MODE_STORAGE_KEY, 'manual');
    scheduleAutomaticRefresh();
    updateAppliedTheme();
    return true;
}

/**
 * Change between the saved manual choice and date-driven themes.
 * @param {string} mode
 * @returns {boolean} Whether the requested mode was supported.
 */
export function setThemeMode(mode) {
    if (mode !== 'manual' && mode !== AUTO_THEME_ID) return false;

    themeMode.value = mode;
    setItem(THEME_MODE_STORAGE_KEY, mode);
    updateAppliedTheme();
    scheduleAutomaticRefresh();
    return true;
}

/** @type {number | null} */
let monthChangeTimer = null;

function refreshAutomaticTheme() {
    if (themeMode.value !== AUTO_THEME_ID) return;
    updateAppliedTheme();
    scheduleAutomaticRefresh();
}

function scheduleAutomaticRefresh() {
    if (typeof window === 'undefined') return;
    if (monthChangeTimer !== null) {
        window.clearTimeout(monthChangeTimer);
        monthChangeTimer = null;
    }
    if (themeMode.value !== AUTO_THEME_ID) return;

    const now = new Date();
    const nextMonth = new Date(now.getFullYear(), now.getMonth() + 1, 1);
    monthChangeTimer = window.setTimeout(
        refreshAutomaticTheme,
        Math.max(1, nextMonth.getTime() - now.getTime())
    );
}

if (typeof window !== 'undefined') {
    window.addEventListener('focus', refreshAutomaticTheme);
    if (typeof document !== 'undefined') {
        document.addEventListener('visibilitychange', () => {
            if (document.visibilityState === 'visible') refreshAutomaticTheme();
        });
    }
}

scheduleAutomaticRefresh();
