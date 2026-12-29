(() => {
  "use strict";

  const element = (id) => document.getElementById(id);
  const page = element("best-of");
  const message = element("best-of-message");
  const choixVod = element("choix-vod");
  const video = element("video-vod");
  const liste = element("liste-passages");
  const boutonPreparer = element("btn-preparer");
  const boutonRetrouver = element("btn-retrouver");
  const boutonAnnuler = element("btn-annuler");
  const DUREE_MAX = Number(page.dataset.dureeMax);
  const DUREE_MIN = Number(page.dataset.dureeMin);
  const APERCU_FIN = 3; // secondes relues quand la fin d'un passage change

  let vods = [];
  let vod = null; // { id, nom, url }
  let etat = null;
  let passages = [];
  let courant = null; // id du passage choisi
  let historique = [];
  let refaire = false;
  let minuteur = null;
  let glisse = null;
  let enregistrement = Promise.resolve();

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

  function temps(secondes) {
    const total = Math.round(secondes);
    const minutes = Math.floor(total / 60) % 60;
    const reste = String(total % 60).padStart(2, "0");
    const heures = Math.floor(total / 3600);
    return heures ? `${heures}:${String(minutes).padStart(2, "0")}:${reste}` : `${minutes}:${reste}`;
  }

  function duree(secondes) {
    const total = Math.round(secondes);
    const reste = total % 60;
    return total < 60 ? `${total} s` : `${Math.floor(total / 60)} min${reste ? ` ${reste} s` : ""}`;
  }

  async function demander(url, methode = "GET", corps) {
    let reponse;
    try {
      reponse = await fetch(url, {
        method: methode,
        headers: corps ? { "Content-Type": "application/json" } : {},
        body: corps ? JSON.stringify(corps) : undefined,
      });
    } catch {
      throw new Error("L'application ne répond pas.");
    }
    const donnees = await reponse.json().catch(() => ({}));
    if (!reponse.ok) {
      const erreur = new Error(donnees.erreur || `Erreur HTTP ${reponse.status}`);
      erreur.vodIntrouvable = donnees.vod_introuvable === true;
      throw erreur;
    }
    return donnees;
  }

  const copie = () => passages.map((passage) => ({ ...passage }));
  const rangCourant = () => passages.findIndex((passage) => passage.id === courant);
  const total = () => passages.reduce((somme, p) => somme + p.fin - p.debut, 0);

  /* Affichage */

  // À côté de « Préparer le best of », ou en haut quand ce panneau est caché.
  function placerChoixVod(dansPanneau) {
    const bloc = element("bloc-choix-vod");
    const place = element(dansPanneau ? "preparer-actions" : "best-of-entete");
    if (bloc.parentElement === place) {
      return;
    }
    const actif = document.activeElement === choixVod;
    if (dansPanneau) {
      place.prepend(bloc);
    } else {
      place.append(bloc);
    }
    if (actif) {
      choixVod.focus();
    }
  }

  function afficherPreparation() {
    const { en_cours: enCours, pourcentage, erreur } = etat.preparation;
    const visible = enCours || refaire || !etat.passages || !etat.vod_presente;
    element("preparer").hidden = !visible;
    element("atelier").hidden = visible;
    placerChoixVod(visible);
    if (!visible) {
      return;
    }
    video.pause();
    element("titre-preparer").textContent = `Préparer le best of de « ${vod.nom} »`;
    const gardes =
      etat.gardes === 0
        ? "Tu n'as gardé aucun clip de cette VOD : je prendrai seulement les moments les plus forts."
        : `${etat.gardes > 1 ? `Tes ${etat.gardes} clips gardés y seront` : "Ton clip gardé y sera"} d'office. Je complète avec les autres moments forts, sans jamais reprendre un clip jeté.`;
    element("preparer-aide").textContent = !etat.vod_presente
      ? "Je ne trouve pas le fichier de cette VOD. Montre-moi où il est."
      : etat.passages
        ? `Le choix repart de zéro : tes corrections sur ce best of seront perdues. ${gardes}`
        : gardes;
    boutonPreparer.hidden = !etat.vod_presente;
    boutonPreparer.disabled = enCours;
    boutonRetrouver.hidden = etat.vod_presente;
    boutonRetrouver.disabled = enCours;
    element("minutes").disabled = enCours;
    element("btn-garder-actuel").hidden = !refaire || enCours;
    element("preparation").hidden = !enCours;
    element("preparation").setAttribute("aria-valuenow", String(pourcentage || 0));
    element("preparation-remplie").style.width = `${pourcentage || 0}%`;
    if (enCours) {
      afficherMessage(`J'écoute la VOD pour trouver les moments forts : ${pourcentage} %`);
    } else if (erreur) {
      afficherMessage(erreur, true);
    }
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

  function ligne(passage, rang) {
    const cree = creer("li", "file-ligne");
    const nom = `passage ${rang + 1}`;
    cree.dataset.id = passage.id;
    cree.draggable = true;
    cree.classList.toggle("courant", passage.id === courant);
    const lire = creer("button", "passage-lire");
    lire.type = "button";
    lire.title = "Lire ce passage";
    if (passage.id === courant) {
      lire.setAttribute("aria-current", "true");
    }
    lire.append(
      creer("strong", "", `${temps(passage.debut)}, ${duree(passage.fin - passage.debut)}`),
      creer("span", "", passage.titre || passage.phrase || (passage.garde ? "Clip gardé" : "Moment fort"))
    );
    lire.addEventListener("click", () => choisir(passage.id, true));
    const actions = creer("div", "file-actions");
    actions.append(
      boutonIcone("↑", `Monter le ${nom}`, () => deplacer(rang, rang - 1), rang === 0),
      boutonIcone("↓", `Descendre le ${nom}`, () => deplacer(rang, rang + 1), rang === passages.length - 1),
      boutonIcone("✕", `Retirer le ${nom}`, () => retirer(passage.id), passages.length === 1)
    );
    cree.append(creer("span", "file-rang", String(rang + 1)), lire);
    if (passage.garde) {
      cree.append(creer("span", "badge garder", "✓ gardé"));
    }
    cree.append(actions);
    return cree;
  }

  function afficherListe() {
    liste.replaceChildren(...passages.map(ligne));
    afficherFrise();
    const somme = total() + etat.duree_intro + etat.duree_outro;
    const trop = somme > DUREE_MAX;
    element("total").textContent = `${duree(somme)}, ${passages.length} passage${passages.length > 1 ? "s" : ""}`;
    element("total").classList.toggle("erreur", trop);
    element("total-aide").textContent = trop
      ? `Trop long : retire ou raccourcis des passages pour descendre à ${duree(DUREE_MAX)}.`
      : somme < etat.minutes * 60 - 60
        ? `Plus court que les ${etat.minutes} minutes voulues.`
        : "Clique sur un passage pour le lire. Glisse-le pour le déplacer.";
    boutonAnnuler.disabled = historique.length === 0;
    element("btn-ordre").hidden = passages.every(
      (passage, rang) => rang === 0 || passages[rang - 1].debut <= passage.debut
    );
    afficherBornes();
  }

  function afficherBornes() {
    const rang = rangCourant();
    const passage = passages[rang];
    if (!passage) {
      return;
    }
    element("titre-bornes").textContent = `Passage ${rang + 1}, ${duree(passage.fin - passage.debut)}`;
    const titre = element("titre-passage");
    if (document.activeElement !== titre || titre.dataset.id !== passage.id) {
      titre.value = passage.titre || "";
      titre.dataset.id = passage.id;
    }
    element("borne-debut").textContent = temps(passage.debut);
    element("borne-fin").textContent = temps(passage.fin);
    element("btn-precedent").disabled = rang === 0;
    element("btn-suivant").disabled = rang === passages.length - 1;
    afficherTemps();
  }

  function afficherTemps() {
    const passage = passages[rangCourant()];
    if (passage) {
      const lu = Math.min(Math.max(video.currentTime - passage.debut, 0), passage.fin - passage.debut);
      element("temps-passage").textContent = `${temps(lu)} / ${temps(passage.fin - passage.debut)}`;
    }
  }

  function recevoir(donnees) {
    etat = donnees;
    if (etat.passages) {
      passages = etat.passages;
      if (rangCourant() < 0) {
        courant = passages[0].id;
      }
      element("best-of-resume").textContent = "Retire, déplace ou rallonge les passages. Tout s'enregistre tout seul.";
      if (video.getAttribute("src") !== etat.video_url && etat.vod_presente) {
        video.src = etat.video_url;
        video.currentTime = passages[rangCourant()].debut;
      }
      remplirMontage();
      afficherListe();
      afficherMontage();
    } else {
      element("best-of-resume").textContent = "Une longue vidéo avec les meilleurs moments d'une VOD.";
    }
    afficherPreparation();
  }

  /* Lecture : les passages s'enchaînent comme dans la future vidéo. */

  function choisir(id, lire, depuis) {
    courant = id;
    const passage = passages[rangCourant()];
    [...liste.children].forEach((enfant) => {
      const actif = enfant.dataset.id === id;
      enfant.classList.toggle("courant", actif);
      enfant.querySelector(".passage-lire").toggleAttribute("aria-current", actif);
    });
    [...element("frise-best-of").querySelectorAll("button")].forEach((bloc) => {
      bloc.classList.toggle("courant", bloc.dataset.id === id);
    });
    montrerCreee(false);
    video.currentTime = depuis ?? passage.debut;
    afficherBornes();
    if (lire) {
      video.play().catch(() => {});
    }
  }

  function surveiller() {
    const rang = rangCourant();
    const passage = passages[rang];
    if (!passage || video.paused || video.seeking) {
      return;
    }
    if (video.currentTime >= passage.fin) {
      if (rang < passages.length - 1) {
        choisir(passages[rang + 1].id, true);
        liste.children[rang + 1].scrollIntoView({ block: "nearest" });
      } else {
        video.pause();
      }
    }
  }

  // « timeupdate » est trop lent pour couper juste.
  function boucle() {
    surveiller();
    afficherTemps();
    if (!video.paused) {
      window.requestAnimationFrame(boucle);
    }
  }

  video.addEventListener("play", () => {
    element("btn-lecture").textContent = "Pause";
    boucle();
  });
  video.addEventListener("pause", () => {
    element("btn-lecture").textContent = "Lire";
  });
  video.addEventListener("seeked", afficherTemps);
  video.addEventListener("error", () => {
    if (video.getAttribute("src")) {
      afficherMessage("L'aperçu ne peut pas lire cette VOD. Le format mp4 marche le mieux.", true);
    }
  });

  function basculerLecture() {
    const passage = passages[rangCourant()];
    if (!video.paused) {
      video.pause();
      return;
    }
    if (video.currentTime < passage.debut || video.currentTime >= passage.fin - 0.05) {
      video.currentTime = passage.debut;
    }
    video.play().catch(() => {});
  }
  element("btn-lecture").addEventListener("click", basculerLecture);
  video.addEventListener("click", basculerLecture);
  element("btn-precedent").addEventListener("click", () => choisir(passages[rangCourant() - 1].id, !video.paused));
  element("btn-suivant").addEventListener("click", () => choisir(passages[rangCourant() + 1].id, !video.paused));
  document.addEventListener("keydown", (evenement) => {
    if (
      evenement.code === "Space" &&
      !element("atelier").hidden &&
      !evenement.target.closest?.("button, input, select, textarea, a, video")
    ) {
      evenement.preventDefault();
      basculerLecture();
    }
  });

  /* Corrections */

  // Les envois se suivent : le dernier état affiché est toujours le dernier enregistré.
  function enregistrer() {
    const { url, id } = vod;
    const corps = { passages: passages.map((p) => ({ id: p.id, debut: p.debut, fin: p.fin, titre: p.titre || "" })) };
    enregistrement = enregistrement.then(() =>
      demander(url, "PUT", corps)
        .then((donnees) => {
          if (vod.id === id) {
            afficherMessage("");
            completer(donnees);
          }
        })
        .catch(async (erreur) => {
          if (vod.id === id) {
            historique = [];
            await demander(url).then(recevoir).catch(() => {});
            afficherMessage(`Correction non enregistrée : ${erreur.message}`, true);
          }
        })
    );
    return enregistrement;
  }

  function changer(nouveaux) {
    historique.push(copie());
    passages = nouveaux;
    if (rangCourant() < 0) {
      courant = passages[0].id;
    }
    afficherListe();
    enregistrer();
  }

  function deplacer(depuis, vers) {
    const nouveaux = copie();
    const [passage] = nouveaux.splice(depuis, 1);
    nouveaux.splice(vers, 0, passage);
    changer(nouveaux);
    // Le bouton utilisé garde le focus, pour déplacer plusieurs fois de suite.
    const fleches = liste.children[vers].querySelectorAll(".fleche");
    const choisie = fleches[vers < depuis ? 0 : 1];
    (choisie.disabled ? fleches[vers < depuis ? 1 : 0] : choisie).focus();
  }

  function retirer(id) {
    const rang = passages.findIndex((passage) => passage.id === id);
    const nouveaux = copie().filter((passage) => passage.id !== id);
    const suivant = nouveaux[Math.min(rang, nouveaux.length - 1)];
    const etaitCourant = id === courant;
    changer(nouveaux);
    if (etaitCourant) {
      choisir(suivant.id, !video.paused);
    }
    liste.children[Math.min(rang, nouveaux.length - 1)].querySelector(".passage-lire").focus();
  }

  boutonAnnuler.addEventListener("click", () => {
    passages = historique.pop();
    if (rangCourant() < 0) {
      courant = passages[0].id;
    }
    afficherListe();
    enregistrer();
  });

  element("btn-ordre").addEventListener("click", () => {
    changer(copie().sort((a, b) => a.debut - b.debut));
  });

  // Un passage ne peut ni sortir de la VOD, ni montrer le même moment qu'un autre.
  function changerBorne(borne, valeur) {
    const nouveaux = copie();
    const passage = nouveaux[rangCourant()];
    const autres = nouveaux.filter((autre) => autre !== passage);
    let voulue;
    if (borne === "debut") {
      const mini = Math.max(0, ...autres.filter((a) => a.fin <= passage.debut + 0.01).map((a) => a.fin));
      voulue = Math.min(Math.max(valeur, mini), passage.fin - DUREE_MIN);
    } else {
      const maxi = Math.min(
        etat.duree_vod,
        ...autres.filter((a) => a.debut >= passage.fin - 0.01).map((a) => a.debut)
      );
      voulue = Math.max(Math.min(valeur, maxi), passage.debut + DUREE_MIN);
    }
    voulue = Math.round(voulue * 1000) / 1000;
    if (voulue === passage[borne]) {
      afficherMessage(
        "Impossible d'aller plus loin : le passage serait trop court, ou toucherait un autre passage ou le bord de la VOD."
      );
      return;
    }
    passage[borne] = voulue;
    changer(nouveaux);
    choisir(
      passage.id,
      !video.paused,
      borne === "debut" ? passage.debut : Math.max(passage.debut, passage.fin - APERCU_FIN)
    );
  }

  document.querySelectorAll("[data-borne]").forEach((bouton) => {
    bouton.addEventListener("click", () => {
      const { borne, pas } = bouton.dataset;
      changerBorne(borne, pas ? passages[rangCourant()][borne] + Number(pas) : video.currentTime);
    });
  });

  element("btn-ajouter").addEventListener("click", async (evenement) => {
    const bouton = evenement.currentTarget;
    const { id, url } = vod;
    bouton.disabled = true;
    try {
      await enregistrement;
      const avant = copie();
      const donnees = await demander(`${url}/ajouter`, "POST");
      if (vod.id === id) {
        historique.push(avant);
        recevoir(donnees);
        choisir(donnees.ajoute, true);
        liste.children[rangCourant()].scrollIntoView({ block: "nearest" });
        afficherMessage("Moment ajouté à sa place dans la VOD.");
      }
    } catch (erreur) {
      afficherMessage(erreur.message, true);
    }
    bouton.disabled = false;
  });

  element("titre-passage").addEventListener("change", (evenement) => {
    const { value, dataset } = evenement.currentTarget;
    const nouveaux = copie();
    const passage = nouveaux.find((autre) => autre.id === dataset.id);
    if (passage && (passage.titre || "") !== value.trim()) {
      passage.titre = value.replace(/[<>]/g, "").trim();
      historique.push(copie());
      passages = nouveaux;
      boutonAnnuler.disabled = false;
      // La liste n'est pas refaite : le clic qui quitte le champ serait perdu.
      const nom = passage.titre || passage.phrase || (passage.garde ? "Clip gardé" : "Moment fort");
      liste.querySelector(`[data-id="${passage.id}"] .passage-lire span`).textContent = nom;
      enregistrer();
    }
  });

  /* Frise et onglets */

  function afficherFrise() {
    const bloc = (balise, secondes, texte, titre) => {
      const cree = creer(balise, "", texte);
      cree.style.flexGrow = String(secondes);
      cree.title = titre;
      return cree;
    };
    const blocs = passages.map((passage, rang) => {
      const secondes = passage.fin - passage.debut;
      const cree = bloc("button", secondes, String(rang + 1), `Passage ${rang + 1}, ${duree(secondes)}`);
      cree.type = "button";
      cree.dataset.id = passage.id;
      cree.classList.toggle("garde", passage.garde);
      cree.classList.toggle("courant", passage.id === courant);
      cree.addEventListener("click", () => {
        choisir(passage.id, true);
        liste.children[passages.findIndex((autre) => autre.id === passage.id)]?.scrollIntoView({ block: "nearest" });
      });
      return cree;
    });
    if (etat.duree_intro) {
      blocs.unshift(bloc("span", etat.duree_intro, "", `Intro, ${duree(etat.duree_intro)}`));
    }
    if (etat.duree_outro) {
      blocs.push(bloc("span", etat.duree_outro, "", `Outro, ${duree(etat.duree_outro)}`));
    }
    element("frise-best-of").replaceChildren(...blocs);
  }

  const onglets = [...document.querySelectorAll(".onglets [role=tab]")];

  function ouvrirOnglet(choisi) {
    onglets.forEach((onglet) => {
      onglet.setAttribute("aria-selected", String(onglet === choisi));
      onglet.tabIndex = onglet === choisi ? 0 : -1;
      element(onglet.getAttribute("aria-controls")).hidden = onglet !== choisi;
    });
  }

  onglets.forEach((onglet, rang) => {
    onglet.addEventListener("click", () => ouvrirOnglet(onglet));
    onglet.addEventListener("keydown", (evenement) => {
      const pas = { ArrowLeft: -1, ArrowRight: 1 }[evenement.key];
      if (pas) {
        const voisin = onglets[(rang + pas + onglets.length) % onglets.length];
        ouvrirOnglet(voisin);
        voisin.focus();
      }
    });
  });

  /* Intro, outro, création de la vidéo et YouTube */

  const videoCreee = element("video-creee");
  const boutonCreer = element("btn-creer");
  const boutonEnvoyer = element("btn-youtube-envoyer");
  const ECRANS = ["intro", "outro"];
  const apercus = { intro: "", outro: "" }; // réglages de l'image affichée
  let suiviMontage = null;

  function montrerCreee(creee) {
    video.hidden = creee;
    videoCreee.hidden = !creee;
    element("btn-voir-montage").setAttribute("aria-pressed", String(!creee));
    element("btn-voir-video").setAttribute("aria-pressed", String(creee));
    (creee ? video : videoCreee).pause();
  }
  element("btn-voir-montage").addEventListener("click", () => montrerCreee(false));
  element("btn-voir-video").addEventListener("click", () => montrerCreee(true));

  // Le reste de l'état ; les passages affichés peuvent être plus récents.
  function completer(donnees) {
    const { passages: _passages, ...reste } = donnees;
    const durees = `${etat.duree_intro} ${etat.duree_outro}`;
    Object.assign(etat, reste);
    if (durees !== `${etat.duree_intro} ${etat.duree_outro}`) {
      afficherListe();
    }
    afficherMontage();
  }

  function remplirMontage() {
    ECRANS.forEach((nom) => {
      const { type, texte, duree: secondes } = etat.montage[nom];
      element(`${nom}-type`).value = type;
      element(`${nom}-texte`).value = texte;
      element(`${nom}-duree`).value = secondes;
      element(`${nom}-message`).textContent = "";
    });
    const { titre, description, chapitres } = etat.montage.youtube;
    element("youtube-titre").value = titre;
    element("youtube-description").value = description;
    element("youtube-chapitres").checked = chapitres;
  }

  function afficherApercu(nom) {
    const { type, texte, duree: secondes, chemin } = etat.montage[nom];
    const image = element(`${nom}-apercu`);
    const borne = nom === "intro" ? passages[0].debut : passages[passages.length - 1].fin;
    const cle =
      type === "aucun" ? "" : [vod.id, type, type === "ecran" ? [texte, borne, etat.logo] : chemin].join();
    if (cle === apercus[nom]) {
      return;
    }
    apercus[nom] = cle;
    image.hidden = true;
    if (cle && (type === "video" || texte || etat.logo)) {
      image.src = `${vod.url}/ecran/${nom}?v=${encodeURIComponent(`${cle},${secondes}`)}`;
    }
  }

  function barre(nom, enCours, pourcentage) {
    element(`${nom}-barre`).hidden = !enCours;
    element(`${nom}-barre`).setAttribute("aria-valuenow", String(pourcentage || 0));
    element(`${nom}-remplie`).style.width = `${pourcentage || 0}%`;
  }

  function ecrire(id, texte, erreur) {
    if (element(id).textContent !== texte) {
      element(id).textContent = texte;
    }
    element(id).classList.toggle("erreur", erreur);
  }

  function texteEnvoi() {
    const { en_cours: enCours, progression, erreur, a_verifier: aVerifier, video: envoyee } = etat.youtube;
    if (enCours) {
      return progression < 100
        ? `Envoi en cours : ${progression} %. Tu peux changer de page, mais laisse l'application ouverte.`
        : "Vidéo reçue, YouTube termine…";
    }
    if (erreur) {
      return erreur;
    }
    if (aVerifier) {
      return "Un envoi a été interrompu. Regarde dans YouTube Studio si la vidéo est arrivée avant de la renvoyer.";
    }
    if (envoyee) {
      const date = new Date(envoyee.date).toLocaleString("fr-FR", { dateStyle: "long", timeStyle: "short" });
      return `Envoyée en privé le ${date}.${envoyee.actuelle ? "" : " Tu as refait la vidéo depuis : YouTube garde l'ancienne."}`;
    }
    return etat.video?.actuelle ? "" : "Crée d'abord la vidéo avec le bouton en haut.";
  }

  function afficherMontage() {
    const { creation, video: creee, youtube, montage } = etat;
    ECRANS.forEach((nom) => {
      const { type, chemin, duree_video: secondes } = montage[nom];
      element(`${nom}-options-ecran`).hidden = type !== "ecran";
      element(`${nom}-options-video`).hidden = type !== "video";
      element(`${nom}-logo`).hidden = etat.logo;
      element(`${nom}-fichier`).textContent = chemin
        ? `${chemin.split(/[\\/]/).pop()}, ${duree(secondes)}`
        : "60 secondes au plus.";
      afficherApercu(nom);
    });
    boutonCreer.hidden = creation.en_cours;
    boutonCreer.disabled = false;
    boutonCreer.textContent = creee ? "Refaire la vidéo" : "Créer la vidéo";
    boutonCreer.classList.toggle("action", !creee?.actuelle);
    boutonCreer.classList.toggle("secondaire", Boolean(creee?.actuelle));
    element("btn-creer-annuler").hidden = !creation.en_cours;
    barre("creation", creation.en_cours, creation.pourcentage);
    ecrire(
      "creation-etat",
      creation.en_cours
        ? `Création de la vidéo : ${creation.pourcentage} %`
        : creation.erreur ||
            (!creee ? "" : creee.actuelle ? "Vidéo prête." : "Tu as changé le montage : refais la vidéo."),
      Boolean(!creation.en_cours && creation.erreur)
    );
    const lien = element("lien-telecharger");
    lien.hidden = !creee || creation.en_cours;
    element("btn-voir-video").disabled = !creee;
    if (creee) {
      lien.href = `${creee.url}&telecharger=1`;
      if (videoCreee.getAttribute("src") !== creee.url) {
        videoCreee.src = creee.url;
      }
    } else {
      videoCreee.removeAttribute("src");
      montrerCreee(false);
    }

    element("chapitres").hidden = !montage.youtube.chapitres || !etat.chapitres;
    element("chapitres").textContent = etat.chapitres;
    element("chapitres-aide").hidden = !montage.youtube.chapitres || Boolean(etat.chapitres);
    element("chapitres-aide").textContent =
      "Pas encore de chapitres : donne un nom à au moins 3 passages, sous la vidéo. YouTube veut des chapitres de 10 secondes au moins.";
    element("youtube-connexion").hidden = etat.youtube_connecte;
    boutonEnvoyer.hidden = youtube.en_cours;
    boutonEnvoyer.disabled = !etat.youtube_connecte || !creee?.actuelle || creation.en_cours;
    boutonEnvoyer.textContent = youtube.video ? "Renvoyer en privé" : "Envoyer en privé";
    element("btn-youtube-annuler").hidden = !youtube.en_cours;
    element("youtube-studio").hidden = !youtube.video;
    if (youtube.video) {
      element("youtube-studio").href = youtube.video.url;
    }
    barre("youtube", youtube.en_cours, youtube.progression);
    ecrire("youtube-etat", texteEnvoi(), !youtube.en_cours && Boolean(youtube.erreur || youtube.a_verifier));

    window.clearTimeout(suiviMontage);
    if (creation.en_cours || youtube.en_cours) {
      suiviMontage = window.setTimeout(suivreMontage, 1000);
    }
  }

  async function suivreMontage() {
    const { id, url } = vod;
    try {
      const donnees = await demander(url);
      if (vod.id === id && donnees.passages) {
        completer(donnees);
      }
    } catch {
      if (vod.id === id) {
        suiviMontage = window.setTimeout(suivreMontage, 3000);
      }
    }
  }

  const lireEcran = (nom) => ({
    ...etat.montage[nom],
    type: element(`${nom}-type`).value,
    texte: element(`${nom}-texte`).value,
    duree: Number(element(`${nom}-duree`).value),
  });

  // Même file que les passages : la vidéo est créée avec tout ce qui est affiché.
  function reglerMontage(partie, contenu, idMessage) {
    const { id, url } = vod;
    enregistrement = enregistrement.then(async () => {
      try {
        const donnees = await demander(`${url}/montage`, "PUT", { [partie]: contenu });
        if (vod.id === id) {
          ecrire(idMessage, "", false);
          completer(donnees);
        }
        return true;
      } catch (erreur) {
        if (vod.id === id) {
          ecrire(idMessage, erreur.message, true);
        }
        return false;
      }
    });
    return enregistrement;
  }

  async function choisirVideo(nom) {
    const bouton = element(`${nom}-choisir`);
    const { id } = vod;
    bouton.disabled = true;
    try {
      const { chemin } = await demander(page.dataset.parcourirUrl, "POST");
      if (chemin && vod.id === id) {
        await reglerMontage(nom, { ...lireEcran(nom), type: "video", chemin }, `${nom}-message`);
      }
    } catch (erreur) {
      ecrire(`${nom}-message`, erreur.message, true);
    }
    bouton.disabled = false;
  }

  ECRANS.forEach((nom) => {
    ["type", "texte", "duree"].forEach((champ) => {
      element(`${nom}-${champ}`).addEventListener("change", () => {
        const contenu = lireEcran(nom);
        if (contenu.type === "video" && !contenu.chemin) {
          // Rien à enregistrer tant que la vidéo n'est pas choisie.
          element(`${nom}-options-ecran`).hidden = true;
          element(`${nom}-options-video`).hidden = false;
          return;
        }
        reglerMontage(nom, contenu, `${nom}-message`);
      });
    });
    element(`${nom}-choisir`).addEventListener("click", () => choisirVideo(nom));
    const image = element(`${nom}-apercu`);
    image.addEventListener("load", () => { image.hidden = false; });
    image.addEventListener("error", () => { image.hidden = true; });
  });

  const enregistrerTextes = () =>
    reglerMontage(
      "youtube",
      {
        titre: element("youtube-titre").value,
        description: element("youtube-description").value,
        chapitres: element("youtube-chapitres").checked,
      },
      "youtube-etat"
    );
  ["youtube-titre", "youtube-description", "youtube-chapitres"].forEach((id) => {
    element(id).addEventListener("change", enregistrerTextes);
  });

  async function agir(action, idMessage, corps) {
    const { id, url } = vod;
    try {
      const donnees = await demander(`${url}/${action}`, "POST", corps);
      if (vod.id === id) {
        completer(donnees);
      }
    } catch (erreur) {
      if (vod.id === id) {
        afficherMontage();
        ecrire(idMessage, erreur.message, true);
      }
    }
  }

  boutonCreer.addEventListener("click", async () => {
    const { id } = vod;
    boutonCreer.disabled = true;
    await enregistrement;
    if (vod.id === id) {
      agir("creer", "creation-etat");
    }
  });
  element("btn-creer-annuler").addEventListener("click", () => agir("creer/annuler", "creation-etat"));

  boutonEnvoyer.addEventListener("click", async () => {
    const { id } = vod;
    if (!element("youtube-titre").value.trim()) {
      ecrire("youtube-etat", "Écris d'abord un titre.", true);
      element("youtube-titre").focus();
      return;
    }
    const deja = Boolean(etat.youtube.video || etat.youtube.a_verifier);
    if (
      deja &&
      !window.confirm("Ce best of a déjà été envoyé. Le renvoyer peut créer une deuxième vidéo sur ta chaîne. Continuer ?")
    ) {
      return;
    }
    boutonEnvoyer.disabled = true;
    if ((await enregistrerTextes()) && vod.id === id) {
      agir("youtube", "youtube-etat", { renvoyer: deja });
    } else {
      boutonEnvoyer.disabled = false;
    }
  });
  element("btn-youtube-annuler").addEventListener("click", () => agir("youtube/annuler", "youtube-etat"));

  /* Glisser-déposer */

  liste.addEventListener("dragstart", (evenement) => {
    if (!evenement.target.matches?.(".file-ligne")) {
      evenement.preventDefault();
      return;
    }
    glisse = evenement.target;
    evenement.dataTransfer.effectAllowed = "move";
    evenement.dataTransfer.setData("text/plain", glisse.dataset.id);
    window.setTimeout(() => glisse?.classList.add("glissee"), 0);
  });
  ["dragenter", "dragover", "drop"].forEach((nom) => {
    liste.addEventListener(nom, (evenement) => {
      if (!glisse) {
        return;
      }
      evenement.preventDefault();
      const cible = evenement.target.closest?.(".file-ligne");
      if (cible && cible !== glisse) {
        const { top, height } = cible.getBoundingClientRect();
        const repere = evenement.clientY > top + height / 2 ? cible.nextSibling : cible;
        if (repere !== glisse && repere !== glisse.nextSibling) {
          liste.insertBefore(glisse, repere);
        }
      }
    });
  });
  liste.addEventListener("dragend", (evenement) => {
    glisse = null;
    const ids = [...liste.children].map((enfant) => enfant.dataset.id);
    const change = ids.join() !== passages.map((passage) => passage.id).join();
    if (evenement.dataTransfer.dropEffect === "none" || !change) {
      // Échap ou lâché ailleurs : l'ordre d'avant revient.
      afficherListe();
      return;
    }
    changer(ids.map((id) => ({ ...passages.find((passage) => passage.id === id) })));
  });

  /* Préparation */

  async function suivre() {
    window.clearTimeout(minuteur);
    const { id, url } = vod;
    let donnees = null;
    try {
      donnees = await demander(url);
    } catch (erreur) {
      afficherMessage(erreur.message, true);
    }
    if (vod.id !== id) {
      return;
    }
    if (donnees && !donnees.preparation.en_cours) {
      refaire = refaire && Boolean(donnees.preparation.erreur);
      historique = [];
      courant = null;
      afficherMessage("");
      recevoir(donnees);
      return;
    }
    if (donnees) {
      etat = donnees;
      afficherPreparation();
    }
    minuteur = window.setTimeout(suivre, 1000);
  }

  async function preparer(chemin) {
    const champ = element("minutes");
    if (!champ.reportValidity()) {
      return;
    }
    const { id, url } = vod;
    boutonPreparer.disabled = true;
    try {
      const donnees = await demander(`${url}/preparer`, "POST", { minutes: Number(champ.value), chemin });
      if (vod.id === id) {
        // « refaire » garde le panneau affiché jusqu'à la nouvelle liste.
        refaire = Boolean(donnees.passages);
        etat = donnees;
        afficherPreparation();
        suivre();
      }
    } catch (erreur) {
      if (vod.id === id) {
        etat.vod_presente = etat.vod_presente && !erreur.vodIntrouvable;
        afficherPreparation();
        afficherMessage(erreur.message, true);
      }
    }
  }

  boutonPreparer.addEventListener("click", () => preparer());
  boutonRetrouver.addEventListener("click", async () => {
    boutonRetrouver.disabled = true;
    try {
      const { chemin } = await demander(page.dataset.parcourirUrl, "POST");
      if (chemin) {
        await preparer(chemin);
      }
    } catch (erreur) {
      afficherMessage(erreur.message, true);
    }
    boutonRetrouver.disabled = Boolean(etat.preparation.en_cours);
  });
  element("btn-refaire").addEventListener("click", () => {
    refaire = true;
    element("minutes").value = etat.minutes;
    afficherPreparation();
  });
  element("btn-garder-actuel").addEventListener("click", () => {
    refaire = false;
    afficherMessage("");
    afficherPreparation();
  });

  /* Choix de la VOD */

  async function ouvrir(id) {
    window.clearTimeout(minuteur);
    window.clearTimeout(suiviMontage);
    montrerCreee(false);
    vod = vods.find((connue) => connue.id === id);
    refaire = false;
    historique = [];
    courant = null;
    video.pause();
    video.removeAttribute("src");
    video.load();
    afficherMessage("");
    window.history.replaceState(null, "", `#${id}`);
    await enregistrement;
    if (vod.id === id) {
      await suivre();
    }
  }
  choixVod.addEventListener("change", () => ouvrir(choixVod.value));

  demander(page.dataset.url)
    .then((donnees) => {
      vods = donnees.vods;
      if (vods.length === 0) {
        element("best-of-resume").textContent =
          "Découpe d'abord une VOD avec « Générer des clips », puis reviens ici.";
        return;
      }
      choixVod.replaceChildren(
        ...vods.map((connue) => {
          const option = document.createElement("option");
          option.value = connue.id;
          option.textContent = connue.duree ? `${connue.nom} (best of prêt)` : connue.nom;
          return option;
        })
      );
      choixVod.disabled = false;
      const demandee = window.location.hash.slice(1);
      choixVod.value = vods.some((connue) => connue.id === demandee) ? demandee : vods[0].id;
      ouvrir(choixVod.value);
    })
    .catch((erreur) => {
      element("best-of-resume").textContent = "";
      afficherMessage(erreur.message, true);
    });
})();
