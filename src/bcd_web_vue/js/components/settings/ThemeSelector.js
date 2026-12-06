/** Browser-local appearance preference selector. */

const { defineComponent } = Vue;
const { useI18n } = VueI18n;
import {
    AUTO_THEME_ID,
    selectedTheme,
    setTheme,
    setThemeMode,
    themeMode,
    WEB_THEMES
} from '../../composables/useTheme.js';

export default defineComponent({
    name: 'ThemeSelector',

    setup() {
        const { t } = useI18n();

        const updateTheme = (event) => {
            if (event.target.value === AUTO_THEME_ID) {
                setThemeMode(AUTO_THEME_ID);
            } else {
                setTheme(event.target.value);
            }
        };

        return {
            t,
            selectedTheme,
            themeMode,
            autoThemeId: AUTO_THEME_ID,
            themes: WEB_THEMES,
            updateTheme
        };
    },

    template: `
        <section class="appearance-settings" aria-labelledby="appearance-settings-title">
            <h4 id="appearance-settings-title" class="border-bottom pb-2 mb-3">
                <i class="bi bi-palette me-1" aria-hidden="true"></i>
                {{ t('settings.appearance') }}
            </h4>
            <div class="row g-3 align-items-center">
                <div class="col-12">
                    <label for="bcd-theme-select" class="form-label">{{ t('settings.theme') }}</label>
                    <select
                        id="bcd-theme-select"
                        class="form-select"
                        :value="themeMode === autoThemeId ? autoThemeId : selectedTheme"
                        @change="updateTheme"
                    >
                        <option v-for="theme in themes" :key="theme.id" :value="theme.id">
                            {{ t(theme.labelKey) }}
                        </option>
                    </select>
                    <small class="form-text text-muted">
                        {{ t(themeMode === autoThemeId ? 'settings.theme_auto_help' : 'settings.theme_help') }}
                    </small>
                </div>
            </div>
        </section>
    `
});
