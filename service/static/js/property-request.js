/** The shared property values used by both existing API endpoints. */
export class PropertyRequest {
    /** @param {Record<string, string>} values */
    constructor(values) {
        this.values = { ...values };
    }

    /** @returns {string} */
    get location() {
        const location = (this.values.location || "").trim();
        return location.toLocaleLowerCase("ru") === "москва" ? "Москва" : location;
    }

    /** @returns {boolean} */
    canEstimate() {
        const rooms = Number(this.values.rooms);
        const area = Number(this.values.area);
        return this.location === "Москва" && this.values.deal_type === "sale"
            && [1, 2, 3].includes(rooms) && area >= 10 && area <= 300;
    }

    /** @returns {Record<string, string | number>} */
    predictionPayload() {
        if (!this.canEstimate()) throw new RangeError("This property is outside the training domain");
        return {
            location: this.location,
            area: Number(this.values.area),
            rooms: Number(this.values.rooms),
            floor: Number(this.values.floor),
            total_floors: Number(this.values.total_floors),
        };
    }

    /** @returns {Record<string, string | number>} */
    searchPayload() {
        const excluded = new Set(["area", "floor", "total_floors", "rooms"]);
        const entries = Object.entries(this.values).filter(([key, value]) => !excluded.has(key) && value !== "");
        return {
            ...Object.fromEntries(entries),
            location: this.location,
            rooms: this.values.rooms === "studio" ? "studio" : Number(this.values.rooms),
        };
    }

    /** @returns {string} */
    roomLabel() {
        if (this.values.rooms === "studio") return "Студия";
        const rooms = Number(this.values.rooms);
        return `${rooms === 5 ? "5+" : rooms} ${rooms === 1 ? "комната" : rooms < 5 ? "комнаты" : "комнат"}`;
    }

    /** @returns {string} */
    propertySummary() {
        return `${this.location} · ${this.roomLabel()} · ${this.values.area} м²`;
    }

    /** @returns {string} */
    searchSummary() {
        return `${this.location} · ${this.roomLabel()} · ${this.values.deal_type === "sale" ? "Продажа" : "Аренда"}`;
    }
}
