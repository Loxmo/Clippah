(() => {
  "use strict";

  const element = (id) => document.getElementById(id);
  const page = element("file");
  const url = page.dataset.url;
  const message = element("file-message");
  const calendrier = element("calendrier");
  const reserve = element("reserve");
  const boutonRetirerJour = element("btn-retirer-jour");
  const boutonProgrammer = element("btn-programmer");
  const dialogue = element("dialogue-programmer");
  const boutonConfirmer = element("btn-confirmer");
  const casesJours = [...document.querySelectorAll("#rythme-jours input")];
  const champHeure = element("rythme-heure");
  const champChaine = element("rythme-chaine");

  const SEMAINES = 4;
  const DELAI_ENVOI = 1500;
  const DELAI_REPOS = 20000;
  const DELAI_SUIVI = 5 * 60 * 1000;
  const ETATS = {
    confirme: ["a-trier", "va partir"],
    envoi: ["a-trier", "envoi…"],
    incertain: ["a-trier", "à vérifier"],
    programme: ["garder", "✓ programmé"],
    publie: ["garder", "✓ publié"],
    annule: ["jeter", "sortie annulée"],
    supprime: ["jeter", "plus sur YouTube"],
    refuse: ["jeter", "refusé"],
  };

  let etat = null;
  let affiche = "";
  let minuteur = null;
  let glisse = null; // identifiant du short qu'on glisse
  let choisi = null; // identifiant du short choisi au clic ou au clavier
  let decalage = 0; // semaines depuis la semaine en cours
  let occupe = false;
  let lecture = null;

  const formatDate = new Intl.DateTimeFormat("fr-FR", {
    weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit",
  });
  const dateLisible = (date) => formatDate.format(new Date(date));
  const compter = (nombre, mot) => `${nombre} ${mot}${nombre > 1 ? "s" : ""}`;

  function creer(balise, classe, texte) {
    const cree = document.createElement(balise);
    cree.className = classe;
    if (texte !== undefined) {
      cree.textContent = texte;
    }
    return cree;
  }

  function afficherMessage(texte, erreur = false) {
    message.textContent = texte;
    message.classList.toggle("erreur", erreur);
  }

  async function demander(action, corps) {
    const options = action
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(corps || {}),
        }
      : {};
    let reponse;
    try {
      reponse = await fetch(action ? `${url}/${action}` : url, options);
    } catch {
      throw new Error("L'application ne répond pas.");
    }
    const donnees = await reponse.json().catch(() => ({}));
    if (!reponse.ok) {
      throw new Error(donnees.erreur || `Erreur HTTP ${reponse.status}`);
    }
    return donnees;
  }

  // Une seule action à la fois ; renvoie vrai si elle a marché.
  async function agir(action, corps) {
    if (occupe) {
      return false;
    }
    occupe = true;
    let reussi = true;
    try {
      afficher(await demander(action, corps));
      afficherMessage("");
    } catch (erreur) {
      reussi = false;
      afficherMessage(erreur.message, true);
      await demander().then(afficher).catch(() => {});
    }
    occupe = false;
    return reussi;
  }

  /* Aperçus : chargés seulement quand la ligne est visible. */

  const observateur = new IntersectionObserver((entrees) => {
    entrees.filter((entree) => entree.isIntersecting).forEach(({ target }) => {
      target.src = target.dataset.src;
      observateur.unobserve(target);
    });
  });

  function apercu(clip) {
    if (!clip.apercu_url) {
      return creer("div", "file-apercu");
    }
    const video = creer("video", "file-apercu");
    video.muted = true;
    video.preload = "metadata";
    video.tabIndex = -1;
    video.setAttribute("aria-hidden", "true");
    video.dataset.src = `${clip.apercu_url}#t=1`;
    observateur.observe(video);
    return video;
  }

  function boutonRetirer(libelle, action) {
    const bouton = creer("button", "bouton-retirer", "✕");
    bouton.type = "button";
    bouton.title = libelle;
    bouton.setAttribute("aria-label", libelle);
    bouton.addEventListener("click", action);
    return bouton;
  }

  function lien(texte, adresse, externe) {
    const cree = creer("a", `bouton ${externe ? "discret" : "secondaire"}`, texte);
    cree.href = adresse;
    if (externe) {
      cree.target = "_blank";
      cree.setAttribute("aria-label", `${texte} : « ${externe} » (nouvel onglet)`);
      cree.rel = "noopener noreferrer";
    }
    return cree;
  }

  function texteDate(clip) {
    if (clip.etat === "attente") {
      const doute = etat.jours_connus ? "" : " (heure à vérifier)";
      return clip.date
        ? `Prévu ${Dates.phrase(clip.date)}${doute}`
        : clip.raison || "Pas encore de jour : glisse-le sur le calendrier.";
    }
    if (clip.etat === "publie") {
      return `Sorti ${Dates.phrase(clip.date)}`;
    }
    if (["annule", "supprime", "refuse"].includes(clip.etat)) {
      return `Était prévu ${Dates.phrase(clip.date)}`;
    }
    return `Sortie ${Dates.phrase(clip.date)}`;
  }

  // Case « Aussi sur TikTok », ou ce que le brouillon est devenu.
  function choixTiktok(clip) {
    const suivi = clip.tiktok;
    if (clip.tiktok_publiee) {
      return null;
    }
    if (clip.tiktok_en_cours) {
      return creer("p", "aide", "Envoi du brouillon sur TikTok…");
    }
    if (suivi?.etat === "parti") {
      return creer(
        "p", suivi.message ? "file-note" : "aide",
        suivi.message || "✓ Brouillon envoyé : ouvre TikTok sur ton téléphone pour le publier."
      );
    }
    const actif = ["attente", "confirme", "envoi", "incertain", "programme"].includes(clip.etat);
    if (!actif && !suivi) {
      return null;
    }
    const bloc = creer("div", "file-tiktok");
    if (suivi?.message) {
      bloc.append(creer("p", "file-note", suivi.message));
    }
    const etiquette = creer("label", "");
    const champ = document.createElement("input");
    champ.type = "checkbox";
    champ.checked = suivi?.etat === "prevu";
    champ.setAttribute("aria-label", `Brouillon TikTok automatique : « ${clip.titre} »`);
    champ.addEventListener("change", async () => {
      affiche = "";
      if (!(await agir("tiktok", { id: clip.id, voulu: champ.checked }))) {
        // Refusé ou occupé : la case revient à ce qui est enregistré.
        champ.checked = suivi?.etat === "prevu";
      }
    });
    etiquette.append(champ, creer("span", "", actif ? "Brouillon TikTok automatique, sur le téléphone" : "Envoyer en brouillon sur TikTok"));
    bloc.append(etiquette);
    return bloc;
  }

  async function copierTexte(clip) {
    return navigator.clipboard.writeText(clip.legende).then(() => true, () => false);
  }

  async function agirTiktok(clip, suffixe, corps) {
    const reponse = await fetch(`${clip.tiktok_url}${suffixe}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(corps),
    }).catch(() => null);
    const donnees = (await reponse?.json().catch(() => null)) || {};
    if (!reponse?.ok) {
      throw new Error(donnees.erreur || "L'application ne répond pas.");
    }
    afficher(await demander());
  }

  // Tout faire sur le PC : l'utilisateur glisse la vidéo et colle le texte dans TikTok Studio.
  function tiktokPc(clip) {
    const bloc = creer("div", "file-tiktok-pc");
    const suite = clip.tiktok_publiee
      ? "✓ fait"
      : clip.tiktok?.etat === "parti"
      ? "brouillon à publier"
      : clip.tiktok?.etat === "prevu"
      ? "brouillon prévu"
      : "à faire";
    bloc.append(creer("span", `badge ${clip.tiktok_publiee ? "garder" : "a-trier"}`, `TikTok : ${suite}`));
    const bouton = (texte, action, classe = "lien-copier") => {
      const cree = creer("button", classe, texte);
      cree.type = "button";
      cree.setAttribute("aria-label", `${texte} : « ${clip.titre} »`);
      cree.addEventListener("click", () => action().catch((erreur) => afficherMessage(erreur.message, true)));
      bloc.append(cree);
    };
    if (clip.tiktok_publiee) {
      bouton("Pas encore fait", () => agirTiktok(clip, "/publiee", { publiee: false }));
      return bloc;
    }
    bouton("Exporter sur TikTok", async () => {
      const copie = await copierTexte(clip);
      const prevu = clip.tiktok?.etat === "prevu";
      await agirTiktok(clip, "/pc", {});
      const date = clip.date && new Date(clip.date) > new Date() ? ` Programme-la pour ${dateLisible(clip.date)}.` : "";
      afficherMessage(
        `${copie ? "Texte copié. " : ""}Glisse la vidéo de l'Explorateur dans TikTok Studio, clique dans la description, puis Ctrl + A et Ctrl + V.${date}${
          prevu ? " Le brouillon automatique est annulé pour ce clip." : ""
        }`
      );
      message.scrollIntoView({ block: "nearest" });
    }, "bouton secondaire");
    bouton("Copier le texte", async () => {
      const copie = await copierTexte(clip);
      afficherMessage(copie ? "Titre et description copiés." : "Copie impossible.", !copie);
    });
    bouton("C'est fait", () => agirTiktok(clip, "/publiee", { publiee: true }));
    return bloc;
  }

  function ligne(clip) {
    const cree = creer("li", "file-ligne");
    cree.dataset.id = clip.id;
    // La section dit déjà « À programmer » : seul un problème mérite un badge.
    const badge = clip.raison ? ["jeter", "à corriger"] : ETATS[clip.etat];
    const infos = creer("div", "file-infos");
    const date = creer("p", "file-date", texteDate(clip));
    date.classList.toggle("erreur", Boolean(clip.raison));
    infos.append(creer("p", "file-nom", clip.titre), date);
    if (clip.vod_nom) {
      infos.append(
        creer(
          "p",
          "aide",
          `${clip.vod_nom}, ${clip.clip_titre ? `« ${clip.clip_titre} »` : clip.clip.replace(/^clip_/, "clip ")}`
        )
      );
    }
    if (clip.message) {
      infos.append(creer("p", "file-note", clip.message));
    }
    const tiktok = choixTiktok(clip);
    if (tiktok) {
      infos.append(tiktok);
    }
    if (clip.tiktok_url && !["annule", "supprime", "refuse"].includes(clip.etat)) {
      infos.append(tiktokPc(clip));
    }
    if (clip.etat === "envoi") {
      const barre = creer("div", "barre-progression");
      const remplie = creer("span", "barre-progression-remplie");
      remplie.style.width = `${clip.progression || 0}%`;
      barre.setAttribute("role", "progressbar");
      barre.setAttribute("aria-label", "Avancement de l'envoi");
      barre.setAttribute("aria-valuemin", "0");
      barre.setAttribute("aria-valuemax", "100");
      barre.setAttribute("aria-valuenow", String(clip.progression || 0));
      barre.append(remplie);
      infos.append(barre);
    }
    const actions = creer("div", "file-actions");
    if (clip.studio_url) {
      actions.append(lien("YouTube Studio", clip.studio_url, clip.titre));
    }
    if (clip.etat === "attente") {
      if (clip.export_url) {
        actions.append(lien("Corriger", clip.export_url));
      }
    }
    if (!["envoi", "programme"].includes(clip.etat)) {
      actions.append(boutonRetirer(`Retirer « ${clip.titre} » de la file`, () => retirer(clip)));
    }
    cree.append(Dates.tuile(clip.date), apercu(clip), infos);
    if (badge) {
      cree.append(creer("span", `badge ${badge[0]}`, badge[1]));
    }
    cree.append(actions);
    return cree;
  }

  function remplir(nom, clips) {
    const liste = element(`liste-${nom}`);
    observateur.takeRecords();
    liste.replaceChildren(...clips.map(ligne));
    element(`section-${nom}`).hidden = clips.length === 0;
    element(`compte-${nom}`).textContent = String(clips.length);
  }

  /* Calendrier : un jour par case, avec tout ce qui sort ce jour-là. */

  const formatJour = new Intl.DateTimeFormat("fr-FR", { weekday: "long", day: "numeric", month: "long" });
  const formatCase = new Intl.DateTimeFormat("fr-FR", { day: "numeric" });
  const formatCaseMois = new Intl.DateTimeFormat("fr-FR", { day: "numeric", month: "short" });
  const formatHeure = new Intl.DateTimeFormat("fr-FR", { hour: "2-digit", minute: "2-digit" });
  const clipEnAttente = (ident) => etat.attente.find((clip) => clip.id === ident);

  // Jour du PC, écrit comme dans la file : 2026-12-31.
  function cleJour(date) {
    const deux = (nombre) => String(nombre).padStart(2, "0");
    return `${date.getFullYear()}-${deux(date.getMonth() + 1)}-${deux(date.getDate())}`;
  }

  function premierJour() {
    const jour = new Date();
    return new Date(
      jour.getFullYear(), jour.getMonth(),
      jour.getDate() - ((jour.getDay() + 6) % 7) + decalage * 7
    );
  }

  // Carte d'un short encore déplaçable : on la glisse, ou on la choisit d'un clic.
  function carte(clip, classe) {
    // Pas un vrai bouton : Firefox ne sait pas les glisser.
    const cree = creer("div", classe);
    cree.setAttribute("role", "button");
    cree.tabIndex = 0;
    cree.draggable = true;
    cree.dataset.clip = clip.id;
    cree.title = clip.titre;
    cree.setAttribute("aria-pressed", String(clip.id === choisi));
    const basculer = () => choisir(clip.id === choisi ? null : clip.id);
    cree.addEventListener("click", basculer);
    cree.addEventListener("keydown", (evenement) => {
      if (evenement.key === "Enter" || evenement.key === " ") {
        evenement.preventDefault();
        basculer();
      }
    });
    return cree;
  }

  function carteReserve(clip) {
    const cree = carte(clip, "carte-short");
    const infos = creer("span", "carte-short-infos");
    infos.append(creer("span", "carte-short-titre", clip.titre));
    if (clip.message) {
      infos.append(creer("span", "file-note", clip.message));
    }
    cree.append(apercu(clip), infos);
    return cree;
  }

  function carteJour(sortie) {
    const heure = sortie.date ? formatHeure.format(new Date(sortie.date)) : "à corriger";
    if (sortie.etat === "attente") {
      const cree = carte(sortie, `sortie deplacable${sortie.raison ? " a-corriger" : ""}`);
      cree.append(creer("strong", "", heure), creer("span", "", sortie.titre));
      return cree;
    }
    const genre = sortie.etat ? ETATS[sortie.etat][1] : "autre vidéo de ta chaîne";
    const cree = creer(sortie.studio_url ? "a" : "div", `sortie ${sortie.etat ? "partie" : "ailleurs"}`);
    cree.title = `${sortie.titre} (${genre})`;
    if (sortie.studio_url) {
      cree.href = sortie.studio_url;
      cree.target = "_blank";
      cree.rel = "noopener noreferrer";
      cree.draggable = false;
    }
    cree.append(
      creer("strong", "", `${sortie.etat === "programme" || sortie.etat === "publie" ? "✓ " : ""}${heure}`),
      creer("span", "", sortie.titre),
      creer("span", "visuellement-cache", `, ${genre}${sortie.studio_url ? " (nouvel onglet)" : ""}`)
    );
    return cree;
  }

  function sortiesParJour() {
    const jours = new Map();
    const ranger = (cle, sortie) => jours.set(cle, [...(jours.get(cle) || []), sortie]);
    [
      ...etat.partis,
      ...etat.termines.filter((clip) => clip.etat === "publie"),
      ...etat.jours_pris.filter((sortie) => !sortie.file),
    ].forEach((sortie) => ranger(cleJour(new Date(sortie.date)), sortie));
    etat.attente.filter((clip) => clip.jour).forEach((clip) => ranger(clip.jour, clip));
    jours.forEach((sorties) => sorties.sort((a, b) => new Date(a.date || 8.64e15) - new Date(b.date || 8.64e15)));
    return jours;
  }

  function caseJour(date, sorties) {
    const cle = cleJour(date);
    const aujourdhui = cleJour(new Date());
    const cree = creer("li", "jour");
    cree.classList.toggle("passe", cle < aujourdhui);
    cree.classList.toggle("aujourdhui", cle === aujourdhui);
    cree.classList.toggle("vide", sorties.length === 0);
    cree.classList.toggle("serre", sorties.length > 1);
    const clip = choisi && clipEnAttente(choisi);
    const entete = creer("button", "jour-numero");
    entete.type = "button";
    entete.disabled = !clip || cle < aujourdhui;
    const nom = formatJour.format(date);
    entete.append(
      creer("span", "jour-nom", nom.split(" ")[0]),
      creer("span", "", (date.getDate() === 1 ? formatCaseMois : formatCase).format(date))
    );
    entete.setAttribute("aria-label", clip && !entete.disabled ? `Mettre « ${clip.titre} » le ${nom}` : nom);
    if (cle === aujourdhui) {
      entete.setAttribute("aria-current", "date");
    }
    if (cle >= aujourdhui) {
      cree.dataset.jour = cle;
    }
    cree.append(entete, ...sorties.map(carteJour));
    return cree;
  }

  function dessinerCalendrier() {
    const actif = document.activeElement;
    const garde = calendrier.contains(actif) || reserve.contains(actif)
      ? actif.dataset.clip
        ? `[data-clip="${actif.dataset.clip}"]`
        : actif.closest("[data-jour]") && `[data-jour="${actif.closest("[data-jour]").dataset.jour}"] .jour-numero`
      : null;
    if (choisi && !clipEnAttente(choisi)) {
      choisi = null;
    }
    const debut = premierJour();
    const dates = Array.from(
      { length: SEMAINES * 7 },
      (_, rang) => new Date(debut.getFullYear(), debut.getMonth(), debut.getDate() + rang)
    );
    const jours = sortiesParJour();
    calendrier.replaceChildren(...dates.map((date) => caseJour(date, jours.get(cleJour(date)) || [])));
    calendrier.classList.toggle("a-placer", Boolean(choisi));
    element("calendrier-periode").textContent =
      `${formatCaseMois.format(dates[0])} – ${formatCaseMois.format(dates.at(-1))} ${dates.at(-1).getFullYear()}`;
    element("btn-avant").disabled = decalage === 0;
    element("btn-aujourdhui").hidden = decalage === 0;

    const sansJour = etat.attente.filter((clip) => !clip.jour && !clip.raison);
    element("reserve-cartes").replaceChildren(...sansJour.map(carteReserve));
    element("compte-reserve").textContent = String(sansJour.length);
    element("btn-repartir").hidden = sansJour.length === 0;
    reserve.hidden = etat.attente.length === 0;
    boutonRetirerJour.hidden = !clipEnAttente(choisi)?.jour;
    element("reserve-aide").textContent = choisi
      ? `« ${clipEnAttente(choisi).titre} » est choisi : clique sur un jour. Échap pour annuler.`
      : sansJour.length
      ? "Glisse un short sur un jour, ou clique dessus puis sur le jour. L'heure se choisit toute seule."
      : "Tous les shorts prêts ont un jour. Pour en retirer un, glisse-le ici.";
    if (garde) {
      page.querySelector(garde)?.focus();
    }
  }

  function choisir(ident) {
    choisi = ident;
    dessinerCalendrier();
  }

  async function placer(ident, jour, avant = null) {
    const { titre } = clipEnAttente(ident) || {};
    choisi = null;
    affiche = "";
    if (!(await agir("placer", { id: ident, jour, avant }))) {
      return;
    }
    const clip = clipEnAttente(ident);
    afficherMessage(
      clip?.date
        ? `« ${titre} » : ${dateLisible(clip.date)}.`
        : jour
        ? `« ${titre} » est posé, mais il reste à corriger.`
        : `« ${titre} » n'a plus de jour.`
    );
    page.querySelector(`[data-clip="${ident}"]`)?.focus({ preventScroll: true });
  }

  function changerPeriode(semaines) {
    decalage = Math.max(0, semaines);
    dessinerCalendrier();
  }

  function afficherLecture() {
    const inconnu = etat.connecte && !etat.jours_connus;
    element("file-lecture").hidden = !inconnu;
    element("btn-relire").hidden = lecture;
    element("file-lecture-texte").textContent =
      lecture || !etat.erreur_lecture
        ? "Je regarde les vidéos déjà prévues sur ta chaîne…"
        : `Je ne sais pas quelles vidéos sont déjà prévues sur ta chaîne : ${etat.erreur_lecture} Rien ne partira avant une lecture réussie.`;
  }

  // La liste est redessinée à chaque nouvelle : le clavier garde sa place.
  function placeClavier() {
    const actif = document.activeElement;
    const ligneActive = actif?.closest?.("main .file-ligne");
    if (!ligneActive) {
      return () => {};
    }
    const liste = ligneActive.parentElement;
    const ident = ligneActive.dataset.id;
    const rang = [...liste.children].indexOf(ligneActive);
    const nom = actif.getAttribute("aria-label") || actif.textContent;
    return () => {
      if (actif.isConnected) {
        return;
      }
      const lignes = [...page.querySelectorAll("li.file-ligne")];
      const retrouvee = lignes.find((candidate) => ident && candidate.dataset.id === ident);
      // Un clip retiré laisse sa place au suivant.
      const voisine = retrouvee || liste.children[Math.min(rang, liste.children.length - 1)];
      const controles = voisine ? [...voisine.querySelectorAll("a, input, button:not(:disabled)")] : [];
      const meme = controles.find((controle) => (controle.getAttribute("aria-label") || controle.textContent) === nom);
      (meme || controles.at(-1) || page).focus();
    };
  }

  const prets = () =>
    etat.attente.filter((clip) => clip.date).sort((a, b) => new Date(a.date) - new Date(b.date));

  function afficher(donnees) {
    // Pas de nouveau dessin pendant un glisser, ni si rien n'a changé.
    const contenu = JSON.stringify(donnees);
    if (glisse || contenu === affiche) {
      return;
    }
    if (etat?.a_envoyer > 0 && donnees.a_envoyer === 0) {
      afficherMessage(
        donnees.partis.some((clip) => clip.tiktok?.etat === "prevu")
          ? "Les envois sur YouTube sont finis. Pour TikTok, ouvre l'application à l'heure de sortie."
          : "Les envois sont finis. YouTube s'occupe des sorties."
      );
    }
    affiche = contenu;
    etat = donnees;
    const rendreClavier = placeClavier();
    casesJours.forEach((champ) => {
      champ.checked = etat.rythme.jours.includes(Number(champ.value));
    });
    if (document.activeElement !== champHeure) {
      champHeure.value = etat.rythme.heure;
    }
    champChaine.checked = etat.tout_compter;
    dessinerCalendrier();
    afficherLecture();
    // Dans l'ordre du calendrier, puis ceux qui n'ont pas de date.
    remplir("attente", [...prets(), ...etat.attente.filter((clip) => !clip.date)]);
    remplir("partis", etat.partis);
    remplir("termines", etat.termines);
    rendreClavier();
    const total = etat.attente.length + etat.partis.length;
    element("file-vide").hidden = total > 0;
    const aFaire = etat.partis.filter((clip) => clip.tiktok_url && !clip.tiktok_publiee && !clip.tiktok).length;
    element("tiktok-a-faire").hidden = aFaire === 0;
    element("tiktok-a-faire").textContent = `TikTok : ${compter(aFaire, "vidéo")} à exporter. Clique sur « Exporter sur TikTok », puis sur « C'est fait ».`;
    element("file-resume").textContent = etat.derniere
      ? `${compter(total, "short")}, le dernier ${dateLisible(etat.derniere)}`
      : total
      ? `${compter(total, "short")} dans la file, sans jour pour l'instant.`
      : "Prépare tes prochains shorts, YouTube les publie tout seul.";
    boutonProgrammer.disabled = !etat.connecte || prets().length === 0;
    element("btn-arreter").hidden = !etat.partis.some((clip) => clip.etat === "confirme");
    element("file-connexion").hidden = etat.connecte || total === 0;
    element("file-pause").hidden = !etat.pause;
    element("file-pause-texte").textContent = etat.pause ? etat.pause.message : "";
    element("file-tiktok").hidden = !etat.tiktok_message;
    element("file-tiktok").textContent = etat.tiktok_message || "";
    element("btn-reprendre").hidden = !etat.connecte;
    element("file-avertissement").hidden = !etat.avertissement;
    element("file-avertissement").textContent = etat.avertissement || "";
  }

  /* Glisser-déposer, et le même geste en deux clics */

  function finirGlisser() {
    glisse = null;
    page.querySelectorAll(".glissee, .survolee, .avant").forEach((cree) => {
      cree.classList.remove("glissee", "survolee", "avant");
    });
  }

  // Case du calendrier ou réserve sous le pointeur, et le short devant lequel se ranger.
  function cibleDe(evenement) {
    const zone = evenement.target.closest?.("[data-jour], #reserve");
    if (!zone) {
      return null;
    }
    const voisin = zone === reserve ? null : evenement.target.closest(".deplacable");
    if (!voisin || voisin.dataset.clip === glisse) {
      return { zone, avant: null };
    }
    const { top, height } = voisin.getBoundingClientRect();
    if (evenement.clientY < top + height / 2) {
      return { zone, avant: voisin };
    }
    const suivants = [...zone.querySelectorAll(".deplacable")].filter((cree) => cree.dataset.clip !== glisse);
    return { zone, avant: suivants[suivants.indexOf(voisin) + 1] || null };
  }

  page.addEventListener("dragstart", (evenement) => {
    const carteGlissee = evenement.target.closest?.("[data-clip]");
    if (!carteGlissee) {
      return;
    }
    glisse = carteGlissee.dataset.clip;
    evenement.dataTransfer.effectAllowed = "move";
    evenement.dataTransfer.setData("text/plain", carteGlissee.title);
    // Après la capture de l'image glissée par le navigateur.
    window.setTimeout(() => {
      if (glisse) {
        carteGlissee.classList.add("glissee");
      }
    }, 0);
  });
  ["dragenter", "dragover"].forEach((nom) => {
    page.addEventListener(nom, (evenement) => {
      if (!glisse) {
        return;
      }
      const cible = cibleDe(evenement);
      page.querySelectorAll(".survolee, .avant").forEach((cree) => cree.classList.remove("survolee", "avant"));
      if (cible) {
        evenement.preventDefault();
        evenement.dataTransfer.dropEffect = "move";
        cible.zone.classList.add("survolee");
        cible.avant?.classList.add("avant");
      }
    });
  });
  page.addEventListener("drop", (evenement) => {
    const cible = glisse && cibleDe(evenement);
    if (!cible) {
      return;
    }
    evenement.preventDefault();
    const ident = glisse;
    const jour = cible.zone.dataset.jour || null;
    const avant = cible.avant?.dataset.clip || null;
    finirGlisser();
    if (jour || clipEnAttente(ident)?.jour) {
      placer(ident, jour, avant);
    }
  });
  page.addEventListener("dragend", finirGlisser);

  calendrier.addEventListener("click", (evenement) => {
    const zone = evenement.target.closest("[data-jour]");
    if (choisi && zone && !evenement.target.closest(".sortie")) {
      placer(choisi, zone.dataset.jour);
    }
  });
  document.addEventListener("keydown", (evenement) => {
    if (evenement.key === "Escape" && choisi && !dialogue.open) {
      choisir(null);
    }
  });
  boutonRetirerJour.addEventListener("click", () => placer(choisi, null));
  element("btn-repartir").addEventListener("click", async () => {
    choisi = null;
    if (await agir("repartir")) {
      afficherMessage("C'est réparti, un short par jour. Tu peux encore les déplacer.");
    }
  });
  element("btn-avant").addEventListener("click", () => changerPeriode(decalage - SEMAINES));
  element("btn-apres").addEventListener("click", () => changerPeriode(decalage + SEMAINES));
  element("btn-aujourdhui").addEventListener("click", () => changerPeriode(0));

  function retirer(clip) {
    const texte = {
      incertain:
        "Cette vidéo est peut-être déjà sur ta chaîne. Si tu retires le clip, l'application ne la cherchera plus. Continuer ?",
      confirme: "Retirer ce clip ? Il ne sera pas envoyé.",
      publie: clip.tiktok?.etat === "prevu" && "Retirer ce clip ? Il ne partira pas sur TikTok.",
    }[clip.etat];
    if (!texte || window.confirm(texte)) {
      agir("retirer", { id: clip.id });
    }
  }

  /* Rythme */

  function reglerRythme() {
    const jours = casesJours.filter((champ) => champ.checked).map((champ) => Number(champ.value));
    affiche = "";
    return agir("rythme", {
      jours, heure: champHeure.value, tout_compter: champChaine.checked,
    });
  }
  champChaine.addEventListener("change", async () => {
    if ((await reglerRythme()) && !etat.jours_connus) {
      relire();
    }
  });
  casesJours.forEach((champ) => champ.addEventListener("change", reglerRythme));
  champHeure.addEventListener("change", () => {
    if (champHeure.value) {
      reglerRythme();
    }
  });

  /* Récapitulatif */

  boutonProgrammer.addEventListener("click", async () => {
    // Relu juste avant : les dates affichées sont celles qui seront confirmées.
    boutonProgrammer.disabled = true;
    afficherMessage("Je regarde les vidéos déjà prévues sur ta chaîne…");
    const lue = await relire();
    boutonProgrammer.disabled = !etat.connecte || prets().length === 0;
    if (!lue) {
      return;
    }
    afficherMessage("");
    const clips = prets();
    if (clips.length === 0) {
      return;
    }
    const exclus = etat.attente.length - clips.length;
    dialogue.dataset.jeton = etat.jeton;
    element("titre-dialogue").textContent = `Programmer ${compter(clips.length, "short")} ?`;
    element("recapitulatif").replaceChildren(
      ...clips.map((clip) => {
        const cree = document.createElement("li");
        const aussi = clip.tiktok?.etat === "prevu" ? " + brouillon TikTok" : "";
        cree.append(
          creer("strong", "", clip.titre),
          creer("span", "", dateLisible(clip.date) + aussi)
        );
        return cree;
      })
    );
    element("recapitulatif-exclus").hidden = exclus === 0;
    element("recapitulatif-exclus").textContent =
      exclus > 1
        ? `${exclus} clips sans jour ou à corriger restent dans la file sans partir.`
        : "1 clip sans jour ou à corriger reste dans la file sans partir.";
    element("recapitulatif-tiktok").hidden = !clips.some((clip) => clip.tiktok?.etat === "prevu");
    element("recapitulatif-chaine").textContent = etat.chaine ? ` sur « ${etat.chaine} »` : "";
    boutonConfirmer.textContent =
      clips.length > 1 ? `Programmer les ${clips.length} shorts` : "Programmer ce short";
    dialogue.showModal();
  });
  element("btn-annuler").addEventListener("click", () => dialogue.close());
  boutonConfirmer.addEventListener("click", async () => {
    dialogue.close();
    if (await agir("programmer", { jeton: dialogue.dataset.jeton })) {
      afficherMessage("C'est confirmé. Laisse l'application ouverte jusqu'à la fin des envois.");
    }
    programmerLecture();
  });
  element("btn-arreter").addEventListener("click", () => agir("arreter"));
  element("btn-reprendre").addEventListener("click", () => agir("reprendre"));
  element("btn-relire").addEventListener("click", () => relire());

  /* Mise à jour */

  function programmerLecture() {
    window.clearTimeout(minuteur);
    const actif = etat && etat.a_envoyer > 0 && !etat.pause;
    minuteur = window.setTimeout(async () => {
      if (!occupe) {
        await demander().then(afficher).catch((erreur) => afficherMessage(erreur.message, true));
      }
      programmerLecture();
    }, actif ? DELAI_ENVOI : DELAI_REPOS);
  }

  // Lit toute la chaîne ; renvoie vrai si c'est fait. Deux demandes se partagent la lecture.
  function relire() {
    if (!lecture) {
      lecture = demander("relire")
        .then((donnees) => [donnees, true])
        .catch(async (erreur) => {
          afficherMessage(erreur.message, true);
          return [await demander().catch(() => etat), false];
        })
        .then(([donnees, reussi]) => {
          lecture = null;
          afficher(donnees);
          afficherLecture();
          return reussi;
        });
      afficherLecture();
    }
    return lecture;
  }

  async function suivre() {
    if (etat.connecte && !occupe && etat.partis.concat(etat.termines).some((clip) => clip.studio_url)) {
      await demander("suivre")
        .then(afficher)
        .catch((erreur) => afficherMessage(`Suivi YouTube impossible : ${erreur.message}`, true));
    }
    window.setTimeout(suivre, DELAI_SUIVI);
  }

  demander()
    .then(async (donnees) => {
      afficher(donnees);
      if (etat.connecte) {
        await relire();
      }
      suivre();
    })
    .catch((erreur) => {
      element("file-resume").textContent = "";
      afficherMessage(erreur.message, true);
    })
    .finally(programmerLecture);
})();
