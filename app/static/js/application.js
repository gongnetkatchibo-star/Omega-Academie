/* Application installable et lecture hors ligne (oct. 2026).
   Voir app/templates/application/sw.js pour ce qui est gardé en copie. */
(function () {
  "use strict";

  var connecte = document.body.getAttribute("data-connecte") === "oui";

  // 1. Service worker : copies des pages consultées.
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js", { scope: "/" }).then(function (inscription) {
      // Page publique (connexion, déconnexion) : on efface les copies du
      // compte précédent, utile sur un téléphone partagé.
      if (!connecte) {
        var actif = navigator.serviceWorker.controller || inscription.active;
        if (actif) actif.postMessage("vider-pages");
      }
    }).catch(function () { /* navigateur sans prise en charge : le site marche normalement */ });
  }

  // 2. Bandeau « hors ligne » et formulaires bloqués sans connexion.
  var bandeau = document.getElementById("bandeau-hors-ligne");

  function mettreAJour() {
    if (bandeau) bandeau.hidden = navigator.onLine;
    document.documentElement.classList.toggle("hors-ligne-actif", !navigator.onLine);
  }

  window.addEventListener("online", mettreAJour);
  window.addEventListener("offline", mettreAJour);
  mettreAJour();

  // Une copie enregistrée garde les messages du moment où elle a été
  // prise (« Paiement enregistré »...) : sans connexion, ils sont périmés.
  if (!navigator.onLine) {
    document.querySelectorAll(".flashes").forEach(function (liste) { liste.hidden = true; });
  }

  document.addEventListener("submit", function (evenement) {
    if (navigator.onLine) return;
    evenement.preventDefault();
    if (bandeau) {
      bandeau.hidden = false;
      bandeau.classList.remove("bandeau-insiste");
      void bandeau.offsetWidth; // relance l'animation
      bandeau.classList.add("bandeau-insiste");
    }
  }, true);

  // 3. Bouton « Installer l'application » (Android, ordinateur). Sur
  // iPhone, l'installation passe par Partager › Sur l'écran d'accueil.
  var bouton = document.getElementById("bouton-installer");
  var proposition = null;

  window.addEventListener("beforeinstallprompt", function (evenement) {
    evenement.preventDefault();
    proposition = evenement;
    if (bouton) bouton.hidden = false;
  });

  if (bouton) {
    bouton.addEventListener("click", function () {
      if (!proposition) return;
      proposition.prompt();
      proposition.userChoice.then(function () {
        proposition = null;
        bouton.hidden = true;
      });
    });
  }

  window.addEventListener("appinstalled", function () {
    if (bouton) bouton.hidden = true;
  });
})();

/* Tableaux sur téléphone (oct. 2026) : chaque cellule reçoit le titre de
   sa colonne (data-label). La feuille de style s'en sert, en dessous de
   700 px de large, pour présenter chaque ligne comme une fiche. Les
   grilles (emploi du temps, bulletin) gardent leur forme et défilent. */
(function () {
  "use strict";

  var GRILLES = ["table-edt", "table-bulletin"];

  document.querySelectorAll("table.table").forEach(function (tableau) {
    var grille = GRILLES.some(function (classe) { return tableau.classList.contains(classe); });
    var titres = tableau.querySelectorAll("thead tr:first-child th");
    var fusion = tableau.querySelector("tbody [colspan], tbody [rowspan], thead [colspan], thead [rowspan]");
    if (grille || !titres.length || fusion) {
      tableau.classList.add("table-defile");
      return;
    }
    var libelles = Array.prototype.map.call(titres, function (th) { return th.textContent.replace(/\s+/g, " ").trim(); });
    tableau.querySelectorAll("tbody tr").forEach(function (ligne) {
      Array.prototype.forEach.call(ligne.children, function (cellule, rang) {
        if (libelles[rang]) cellule.setAttribute("data-label", libelles[rang]);
      });
    });
    tableau.classList.add("table-fiches");
  });
})();

/* Logos : ni clic droit « enregistrer », ni glisser hors de la page. */
(function () {
  var LOGOS = 'img[src*="logo"], img[src*="/icone-"]';
  ["contextmenu", "dragstart"].forEach(function (nom) {
    document.addEventListener(nom, function (e) {
      if (e.target.matches && e.target.matches(LOGOS)) e.preventDefault();
    });
  });
})();

