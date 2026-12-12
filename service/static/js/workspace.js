import { ApiClient, ApiError } from "./api.js";
import { element } from "./dom.js";
import { PropertyForm } from "./property-form.js";
import { ResultsView } from "./results-view.js";

class PropertyWorkspace {
    /** @param {Document} root */
    constructor(root) {
        this.root = root;
        this.form = new PropertyForm(root);
        this.view = new ResultsView(root);
        this.api = new ApiClient();
        this.busy = false;
        this.hasResult = false;
    }

    /** @returns {void} */
    initialize() {
        this.form.initialize();
        this.form.form.addEventListener("submit", event => { event.preventDefault(); void this.submit(); });
        element(this.root, "#reset-example", HTMLButtonElement).addEventListener("click", () => this.reset());
        this.form.form.addEventListener("input", () => this.parametersChanged());
        this.view.reset(this.form.read());
        void this.loadOptions();
    }

    /** @returns {Promise<void>} */
    async loadOptions() {
        try {
            this.form.populate(await this.api.request("/api/parse/options"));
        } catch {
            const notice = element(this.root, "#options-error", HTMLElement);
            notice.hidden = false;
            notice.textContent = "Справочники пока недоступны. Основные параметры можно заполнить вручную.";
        }
    }

    /** @returns {Promise<void>} */
    async submit() {
        if (this.busy || !this.form.validate()) return;
        this.form.showError();
        const token = this.form.token();
        if (!token) { this.form.requireToken("Укажите ключ доступа в правом верхнем углу."); return; }
        const request = this.form.read();
        this.form.rememberToken();
        this.form.access.open = false;
        this.setBusy(true);
        this.view.prepare(request);
        try {
            await Promise.allSettled([this.estimate(request, token), this.search(request, token)]);
        } finally {
            this.hasResult = true;
            this.setBusy(false);
        }
    }

    /** @param {import('./property-request.js').PropertyRequest} request @param {string} token @returns {Promise<void>} */
    async estimate(request, token) {
        if (!request.canEstimate()) {
            this.view.estimateError("Модель оценивает продажу 1–3-комнатных квартир до 300 м² в Москве. Для ваших параметров найдём объявления ниже.", true);
            return;
        }
        try {
            const price = await this.api.request("/api/numbers", request.predictionPayload(), token);
            this.view.showEstimate(Number(price), Number(request.values.area));
        } catch (error) {
            this.view.estimateError(this.message(error));
            this.checkAccess(error);
        }
    }

    /** @param {import('./property-request.js').PropertyRequest} request @param {string} token @returns {Promise<void>} */
    async search(request, token) {
        try {
            const result = await this.api.request("/api/parse", request.searchPayload(), token);
            if (!Array.isArray(result?.flats)) throw new Error("Сервис не вернул список объявлений.");
            this.view.showListings(result.flats, request.values.deal_type === "rent_long");
        } catch (error) {
            this.view.listingState("error", "Объявления пока недоступны", this.message(error));
            this.checkAccess(error);
        }
    }

    /** @param {boolean} busy @returns {void} */
    setBusy(busy) {
        this.busy = busy;
        element(this.root, "#submit-button", HTMLButtonElement).disabled = busy;
        element(this.root, "#reset-example", HTMLButtonElement).disabled = busy;
        this.form.form.setAttribute("aria-busy", String(busy));
        this.view.text("submit-label", busy ? "Получаем информацию…" : this.hasResult ? "Обновить результаты" : "Оценить и найти");
    }

    /** @returns {void} */
    reset() {
        if (this.busy) return;
        this.form.reset();
        this.hasResult = false;
        this.view.reset(this.form.read());
        this.setBusy(false);
    }

    /** @returns {void} */
    parametersChanged() {
        element(this.form.form, "#floor", HTMLInputElement).setCustomValidity("");
        if (!this.hasResult && !this.busy) this.view.text("estimate-property", this.form.read().propertySummary());
    }

    /** @param {unknown} error @returns {string} */
    message(error) { return error instanceof Error ? error.message : "Не удалось получить информацию. Попробуйте ещё раз."; }

    /** @param {unknown} error @returns {void} */
    checkAccess(error) {
        if (error instanceof ApiError && error.status === 401) this.form.requireToken(error.message);
    }
}

new PropertyWorkspace(document).initialize();
