(() => {
  "use strict";

  const element = (id) => document.getElementById(id);
  const page = element("file");
  const url = page.dataset.url;
  const message = element("file-message");
  const listeAttente = element("liste-attente");
  const boutonProgrammer = element("btn-programmer");
  const dialogue = element("dialogue-programmer");
  const boutonConfirmer = element("btn-confirmer");
  const casesJours = [...document.querySelectorAll("#rythme-jours input")];
  const champHeure = element("rythme-heure");
  const champChaine = element("rythme-chaine");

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
  let glisse = null;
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

  function boutonIcone(symbole, libelle, action, inactif = false) {
    const bouton = creer("button", `bouton-retirer${symbole === "✕" ? "" : " fleche"}`, symbole);
    bouton.type = "button";
    bouton.title = libelle;
    bouton.setAttribute("aria-label", libelle);
    bouton.disabled = inactif;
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
      const reserve = etat.jours_connus ? "" : " (jour à vérifier)";
      return clip.date ? `Prévu ${Dates.phrase(clip.date)}${reserve}` : clip.raison;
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

  function ligne(clip, index) {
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
        creer("p", "aide", `${clip.vod_nom}, ${clip.clip.replace(/^clip_/, "clip ")}`)
      );
    }
    if (clip.message) {
      infos.append(creer("p", "file-note", clip.message));
    }
    if (clip.meme_jour?.length) {
      infos.append(
        creer(
          "p", "file-note",
          `Le même jour, il y a aussi « ${clip.meme_jour.join(" », « ")} ». Tu peux changer la date dans YouTube Studio.`
        )
      );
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
      actions.append(
        boutonIcone("↑", `Monter « ${clip.titre} »`, () => deplacer(index, index - 1), index === 0),
        boutonIcone(
          "↓", `Descendre « ${clip.titre} »`, () => deplacer(index, index + 1),
          index === etat.attente.length - 1
        )
      );
      cree.draggable = true;
    }
    if (!["envoi", "programme"].includes(clip.etat)) {
      actions.append(boutonIcone("✕", `Retirer « ${clip.titre} » de la file`, () => retirer(clip)));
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

  function jourPris(sortie) {
    const cree = document.createElement("li");
    cree.append(
      creer("span", "", dateLisible(sortie.date)),
      creer("strong", "", sortie.titre)
    );
    return cree;
  }

  function afficherLecture() {
    const inconnu = etat.connecte && !etat.jours_connus;
    element("file-lecture").hidden = !inconnu;
    element("btn-relire").hidden = lecture;
    element("file-lecture-texte").textContent =
      lecture || !etat.erreur_lecture
        ? "Je regarde les jours déjà pris sur ta chaîne…"
        : `Je ne sais pas quels jours sont déjà pris sur ta chaîne : ${etat.erreur_lecture} Rien ne partira avant une lecture réussie.`;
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

  const prets = () => etat.attente.filter((clip) => clip.date);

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
    const ailleurs = etat.jours_pris.filter((sortie) => !sortie.file);
    element("section-pris").hidden = ailleurs.length === 0;
    element("liste-pris").replaceChildren(
      ...ailleurs.map((sortie) => {
        const cree = creer("li", "file-ligne");
        const infos = creer("div", "file-infos");
        infos.append(
          creer("p", "file-nom", sortie.titre),
          creer("p", "file-date", `Sortie ${Dates.phrase(sortie.date)}`)
        );
        cree.append(Dates.tuile(sortie.date), infos, lien("YouTube Studio", sortie.studio_url, sortie.titre));
        return cree;
      })
    );
    afficherLecture();
    remplir("attente", etat.attente);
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

  /* Ordre : boutons et glisser-déposer */

  async function ranger(ids) {
    await agir("ordre", { ids });
  }

  async function deplacer(depuis, vers) {
    const ids = etat.attente.map((clip) => clip.id);
    const [ident] = ids.splice(depuis, 1);
    ids.splice(vers, 0, ident);
    if (await agir("ordre", { ids })) {
      const { titre } = etat.attente.find((clip) => clip.id === ident) || {};
      afficherMessage(`« ${titre} » passe en position ${vers + 1} sur ${ids.length}.`);
    }
    // Le bouton utilisé garde le focus, pour déplacer plusieurs fois de suite.
    const boutons = listeAttente.children[vers]?.querySelectorAll(".fleche");
    const choisi = boutons?.[vers < depuis ? 0 : 1];
    (choisi?.disabled ? boutons[vers < depuis ? 1 : 0] : choisi)?.focus();
  }

  listeAttente.addEventListener("dragstart", (evenement) => {
    const choisie = evenement.target.closest?.(".file-ligne");
    if (!choisie || evenement.target !== choisie) {
      // Un lien ou un bouton ne se glisse pas.
      evenement.preventDefault();
      return;
    }
    glisse = choisie;
    evenement.dataTransfer.effectAllowed = "move";
    evenement.dataTransfer.setData("text/plain", choisie.dataset.id);
    // Après la capture de l'image glissée par le navigateur.
    window.setTimeout(() => glisse?.classList.add("glissee"), 0);
  });
  function placer(evenement) {
    if (!glisse) {
      return;
    }
    evenement.preventDefault();
    const cible = evenement.target.closest?.(".file-ligne");
    if (cible && cible !== glisse) {
      const { top, height } = cible.getBoundingClientRect();
      const apres = evenement.clientY > top + height / 2;
      const repere = apres ? cible.nextSibling : cible;
      if (repere !== glisse && repere !== glisse.nextSibling) {
        listeAttente.insertBefore(glisse, repere);
      }
    }
  }
  // Un geste rapide peut finir sans « dragover » sur la dernière ligne.
  ["dragenter", "dragover", "drop"].forEach((nom) => {
    listeAttente.addEventListener(nom, placer);
  });
  listeAttente.addEventListener("dragend", async (evenement) => {
    const ligneGlissee = glisse;
    glisse = null;
    ligneGlissee?.classList.remove("glissee");
    const ids = [...listeAttente.children].map((enfant) => enfant.dataset.id);
    affiche = "";
    if (
      evenement.dataTransfer.dropEffect === "none" ||
      ids.join() === etat.attente.map((clip) => clip.id).join()
    ) {
      // Échap ou lâché ailleurs : l'ordre d'avant revient.
      afficher(etat);
      return;
    }
    await ranger(ids);
  });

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
    afficherMessage("Je regarde les jours déjà pris sur ta chaîne…");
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
    const derniere = clips[clips.length - 1].date;
    const sautes = etat.jours_pris.filter(
      (sortie) =>
        new Date(sortie.date) < new Date(derniere) &&
        etat.rythme.jours.includes((new Date(sortie.date).getDay() + 6) % 7)
    );
    element("recapitulatif-pris").hidden = sautes.length === 0;
    element("recapitulatif-jours").replaceChildren(...sautes.map(jourPris));
    element("recapitulatif-exclus").hidden = exclus === 0;
    element("recapitulatif-exclus").textContent =
      exclus > 1
        ? `${exclus} clips à corriger restent dans la file sans partir.`
        : "1 clip à corriger reste dans la file sans partir.";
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
