/**
 * @template {Element} T
 * @param {Document | Element} root
 * @param {string} selector
 * @param {new (...args: any[]) => T} kind
 * @returns {T}
 */
export function element(root, selector, kind) {
    const node = root.querySelector(selector);
    if (!(node instanceof kind)) throw new Error(`Missing interface element: ${selector}`);
    return node;
}
