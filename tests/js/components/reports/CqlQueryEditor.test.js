import { describe, expect, it, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';

import CqlQueryEditor from '../../../../src/bcd_web_vue/js/components/reports/CqlQueryEditor.js';

describe('CqlQueryEditor', () => {
    it('starts with a compact single-line input', () => {
        const wrapper = mount(CqlQueryEditor);
        const input = wrapper.get('input');

        expect(input.attributes('type')).toBe('text');
        expect(wrapper.find('textarea').exists()).toBe(false);
        expect(input.element.style.height).toBe('100%');
        wrapper.unmount();
    });

    it('provides a localized CQL help panel beside the query controls', () => {
        const wrapper = mount(CqlQueryEditor);
        const helpPanel = wrapper.findComponent({ name: 'HelpPanel' });

        expect(helpPanel.exists()).toBe(true);
        expect(helpPanel.props('section')).toBe('cql');
        expect(helpPanel.props('iconOnly')).toBe(true);
        const controls = Array.from(wrapper.element.children);
        expect(controls.indexOf(helpPanel.element))
            .toBeLessThan(controls.indexOf(wrapper.get('[data-testid="cql-multiline-mode-toggle"]').element));
        wrapper.unmount();
    });

    it('applies the search on Enter', () => {
        const wrapper = mount(CqlQueryEditor);
        const event = new KeyboardEvent('keydown', {
            key: 'Enter',
            bubbles: true,
            cancelable: true,
        });

        wrapper.get('input').element.dispatchEvent(event);

        expect(event.defaultPrevented).toBe(true);
        expect(wrapper.emitted('apply')).toHaveLength(1);
        wrapper.unmount();
    });

    it('applies search on Alt+Enter while single-line mode is active', () => {
        const wrapper = mount(CqlQueryEditor);
        const event = new KeyboardEvent('keydown', {
            key: 'Enter',
            altKey: true,
            bubbles: true,
            cancelable: true,
        });

        wrapper.get('input').element.dispatchEvent(event);

        expect(event.defaultPrevented).toBe(true);
        expect(wrapper.emitted('apply')).toHaveLength(1);
        wrapper.unmount();
    });

    it('uses Enter to add a line in multiline mode', async () => {
        const wrapper = mount(CqlQueryEditor, {
            props: { modelValue: 'abcDEFxyz' },
        });
        const toggle = wrapper.get('[data-testid="cql-multiline-mode-toggle"]');
        expect(wrapper.get('input').exists()).toBe(true);
        await toggle.trigger('click');
        await flushPromises();
        expect(wrapper.find('input').exists()).toBe(false);
        const textarea = wrapper.get('textarea').element;
        expect(textarea.rows).toBe(3);
        expect(textarea.style.height).toBe('auto');
        textarea.setSelectionRange(3, 6);
        const event = new KeyboardEvent('keydown', {
            key: 'Enter',
            bubbles: true,
            cancelable: true,
        });

        textarea.dispatchEvent(event);
        await flushPromises();

        expect(toggle.attributes('aria-pressed')).toBe('true');
        expect(event.defaultPrevented).toBe(true);
        expect(wrapper.emitted('update:modelValue')).toEqual([['abc\nxyz']]);
        expect(wrapper.emitted('apply')).toBeUndefined();
        expect(wrapper.classes()).toContain('cql-query-editor');
        expect(wrapper.findComponent({ name: 'HelpPanel' }).classes()).toContain('cql-help-panel');
        wrapper.unmount();
    });

    it('converts scanned barcode lines to CQL when applying in multiline mode', async () => {
        const query = '.123\n.456';
        const wrapper = mount(CqlQueryEditor, {
            props: {
                modelValue: query,
                schema: { indexes: [], aliases: {}, barcodePrefixes: ['.'] },
            },
        });
        await wrapper.get('[data-testid="cql-multiline-mode-toggle"]').trigger('click');

        wrapper.vm.applyQuery();

        const barcodeQuery = 'bcd.barcode any ".123 .456"';
        expect(wrapper.emitted('update:modelValue')).toEqual([[barcodeQuery]]);
        expect(wrapper.emitted('apply')).toEqual([[barcodeQuery]]);
        wrapper.unmount();
    });

    it('suggests indexes after the three-character namespace prefix and explains the exact index', async () => {
        const wrapper = mount(CqlQueryEditor, {
            props: {
                modelValue: 'dc.',
                schema: {
                    indexes: [
                        { index: 'dc.title', type: 'text', relations: ['=', 'all'] },
                        { index: 'dc.subtitle', type: 'text', relations: ['=', 'all'] },
                        { index: 'dc.subject', type: 'text', relations: ['=', 'all'] },
                        { index: 'stats.rotation', type: 'number', relations: ['=', '>='] },
                    ],
                    aliases: {},
                },
            },
            attachTo: document.body,
        });
        const input = wrapper.get('input');
        input.element.setSelectionRange(3, 3);
        await input.trigger('click');

        const suggestion = wrapper.findAll('[role="option"]')
            .find(option => option.find('.font-monospace').text() === 'dc.title');
        expect(suggestion).toBeDefined();
        expect(suggestion.text()).toContain('reports.usage.titleSearch');
        const subtitleSuggestion = wrapper.findAll('[role="option"]')
            .find(option => option.find('.font-monospace').text() === 'dc.subtitle');
        expect(subtitleSuggestion).toBeDefined();
        expect(subtitleSuggestion.text())
            .toContain('reports.usage.cqlSuggestion.fields.subtitle');

        const subjectQuery = 'dc.subject';
        await wrapper.setProps({ modelValue: subjectQuery });
        input.element.setSelectionRange(subjectQuery.length, subjectQuery.length);
        await input.trigger('click');
        expect(wrapper.findAll('[role="option"]')
            .some(option => option.find('.font-monospace').text() === 'dc.subject')).toBe(true);
        expect(wrapper.findAll('[role="option"]')
            .some(option => option.find('.font-monospace').text() === 'dc.subjects')).toBe(false);

        await wrapper.setProps({ modelValue: 'stats.' });
        input.element.setSelectionRange(6, 6);
        await input.trigger('click');
        expect(wrapper.findAll('[role="option"]')
            .some(option => option.find('.font-monospace').text() === 'stats.rotation')).toBe(true);
        wrapper.unmount();
    });

    it('suggests title and subtitle values from their CQL fields', async () => {
        const values = {
            'dc.title': ["Harry Potter à l'école des sorciers — Folio junior, 899"],
            'dc.subtitle': ['Un grand voyage'],
        };
        const valueLoader = vi.fn(async (field, search) => {
            const fieldValues = values[field] || [];
            return fieldValues
                .filter(value => value.toLocaleLowerCase().includes(search.toLocaleLowerCase()))
                .map(value => ({ key: value, label: value }));
        });
        const schema = {
            indexes: [
                {
                    index: 'dc.title',
                    type: 'text',
                    relations: ['=', 'all'],
                    optionField: 'dc.title',
                },
                {
                    index: 'dc.subtitle',
                    type: 'text',
                    relations: ['=', 'all'],
                    optionField: 'dc.subtitle',
                },
            ],
            aliases: {},
        };

        for (const [query, field, search, expected] of [
            [
                'dc.title = Harry',
                'dc.title',
                'Harry',
                "Harry Potter à l'école des sorciers — Folio junior, 899",
            ],
            ['dc.subtitle = grand', 'dc.subtitle', 'grand', 'Un grand voyage'],
        ]) {
            const wrapper = mount(CqlQueryEditor, {
                props: { modelValue: query, schema, valueLoader },
                attachTo: document.body,
            });
            const input = wrapper.get('input');
            input.element.focus();
            input.element.setSelectionRange(query.length, query.length);
            await input.trigger('click');
            await new Promise(resolve => setTimeout(resolve, 140));
            await flushPromises();

            expect(valueLoader).toHaveBeenLastCalledWith(field, search);
            expect(wrapper.findAll('[role="option"]').map(option => option.text())).toContain(expected);
            wrapper.unmount();
        }
    });

    it('suggests availability values after an equals relation', async () => {
        const values = ['available', 'borrowed', 'reserved']
            .map(value => ({ key: value, label: value }));
        const valueLoader = vi.fn(async (_field, search) => values.filter(option =>
            option.label.includes(search.toLocaleLowerCase())));
        const query = 'bcd.availability = ';
        const wrapper = mount(CqlQueryEditor, {
            props: {
                modelValue: query,
                schema: {
                    indexes: [{
                        index: 'bcd.availability',
                        type: 'text',
                        relations: ['=', '==', 'exact'],
                        optionField: 'bcd.availability',
                    }],
                    aliases: {},
                },
                valueLoader,
            },
            attachTo: document.body,
        });
        const input = wrapper.get('input');
        input.element.focus();
        input.element.setSelectionRange(query.length, query.length);
        await input.trigger('click');
        await new Promise(resolve => setTimeout(resolve, 140));
        await flushPromises();

        expect(valueLoader).toHaveBeenCalledWith('bcd.availability', '');
        expect(wrapper.findAll('[role="option"]').map(option => option.text())).toEqual(values.map(
            option => option.label,
        ));
        wrapper.unmount();
    });

    it('suggests matching values after an equals sign when the value has fewer than three characters', async () => {
        const values = [
            { key: 'book', label: 'Book' },
            { key: 'magazine', label: 'Magazine' },
        ];
        const valueLoader = vi.fn(async (_field, search) => values.filter(option =>
            option.label.toLocaleLowerCase().includes(search.toLocaleLowerCase())));
        const query = 'dc.type = Bo';
        const wrapper = mount(CqlQueryEditor, {
            props: {
                modelValue: query,
                schema: {
                    indexes: [{
                        index: 'dc.type', type: 'text', relations: ['=', '<>'],
                        optionField: 'medium_type',
                    }],
                    aliases: {},
                },
                valueLoader,
            },
            attachTo: document.body,
        });
        const textarea = wrapper.get('input');
        textarea.element.focus();
        textarea.element.setSelectionRange(query.length, query.length);
        await textarea.trigger('click');
        await new Promise(resolve => setTimeout(resolve, 140));
        await flushPromises();

        expect(valueLoader).toHaveBeenCalledWith('medium_type', 'Bo');
        expect(wrapper.findAll('[role="option"]').map(option => option.text())).toEqual([
            'Book',
        ]);

        const nextQuery = 'dc.type = Mag';
        await wrapper.setProps({ modelValue: nextQuery });
        textarea.element.setSelectionRange(nextQuery.length, nextQuery.length);
        await textarea.trigger('click');
        await new Promise(resolve => setTimeout(resolve, 140));
        await flushPromises();

        expect(valueLoader).toHaveBeenLastCalledWith('medium_type', 'Mag');
        expect(wrapper.findAll('[role="option"]').map(option => option.text())).toEqual([
            'Magazine',
        ]);
        wrapper.unmount();
    });

    it('keeps multiword values intact with or without quotes while completing', async () => {
        const valueLoader = vi.fn(async (_field, search) => (
            'mr tan'.includes(search.toLocaleLowerCase())
                ? [{ key: 'Mr Tan', label: 'Mr Tan' }]
                : []
        ));
        const schema = {
            indexes: [
                { index: 'dc.type', type: 'text', relations: ['=', '<>'], optionField: 'medium_type' },
                { index: 'dc.creator', type: 'text', relations: ['=', '<>'], optionField: 'author' },
            ],
            aliases: {},
        };
        for (const query of [
            'dc.creator = Mr Tan',
            'dc.creator = "Mr Tan"',
            'dc.type = "Bande dessinée" NOT dc.creator = Mr Tan',
        ]) {
            const wrapper = mount(CqlQueryEditor, {
                props: { modelValue: query, schema, valueLoader },
                attachTo: document.body,
            });
            const input = wrapper.get('input');
            input.element.focus();
            input.element.setSelectionRange(query.length, query.length);
            await input.trigger('click');
            await new Promise(resolve => setTimeout(resolve, 140));
            await flushPromises();

            if (query.includes(' NOT ')) {
                expect(valueLoader).toHaveBeenLastCalledWith(
                    'author', 'Mr Tan', 'dc.type = "Bande dessinée"'
                );
            } else {
                expect(valueLoader).toHaveBeenLastCalledWith('author', 'Mr Tan');
            }
            expect(wrapper.findAll('[role="option"]').map(option => option.text())).toEqual(['Mr Tan']);
            wrapper.unmount();
        }
    });

    it('passes completed CQL clauses as context for later value suggestions', async () => {
        const valueLoader = vi.fn().mockResolvedValue([{ key: 'Bande dessinée', label: 'Bande dessinée' }]);
        const query = 'dc.creator = "Mr Tan" AND dc.type = BD';
        const wrapper = mount(CqlQueryEditor, {
            props: {
                modelValue: query,
                schema: {
                    indexes: [
                        { index: 'dc.creator', type: 'text', relations: ['='], optionField: 'dc.creator' },
                        { index: 'dc.type', type: 'text', relations: ['='], optionField: 'dc.type' },
                    ],
                    aliases: {},
                },
                valueLoader,
            },
            attachTo: document.body,
        });
        const input = wrapper.get('input');
        input.element.focus();
        input.element.setSelectionRange(query.length, query.length);
        await input.trigger('click');
        await new Promise(resolve => setTimeout(resolve, 140));
        await flushPromises();

        expect(valueLoader).toHaveBeenCalledWith(
            'dc.type',
            'BD',
            'dc.creator = "Mr Tan"',
        );
        expect(wrapper.findAll('[role="option"]').map(option => option.text())).toEqual([
            'Bande dessinée',
        ]);
        wrapper.unmount();
    });

    it('inserts the displayed value with its original casing', async () => {
        const query = 'dc.creator == "ponti, cla"';
        const wrapper = mount(CqlQueryEditor, {
            props: {
                modelValue: query,
                schema: {
                    indexes: [{
                        index: 'dc.creator', type: 'text', relations: ['=', '=='],
                        optionField: 'author',
                    }],
                    aliases: {},
                },
                valueLoader: vi.fn().mockResolvedValue([
                    { key: 'ponti, claude', label: 'Ponti, Claude' },
                ]),
            },
            attachTo: document.body,
        });
        const textarea = wrapper.get('input');
        textarea.element.focus();
        textarea.element.setSelectionRange(query.length, query.length);
        await textarea.trigger('click');
        await new Promise(resolve => setTimeout(resolve, 140));
        await flushPromises();
        await wrapper.get('[role="option"]').trigger('mousedown');

        expect(wrapper.emitted('update:modelValue').at(-1)[0])
            .toBe('dc.creator == "Ponti, Claude" ');
        wrapper.unmount();
    });

    it('converts a pasted list of configured barcodes to a grouped CQL search', async () => {
        const wrapper = mount(CqlQueryEditor, {
            props: {
                schema: {
                    indexes: [],
                    aliases: {},
                    barcodePrefixes: ['.', 'BC-'],
                },
            },
            attachTo: document.body,
        });
        const textarea = wrapper.get('input');
        const paste = new Event('paste', { bubbles: true, cancelable: true });
        Object.defineProperty(paste, 'clipboardData', {
            value: { getData: () => '.101\nBC-202\n' },
        });
        textarea.element.setSelectionRange(0, 0);
        textarea.element.dispatchEvent(paste);
        await flushPromises();

        expect(paste.defaultPrevented).toBe(true);
        expect(wrapper.emitted('update:modelValue').at(-1)[0])
            .toBe('bcd.barcode any ".101 BC-202"');
        wrapper.unmount();
    });

    it('leaves ordinary multiline text unchanged when it is not a prefixed barcode list', async () => {
        const wrapper = mount(CqlQueryEditor, {
            props: {
                schema: { indexes: [], aliases: {}, barcodePrefixes: ['.'] },
            },
        });
        const paste = new Event('paste', { bubbles: true, cancelable: true });
        Object.defineProperty(paste, 'clipboardData', {
            value: { getData: () => '.101\nTitle' },
        });
        wrapper.get('input').element.dispatchEvent(paste);

        expect(paste.defaultPrevented).toBe(false);
        expect(wrapper.emitted('update:modelValue')).toBeUndefined();
        wrapper.unmount();
    });
});
