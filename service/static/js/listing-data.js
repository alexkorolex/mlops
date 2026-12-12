/** Normalize external listing data before rendering it as text. */
export class ListingData {
    /** @param {Record<string, any>} flat @param {boolean} rent */
    constructor(flat, rent = false) {
        this.flat = flat;
        this.rent = rent;
        this.price = ListingData.number(rent ? flat.price_per_month : flat.price);
        this.area = ListingData.number(flat.total_meters);
    }

    /** @param {unknown} value @returns {number | null} */
    static number(value) {
        if (typeof value !== "string" && typeof value !== "number") return null;
        if (typeof value === "string" && !value.trim()) return null;
        const number = Number(typeof value === "string" ? value.replace(/\s/g, "").replace(",", ".") : value);
        return Number.isFinite(number) && number > 0 ? number : null;
    }

    /** @param {unknown} value @returns {string} */
    static text(value) {
        return (typeof value === "string" || typeof value === "number")
            && value !== -1 && value !== "-1" ? String(value).trim() : "";
    }

    /** @param {number | null} value @param {string} suffix @returns {string} */
    static money(value, suffix = "₽") {
        return `${value === null ? "—" : new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 0 }).format(value)} ${suffix}`;
    }

    /** @returns {string} */
    title() {
        const rooms = ListingData.number(this.flat.rooms_count);
        const label = this.flat.rooms_count === "studio" || this.flat.rooms_count === 0
            ? "Студия" : rooms ? `${rooms}-комн. квартира` : "Квартира";
        const floor = ListingData.number(this.flat.floor);
        const floors = ListingData.number(this.flat.floors_count);
        return [label, this.area ? `${this.area} м²` : "", floor ? `${floor}${floors ? `/${floors}` : ""} этаж` : ""].filter(Boolean).join(" · ");
    }

    /** @returns {string} */
    address() {
        return [this.flat.street, this.flat.house_number].map(ListingData.text).filter(Boolean).join(", ")
            || ListingData.text(this.flat.district) || "Адрес не указан";
    }

    /** @returns {string | null} */
    sourceUrl() {
        try {
            const url = new URL(String(this.flat.url));
            return ["https:", "http:"].includes(url.protocol) ? url.href : null;
        } catch {
            return null;
        }
    }

    /** @returns {Array<[string, string]>} */
    details() {
        const fields = [
            ["district", "Район"], ["residential_complex", "Жилой комплекс"],
            ["year_of_construction", "Год постройки"], ["house_material_type", "Материал дома"],
            ["finish_type", "Отделка"], ["kitchen_meters", "Кухня, м²"],
            ["author", "Автор"], ["author_type", "Тип автора"], ["phone", "Телефон"],
        ];
        return fields.map(([key, label]) => /** @type {[string, string]} */ ([label, ListingData.text(this.flat[key])]))
            .filter(([, value]) => value !== "");
    }

    /** @param {ListingData[]} listings @returns {number | null} */
    static median(listings) {
        const prices = listings.map(listing => listing.price).filter(price => price !== null).sort((a, b) => a - b);
        if (!prices.length) return null;
        const middle = Math.floor(prices.length / 2);
        return prices.length % 2 ? prices[middle] : (prices[middle - 1] + prices[middle]) / 2;
    }
}
