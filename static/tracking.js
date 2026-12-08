window.jetgoFindAddress = async function(query) {
    const response = await fetch('/api/jetgo/geocode', {method:'POST', credentials:'same-origin', body:new URLSearchParams({q:query,demo:'true'}), signal:AbortSignal.timeout(22000)});
    if (!response.ok) throw new Error('Address search failed');
    return response.json();
};


(() => {
    const root = document.getElementById("tracking-root");
    if (!root) return;

    const status = document.getElementById("current-status");
    const note = document.getElementById("refresh-note");
    const history = document.getElementById("history-list");
    const mapEl = document.getElementById("tracking-map");
    const gpsInfo = document.getElementById("gps-info");

    if (!mapEl || !gpsInfo) return;

    let map = null;
    let courier = null;
    let marker = null;
    let route = null;
    let point = null;
    let target = null;
    let address = "";
    let fresh = false;
    let selecting = false;
    let allowed = false;
    let busy = false;
    let lastRoute = 0;
    let lastPoint = null;
    let version = 0;

    const panel = document.createElement("div");

    panel.style.cssText = `
        background:#e5f5ef;
        padding:22px;
        border-radius:18px;
        margin-top:16px;
    `;

    panel.innerHTML = `
        <h3>Жеткізу бағыты</h3>

        <input id="address-search"
               style="width:100%;padding:14px;
               border:1px solid #ccc;
               border-radius:12px;margin:15px 0">

        <div style="display:grid;
                    grid-template-columns:1fr 1fr;
                    gap:15px;margin-bottom:20px">

            <div>
                <p>Қалған қашықтық</p>
                <strong id="route-distance"
                    style="font-size:25px;color:#00866c">
                    —
                </strong>
            </div>

            <div>
                <p>Болжамды уақыт</p>
                <strong id="route-time"
                    style="font-size:25px;color:#00866c">
                    —
                </strong>
            </div>
        </div>

        <button id="search-address"
                class="login-btn" type="button">
            Мекенжайды іздеу
        </button>

        <button id="select-map"
                class="login-btn" type="button">
            Картадан таңдау
        </button>

        <p id="route-message"
           style="margin-top:15px;font-size:14px">
        </p>
    `;

    mapEl.after(panel);
    panel.hidden = true;

    const input = document.getElementById("address-search");
    const distance = document.getElementById("route-distance");
    const duration = document.getElementById("route-time");
    const message = document.getElementById("route-message");
    const searchButton = document.getElementById("search-address");
    const mapButton = document.getElementById("select-map");

    function consent() {
        if (allowed) return true;

        allowed = confirm(
            "Тестілік мекенжай мен GPS деректері " +
            "сыртқы Photon және OSRM сервистеріне " +
            "жіберіледі. Жалғастыру?"
        );

        return allowed;
    }

    function clearRoute() {
        if (route && map) map.removeLayer(route);

        route = null;
        distance.textContent = "—";
        duration.textContent = "—";
    }

    function resetTarget() {
        version++;
        clearRoute();

        if (marker && map) map.removeLayer(marker);

        marker = null;
        target = null;
        selecting = false;
        lastPoint = null;
        lastRoute = 0;
    }

    function setTarget(lat, lon) {
        if (!map) return;

        resetTarget();

        target = [lat, lon];

        marker = L.marker(target).addTo(map);
        marker.bindTooltip("Жеткізу нүктесі");

        calculateRoute(true);
    }

    async function calculateRoute(force = false) {
        if (!allowed || !fresh || !map ||
            !point || !target || busy) return;

        if (!force && Date.now() - lastRoute < 30000) {
            return;
        }

        if (!force && lastPoint && route &&
            map.distance(lastPoint, point) < 50) {
            return;
        }

        busy = true;
        lastRoute = Date.now();

        const start = [...point];
        const end = [...target];
        const currentVersion = version;

        message.textContent = "Маршрут есептелуде...";

        try {
            const coords =
                start[1] + "," + start[0] + ";" +
                end[1] + "," + end[0];

            const url =
                "https://router.project-osrm.org" +
                "/route/v1/driving/" + coords +
                "?overview=full&geometries=geojson";

            const response = await fetch(url, {
                signal: AbortSignal.timeout(15000)
            });

            if (!response.ok) {
                throw new Error("Route error");
            }

            const data = await response.json();

            if (!data.routes?.length) {
                throw new Error("No route");
            }

            if (!map || !fresh ||
                currentVersion !== version) return;

            const result = data.routes[0];

            clearRoute();

            route = L.geoJSON(result.geometry, {
                style: {
                    color: "#00866c",
                    weight: 6,
                    opacity: 0.9
                }
            }).addTo(map);

            distance.textContent =
                (result.distance / 1000).toFixed(2) +
                " км";

            duration.textContent =
                Math.max(1, Math.ceil(result.duration / 60)) +
                " мин";

            message.textContent =
                "Көше жолдары бойынша болжам · OSRM";

            lastPoint = start;

            if (force) {
                map.fitBounds(route.getBounds(), {
                    padding: [35, 35],
                    maxZoom: 17
                });
            }

        } catch (error) {
            if (currentVersion !== version || !map) return;

            clearRoute();

            const km = map.distance(start, end) / 1000;

            distance.textContent = km.toFixed(2) + " км";

            duration.textContent =
                Math.max(1, Math.ceil(km / 25 * 60)) +
                " мин";

            route = L.polyline([start, end], {
                color: "#00866c",
                weight: 4,
                dashArray: "8 8"
            }).addTo(map);

            message.textContent =
                "OSRM қолжетімсіз. Түзу сызық бойынша " +
                "болжам (25 км/сағ).";

        } finally {
            busy = false;
        }
    }

    // Мекенжайды автоматты іздеу

    searchButton.addEventListener("click", async () => {
        if (!map || !fresh) {
            message.textContent = "Алдымен GPS қосыңыз.";
            return;
        }

        const query = input.value.trim();

        if (!query || !consent()) return;

        searchButton.disabled = true;
        message.textContent = "Мекенжай ізделуде...";

        const currentVersion = version;

        try {
            if (!confirm("Тек тестілік мекенжай сыртқы Photon сервисіне жіберіледі. Нақты жеке мекенжайды қолданбаңыз. Жалғастыру?")) {
                message.textContent = "Іздеу тоқтатылды.";
                return;
            }
            const data = await window.jetgoFindAddress(query);

            if (!map || currentVersion !== version) return;

            if (!data.features?.length) {
                throw new Error("Not found");
            }

            const options = data.features.map((f, i) => {
                const p = f.properties;

                return (i + 1) + ". " +
                    [p.city, p.street, p.housenumber,
                     p.name, p.country]
                    .filter(Boolean).join(", ");
            });

            const choice = prompt(
                "Дұрыс мекенжайды таңдаңыз:\n\n" +
                options.join("\n"),
                "1"
            );

            if (choice === null) {
                message.textContent = "Іздеу тоқтатылды.";
                return;
            }

            const selected =
                data.features[Number(choice) - 1];

            if (!selected) throw new Error("Invalid choice");

            const [lon, lat] =
                selected.geometry.coordinates;

            setTarget(lat, lon);

        } catch (error) {
            message.textContent =
                "Мекенжай табылмады. Басқа атаумен " +
                "іздеңіз немесе картадан таңдаңыз.";
        } finally {
            searchButton.disabled = false;
        }
    });

    // Картадан нүктені таңдау

    mapButton.addEventListener("click", () => {
        if (!map || !fresh) {
            message.textContent = "Алдымен GPS қосыңыз.";
            return;
        }

        if (!consent()) return;

        selecting = true;

        message.textContent =
            "Картадан жеткізу мекенжайын басыңыз.";

        mapEl.style.cursor = "crosshair";
    });

    function hideMap() {
        resetTarget();

        if (map) map.remove();

        map = null;
        courier = null;
        point = null;
        fresh = false;
        mapEl.hidden = true;
        panel.hidden = true;
    }

    function showGps(gps) {
        if (!gps) {
            hideMap();
            gpsInfo.textContent = "GPS дерегі күтілуде.";
            return;
        }

        fresh = Number(gps.age_seconds) <= 60;

        point = [gps.latitude, gps.longitude];

        gpsInfo.textContent =
            "Соңғы координат: " + gps.time + " (UTC+5)";

        if (!fresh) {
            gpsInfo.textContent += " · Дерек ескірген";
        }

        if (!window.L) return;

        mapEl.hidden = false;
        panel.hidden = false;

        if (!map) {
            map = L.map(mapEl).setView(point, 16);

            L.tileLayer(
                "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
                {
                    maxZoom: 19,
                    referrerPolicy: "strict-origin",
                    attribution:
                        '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
                }
            ).addTo(map);

            courier = L.circleMarker(point, {
                radius: 10,
                color: "white",
                weight: 3,
                fillColor: "#00866c",
                fillOpacity: 1
            }).addTo(map);

            courier.bindTooltip("Курьер");

            map.on("click", event => {
                if (!selecting || !fresh) return;

                selecting = false;
                mapEl.style.cursor = "";

                setTarget(
                    event.latlng.lat,
                    event.latlng.lng
                );
            });

        } else {
            courier.setLatLng(point);
        }

        if (!fresh) {
            clearRoute();

            message.textContent =
                "Жаңа GPS дерегі күтілуде.";

            return;
        }

        if (target) calculateRoute();
    }

    async function refresh() {
        try {
            const response = await fetch(
                "/api/tracking/" +
                encodeURIComponent(root.dataset.code),
                {
                    cache: "no-store",
                    credentials: "same-origin"
                }
            );

            if (!response.ok) {
                throw new Error("Connection error");
            }

            const data = await response.json();

            status.textContent = data.status;

            note.textContent =
                "Мәртебе әр 5 секунд сайын жаңартылады.";

            const newAddress =
                data.status === "Курьер тағайындалды"
                    ? data.from_address
                    : data.to_address;

            if (newAddress !== address) {
                resetTarget();
                address = newAddress || "";
                input.value = address;
            }

            history.replaceChildren(
                ...data.history.map(event => {
                    const li = document.createElement("li");
                    const title = document.createElement("strong");

                    title.textContent = event.status;
                    li.append(title);

                    if (event.location) {
                        const p = document.createElement("p");
                        p.textContent = event.location;
                        li.append(p);
                    }

                    const time = document.createElement("small");

                    time.textContent =
                        event.time + " (UTC+5)";

                    li.append(time);

                    return li;
                })
            );

            if (data.status === "Жеткізілді") {
                hideMap();

                gpsInfo.textContent =
                    "Жеткізілім аяқталды.";
            } else if (!address) {
                hideMap();
                gpsInfo.textContent =
                    "Карта дерегі қолжетімсіз.";
            } else {
                showGps(data.gps);
            }

        } catch (error) {
            note.textContent = "Сервермен байланыс қатесі.";
            hideMap();

        } finally {
            setTimeout(refresh, 5000);
        }
    }

    refresh();
})();
