/**
 * @template T
 * @param {{
 *   title: string,
 *   metadata: Array<[string, string]>,
 *   headers: string[],
 *   totalCount: number,
 *   pageSize?: number,
 *   warningText: string,
 *   confirmLarge?: boolean,
 *   fetchPage: (offset: number, limit: number) => Promise<{ items: T[], total: number }>,
 *   rowValues: (item: T) => unknown[],
 *   groupLabel?: (item: T) => string,
 *   isCurrent?: () => boolean
 * }} options
 */
export async function printPaginatedSelection({
    title,
    metadata,
    headers,
    totalCount,
    pageSize = 100,
    warningText,
    confirmLarge = true,
    fetchPage,
    rowValues,
    groupLabel,
    isCurrent = () => true,
}) {
    const printWindow = window.open('', '_blank');
    if (!printWindow) throw new Error('The print window could not be opened');

    if (confirmLarge && totalCount > 500 && !window.confirm(warningText)) {
        printWindow.close();
        return false;
    }

    try {
        const doc = printWindow.document;
        doc.open();
        doc.write('<!doctype html><html><head><meta charset="utf-8"><title></title><style>body{font:12px sans-serif;margin:20px}h1{font-size:20px}dl{display:grid;grid-template-columns:max-content 1fr;gap:4px 12px}dt{font-weight:bold}table{border-collapse:collapse;width:100%;margin-top:16px}th,td{border:1px solid #777;padding:4px;text-align:left}thead{display:table-header-group}tr{break-inside:avoid}@media print{body{margin:10mm}}</style></head><body></body></html>');
        doc.close();
        doc.title = title;

        const heading = doc.createElement('h1');
        heading.textContent = title;
        doc.body.append(heading);

        const details = doc.createElement('dl');
        for (const [label, value] of metadata) {
            const term = doc.createElement('dt');
            term.textContent = label;
            const description = doc.createElement('dd');
            description.textContent = value == null ? '' : String(value);
            details.append(term, description);
        }
        doc.body.append(details);

        const table = doc.createElement('table');
        const thead = doc.createElement('thead');
        const headerRow = doc.createElement('tr');
        for (const label of headers) {
            const cell = doc.createElement('th');
            cell.scope = 'col';
            cell.textContent = label;
            headerRow.append(cell);
        }
        thead.append(headerRow);
        const tbody = doc.createElement('tbody');
        table.append(thead, tbody);
        doc.body.append(table);

        let count = 0;
        let previousGroup;
        let hasPreviousGroup = false;
        for (let offset = 0; offset < totalCount; offset += pageSize) {
            if (printWindow.closed || !isCurrent()) {
                throw new DOMException('Print selection changed', 'AbortError');
            }
            const { items, total } = await fetchPage(offset, pageSize);
            if (printWindow.closed || !isCurrent()) {
                throw new DOMException('Print selection changed', 'AbortError');
            }
            if (!Array.isArray(items) || total !== totalCount || items.length === 0) {
                throw new Error('The print selection changed while it was being prepared');
            }
            if (items.length > pageSize || count + items.length > totalCount) {
                throw new Error('The print selection returned an invalid page');
            }
            const fragment = doc.createDocumentFragment();
            for (const item of items) {
                if (groupLabel) {
                    const currentGroup = groupLabel(item);
                    if (!hasPreviousGroup || currentGroup !== previousGroup) {
                        const groupRow = doc.createElement('tr');
                        const groupCell = doc.createElement('th');
                        groupCell.colSpan = headers.length;
                        groupCell.scope = 'rowgroup';
                        groupCell.textContent = currentGroup;
                        groupRow.append(groupCell);
                        fragment.append(groupRow);
                    }
                    previousGroup = currentGroup;
                    hasPreviousGroup = true;
                }
                const row = doc.createElement('tr');
                for (const value of rowValues(item)) {
                    const cell = doc.createElement('td');
                    cell.textContent = value == null ? '' : String(value);
                    row.append(cell);
                }
                fragment.append(row);
            }
            tbody.append(fragment);
            count += items.length;
        }
        if (count !== totalCount || printWindow.closed || !isCurrent()) {
            throw new DOMException('Print selection changed', 'AbortError');
        }

        printWindow.addEventListener('afterprint', () => {
            doc.body.replaceChildren();
            printWindow.close();
        }, { once: true });
        printWindow.focus();
        printWindow.print();
        return true;
    } catch (error) {
        printWindow.close();
        throw error;
    }
}
