/* Ordre des morceaux d'un montage : mêmes calculs que ordre.py.

   « Base » : temps dans la vidéo qui contient tous les clips bout à bout.
   « Monté » : temps dans la vidéo créée, une fois les morceaux mis dans l'ordre. */
window.Ordre = (() => {
  "use strict";

  const DUREE_MIN = 0.05;
  const total = (passages) => passages.reduce((somme, { debut, fin }) => somme + fin - debut, 0);

  // Instant monté où commence chaque morceau.
  function debuts(passages) {
    let avant = 0;
    return passages.map(({ debut, fin }) => {
      const place = avant;
      avant += fin - debut;
      return place;
    });
  }

  // Instant monté d'un élément ; null si son moment n'est plus dans la vidéo.
  function placer(passages, debut, fin) {
    const places = debuts(passages);
    const direct = passages.findIndex((p) => p.debut <= debut && debut < p.fin);
    if (direct >= 0) {
      return places[direct] + debut - passages[direct].debut;
    }
    const suite = passages.findIndex((p) => debut < p.debut && p.debut < fin);
    return suite >= 0 ? places[suite] : null;
  }

  // Parties montées d'un intervalle de la base, coupé comme les clips.
  function parties(passages, debut, fin) {
    const places = debuts(passages);
    return passages.flatMap((p, rang) => {
      const a = Math.max(debut, p.debut);
      const b = Math.min(fin, p.fin);
      const place = places[rang] + a - p.debut;
      return b - a >= DUREE_MIN ? [[place, place + b - a]] : [];
    });
  }

  // Morceau et instant de la base lus à un instant monté.
  function lieu(passages, instant) {
    const places = debuts(passages);
    let rang = 0;
    while (rang + 1 < passages.length && places[rang + 1] <= instant) {
      rang += 1;
    }
    const { debut, fin } = passages[rang];
    return {
      rang,
      base: Math.min(Math.max(debut, debut + instant - places[rang]), fin - 0.01),
    };
  }

  // Place d'un clip lâché à cet instant : avant le morceau dont il touche la première moitié.
  function rangDepose(passages, instant) {
    const places = debuts(passages);
    const suivant = passages.findIndex(
      ({ debut, fin }, rang) => instant < places[rang] + (fin - debut) / 2
    );
    return suivant < 0 ? passages.length : suivant;
  }

  return { total, debuts, placer, parties, lieu, rangDepose };
})();
