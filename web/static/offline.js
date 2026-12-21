// Offline page: reload when the button is tapped or the network returns.
(function () {
  function go() { window.location.replace("/toddler?source=pwa"); }
  document.getElementById("again").addEventListener("click", go);
  window.addEventListener("online", go);
})();
