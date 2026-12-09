(() => {
    const selector = document.getElementById("theme-select");
    if (!selector) return;

    const root = document.documentElement;
    const storageKey = "petpals-theme";
    const systemPreference = window.matchMedia("(prefers-color-scheme: dark)");

    function applyTheme(choice) {
        root.dataset.theme = choice === "auto"
            ? (systemPreference.matches ? "dark" : "light")
            : choice;
        selector.value = choice;
    }

    let savedChoice = "auto";
    try {
        const saved = localStorage.getItem(storageKey);
        if (["auto", "light", "dark"].includes(saved)) {
            savedChoice = saved;
        }
    } catch (_) {}

    applyTheme(savedChoice);

    selector.addEventListener("change", () => {
        applyTheme(selector.value);
        try {
            localStorage.setItem(storageKey, selector.value);
        } catch (_) {}
    });

    systemPreference.addEventListener("change", () => {
        if (selector.value === "auto") applyTheme("auto");
    });
})();
