// @ts-check

/**
 * Downloads a Blob as a file with the given filename.
 * Defers object URL cleanup briefly so browsers can start the download.
 *
 * @param {Blob} blob - The blob to download.
 * @param {string} filename - The target filename.
 */
export function downloadBlob(blob, filename) {
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    try {
        a.click();
    } finally {
        document.body.removeChild(a);
        window.setTimeout(() => window.URL.revokeObjectURL(url), 1000);
    }
}
