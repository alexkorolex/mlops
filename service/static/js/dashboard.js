import { ApiClient, ApiError, readToken, saveToken } from "./api.js";
import { element } from "./dom.js";

/** @typedef {{day:string, success:number, errors:number}} Day */
/** @typedef {{created_at:string, model:string, parameters:Record<string,string|number>, status:number, price:number|null, error:string|null, latency_ms:number}} Entry */
/** @typedef {{summary:{total:number, errors:number, avg_ms:number|null, avg_price:number|null}, daily:Day[], requests:Entry[], page:number, page_size:number}} Report */

/** @param {string} id @returns {HTMLElement} */
function node(id) { return element(document, "#" + id, HTMLElement); }

/** @param {number|null} value @param {string} unit @returns {string} */
function metric(value, unit = "") {
    return value == null ? "—" : value.toLocaleString("ru-RU") + unit;
}

/** @param {string} iso @returns {string} */
function dateLabel(iso) { return iso.slice(8, 10) + "." + iso.slice(5, 7); }

/** @param {Day[]} days @returns {void} */
function renderChart(days) {
    const peak = Math.max(1, ...days.map(day => day.success + day.errors));
    const step = Math.ceil(days.length / 7);
    const bars = days.map(({ day, success, errors }, index) => {
        const bar = document.createElement("div");
        const label = dateLabel(day);
        bar.className = "bar";
        bar.tabIndex = 0;
        bar.dataset.tip = `${label} · Успешные ${success} · Ошибки ${errors}`;
        bar.setAttribute("aria-label", bar.dataset.tip);
        bar.setAttribute("role", "img");
        const count = document.createElement("b");
        count.textContent = success + errors ? String(success + errors) : "";
        const stack = document.createElement("div");
        stack.style.height = (success + errors) / peak * 80 + "%";
        const failed = document.createElement("div");
        failed.style.height = errors / Math.max(1, success + errors) * 100 + "%";
        stack.append(failed);
        const caption = document.createElement("span");
        if ((days.length - index - 1) % step === 0) caption.textContent = label;
        bar.append(count, stack, caption);
        return bar;
    });
    node("bars").replaceChildren(...bars);
}

/** @param {Entry} entry @returns {HTMLTableRowElement} */
function historyRow(entry) {
    const row = document.createElement("tr");
    const { location, rooms, area, floor, total_floors } = entry.parameters;
    const time = dateLabel(entry.created_at) + " · " + entry.created_at.slice(11, 19);
    const answer = entry.error ? `${entry.status} · ${entry.error}` : metric(entry.price, " ₽");
    const fields = [time, location, rooms, area == null ? "—" : area + " м²",
        `${floor ?? "—"} / ${total_floors ?? "—"}`, entry.model, answer, metric(entry.latency_ms, " мс")];
    const labels = document.querySelectorAll(".history th");
    fields.forEach((value, index) => {
        const cell = row.insertCell();
        cell.dataset.label = labels[index].textContent || "";
        cell.textContent = String(value ?? "—");
    });
    row.classList.toggle("failed", Boolean(entry.error));
    return row;
}

/** @param {Report} report @returns {void} */
function render(report) {
    const { summary, daily, requests, page, page_size: size } = report;
    node("total").textContent = metric(summary.total);
    node("errors").textContent = metric(summary.errors);
    node("avg_ms").textContent = metric(summary.avg_ms, " мс");
    node("avg_price").textContent = metric(summary.avg_price, " ₽");
    renderChart(daily);
    node("rows").replaceChildren(...requests.map(historyRow));
    node("empty").hidden = requests.length > 0;
    element(document, "table", HTMLTableElement).hidden = !requests.length;
    element(document, "nav", HTMLElement).hidden = summary.total <= size;
    node("range").textContent = `${(page - 1) * size + 1}–${Math.min(page * size, summary.total)} из ${summary.total}`;
    element(document, "#prev", HTMLButtonElement).disabled = page === 1;
    element(document, "#next", HTMLButtonElement).disabled = page * size >= summary.total;
    node("updated").textContent = "Обновлено в " + new Date().toLocaleTimeString("ru-RU");
}

class Dashboard {
    constructor() {
        this.api = new ApiClient();
        this.token = element(document, "#token", HTMLInputElement);
        this.days = element(document, "#days", HTMLSelectElement);
        this.page = 1;
        this.period = this.days.value;
        this.busy = false;
    }

    /** @returns {void} */
    initialize() {
        this.token.value = readToken();
        node("login").onsubmit = event => { event.preventDefault(); void this.load(1); };
        node("logout").onclick = () => this.lock();
        this.days.onchange = () => void this.load(1);
        node("refresh").onclick = () => void this.load(1);
        node("prev").onclick = () => void this.load(this.page - 1);
        node("next").onclick = () => void this.load(this.page + 1);
        if (this.token.value) void this.load(1);
        else this.lock();
    }

    /** @returns {void} */
    lock() {
        saveToken("");
        this.token.value = "";
        node("rows").replaceChildren();
        node("report").hidden = node("logout").hidden = true;
        node("login").hidden = false;
        node("notice").textContent = "";
        this.token.focus();
    }

    /** @param {number} page @returns {Promise<void>} */
    async load(page) {
        if (this.busy) return;
        const key = this.token.value.trim();
        this.busy = this.days.disabled = true;
        element(document, "#logout", HTMLButtonElement).disabled = true;
        node("notice").textContent = "Загружаем историю…";
        try {
            const report = await this.api.request(`/api/monitoring?days=${this.days.value}&page=${page}`, null, key);
            saveToken(key);
            this.page = page;
            this.period = this.days.value;
            render(report);
            node("notice").textContent = "";
            node("login").hidden = true;
            node("report").hidden = node("logout").hidden = false;
        } catch (error) {
            this.days.value = this.period;
            if (error instanceof ApiError && error.status === 401) this.lock();
            node("login").hidden = !node("report").hidden;
            node("notice").textContent = error instanceof Error ? error.message : "Ошибка загрузки.";
        } finally {
            this.busy = this.days.disabled = false;
            element(document, "#logout", HTMLButtonElement).disabled = false;
        }
    }
}

new Dashboard().initialize();
