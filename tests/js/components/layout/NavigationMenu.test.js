import { describe, expect, it } from 'vitest';
import { defineComponent } from 'vue';
import { mount } from '@vue/test-utils';

import NavigationMenu from '../../../../src/bcd_web_vue/js/components/layout/NavigationMenu.js';

const NavLinkStub = defineComponent({
    name: 'NavLink',
    props: ['to', 'label', 'submenu'],
    template: `
        <div :data-nav-to="to" :data-nav-label="label">
            <span v-for="item in submenu" :key="item.to" :data-submenu-to="item.to">{{ item.label }}</span>
        </div>
    `,
});

describe('NavigationMenu', () => {
    it('has a single collection-usage submenu entry for analytical reports', () => {
        const wrapper = mount(NavigationMenu, {
            global: { stubs: { NavLink: NavLinkStub } },
        });
        const reports = wrapper.find('[data-nav-to="/reports"]');

        expect(reports.exists()).toBe(true);
        expect(reports.findAll('[data-submenu-to]').map(item => item.attributes('data-submenu-to'))).toEqual([
            '/reports/overdue',
            '/reports/active-loans',
            '/reports/holds',
            '/reports/usage',
        ]);
        wrapper.unmount();
    });
});
