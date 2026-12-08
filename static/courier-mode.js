document.addEventListener("DOMContentLoaded", async () => {

    const main = document.querySelector("main");
    if (!main) return;

    let online = false;

    const panel = document.createElement("section");

    panel.style.cssText =
        "background:white;padding:25px;" +
        "border-radius:22px;margin-bottom:25px";

    panel.innerHTML = `
        <h2>Жұмыс режимі</h2>

        <p id="mode-status"
           style="font-size:22px;font-weight:bold;margin:15px 0">
            Тексерілуде...
        </p>

        <button id="mode-button"
                type="button"
                disabled
                style="background:#00866c;color:white;
                       padding:15px 25px;border:0;
                       border-radius:30px;font-weight:bold;
                       cursor:pointer">
            Жүктелуде...
        </button>

        <p id="mode-message"
           style="margin-top:15px;color:#68736e">
        </p>
    `;

    main.prepend(panel);

    const status = document.getElementById("mode-status");
    const button = document.getElementById("mode-button");
    const message = document.getElementById("mode-message");

    function render() {

        status.textContent =
            online ? "● Онлайн" : "● Офлайн";

        status.style.color =
            online ? "#00866c" : "#68736e";

        button.textContent =
            online ? "Жұмысты аяқтау" : "Жұмысты бастау";

        button.style.background =
            online ? "#e74c3c" : "#00866c";

        message.textContent = online
            ? "Жаңа тапсырыстар автоматты түрде қабылданады."
            : "Жаңа тапсырыстар берілмейді.";

        button.disabled = false;
    }

    try {

        const response = await fetch(
            "/api/courier/availability",
            {cache: "no-store"}
        );

        if (!response.ok) throw new Error();

        const data = await response.json();

        online = data.online;

        render();

    } catch (error) {

        status.textContent = "Байланыс қатесі";
        return;
    }

    button.addEventListener("click", async () => {

        button.disabled = true;

        try {

            const response = await fetch(
                "/api/courier/availability",
                {
                    method: "POST",
                    body: new URLSearchParams({
                        online: String(!online)
                    })
                }
            );

            if (!response.ok) throw new Error();

            window.location.reload();

        } catch (error) {

            message.textContent =
                "Жұмыс режимін өзгерту мүмкін болмады.";

            button.disabled = false;
        }
    });
});