/* Numéros de téléphone : un seul numéro par champ. Deux numéros séparés par
   « / » rendent le contact WhatsApp invalide : alerte dès la saisie. */
(function () {
  var SEPARATEUR = /[\/;,\\|]|\s(?:et|ou)\s/i;
  var MESSAGE = "Un seul numéro par champ : mets le second dans « Autre numéro ».";
  document.addEventListener("input", function (e) {
    var champ = e.target;
    if (!champ.matches || !champ.matches("input[data-un-numero]")) return;
    var alerte = champ.parentNode.querySelector(".alerte-numero");
    var invalide = SEPARATEUR.test(champ.value) || (champ.value.replace(/\D/g, "").length > 15);
    champ.setCustomValidity(invalide ? MESSAGE : "");
    if (invalide && !alerte) {
      alerte = document.createElement("small");
      alerte.className = "alerte-numero";
      alerte.setAttribute("role", "alert");
      alerte.textContent = MESSAGE;
      champ.parentNode.appendChild(alerte);
    } else if (!invalide && alerte) {
      alerte.remove();
    }
  });
})();

/* Listes : reconnaît les colonnes de chiffres (alignées à droite), les
   colonnes courtes et la colonne d'actions, et rend les tableaux larges
   défilables sur téléphone. Rien n'est modifié dans les données. */
(function () {
  function texte(c) { return (c.textContent || "").replace(/\s+/g, " ").trim(); }
  var NOMBRE = /^[-–+]?\s*[\d\s.,  ]+\s*(%|FCFA|F|XAF|\/\s*\d+)?$|^[-–]$/;
  function miseEnForme(table) {
    if (table.dataset.misEnForme) return;
    table.dataset.misEnForme = "1";
    var lignes = table.tBodies.length ? table.tBodies[0].rows : [];
    if (!lignes.length) return;
    var entete = table.tHead && table.tHead.rows.length ? table.tHead.rows[table.tHead.rows.length - 1].cells : null;
    var nbCol = 0;
    for (var q = 0; q < lignes.length; q++) nbCol = Math.max(nbCol, lignes[q].cells.length);
    var pleines = 0;
    for (var q2 = 0; q2 < lignes.length; q2++) if (lignes[q2].cells.length === nbCol) pleines++;
    for (var i = 0; i < nbCol; i++) {
      var chiffres = 0, remplis = 0, actions = 0, longueur = 0;
      for (var r = 0; r < lignes.length; r++) {
        if (lignes[r].cells.length !== nbCol) continue;
        var c = lignes[r].cells[i];
        if (!c || c.colSpan > 1) continue;
        var t = texte(c);
        if (c.querySelector("form, .lien-action, .actions-tableau, a.bouton, button")) actions++;
        if (!t) continue;
        remplis++; longueur = Math.max(longueur, t.length);
        if (NOMBRE.test(t) && /\d|^[-–]$/.test(t)) chiffres++;
      }
      var classe = null;
      if (i > 0 && actions && actions >= pleines * 0.6 && i === nbCol - 1) classe = "col-actions";
      else if (i > 0 && remplis && chiffres === remplis && /\d/.test(table.tBodies[0].textContent)) classe = "nombre";
      else if (longueur && longueur <= 14) classe = "col-courte";
      if (!classe) continue;
      for (var r2 = 0; r2 < lignes.length; r2++) {
        if (lignes[r2].cells.length !== nbCol) continue;
        var c2 = lignes[r2].cells[i];
        if (c2 && c2.colSpan === 1) c2.classList.add(classe);
      }
      if (entete && entete[i] && entete.length === nbCol) entete[i].classList.add(classe);
    }
    var parent = table.parentElement;
    if (parent && !parent.classList.contains("defile-horizontal") && !parent.classList.contains("defile-tableau")
        && !table.classList.contains("table-fiches") && !table.closest(".stat-ecran")) {
      var enveloppe = document.createElement("div");
      enveloppe.className = "defile-tableau";
      parent.insertBefore(enveloppe, table);
      enveloppe.appendChild(table);
    }
  }
  function tout() {
    var tables = document.querySelectorAll("table.table:not(.table-edt):not(.table-bulletin), table.tableau-compact");
    for (var k = 0; k < tables.length; k++) miseEnForme(tables[k]);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", tout);
  else tout();
})();
