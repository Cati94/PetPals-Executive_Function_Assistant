(() => {
    const boxes = document.querySelectorAll("[data-calm-timer]");
    if (!boxes.length) return;

    boxes.forEach((box) => {
        const startBtn = box.querySelector("[data-timer-start]");
        const resetBtn = box.querySelector("[data-timer-reset]");
        const panel = box.querySelector("[data-timer-panel]");
        const fill = box.querySelector("[data-timer-fill]");
        const status = box.querySelector("[data-timer-status]");

        if (!startBtn || !panel || !fill || !status) return;

        const durationSeconds = Number(box.dataset.duration || "120");
        const runningText = box.dataset.runningText || "A acompanhar este momento com calma...";
        const doneText = box.dataset.doneText || "Tempo concluído. Podes parar aqui ou continuar ao teu ritmo.";

        let intervalId = null;
        let startedAt = null;

        function stopTimer() {
            if (intervalId !== null) {
                window.clearInterval(intervalId);
                intervalId = null;
            }
        }

        function updateProgress() {
            const elapsed = (Date.now() - startedAt) / 1000;
            const pct = Math.min(100, (elapsed / durationSeconds) * 100);
            fill.style.width = `${pct.toFixed(1)}%`;

            if (elapsed >= durationSeconds) {
                stopTimer();
                status.textContent = doneText;
                startBtn.disabled = false;
                startBtn.textContent = "Recomeçar";
            }
        }

        startBtn.addEventListener("click", () => {
            stopTimer();
            panel.hidden = false;
            startedAt = Date.now();
            fill.style.width = "0%";
            status.textContent = runningText;
            startBtn.disabled = true;
            intervalId = window.setInterval(updateProgress, 500);
        });

        if (resetBtn) {
            resetBtn.addEventListener("click", () => {
                stopTimer();
                panel.hidden = true;
                fill.style.width = "0%";
                startBtn.disabled = false;
                startBtn.textContent = box.dataset.startLabel || "Iniciar";
            });
        }
    });
})();
