/* Page Aide : un lien vers une question l'ouvre. */
"use strict";

(() => {
  function ouvrir() {
    const question = document.getElementById(window.location.hash.slice(1));
    if (question?.matches("details")) {
      question.open = true;
      question.scrollIntoView();
      question.querySelector("summary").focus();
    }
  }
  window.addEventListener("hashchange", ouvrir);
  ouvrir();
})();
