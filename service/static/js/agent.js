import { ApiClient, ApiError, readToken, saveToken } from "./api.js";
import { element } from "./dom.js";

const api = new ApiClient();
const root = document;
const form = element(root, "#agent-form", HTMLFormElement);
const input = element(root, "#agent-message", HTMLTextAreaElement);
const send = element(root, "#send-message", HTMLButtonElement);
const messages = element(root, "#chat-messages", HTMLDivElement);
const results = element(root, "#rag-results", HTMLDivElement);
const errorNotice = element(root, "#agent-error", HTMLParagraphElement);
const tokenInput = element(root, "#api-token", HTMLInputElement);
const history = [];
const MAX_HISTORY_MESSAGES = 12;

function message(role, content, loading = false) {
    const template = element(root, "#message-template", HTMLTemplateElement);
    const node = template.content.firstElementChild.cloneNode(true);
    node.classList.add(role === "user" ? "user-message" : "assistant-message");
    if (loading) node.classList.add("loading");
    node.querySelector(".message-label").textContent = role === "user" ? "Вы" : "Агент";
    node.querySelector(".message-content").textContent = content;
    messages.append(node);
    node.scrollIntoView({ block: "nearest" });
    return node;
}

function showError(text) {
    errorNotice.textContent = text;
    errorNotice.hidden = false;
}

function clearError() {
    errorNotice.hidden = true;
    errorNotice.textContent = "";
}

function token() {
    return tokenInput.value.trim();
}

function checkAccess(error) {
    if (error instanceof ApiError && error.status === 401) {
        element(root, "#access-settings", HTMLDetailsElement).open = true;
        tokenInput.focus();
    }
}

function roomLabel(count) {
    if (count === 0) return "Студия";
    return `${count} ${count === 1 ? "комната" : count < 5 ? "комнаты" : "комнат"}`;
}

function money(value) {
    return new Intl.NumberFormat("ru-RU").format(value) + " ₽";
}

function showEmptyContext() {
    const empty = document.createElement("div");
    empty.className = "rag-empty";
    empty.textContent = "Здесь появятся найденные квартиры.";
    results.replaceChildren(empty);
}

function showEvents(events) {
    for (const event of events || []) {
        if (event.tool === "estimate_apartment" && event.status === "success") {
            const text = `ML-оценка: ${money(event.data.price)}. ${event.data.note || ""}`;
            message("assistant", text);
        }
        if (event.tool === "find_apartments" && event.status === "success") {
            const flats = event.data.flats || [];
            const text = flats.length
                ? `Найдено актуальных объявлений на Циане: ${flats.length}.`
                : "Актуальных объявлений на Циане не найдено.";
            message("assistant", text);
        }
        if (event.tool === "rag_search" && event.status === "error") {
            showError(event.data);
        }
    }
}

function showContext(context) {
    results.replaceChildren();
    if (!context?.length) {
        showEmptyContext();
        return;
    }
    const template = element(root, "#flat-template", HTMLTemplateElement);
    for (const flat of context) {
        const card = template.content.firstElementChild.cloneNode(true);
        card.querySelector(".rag-card-rooms").textContent = roomLabel(flat.rooms_count);
        card.querySelector(".rag-card-price").textContent = money(flat.price);
        card.querySelector(".rag-card-address").textContent = flat.address;
        card.querySelector(".rag-card-characteristics").textContent =
            `${flat.total_meters} м² · ${flat.floor}/${flat.floors_count} эт. · ${money(flat.price_per_meter)}/м²`;
        card.querySelector(".rag-card-source").textContent = flat.source;
        const link = card.querySelector(".rag-card-link");
        link.href = flat.source_url;
        results.append(card);
    }
}

async function checkRag() {
    const status = element(root, "#rag-status", HTMLSpanElement);
    if (!token()) {
        status.textContent = "нужен ключ";
        status.className = "rag-status";
        return;
    }
    try {
        const data = await api.request("/api/rag/health", null, token());
        status.textContent = `${data.documents} карточек`;
        status.className = "rag-status ready";
    } catch (error) {
        status.textContent = "недоступна";
        status.className = "rag-status error";
        if (error instanceof ApiError && error.status === 401) checkAccess(error);
    }
}

/** @returns {() => void} */
function beginWaiting() {
    const label = element(send, "#send-label", HTMLSpanElement);
    const hint = element(form, "#chat-hint", HTMLSpanElement);
    const originalHint = hint.textContent;
    const started = performance.now();
    send.disabled = true;
    label.textContent = "Агент думает…";
    form.setAttribute("aria-busy", "true");
    const tick = () => {
        const seconds = Math.floor((performance.now() - started) / 1000);
        hint.textContent = `Ждём ответ · ${seconds} с`;
    };
    tick();
    const timer = window.setInterval(tick, 1000);
    return () => {
        window.clearInterval(timer);
        hint.textContent = originalHint;
        label.textContent = "Спросить агента";
        send.disabled = false;
        form.removeAttribute("aria-busy");
    };
}

/** @param {string} text @returns {Promise<void>} */
async function askAgent(text) {
    const pending = message("assistant", "Готовлю ответ…", true);
    const stopWaiting = beginWaiting();
    try {
        const data = await api.request("/api/agent", { message: text, history }, token());
        history.push({ role: "user", content: text });
        history.push({ role: "assistant", content: Array.from(data.message).slice(0, 2000).join("") });
        if (history.length > MAX_HISTORY_MESSAGES) history.splice(0, history.length - MAX_HISTORY_MESSAGES);
        pending.classList.remove("loading");
        pending.querySelector(".message-content").textContent = data.message;
        showContext(data.context);
        showEvents(data.events);
        messages.scrollTop = messages.scrollHeight;
    } catch (error) {
        pending.remove();
        const detail = error instanceof Error ? error.message : "Не удалось получить ответ агента.";
        message("assistant", detail);
        checkAccess(error);
    } finally {
        stopWaiting();
        if (document.activeElement !== tokenInput) input.focus({ preventScroll: true });
    }
}

form.addEventListener("submit", async event => {
    event.preventDefault();
    if (send.disabled) return;
    clearError();
    const text = input.value.trim();
    if (!text) { showError("Введите сообщение для агента."); return; }
    if (!token()) {
        showError("Укажите ключ доступа в правом верхнем углу.");
        element(root, "#access-settings", HTMLDetailsElement).open = true;
        tokenInput.focus();
        return;
    }
    saveToken(token());
    element(root, "#access-settings", HTMLDetailsElement).open = false;
    message("user", text);
    input.value = "";
    await askAgent(text);
});

element(root, "#clear-chat", HTMLButtonElement).addEventListener("click", () => {
    if (send.disabled) return;
    history.length = 0;
    messages.querySelectorAll(".message:not(:first-child)").forEach(node => node.remove());
    showEmptyContext();
    clearError();
    input.focus();
});

tokenInput.value = readToken();
element(root, "#toggle-token", HTMLButtonElement).addEventListener("click", event => {
    const button = event.currentTarget;
    const visible = tokenInput.type === "text";
    tokenInput.type = visible ? "password" : "text";
    button.setAttribute("aria-pressed", String(!visible));
});
/** @returns {void} */
function updateAccess() {
    element(root, "#access-label", HTMLSpanElement).textContent = token() ? "Ключ указан" : "Ключ доступа";
    element(root, "#access-dot", HTMLSpanElement).classList.toggle("is-ready", Boolean(token()));
    void checkRag();
}

tokenInput.addEventListener("change", () => {
    saveToken(token());
    updateAccess();
});
updateAccess();
