
document.querySelectorAll(".gps-control").forEach(box => {

  const start = box.querySelector(".gps-start");
  const stop = box.querySelector(".gps-stop");
  const msg = box.querySelector(".gps-message");

  const key = "jetgo_gps_" + box.dataset.order;

  let timer = null;
  let running = false;
  let pending = false;
  let generation = 0;

  function stopGPS(text, remember = false) {
      running = false;
      generation++;

      clearInterval(timer);
      timer = null;

      start.disabled = false;
      stop.disabled = true;

      if (!remember) {
          sessionStorage.removeItem(key);
      }

      msg.textContent = text;
  }

  async function sendPosition(position, run) {

      if (!running || run !== generation) return;

      if (Date.now() - position.timestamp > 30000) {
          msg.textContent = "Жаңа GPS дерегі күтілуде";
          return;
      }

      try {
          const body = new URLSearchParams({
              latitude: position.coords.latitude,
              longitude: position.coords.longitude
          });

          const response = await fetch(
              "/courier/gps/" + box.dataset.order,
              {
                  method: "POST",
                  body: body,
                  credentials: "same-origin",
                  signal: AbortSignal.timeout(10000)
              }
          );

          if (run !== generation) return;

          if ([401, 403, 404, 409].includes(response.status)) {
              stopGPS("GPS тоқтатылды");
              return;
          }

          if (!response.ok) {
              throw new Error("GPS error");
          }

          msg.textContent =
              "GPS жіберілді · " +
              new Date().toLocaleTimeString("ru-RU", {timeZone: "Asia/Almaty"});

      } catch (error) {
          if (run === generation) {
              msg.textContent =
                  "Байланыс қатесі. Қайта жіберіледі.";
          }
      }
  }

  function updateGPS() {

      if (!running || pending) return;

      const run = generation;
      pending = true;

      navigator.geolocation.getCurrentPosition(

          async position => {
              try {
                  await sendPosition(position, run);
              } finally {
                  pending = false;
              }
          },

          error => {
              pending = false;

              if (run !== generation) return;

              if (error.code === 1) {
                  stopGPS("GPS рұқсаты берілмеді");
              } else {
                  msg.textContent =
                      "GPS сигналы күтілуде...";
              }
          },

          {
              enableHighAccuracy: true,
              maximumAge: 0,
              timeout: 12000
          }
      );
  }

  function startGPS() {

      if (running) return;

      if (!navigator.geolocation ||
          !window.isSecureContext) {

          msg.textContent = "GPS қолжетімсіз";
          return;
      }

      running = true;
      generation++;

      sessionStorage.setItem(key, "on");

      start.disabled = true;
      stop.disabled = false;

      msg.textContent = "GPS қосылуда...";

      updateGPS();

      timer = setInterval(updateGPS, 10000);
  }

  start.addEventListener("click", startGPS);

  stop.addEventListener("click", () => {
      stopGPS("GPS өшірулі");
  });

  document.addEventListener("visibilitychange", () => {
      if (!document.hidden && running) {
          updateGPS();
      }
  });

  window.addEventListener("pagehide", () => {
      stopGPS("GPS тоқтатылды", true);
  });

  window.addEventListener("pageshow", () => {
      if (sessionStorage.getItem(key) === "on") {
          startGPS();
      }
  });

  // Бұрын қосылған GPS-ті қайта іске қосу

  if (sessionStorage.getItem(key) === "on") {
      startGPS();
  }

});
