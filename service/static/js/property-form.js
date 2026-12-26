import { readToken, saveToken } from "./api.js";
import { element } from "./dom.js";
import { PropertyRequest } from "./property-request.js";

export class PropertyForm {
    /** @param {Document} root */
    constructor(root) {
        this.root = root;
        this.form = element(root, "#property-form", HTMLFormElement);
        this.tokenInput = element(root, "#api-token", HTMLInputElement);
        this.access = element(root, "#access-settings", HTMLDetailsElement);
        /** @type {Record<string, string[]>} */
        this.stations = {};
    }

    /** @returns {void} */
    initialize() {
        this.tokenInput.value = readToken();
        for (const link of this.root.querySelectorAll(".header-link")) {
            link.addEventListener("click", () => this.rememberToken());
        }
        this.updateAccess();
        this.tokenInput.addEventListener("input", () => this.updateAccess());
        element(this.root, "#toggle-token", HTMLButtonElement).addEventListener("click", () => this.toggleToken());
        element(this.root, "#metro", HTMLSelectElement).addEventListener("change", () => this.fillStations());
        this.form.addEventListener("change", event => this.exclusiveOptions(event));
    }

    /** @returns {PropertyRequest} */
    read() {
        const values = Object.fromEntries([...new FormData(this.form)].map(([key, value]) => [key, String(value)]));
        return new PropertyRequest(values);
    }

    /** @returns {boolean} */
    validate() {
        const floor = element(this.form, "#floor", HTMLInputElement);
        const floors = element(this.form, "#total-floors", HTMLInputElement);
        floor.setCustomValidity(Number(floor.value) > Number(floors.value) ? "Этаж квартиры не может быть выше этажности дома." : "");
        const invalid = this.form.querySelector(":invalid");
        const disclosure = invalid?.closest("details");
        if (disclosure) disclosure.open = true;
        return this.form.reportValidity();
    }

    /** @returns {string} */
    token() { return this.tokenInput.value.trim(); }

    /** @returns {void} */
    rememberToken() {
        saveToken(this.token());
    }

    /** @param {string} message @returns {void} */
    requireToken(message) {
        this.showError(message);
        this.access.open = true;
        this.tokenInput.focus();
    }

    /** @param {string} message @returns {void} */
    showError(message = "") {
        const output = element(this.root, "#form-error", HTMLElement);
        output.textContent = message;
        output.hidden = !message;
    }

    /** @returns {void} */
    reset() {
        this.form.reset();
        element(this.form, "#floor", HTMLInputElement).setCustomValidity("");
        this.fillStations();
        this.showError();
    }

    /** @param {Record<string, any>} options @returns {void} */
    populate(options) {
        const cities = element(this.root, "#locations", HTMLDataListElement);
        cities.replaceChildren(...options.locations.map(location => new Option(location, location)));
        for (const [id, key] of [["object-type", "object_types"], ["sort-by", "sort_options"], ["house-material", "house_material_types"], ["flat-share", "flat_share_options"]]) {
            this.addOptions(id, Object.entries(options[key]));
        }
        this.stations = options.metro;
        this.addOptions("metro", Object.keys(options.metro).map(name => [name, name]));
        for (const id of ["start-page", "end-page"]) element(this.root, `#${id}`, HTMLInputElement).max = String(options.max_page);
        element(this.root, "#pages-hint", HTMLElement).textContent = `Одна страница — около 28 объявлений. Не больше ${options.max_pages_per_request} страниц за один поиск.`;
    }

    /** @param {string} id @param {Array<[string, string]>} entries @returns {void} */
    addOptions(id, entries) {
        const select = element(this.root, `#${id}`, HTMLSelectElement);
        for (const [value, label] of entries) select.add(new Option(label, value));
    }

    /** @returns {void} */
    fillStations() {
        const metro = element(this.root, "#metro", HTMLSelectElement).value;
        const station = element(this.root, "#metro-station", HTMLSelectElement);
        station.replaceChildren(new Option("Любая", ""));
        station.disabled = !metro;
        const names = [...new Set(this.stations[metro] || [])].sort((a, b) => a.localeCompare(b, "ru"));
        for (const name of names) station.add(new Option(name, name));
    }

    /** @param {Event} event @returns {void} */
    exclusiveOptions(event) {
        const input = event.target;
        if (!(input instanceof HTMLInputElement) || !input.checked) return;
        const other = input.name === "only_flat" ? "only_apartment" : input.name === "only_apartment" ? "only_flat" : "";
        if (other) element(this.form, `[name="${other}"]`, HTMLInputElement).checked = false;
    }

    /** @returns {void} */
    updateAccess() {
        element(this.root, "#access-label", HTMLElement).textContent = this.token() ? "Ключ указан" : "Ключ доступа";
        element(this.root, "#access-dot", HTMLElement).classList.toggle("is-ready", Boolean(this.token()));
    }

    /** @returns {void} */
    toggleToken() {
        const visible = this.tokenInput.type === "password";
        this.tokenInput.type = visible ? "text" : "password";
        const button = element(this.root, "#toggle-token", HTMLButtonElement);
        button.setAttribute("aria-pressed", String(visible));
        button.setAttribute("aria-label", visible ? "Скрыть ключ" : "Показать ключ");
    }
}
