// Registers the service worker (scope /). Needed on every page, so the toddler pages load it too.
(function () {
  var ok = "serviceWorker" in navigator &&
    (window.isSecureContext || location.hostname === "localhost" || location.hostname === "127.0.0.1");
  if (ok) {
    window.addEventListener("load", function () {
      navigator.serviceWorker.register("/service-worker.js", { scope: "/" }).catch(function () {});
    });
  }
})();
