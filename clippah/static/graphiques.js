// Courbes et barres des pages Stats et Accueil, sans bibliothèque.
const Graphiques = (() => {
  "use strict";

  const SVG = "http://www.w3.org/2000/svg";
  const nombre = new Intl.NumberFormat("fr-FR");
  const decimal = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 1 });
  const court = new Intl.NumberFormat("fr-FR", { notation: "compact", maximumFractionDigits: 1 });
  const ABSENT = "–";
  const vide = (valeur) => valeur === null || valeur === undefined;

  const formats = {
    entier: (valeur) => (vide(valeur) ? ABSENT : nombre.format(Math.round(valeur))),
    pourcent: (valeur) => (vide(valeur) ? ABSENT : `${decimal.format(valeur)} %`),
    secondes: (valeur) => {
      if (vide(valeur)) {
        return ABSENT;
      }
      const total = Math.round(valeur);
      return total < 60 ? `${total} s` : `${Math.floor(total / 60)} min ${String(total % 60).padStart(2, "0")} s`;
    },
    minutes: (valeur) => {
      if (vide(valeur)) {
        return ABSENT;
      }
      return valeur < 60 ? `${nombre.format(Math.round(valeur))} min` : `${decimal.format(valeur / 60)} h`;
    },
  };

  function creer(balise, texte, classe) {
    const cree = document.createElement(balise);
    if (texte !== undefined) {
      cree.textContent = texte;
    }
    if (classe) {
      cree.className = classe;
    }
    return cree;
  }

  function tracer(balise, attributs, parent) {
    const trace = document.createElementNS(SVG, balise);
    Object.entries(attributs).forEach(([nom, valeur]) => trace.setAttribute(nom, valeur));
    parent.append(trace);
    return trace;
  }

  // Graduations rondes : 1, 2 ou 5 fois une puissance de 10.
  function graduations(maximum, entieres) {
    const brut = maximum / 4 || 1;
    const puissance = 10 ** Math.floor(Math.log10(brut));
    let pas = [1, 2, 5, 10].map((facteur) => facteur * puissance).find((valeur) => valeur >= brut);
    pas = entieres ? Math.max(1, pas) : pas;
    const liste = [];
    for (let valeur = 0; valeur < (maximum || pas) + pas; valeur += pas) {
      liste.push(valeur);
    }
    return liste;
  }

  const observateur = new ResizeObserver((entrees) => entrees.forEach(({ target }) => {
    if (target.redessiner && target.clientWidth !== target.largeur) {
      target.redessiner();
    }
  }));

  // points : [{ x: texte, y: nombre, t: instant }], dans l'ordre ; sans « t », à intervalles égaux.
  function courbe(conteneur, { nom, points, format = formats.entier, hauteur = 220, entieres = true }) {
    conteneur.classList.add("courbe");
    observateur.observe(conteneur);
    conteneur.redessiner = () => {
      const largeur = conteneur.clientWidth;
      conteneur.largeur = largeur;
      conteneur.replaceChildren();
      if (!points.length || largeur < 40) {
        return;
      }
      const marge = { haut: 12, droite: 16, bas: 26, gauche: 46 };
      const valeurs = points.map((point) => point.y);
      const marques = graduations(Math.max(...valeurs, 0), entieres);
      const sommet = marques[marques.length - 1];
      const bas = hauteur - marge.bas;
      const zone = largeur - marge.gauche - marge.droite;
      const instants = points.map((point, rang) => point.t ?? rang);
      const duree = instants.at(-1) - instants[0];
      const px = (rang) => marge.gauche + (duree ? ((instants[rang] - instants[0]) * zone) / duree : zone / 2);
      const py = (valeur) => bas - (valeur / sommet) * (bas - marge.haut);
      const svg = tracer("svg", {
        viewBox: `0 0 ${largeur} ${hauteur}`, width: largeur, height: hauteur, role: "img", tabindex: 0,
        "aria-label": `${nom} : de ${points[0].x} (${format(valeurs[0])}) à ${points.at(-1).x} (${format(valeurs.at(-1))}). Flèches pour lire chaque point.`,
      }, conteneur);
      marques.forEach((marque) => {
        tracer("line", { class: "courbe-grille", x1: marge.gauche, x2: largeur - marge.droite, y1: py(marque), y2: py(marque) }, svg);
        tracer("text", { class: "courbe-texte", x: marge.gauche - 8, y: py(marque) + 4, "text-anchor": "end" }, svg)
          .textContent = marque >= 10000 ? court.format(marque) : decimal.format(marque);
      });
      // Les dates des bouts d'abord, puis celles qui tiennent entre les deux.
      const place = 24 + 7 * Math.max(...points.map((point) => point.x.length));
      const rangs = new Set([0, points.length - 1]);
      let dernier = px(0) + place / 2;
      points.forEach((_, rang) => {
        if (px(rang) - dernier >= place && px(points.length - 1) - px(rang) >= 1.5 * place) {
          rangs.add(rang);
          dernier = px(rang);
        }
      });
      rangs.forEach((rang) => {
        const ancre = points.length === 1 ? "middle" : rang === 0 ? "start" : rang === points.length - 1 ? "end" : "middle";
        tracer("text", { class: "courbe-texte", x: px(rang), y: hauteur - 6, "text-anchor": ancre }, svg).textContent = points[rang].x;
      });
      const ligne = points.map((point, rang) => `${rang ? "L" : "M"}${px(rang)} ${py(point.y)}`).join("");
      if (points.length > 1) {
        tracer("path", { class: "courbe-aire", d: `${ligne}L${px(points.length - 1)} ${bas}L${px(0)} ${bas}Z` }, svg);
        tracer("path", { class: "courbe-ligne", d: ligne }, svg);
      }
      const repere = tracer("line", { class: "courbe-repere", y1: marge.haut, y2: bas, visibility: "hidden" }, svg);
      const rond = tracer("circle", { class: "courbe-point", r: 4, cx: px(points.length - 1), cy: py(valeurs.at(-1)) }, svg);
      const bulle = creer("div", undefined, "bulle");
      bulle.hidden = true;
      bulle.setAttribute("role", "status");
      conteneur.append(bulle);
      let actuel = points.length - 1;

      function montrer(rang) {
        actuel = Math.max(0, Math.min(points.length - 1, rang));
        repere.setAttribute("x1", px(actuel));
        repere.setAttribute("x2", px(actuel));
        repere.setAttribute("visibility", "visible");
        rond.setAttribute("cx", px(actuel));
        rond.setAttribute("cy", py(valeurs[actuel]));
        bulle.replaceChildren(creer("strong", format(valeurs[actuel])), creer("span", points[actuel].x));
        bulle.hidden = false;
        const gauche = px(actuel) + 12;
        bulle.style.left = `${gauche + bulle.offsetWidth > largeur ? px(actuel) - 12 - bulle.offsetWidth : gauche}px`;
        bulle.style.top = `${marge.haut}px`;
      }

      function cacher() {
        bulle.hidden = true;
        repere.setAttribute("visibility", "hidden");
        rond.setAttribute("cx", px(points.length - 1));
        rond.setAttribute("cy", py(valeurs.at(-1)));
      }

      svg.addEventListener("pointermove", (evenement) => {
        const x = evenement.clientX - svg.getBoundingClientRect().left;
        const ecarts = points.map((_, rang) => Math.abs(px(rang) - x));
        montrer(ecarts.indexOf(Math.min(...ecarts)));
      });
      svg.addEventListener("pointerleave", cacher);
      svg.addEventListener("focus", () => montrer(actuel));
      svg.addEventListener("blur", cacher);
      svg.addEventListener("keydown", (evenement) => {
        const pas = { ArrowLeft: -1, ArrowRight: 1 }[evenement.key];
        if (pas) {
          evenement.preventDefault();
          montrer(actuel + pas);
        }
      });
    };
    conteneur.redessiner();
  }

  // lignes : [{ nom, valeur, detail }] ; la barre montre la part du total.
  function barres(conteneur, lignes, { format = formats.pourcent, maximum } = {}) {
    const plus = maximum || Math.max(...lignes.map((ligne) => ligne.valeur), 0) || 1;
    conteneur.replaceChildren(...lignes.map(({ nom, valeur, detail }) => {
      const ligne = creer("li", undefined, "barre-ligne");
      const piste = creer("span", undefined, "barre-piste");
      const barre = creer("span", undefined, "barre-valeur");
      barre.style.width = `${(100 * valeur) / plus}%`;
      piste.append(barre);
      ligne.append(creer("span", nom, "barre-nom"), creer("strong", format(valeur)), piste);
      if (detail) {
        ligne.append(creer("small", detail));
      }
      return ligne;
    }));
  }

  return { courbe, barres, creer, formats };
})();
