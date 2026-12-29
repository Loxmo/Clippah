(() => {
  "use strict";

  const element = (id) => document.getElementById(id);
  const page = element("stats");
  const url = page.dataset.url;
  const message = element("stats-message");
  const boutonActualiser = element("btn-actualiser");
  const DELAI_CLASSEMENT = 4000;

  let etat = null;
  let minuteur = null;
  let occupe = false;

  const { courbe, barres, creer, formats } = Graphiques;
  const nombre = new Intl.NumberFormat("fr-FR");
  const formatJour = new Intl.DateTimeFormat("fr-FR", { day: "numeric", month: "long" });
  const formatLecture = new Intl.DateTimeFormat("fr-FR", {
    day: "numeric", month: "long", hour: "2-digit", minute: "2-digit",
  });
  const formatReleve = new Intl.DateTimeFormat("fr-FR", {
    day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
  });
  const { entier, pourcent } = formats;
  const compter = (total, mot) => `${nombre.format(total)} ${mot}${total > 1 ? "s" : ""}`;

  function ligne(cellules, balise = "td") {
    const rangee = creer("tr");
    cellules.forEach((contenu, index) => {
      const cellule = creer(index === 0 && balise === "td" ? "th" : balise);
      cellule.scope = balise === "th" ? "col" : index === 0 ? "row" : "";
      if (!cellule.scope) {
        cellule.removeAttribute("scope");
      }
      cellule.append(contenu);
      rangee.append(cellule);
    });
    return rangee;
  }

  // Une date seule est lue à midi : le jour reste le même dans tous les fuseaux.
  const jour = (date) => new Date(`${date}T12:00:00`);

  function periode(semaine) {
    const debut = jour(semaine.debut);
    const fin = new Date(debut);
    fin.setDate(fin.getDate() + 6);
    return `du ${formatJour.format(debut)} au ${formatJour.format(fin)}`;
  }

  function phrasesSemaine(semaine) {
    const phrases = [];
    if (semaine.exact) {
      let vues = `${compter(semaine.vues, "vue")} sur tes shorts`;
      if (semaine.evolution !== undefined) {
        const signe = semaine.evolution > 0 ? "+" : "";
        vues += ` (${signe}${semaine.evolution} % par rapport à la semaine d'avant)`;
      }
      phrases.push(`${vues}, ${compter(semaine.sortis, "short")} sorti${semaine.sortis > 1 ? "s" : ""}.`);
      if (semaine.abonnes) {
        phrases.push(`${compter(semaine.abonnes, "abonné")} gagné${semaine.abonnes > 1 ? "s" : ""}.`);
      }
    } else if (semaine.sortis) {
      phrases.push(
        `${compter(semaine.sortis, "short")} sorti${semaine.sortis > 1 ? "s" : ""}, ` +
        `${compter(semaine.vues, "vue")} jusqu'à maintenant.`,
      );
    } else {
      phrases.push("Aucun short sorti.");
    }
    if (semaine.meilleur) {
      phrases.push(`Le plus vu : « ${semaine.meilleur.titre} » (${compter(semaine.meilleur.vues, "vue")}).`);
    }
    if (semaine.provisoire) {
      phrases.push("YouTube n'a pas fini de compter cette semaine : les chiffres peuvent encore monter.");
    }
    return phrases;
  }

  const phraseAttente = () =>
    "Pas encore de différence nette. Il faut au moins " +
    `${etat.groupe_min} shorts dans deux groupes à comparer, sortis depuis 3 jours ou plus ` +
    `(${compter(etat.comparables, "short")} pour l'instant).`;

  function afficherSemaines() {
    const [derniere, ...avant] = etat.semaines;
    element("section-semaines").hidden = !derniere;
    if (!derniere) {
      return;
    }
    element("titre-semaines").textContent = `Semaine ${periode(derniere)}`;
    element("semaine-derniere").replaceChildren(
      ...phrasesSemaine(derniere).map((phrase) => creer("p", phrase)),
    );
    element("semaines-avant").hidden = !avant.length;
    element("liste-semaines").replaceChildren(
      ...avant.map((semaine) => {
        const item = creer("li");
        item.append(creer("span", periode(semaine)), creer("strong", phrasesSemaine(semaine).join(" ")));
        return item;
      }),
    );
  }

  function afficherLecons() {
    element("lecons-vide").hidden = etat.lecons.length > 0;
    element("lecons-vide").textContent = phraseAttente();
    element("liste-lecons").replaceChildren(...etat.lecons.map((phrase) => creer("li", phrase)));
    element("bloc-consignes").hidden = !etat.consignes.length;
    element("liste-consignes").replaceChildren(...etat.consignes.map((phrase) => creer("li", phrase)));
  }

  function afficherTableaux() {
    const tableaux = etat.tableaux.filter((tableau) => tableau.groupes.length);
    element("section-tableaux").hidden = !tableaux.length;
    element("tableaux").replaceChildren(
      ...tableaux.map((tableau) => {
        const table = creer("table", undefined, "stats-table");
        table.append(creer("caption", tableau.titre));
        const entete = creer("thead");
        entete.append(ligne(["Groupe", "Shorts", "Vues", "Réactions", "Regardé"], "th"));
        const corps = creer("tbody");
        tableau.groupes.forEach((groupe) => {
          const nom = creer("span", groupe.nom);
          if ([tableau.plus_vu, tableau.plus_engageant].includes(groupe.nom)) {
            nom.append(" ", creer("span", "marche mieux", "badge garder"));
          }
          corps.append(ligne([
            nom, entier(groupe.nombre), entier(groupe.vues),
            pourcent(groupe.engagement), pourcent(groupe.retention),
          ]));
        });
        table.append(entete, corps);
        return table;
      }),
    );
  }

  function choixReaction(short) {
    const choix = creer("select");
    choix.setAttribute("aria-label", `Type de moment de « ${short.titre} »`);
    if (!short.reaction) {
      const vide = new Option("À choisir", "", true, true);
      vide.disabled = true;
      choix.append(vide);
    }
    Object.entries(etat.reactions).forEach(([cle, nom]) => {
      const suffixe = short.reaction === cle && short.reaction_auto ? " (proposé)" : "";
      choix.append(new Option(nom + suffixe, cle, false, short.reaction === cle));
    });
    choix.addEventListener("change", () => demander("/reaction", { id: short.id, reaction: choix.value }));
    return choix;
  }

  function titreVideo(video) {
    const bloc = creer("div");
    const lien = creer("a", video.titre);
    lien.href = `#video=${encodeURIComponent(video.id)}`;
    bloc.append(lien);
    const details = [formatJour.format(new Date(video.publiee))];
    if (!video.short) {
      details.push("vidéo longue");
    } else if (video.recent) {
      details.push("trop récent pour comparer");
    }
    bloc.append(creer("small", details.join(", ")));
    return bloc;
  }

  const COLONNES = [
    ["Vidéo", (video) => video.publiee, titreVideo],
    ["Type de moment", (video) => etat.reactions[video.reaction] || "", (video) => (video.short ? choixReaction(video) : "–")],
    ["Vues", (video) => video.vues, (video) => entier(video.vues)],
    ["Likes", (video) => video.likes, (video) => entier(video.likes)],
    ["Commentaires", (video) => video.commentaires, (video) => entier(video.commentaires)],
    ["Partages", (video) => video.partages, (video) => entier(video.partages)],
    ["Abonnés", (video) => video.abonnes, (video) => entier(video.abonnes)],
    ["Réactions", (video) => video.engagement, (video) => pourcent(video.engagement)],
    ["Regardé", (video) => video.retention, (video) => pourcent(video.retention)],
  ];
  let tri = { colonne: 2, sens: -1 };

  function afficherVideos() {
    element("section-shorts").hidden = !etat.videos.length || onglet !== "contenu" || Boolean(videoOuverte());
    element("stats-classement").hidden = !etat.classement;
    // Une liste ouverte se fermerait sous la souris.
    if (element("corps-shorts").contains(document.activeElement)) {
      return;
    }
    const entete = ligne(COLONNES.map(([nom], colonne) => {
      const bouton = creer("button", nom, "tri-colonne");
      bouton.type = "button";
      bouton.addEventListener("click", () => {
        tri = { colonne, sens: tri.colonne === colonne ? -tri.sens : -1 };
        afficherVideos();
        element("entete-shorts").querySelectorAll("button")[colonne].focus();
      });
      return bouton;
    }), "th");
    entete.children[tri.colonne].setAttribute("aria-sort", tri.sens < 0 ? "descending" : "ascending");
    element("entete-shorts").replaceChildren(entete);
    const valeur = COLONNES[tri.colonne][1];
    const rangees = [...etat.videos].sort((a, b) => {
      const [x, y] = [valeur(a) ?? -1, valeur(b) ?? -1];
      return tri.sens * (x < y ? -1 : x > y ? 1 : 0);
    });
    element("corps-shorts").replaceChildren(
      ...rangees.map((video) => ligne(COLONNES.map(([, , cellule]) => cellule(video)))),
    );
  }

  // Rapports détaillés

  const MESURES = [
    ["Vues", (j) => j.views, entier],
    ["Vues engagées", (j) => j.engagedViews, entier],
    ["Temps regardé", (j) => j.estimatedMinutesWatched, formats.minutes],
    ["Durée moyenne", (j) => j.averageViewDuration, formats.secondes],
    ["Part regardée", (j) => j.averageViewPercentage, pourcent],
    ["Likes", (j) => j.likes, entier],
    ["Commentaires", (j) => j.comments, entier],
    ["Partages", (j) => j.shares, entier],
    ["Abonnés", (j) => j.subscribersGained - j.subscribersLost, entier],
  ];
  const SOURCES = {
    SHORTS: "Flux Shorts", YT_SEARCH: "Recherche YouTube", SUBSCRIBER: "Accueil et abonnements",
    YT_CHANNEL: "Pages de chaînes", RELATED_VIDEO: "Vidéos suggérées", YT_OTHER_PAGE: "Autres pages YouTube",
    EXT_URL: "Autres sites et applis", NO_LINK_OTHER: "Directe ou inconnue", NOTIFICATION: "Notifications",
    PLAYLIST: "Playlists", YT_PLAYLIST_PAGE: "Pages de playlists", HASHTAGS: "Pages de hashtags",
    SOUND_PAGE: "Pages de sons", VIDEO_REMIXES: "Remix", END_SCREEN: "Écrans de fin",
    ADVERTISING: "Publicité", NO_LINK_EMBEDDED: "Lecteur sur un autre site", LIVE_REDIRECT: "Redirection de live",
  };
  const APPAREILS = {
    MOBILE: "Téléphone", DESKTOP: "Ordinateur", TABLET: "Tablette", TV: "Télé",
    GAME_CONSOLE: "Console", UNKNOWN_PLATFORM: "Inconnu",
  };
  const GENRES = { male: "Hommes", female: "Femmes", user_specified: "Autre ou non précisé" };
  const SERVICES = {
    COPY_PASTE: "Lien copié", OTHER: "Autre", WHATS_APP: "WhatsApp", FACEBOOK_MESSENGER: "Messenger",
    ANDROID_MESSAGING: "SMS", TEXT_MESSAGE: "SMS", MAIL: "E-mail", TWITTER: "X", UNKNOWN: "Inconnu",
  };
  const nomPays = new Intl.DisplayNames("fr", { type: "region" });
  const lisible = (code) => code.toLowerCase().replaceAll("_", " ").replace(/^./, (lettre) => lettre.toUpperCase());

  let onglet = "ensemble";
  let mesure = 0;
  let detail = null;
  let demande = 0;

  function videoOuverte() {
    const ident = window.location.hash.startsWith("#video=") ? decodeURIComponent(window.location.hash.slice(7)) : null;
    return ident && etat ? etat.videos.find((video) => video.id === ident) : undefined;
  }

  function tuile(nom, valeur, note, balise = "div") {
    const bloc = creer(balise, undefined, "tuile-stat");
    bloc.append(creer("span", nom), creer("strong", valeur));
    if (note) {
      bloc.append(creer("small", note));
    }
    return bloc;
  }

  function evolution(valeur, avant) {
    if (avant === undefined || !avant) {
      return "";
    }
    const ecart = Math.round(100 * (valeur / avant - 1));
    return ecart === 0 ? "= période d'avant" : `${ecart > 0 ? "▲ +" : "▼ "}${ecart} % / période d'avant`;
  }

  function afficherDirect(video) {
    const direct = video ? detail?.direct : etat.direct;
    const somme = (champ) => (video ? video[champ] : etat.videos.reduce((total, v) => total + (v[champ] || 0), 0));
    const gain = direct && direct.gagnees !== null
      ? `${direct.gagnees >= 0 ? "+" : ""}${entier(direct.gagnees)} depuis le ${formatLecture.format(new Date(direct.depuis))}` : "";
    const tuiles = [
      tuile("Vues", entier(somme("vues")), gain),
      tuile("Likes", entier(somme("likes"))),
      tuile("Commentaires", entier(somme("commentaires"))),
    ];
    if (!video) {
      tuiles.push(tuile("Abonnés", entier(etat.compte.abonnes)), tuile("Vidéos publiques", entier(etat.videos.length)));
    } else {
      tuiles.push(tuile("Réactions pour 100 vues", pourcent(video.engagement)));
    }
    element("direct-chiffres").replaceChildren(...tuiles);
    const points = (direct?.points || []).map((point) => ({ x: formatReleve.format(new Date(point.t)), y: point.vues, t: Date.parse(point.t) }));
    element("direct-courbe").hidden = points.length < 3;
    if (points.length >= 3) {
      courbe(element("direct-courbe"), { nom: "Vues relevées", points, hauteur: 160 });
    }
    element("direct-note").textContent = points.length >= 3
      ? "Total des vues à chaque lecture de ta chaîne."
      : "Chiffres à jour. La courbe apparaît après quelques lectures de ta chaîne.";
  }

  function afficherJours() {
    const jours = detail?.jours || [];
    element("mesures").replaceChildren(...(detail?.total ? MESURES.map(([nom, lire, format], rang) => {
      const total = lire(detail.total);
      const bouton = tuile(nom, format(total), evolution(total, detail.avant ? lire(detail.avant) : undefined), "button");
      bouton.type = "button";
      bouton.setAttribute("aria-pressed", String(rang === mesure));
      bouton.addEventListener("click", () => {
        mesure = rang;
        afficherJours();
        element("mesures").children[rang].focus();
      });
      return bouton;
    }) : []));
    const [nom, lire, format] = MESURES[mesure];
    element("courbe-jours").hidden = !jours.length;
    element("details-jours").hidden = !jours.length;
    if (jours.length) {
      // Le nombre d'abonnés peut baisser : la courbe part toujours de zéro.
      courbe(element("courbe-jours"), {
        nom, format, entieres: ![3, 4].includes(mesure),
        points: jours.map((j) => ({ x: formatJour.format(jour(j.day)), y: Math.max(0, lire(j)) })),
      });
    }
    element("entete-jours").replaceChildren(ligne(["Jour", ...MESURES.map(([titre]) => titre)], "th"));
    element("corps-jours").replaceChildren(...[...jours].reverse().map((j) => ligne([
      formatJour.format(jour(j.day)), ...MESURES.map(([, valeur, ecrire]) => ecrire(valeur(j))),
    ])));
  }

  function liste(id, lignes, nommer, champ = "views", noter = () => "") {
    const cible = element(id);
    if (!lignes?.length) {
      cible.replaceChildren(creer("li", lignes ? "YouTube n'a pas encore assez de vues pour le dire." : "YouTube n'a pas répondu. Clique sur Actualiser.", "aide"));
      return;
    }
    const total = lignes.reduce((somme, l) => somme + l[champ], 0) || 1;
    barres(cible, lignes.map((l) => ({
      nom: nommer(l), valeur: (100 * l[champ]) / total, detail: noter(l),
    })), { maximum: 100 });
  }

  function cumuler(lignes, champ) {
    if (!lignes) {
      return lignes;
    }
    const sommes = new Map();
    lignes.forEach((l) => sommes.set(l[champ], (sommes.get(l[champ]) || 0) + l.viewerPercentage));
    return [...sommes].map(([nom, viewerPercentage]) => ({ nom, viewerPercentage }));
  }

  function afficherProvenance() {
    const vues = (l) => compter(Math.round(l.views), "vue");
    const vuesEtPart = (l) => `${vues(l)}, regardé à ${pourcent(l.averageViewPercentage)}`;
    const jusque = detail?.jours ? detail : {};
    const vide = jusque.jours?.length ? null : [];
    const lire = (nom) => vide || jusque[nom];
    liste("liste-sources", lire("sources"), (l) => SOURCES[l.insightTrafficSourceType] || lisible(l.insightTrafficSourceType), "views", vuesEtPart);
    liste("liste-recherches", lire("recherches"), (l) => l.insightTrafficSourceDetail, "views", vues);
    liste("liste-partages", lire("partages"), (l) => SERVICES[l.sharingService] || lisible(l.sharingService), "shares", (l) => compter(Math.round(l.shares), "partage"));
    liste("liste-pays", lire("pays"), (l) => (/^[A-Z]{2}$/.test(l.country) && l.country !== "ZZ" ? nomPays.of(l.country) : "Inconnu"), "views", vuesEtPart);
    liste("liste-appareils", lire("appareils"), (l) => APPAREILS[l.deviceType] || lisible(l.deviceType), "views", vues);
    const ages = cumuler(lire("ages"), "ageGroup");
    ages?.sort((a, b) => a.nom.localeCompare(b.nom));
    liste("liste-ages", ages, (l) => `${l.nom.replace("age", "").replace("65-", "65 et plus").replace("-", " à ").trim()} ans`, "viewerPercentage");
    liste("liste-genres", cumuler(lire("ages"), "gender"), (l) => GENRES[l.nom] || lisible(l.nom), "viewerPercentage");
  }

  function mediane(valeurs) {
    const triees = valeurs.filter((v) => v !== null && v !== undefined).sort((a, b) => a - b);
    const milieu = triees.length >> 1;
    return triees.length ? (triees.length % 2 ? triees[milieu] : (triees[milieu - 1] + triees[milieu]) / 2) : null;
  }

  function afficherFiche(video) {
    const retention = (video && detail?.retention) || [];
    element("section-retention").hidden = !video;
    element("courbe-retention").hidden = !retention.length;
    element("retention-note").textContent = retention.length ? "" : "YouTube donne cette courbe quand la vidéo a assez de vues, avec 2 ou 3 jours de retard.";
    if (retention.length) {
      courbe(element("courbe-retention"), {
        nom: "Spectateurs encore là", format: pourcent, entieres: false,
        points: retention.map((l) => ({
          x: formats.secondes(Number(l.elapsedVideoTimeRatio) * video.duree), y: 100 * l.audienceWatchRatio,
        })),
      });
      const chute = retention.slice(1).map((l, rang) => ({
        perte: retention[rang].audienceWatchRatio - l.audienceWatchRatio, quand: Number(l.elapsedVideoTimeRatio),
      })).sort((a, b) => b.perte - a.perte)[0];
      if (chute?.perte > 0) {
        element("retention-note").textContent = `Plus grosse perte vers ${formats.secondes(chute.quand * video.duree)} : ${pourcent(100 * chute.perte)} des spectateurs.`;
      }
    }
    const autres = video ? etat.videos.filter((v) => v.short && v.id !== video.id) : [];
    element("section-reperes").hidden = !video?.short || !autres.length;
    if (video?.short && autres.length) {
      element("entete-reperes").replaceChildren(ligne(["", "Ce short", `Milieu de tes ${autres.length} autres`], "th"));
      element("corps-reperes").replaceChildren(...[
        ["Vues", "vues", entier], ["Likes", "likes", entier], ["Réactions pour 100 vues", "engagement", pourcent],
        ["Part regardée", "retention", pourcent], ["Partages", "partages", entier], ["Abonnés gagnés", "abonnes", entier],
      ].map(([nom, champ, format]) => ligne([nom, format(video[champ]), format(mediane(autres.map((v) => v[champ])))])));
    }
  }

  function afficherTitre(video) {
    element("retour-chaine").hidden = !video;
    element("stats-titre").textContent = video ? video.titre : "Stats";
    const resume = element("stats-resume");
    if (video) {
      const youtube = creer("a", "voir sur YouTube");
      youtube.append(creer("span", " (nouvel onglet)", "visuellement-cache"));
      youtube.href = video.short
        ? `https://www.youtube.com/shorts/${encodeURIComponent(video.id)}`
        : `https://www.youtube.com/watch?v=${encodeURIComponent(video.id)}`;
      youtube.target = "_blank";
      youtube.rel = "noopener noreferrer";
      const details = [`Sorti le ${formatLecture.format(new Date(video.publiee))}`, formats.secondes(video.duree)];
      if (video.jeu) {
        details.push(video.jeu);
      }
      if (video.reaction) {
        details.push(etat.reactions[video.reaction]);
      }
      resume.replaceChildren(`${details.join(", ")}, `, youtube);
      if (video.cle) {
        const clip = creer("a", "ouvrir le clip");
        clip.href = `${page.dataset.export}#${encodeURIComponent(video.cle)}`;
        resume.append(", ", clip);
      }
      return;
    }
    const lu = etat.lu ? `lu le ${formatLecture.format(new Date(etat.lu))}` : "jamais lu";
    resume.textContent = etat.videos.length
      ? `${compter(etat.videos.length, "vidéo")} publique${etat.videos.length > 1 ? "s" : ""}, ${lu}.`
      : etat.lu ? `Aucune vidéo publique sur ta chaîne, ${lu}.` : "Vois ce qui plaît le plus sur ta chaîne.";
  }

  function afficherParties() {
    const video = videoOuverte();
    if (video && onglet === "marche") {
      onglet = "ensemble";
    }
    element("stats-filtres").hidden = !etat.videos.length;
    element("onglet-marche").hidden = Boolean(video);
    ["ensemble", "contenu", "public", "marche"].forEach((nom) => {
      const choisi = nom === onglet;
      const bouton = element(`onglet-${nom}`);
      bouton.setAttribute("aria-selected", String(choisi));
      bouton.tabIndex = choisi ? 0 : -1;
      element(`partie-${nom}`).hidden = !choisi || !etat.videos.length;
    });
    element("periode").parentElement.hidden = onglet === "marche";
    const retard = element("stats-retard");
    retard.hidden = !detail || onglet === "marche" || !etat.videos.length;
    if (detail) {
      retard.textContent = detail.jusqu_au
        ? `YouTube a compté jusqu'au ${formatJour.format(jour(detail.jusqu_au))}. Les jours suivants arrivent avec 2 ou 3 jours de retard ; seul « En direct » est à jour.`
        : "YouTube n'a encore rien compté pour cette période : les chiffres arrivent avec 2 ou 3 jours de retard. « En direct » est déjà à jour.";
    }
    afficherTitre(video);
    if (etat.videos.length) {
      // Une courbe se mesure : sa partie doit déjà être visible.
      afficherDirect(video);
      afficherJours();
      afficherFiche(video);
      afficherProvenance();
    }
    afficherVideos();
  }

  async function chargerDetail() {
    if (!etat?.videos.length || !etat.connecte || ["inactive", "autorisation"].includes(etat.detail)) {
      return;
    }
    const numero = ++demande;
    const parametres = new URLSearchParams({ periode: element("periode").value });
    const video = videoOuverte();
    if (video) {
      parametres.set("video", video.id);
    }
    page.setAttribute("aria-busy", "true");
    try {
      const recu = await appeler(`${url}/detail?${parametres}`);
      if (numero === demande) {
        detail = recu;
        afficherParties();
      }
    } catch (erreur) {
      if (numero === demande) {
        afficherMessage(erreur.message, true);
      }
    } finally {
      if (numero === demande) {
        page.removeAttribute("aria-busy");
      }
    }
  }

  function afficher(donnees) {
    etat = donnees;
    element("stats-connexion").hidden = etat.connecte;
    boutonActualiser.disabled = occupe || !etat.connecte;
    element("stats-inactive").hidden = etat.detail !== "inactive";
    if (etat.activation) {
      element("stats-activation").href = etat.activation;
    }
    element("stats-autorisation").hidden = etat.detail !== "autorisation" || !etat.connecte;
    element("section-lecons").hidden = !etat.nombre_shorts;
    afficherSemaines();
    afficherLecons();
    afficherTableaux();
    afficherParties();
    clearTimeout(minuteur);
    if (etat.classement) {
      minuteur = setTimeout(() => demander(""), DELAI_CLASSEMENT);
    }
  }

  function afficherMessage(texte, erreur = false) {
    message.textContent = texte;
    message.classList.toggle("erreur", erreur);
  }

  async function appeler(adresse, corps) {
    const reponse = await fetch(adresse, corps === undefined ? {} : {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(corps),
    });
    const donnees = await reponse.json().catch(() => ({}));
    if (!reponse.ok) {
      throw new Error(donnees.erreur || `erreur HTTP ${reponse.status}`);
    }
    return donnees;
  }

  async function demander(action, corps) {
    try {
      afficher(await appeler(url + action, corps));
      return true;
    } catch (erreur) {
      afficherMessage(erreur.message, true);
      return false;
    }
  }

  async function actualiser(forcer) {
    occupe = true;
    boutonActualiser.disabled = true;
    afficherMessage("Lecture de ta chaîne…");
    const reussi = await demander("/actualiser", { forcer });
    occupe = false;
    boutonActualiser.disabled = !etat?.connecte;
    if (reussi) {
      chargerDetail();
      afficherMessage(etat.detail === "panne" ? "YouTube n'a pas donné les stats détaillées. Réessaie plus tard." : "");
    }
  }

  function texteResume() {
    const lignes = [
      `Résumé des shorts, semaine ${periode(etat.semaines[0])}`,
      ...phrasesSemaine(etat.semaines[0]),
      "",
      "Ce qui marche :",
      ...(etat.lecons.length ? etat.lecons.map((phrase) => `- ${phrase}`) : [phraseAttente()]),
    ];
    etat.tableaux.forEach((tableau) => {
      if (tableau.groupes.length) {
        lignes.push("", `${tableau.titre} :`);
        tableau.groupes.forEach((groupe) => lignes.push(
          `- ${groupe.nom} : ${compter(groupe.nombre, "short")}, ${entier(groupe.vues)} vues, ` +
          `${pourcent(groupe.engagement)} de réactions, ${pourcent(groupe.retention)} regardé`,
        ));
      }
    });
    return lignes.join("\n");
  }

  const onglets = ["ensemble", "contenu", "public", "marche"].map((nom) => element(`onglet-${nom}`));
  onglets.forEach((bouton) => {
    bouton.addEventListener("click", () => {
      onglet = bouton.id.slice(7);
      afficherParties();
    });
    bouton.addEventListener("keydown", (evenement) => {
      const pas = { ArrowLeft: -1, ArrowRight: 1 }[evenement.key];
      if (pas) {
        const visibles = onglets.filter((autre) => !autre.hidden);
        const suivant = visibles[(visibles.indexOf(bouton) + pas + visibles.length) % visibles.length];
        suivant.click();
        suivant.focus();
      }
    });
  });
  element("periode").addEventListener("change", chargerDetail);
  window.addEventListener("hashchange", () => {
    detail = null;
    onglet = "ensemble";
    page.scrollTop = 0;
    afficherParties();
    element("stats-titre").focus();
    chargerDetail();
  });

  boutonActualiser.addEventListener("click", () => actualiser(true));
  element("btn-copier").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(texteResume());
      afficherMessage("Résumé copié.");
    } catch {
      afficherMessage("La copie n'a pas marché.", true);
    }
  });
  element("btn-autoriser").addEventListener("click", async () => {
    try {
      await appeler("/api/youtube/connexion", {});
      afficherMessage("Accepte dans la page de Google qui vient de s'ouvrir, puis clique sur Actualiser.");
    } catch (erreur) {
      afficherMessage(erreur.message, true);
    }
  });

  demander("").then((reussi) => {
    if (reussi && etat.a_relire) {
      actualiser(false);
    } else if (reussi) {
      chargerDetail();
    }
  });
})();
