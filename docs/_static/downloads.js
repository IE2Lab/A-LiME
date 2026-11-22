// Save source files even when the web server serves them as plain text or JSON.
for (const link of document.querySelectorAll(".dropdown-download-buttons a")) {
  link.download = "";
}
