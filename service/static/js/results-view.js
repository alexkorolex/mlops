import { element } from "./dom.js";
import { ListingData } from "./listing-data.js";

export class ResultsView {
    /** @param {Document} root */
    constructor(root) { this.root = root; }

    /** @param {string} id @param {string} value @returns {void} */
    text(id, value) { element(this.root, `#${id}`, HTMLElement).textContent = value; }

    /** @param {import('./property-request.js').PropertyRequest} request @returns {void} */
    reset(request) {
        element(this.root, "#estimate-panel", HTMLElement).dataset.state = "idle";
        this.text("estimate-property", request.propertySummary());
        this.text("estimate-status", "Оценка модели");
        this.text("estimate-price", "— ₽");
        this.text("estimate-message", "Узнайте стоимость квартиры по её характеристикам.");
        this.text("price-per-meter", "— ₽/м²");
        this.text("market-median", "— ₽");
        this.text("market-count", "—");
        this.text("median-label", "Медиана объявлений");
        this.text("median-note", "После поиска на Циане");
        this.text("count-note", "По вашим параметрам");
        this.text("search-summary", "Тот же город и количество комнат");
        this.listingState("idle", "Найдём, с чем сравнить", "Запустите поиск — здесь появятся цены, адреса и характеристики квартир.");
    }

    /** @param {import('./property-request.js').PropertyRequest} request @returns {void} */
    prepare(request) {
        this.reset(request);
        element(this.root, "#estimate-panel", HTMLElement).dataset.state = "loading";
        this.text("estimate-status", "Считаем стоимость");
        this.text("estimate-message", "Оцениваем квартиру по вашим параметрам…");
        this.text("search-summary", request.searchSummary());
        this.text("median-label", request.values.deal_type === "sale" ? "Медиана объявлений" : "Медиана аренды");
        this.listingState("loading", "Ищем похожие квартиры", "Собираем объявления на Циане. Оценка стоимости появится независимо от поиска.");
    }

    /** @param {number} price @param {number} area @returns {void} */
    showEstimate(price, area) {
        if (!Number.isFinite(price) || price <= 0) throw new Error("Модель не смогла рассчитать стоимость.");
        element(this.root, "#estimate-panel", HTMLElement).dataset.state = "success";
        this.text("estimate-status", "Оценка готова");
        this.text("estimate-price", ListingData.money(price));
        this.text("estimate-message", "Расчёт по характеристикам вашей квартиры.");
        this.text("price-per-meter", ListingData.money(price / area, "₽/м²"));
    }

    /** @param {string} message @param {boolean} unavailable @returns {void} */
    estimateError(message, unavailable = false) {
        element(this.root, "#estimate-panel", HTMLElement).dataset.state = unavailable ? "unavailable" : "error";
        this.text("estimate-status", unavailable ? "Доступен поиск" : "Оценка недоступна");
        this.text("estimate-message", message);
    }

    /** @param {string} state @param {string} title @param {string} message @returns {void} */
    listingState(state, title, message) {
        const placeholder = element(this.root, "#listings-placeholder", HTMLElement);
        placeholder.hidden = false;
        placeholder.dataset.state = state;
        this.text("listings-state-title", title);
        this.text("listings-state-message", message);
        const list = element(this.root, "#listings-list", HTMLElement);
        list.hidden = true;
        list.replaceChildren();
    }

    /** @param {Array<Record<string, any>>} flats @param {boolean} rent @returns {void} */
    showListings(flats, rent) {
        const listings = flats.map(flat => new ListingData(flat, rent));
        this.text("market-count", String(listings.length));
        this.text("market-median", ListingData.money(ListingData.median(listings), rent ? "₽/мес." : "₽"));
        this.text("median-note", listings.length ? "По найденным объявлениям" : "Недостаточно данных");
        this.text("count-note", listings.length ? "Объявлений на Циане" : "Попробуйте другие фильтры");
        if (!listings.length) {
            this.listingState("empty", "Пока без совпадений", "Попробуйте ослабить фильтры или изменить город и количество комнат. Источник также может временно ограничивать доступ.");
            return;
        }
        const list = element(this.root, "#listings-list", HTMLElement);
        list.replaceChildren(...listings.map(listing => this.listingCard(listing)));
        list.hidden = false;
        element(this.root, "#listings-placeholder", HTMLElement).hidden = true;
    }

    /** @param {ListingData} listing @returns {HTMLElement} */
    listingCard(listing) {
        const template = element(this.root, "#listing-template", HTMLTemplateElement);
        const card = /** @type {HTMLElement} */ (template.content.firstElementChild.cloneNode(true));
        element(card, ".listing-title", HTMLElement).textContent = listing.title();
        element(card, ".listing-address", HTMLElement).textContent = listing.address();
        element(card, ".listing-metro", HTMLElement).textContent = ListingData.text(listing.flat.underground);
        element(card, ".listing-price", HTMLElement).textContent = listing.price ? ListingData.money(listing.price, listing.rent ? "₽/мес." : "₽") : "Цена не указана";
        element(card, ".listing-unit-price", HTMLElement).textContent = listing.price && listing.area ? ListingData.money(listing.price / listing.area, "₽/м²") : "";
        const type = ListingData.text(listing.flat.object_type);
        element(card, ".listing-tag", HTMLElement).textContent = type === "secondary" ? "Вторичное жильё" : type === "new" ? "Новостройка" : type || (listing.rent ? "Аренда" : "Продажа");
        const link = element(card, ".listing-link", HTMLAnchorElement);
        const url = listing.sourceUrl();
        if (url) link.href = url;
        else link.hidden = true;
        this.fillDetails(card, listing);
        return card;
    }

    /** @param {HTMLElement} card @param {ListingData} listing @returns {void} */
    fillDetails(card, listing) {
        const details = listing.details();
        const disclosure = element(card, ".listing-details", HTMLDetailsElement);
        disclosure.hidden = !details.length;
        const list = element(disclosure, "dl", HTMLDListElement);
        for (const [label, value] of details) {
            const pair = this.root.createElement("div");
            const term = this.root.createElement("dt");
            const description = this.root.createElement("dd");
            term.textContent = label;
            description.textContent = value;
            pair.append(term, description);
            list.appendChild(pair);
        }
    }
}
