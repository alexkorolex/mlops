export class ApiError extends Error {
    /** @param {string} message @param {number} status */
    constructor(message, status = 0) {
        super(message);
        this.name = "ApiError";
        this.status = status;
    }
}

export class ApiClient {
    /** @param {typeof fetch} fetcher @param {number} timeout */
    constructor(fetcher = globalThis.fetch.bind(globalThis), timeout = 180000) {
        this.fetcher = fetcher;
        this.timeout = timeout;
    }

    /** @param {string} path @param {object | null} payload @param {string} token @returns {Promise<any>} */
    async request(path, payload = null, token = "") {
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), this.timeout);
        console.info("api_request_started", { path, method: payload ? "POST" : "GET" });
        try {
            const response = await this.fetcher(path, {
                method: payload ? "POST" : "GET",
                headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
                body: payload ? JSON.stringify(payload) : undefined,
                signal: controller.signal,
            });
            return await this.readResponse(response);
        } catch (error) {
            console.warn("api_request_failed", { path, reason: error instanceof Error ? error.name : "unknown" });
            if (error instanceof Error && error.name === "AbortError") {
                throw new ApiError("Сервис долго не отвечает. Попробуйте уменьшить количество страниц.", 408);
            }
            throw error instanceof ApiError ? error : new ApiError("Не удалось связаться с сервисом. Попробуйте ещё раз.");
        } finally {
            clearTimeout(timer);
        }
    }

    /** @param {Response} response @returns {Promise<any>} */
    async readResponse(response) {
        if (response.status === 401) throw new ApiError("Проверьте ключ доступа к сервису.", 401);
        let payload;
        try {
            payload = await response.json();
        } catch {
            throw new ApiError("Сервис вернул неожиданный ответ. Попробуйте позже.", response.status);
        }
        if (!response.ok || payload?.status !== "success") {
            throw new ApiError(typeof payload?.data === "string" ? payload.data : "Не удалось получить результат.", response.status);
        }
        return payload.data;
    }
}

/** @returns {string} */
export function readToken() {
    try { return sessionStorage.getItem("kvadrat.access") || ""; }
    catch { return ""; }
}

/** @param {string} token @returns {void} */
export function saveToken(token) {
    try { sessionStorage.setItem("kvadrat.access", token); }
    catch { /* Access also works when storage is disabled. */ }
}
