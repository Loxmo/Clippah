/* Onglet TikTok de la page Export. */
"use strict";

window.OngletTikTok = ({
  clipActuel, estConnecte, demander, remplacerClip, enregistrer, suivre, textesYoutube, dureeVideo,
}) => {
  const UNE_MINUTE = 60;
  const element = (id) => document.getElementById(id);
  const legende = element("tiktok-legende");
  const compteur = element("tiktok-compteur");
  const duree = element("tiktok-duree");
  const message = element("tiktok-etat");
  const publiee = element("tiktok-publiee");
  const telecharger = element("tiktok-telecharger");
  const boutonReprendre = element("btn-tiktok-reprendre");
  const boutonCopier = element("btn-tiktok-copier");
  const boutonEnvoyer = element("btn-tiktok-envoyer");
  const boutonAnnuler = element("btn-tiktok-annuler");
  const envoi = element("tiktok-envoi");

  const boutonPc = element("btn-tiktok-pc");

  function dire(texte, erreur = false) {
    message.textContent = texte;
    message.classList.toggle("erreur", erreur);
  }

  function compter() {
    compteur.textContent = `${legende.value.length} / ${legende.maxLength}`;
  }

  // Une réponse arrivée après un changement de clip ne doit rien afficher.
  async function envoyer(suffixe, options) {
    const clip = clipActuel();
    const memeClip = () => clipActuel().tiktok_url === clip.tiktok_url;
    try {
      remplacerClip(await demander(`${clip.tiktok_url}${suffixe}`, options));
      return memeClip();
    } catch (erreur) {
      if (memeClip()) {
        dire(erreur.message, true);
      }
      return false;
    }
  }

  const garder = () => envoyer("", { method: "PUT", corps: { legende: legende.value } });

  legende.addEventListener("input", compter);
  legende.addEventListener("change", garder);

  function texteYoutube() {
    const { titre, description } = textesYoutube();
    return [titre.trim(), description.trim()].filter(Boolean).join("\n\n");
  }

  boutonPc.addEventListener("click", async () => {
    const texte = legende.value.trim() || texteYoutube();
    const copie = await navigator.clipboard.writeText(texte).then(() => true, () => false);
    boutonPc.disabled = true;
    if (await envoyer("/pc", { method: "POST" })) {
      const sortie = clipActuel().file?.actif && clipActuel().file.date;
      const heure = sortie && new Date(sortie) > new Date()
        ? ` Programme-la pour ${new Date(sortie).toLocaleString("fr-FR", {
            weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit",
          })}.`
        : "";
      dire(
        (copie && texte
          ? "Texte copié. Glisse la vidéo de l'Explorateur dans TikTok Studio, clique dans la description, puis Ctrl + A et Ctrl + V."
          : "Glisse la vidéo de l'Explorateur dans TikTok Studio. Le texte n'a pas été copié.") + heure
      );
    }
    maj();
  });

  boutonReprendre.addEventListener("click", async () => {
    const texte = texteYoutube();
    if (!texte) {
      dire("Écris d'abord un titre dans l'onglet YouTube, ou demande-le à l'IA.", true);
      return;
    }
    if (legende.value.trim() && !window.confirm("Remplacer la légende actuelle ?")) {
      return;
    }
    legende.value = texte.slice(0, legende.maxLength);
    compter();
    if (await garder()) {
      dire("Légende reprise de l'onglet YouTube.");
    }
  });

  boutonCopier.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(legende.value);
      dire("Légende copiée. Colle-la dans TikTok.");
    } catch {
      legende.focus();
      legende.select();
      dire("Copie impossible : la légende est sélectionnée, fais Ctrl + C.", true);
    }
  });

  publiee.addEventListener("change", async () => {
    const corps = { publiee: publiee.checked };
    if (!(await envoyer("/publiee", { method: "POST", corps }))) {
      maj();
    }
  });

  boutonEnvoyer.addEventListener("click", async () => {
    const deja = Boolean(clipActuel().tiktok.brouillon);
    if (deja && !window.confirm("Ce clip a déjà été envoyé. Le renvoyer peut créer un deuxième brouillon. Continuer ?")) {
      return;
    }
    dire("");
    boutonEnvoyer.disabled = true;
    if (await enregistrer()) {
      await envoyer("", { method: "POST", corps: { renvoyer: deja } });
      suivre();
    }
    maj();
  });

  boutonAnnuler.addEventListener("click", () => envoyer("/annuler", { method: "POST" }));

  function texteEnvoi({ en_cours: enCours, progression, erreur, brouillon }) {
    if (enCours) {
      return progression < 100
        ? `Envoi en cours : ${progression} %. Laisse l'application ouverte.`
        : "Vidéo reçue, TikTok la prépare…";
    }
    if (erreur) {
      return erreur;
    }
    if (!brouillon) {
      return "";
    }
    const date = new Date(brouillon.date).toLocaleString("fr-FR", {
      dateStyle: "long",
      timeStyle: "short",
    });
    if (!brouillon.arrive) {
      return `Envoi du ${date} non confirmé. Regarde la boîte de réception de TikTok avant de renvoyer la vidéo.`;
    }
    return `Brouillon envoyé le ${date}. Ouvre TikTok sur ton téléphone pour le publier.${
      brouillon.actuelle ? "" : " Tu as changé la vidéo depuis."
    }`;
  }

  function majEnvoi(clip) {
    const { en_cours: enCours, erreur, brouillon } = clip.tiktok;
    const connecte = estConnecte();
    boutonEnvoyer.disabled = enCours || !connecte || clip.etat !== "prete";
    boutonEnvoyer.textContent = brouillon ? "Renvoyer en brouillon" : "Envoyer en brouillon";
    boutonAnnuler.hidden = !enCours;
    element("tiktok-connexion").hidden = connecte;
    const texte = texteEnvoi(clip.tiktok);
    if (envoi.textContent !== texte) {
      envoi.textContent = texte;
    }
    // Un pourcentage par seconde couvrirait le reste : seule la fin est annoncée.
    envoi.setAttribute("aria-live", enCours ? "off" : "polite");
    envoi.classList.toggle("erreur", !enCours && Boolean(erreur));
  }

  function majDuree() {
    const secondes = dureeVideo();
    const courte = secondes < UNE_MINUTE;
    duree.textContent = courte
      ? `Vidéo de ${Math.floor(secondes)} s : TikTok ne rémunère que les vidéos d'au moins une minute.`
      : "La vidéo dure au moins une minute, comme TikTok le demande pour la rémunérer.";
  }

  function maj() {
    const clip = clipActuel();
    const prete = clip.etat === "prete";
    publiee.checked = Boolean(clip.tiktok.publiee);
    telecharger.hidden = !prete;
    boutonPc.disabled = !prete;
    if (prete) {
      telecharger.href = `${clip.vertical_url}&telecharger=1`;
    }
    element("tiktok-a-creer").hidden = prete;
    majEnvoi(clip);
  }

  // Appelé à l'ouverture d'un clip.
  function ouvrir() {
    legende.value = clipActuel().tiktok.legende;
    compter();
    dire("");
  }

  // Une légende vide reprend le texte de YouTube, crédit compris : elle reste vide.
  function changerLegende(changer) {
    const texte = legende.value.trim() ? changer(legende.value, legende.maxLength) : legende.value;
    if (texte !== legende.value) {
      legende.value = texte;
      compter();
      garder();
    }
  }

  return { ouvrir, maj, majDuree, changerLegende };
};
