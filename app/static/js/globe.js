/* Globe des pages d'accueil (déc. 2026) : sphère sombre et nette, fines
   lignes de latitude et de longitude, continents en points (face arrière
   atténuée), lente rotation. Un repère doré et son étiquette marquent un
   lieu : le Tchad sur l'accueil de la plateforme, la ville de l'école sur
   l'accueil d'une école (attributs data-lat, data-lon, data-etiquette). Dessiné dans la page, sans
   image ni service extérieur (léger sur une connexion lente). Immobile
   pour les visiteurs qui ont demandé moins d'animations. */
(function () {
  "use strict";

  var toile = document.getElementById("globe-accueil");
  if (!toile || !toile.getContext) return;
  var ctx = toile.getContext("2d");

  /* Contours simplifiés des terres : [longitude, latitude, ...]. */
  var TERRES = [
    /* Afrique */
    [-17,21, -16,12, -13,8, -8,4.5, -4,5, 2,6, 6,4.5, 9,4, 9.5,1, 12,-5, 13.5,-12, 11.7,-17.5, 14.5,-22.5, 15,-27,
     18,-32, 20,-34.8, 25.5,-34, 30,-31, 32.8,-26, 35.5,-23, 40.5,-15, 40,-10, 39,-5, 42,-1, 48,5, 51,11.8, 44,11,
     43,12.5, 39,15.5, 37,21, 34,27, 32.5,30, 32,31.3, 25,31.8, 20,32.5, 19,30.3, 15,32.3, 10,33.8, 10,37, 3,36.8,
     -2,35.2, -5.5,35.8, -9.5,31.5, -10,29, -13,27.7],
    /* Madagascar */
    [49.3,-12, 50.4,-15.5, 47.5,-24.8, 45,-25.5, 43.3,-22, 44.3,-17, 47,-14.5],
    /* Europe et Asie */
    [-9.5,37, -9,43, -1.5,43.5, -1.2,46, -4.7,48.4, 1.5,50.8, 4,52, 8.5,54, 8.3,57, 10.5,57.5, 10,54.3, 14,54,
     19,54.5, 21,56, 21.5,59, 28,60, 25,60, 21.5,60.5, 21.5,63, 25,65.5, 22,65.8, 17.5,62, 18.5,59.5, 16.5,56.5,
     13,55.5, 11,59, 5.5,58.5, 5,62, 12,66, 15,69, 25,71, 31,70, 41,67, 44,68.5, 60,69, 68,68.5, 73,71.5, 80,73.5,
     104,77.5, 113,73.7, 130,71, 140,72.5, 160,69.7, 170,70, 180,68.5, 180,65, 172,61, 163,60, 160,53, 156,51,
     155.5,57, 150,59.5, 142,59, 135,54.5, 141,53, 140,48, 135,43.5, 130,42.5, 128,39, 129.5,35.2, 126.3,34.5,
     125,38, 121.5,39, 122,37, 119,35, 121.8,31, 120,27, 116,23, 110,21, 108,21.5, 106,18.5, 109,13, 107,10.5,
     105,9, 100,13.5, 99,9, 103.5,1.5, 101,3, 98,8, 97.5,16, 94,18, 91.5,22.5, 87,21.5, 80.3,15.5, 80,10, 77.5,8,
     73,17, 72.5,21, 70,21, 67,25, 61.5,25, 57,25.5, 48.5,30, 50,26.5, 51.5,24, 54,24, 56.3,26, 59.7,22.5, 55,17,
     52,16, 45,12.8, 43.3,12.7, 42.5,16.5, 39,21.5, 35,28, 34.5,29.5, 32.5,30, 34.3,31.3, 36,36, 32,36.5, 28,36.7,
     26.5,38.5, 26.5,40, 29,41, 35,42, 41.5,41.5, 39,44, 37.5,45.5, 33,46, 30.5,46, 28.5,43.5, 28,41.5, 26,40.7,
     24,40.8, 22.8,38, 21.5,37, 19.5,41.5, 14,45.2, 12.3,44.2, 16,41.8, 18.5,40.2, 16.5,38.5, 15.7,38, 16,40,
     12.5,41.5, 10.2,43.9, 7.5,43.8, 3.2,43.3, 3,41.8, 0,39, -0.5,37.5, -5,36.2],
    /* Îles britanniques, Islande */
    [-5.5,50, 1.5,51.2, 0,53.5, -2,56, -2,57.7, -5,58.6, -6,56.5, -3,54, -5,53, -4.5,51.7],
    [-10,52, -6,52.2, -6,55, -8,55.2, -10,54],
    [-24,65.5, -22,64, -14,64.5, -14.5,66, -22,66.4],
    /* Japon, Philippines, Indonésie, Nouvelle-Guinée */
    [130,31.5, 131.5,34, 136,34.5, 140.5,35.5, 141.5,39, 141.5,41.5, 145,43.5, 141.5,45.3, 140,42, 139.5,38.5,
     136,36.5, 132.5,35.5, 130,33.5],
    [120,18.5, 122.3,18, 124,13, 126.5,7, 122,7, 120.5,14],
    [95.5,5.5, 104,-2, 106,-6, 102,-4.5, 98,1.5],
    [109,1.5, 117,7, 119,1, 116,-4, 110.5,-3],
    [105.5,-6.5, 114.5,-7.5, 114.5,-8.7, 106,-7.7],
    [119.5,0.5, 125,1.5, 122,-5, 119.5,-5],
    [131,-1, 141,-2.7, 147,-6, 150.5,-10.5, 143,-9, 138,-8.3, 132.5,-4],
    /* Australie, Nouvelle-Zélande */
    [114,-22, 113.5,-26, 115,-34, 118,-35, 124,-33, 129,-31.7, 135.5,-34.8, 140.5,-38, 146.5,-39, 150,-37.5,
     153.5,-28, 149,-21, 146,-19, 142.5,-10.8, 141,-17, 136,-15, 136.8,-12, 131,-11.5, 129,-15, 125,-14, 122,-18],
    [173,-34.5, 178.5,-37.7, 175,-41.5, 174,-39],
    [172.7,-40.5, 174,-42, 170.5,-46.3, 166.5,-46, 168.5,-43.8],
    /* Amérique du Nord et centrale */
    [-168,65.5, -164,60, -158,57, -152,59, -145,60, -137,58.5, -131,54, -125,49, -124,42, -121,35, -117,32.5,
     -112.5,31, -109.5,23, -106,23, -105,20, -97,16, -94,16, -92,14.5, -87.5,13, -85.5,10.5, -83,8, -80,7.5,
     -77.5,8.5, -79.5,9.5, -83.5,11, -83.5,15, -88,16, -87,21.5, -90.5,21, -91,18.5, -96,19, -97.5,22, -97.3,27.5,
     -93.5,29.7, -89.5,29.5, -85,29.7, -82.7,28, -81,25.2, -80,26.5, -81.3,31, -76,35, -75.5,38, -71,41.5,
     -70,43.5, -66.5,45, -63,44.5, -61,46.5, -65,48.5, -66,50, -59,50.5, -55.7,52, -61,56, -64.5,60.3, -70,61.5,
     -78,62.5, -78,58, -80,55, -79,51.5, -82.5,55, -92.5,57, -94.5,60, -88,64, -82,66.5, -85,69.5, -95,69,
     -108,68, -115,68.5, -128,70, -141,69.7, -156.5,71.3, -166,68.5],
    [-68,62.5, -64,66, -67.5,69, -78,73, -89,73.5, -85,70.5, -78,69.5, -73,66.5],
    [-59,47.7, -53,46.7, -53,49, -56,51.5],
    [-85,22, -80,23, -74.5,20.2, -77.7,19.8],
    [-74.4,18.3, -72,19.9, -68.5,18.3, -71.5,17.7],
    /* Groenland */
    [-73,78.5, -61,82, -32,83.5, -18,80, -21.5,72, -27,68.5, -41,63, -45,60, -51,63.5, -54,69.5, -58.5,75.5, -68,76],
    /* Amérique du Sud */
    [-77.5,8.5, -75,11, -72,12, -68,11.5, -62,10.7, -60,8.5, -52,5, -50.5,0, -44.5,-2.5, -39,-3.5, -35,-6, -35,-9,
     -39,-14, -39.5,-18, -41,-22, -48,-25.5, -48.7,-28.5, -53.5,-34, -58.3,-34.2, -57,-38, -62,-39, -65,-41,
     -63.5,-42.7, -67.5,-46, -65.8,-48, -69,-51, -68.5,-54.8, -72,-53.5, -75,-50, -74.5,-45, -73.5,-37, -71.5,-30,
     -70.3,-18.5, -76,-14, -81,-6, -80,-2.5, -80,1, -77.5,4],
    /* Antarctique */
    [-180,-90, -180,-74, -150,-76, -120,-73.5, -100,-72.5, -75,-72, -60,-64, -57,-71, -40,-78, -20,-73, 0,-70,
     30,-69, 60,-67.5, 90,-66.5, 120,-67, 150,-68.5, 170,-72, 180,-74, 180,-90]
  ];
  var TCHAD = [14,13, 15.5,10, 16,7.8, 19,9, 22.5,11, 22,13, 24,15.7, 24,19.5, 16,23.5, 15,23, 15.5,20, 15.6,16, 13.5,14.5];
  function nombreAttr(nom, defaut) {
    var v = parseFloat(toile.getAttribute(nom));
    return isFinite(v) ? v : defaut;
  }
  /* [longitude, latitude] du repère ; le Tchad par défaut. */
  var REPERE = [nombreAttr("data-lon", 18.7), nombreAttr("data-lat", 15.4)];
  var SURLIGNER_TCHAD = toile.getAttribute("data-surligner-pays") !== "non";

  function dans(contour, lon, lat) {
    var interieur = false;
    for (var i = 0, j = contour.length - 2; i < contour.length; j = i, i += 2) {
      var xi = contour[i], yi = contour[i + 1], xj = contour[j], yj = contour[j + 1];
      if ((yi > lat) !== (yj > lat) && lon < (xj - xi) * (lat - yi) / (yj - yi) + xi) interieur = !interieur;
    }
    return interieur;
  }

  function surTerre(lon, lat) {
    for (var k = 0; k < TERRES.length; k++) if (dans(TERRES[k], lon, lat)) return true;
    return false;
  }

  /* Points régulièrement espacés sur la sphère (moins nombreux près des pôles). */
  var RAD = Math.PI / 180, PAS = 2.6, points = [];
  for (var lat = -88; lat <= 88; lat += PAS) {
    var nombre = Math.max(1, Math.round(360 * Math.cos(lat * RAD) / PAS));
    for (var n = 0; n < nombre; n++) {
      var lon = -180 + (n + 0.5) * 360 / nombre;
      var terre = surTerre(lon, lat);
      points.push({
        cl: Math.cos(lat * RAD), sl: Math.sin(lat * RAD), lon: lon * RAD,
        terre: terre, tchad: SURLIGNER_TCHAD && terre && dans(TCHAD, lon, lat)
      });
    }
  }

  var INCLINAISON = 16 * RAD, CI = Math.cos(INCLINAISON), SI = Math.sin(INCLINAISON);
  var TOUR = 80000;                       /* durée d'un tour, en millisecondes */
  var immobile = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var cote = 0, echelle = 1, visible = true, image = null, depart = null;

  function ajuster() {
    echelle = Math.min(window.devicePixelRatio || 1, 2);
    cote = toile.clientWidth;
    toile.width = toile.height = Math.round(cote * echelle);
  }

  function projeter(p, centre) {
    var d = p.lon - centre, cd = Math.cos(d);
    return {
      x: p.cl * Math.sin(d),
      y: CI * p.sl - SI * p.cl * cd,
      z: SI * p.sl + CI * p.cl * cd
    };
  }

  function pointGeo(lon, lat) {
    return { cl: Math.cos(lat * RAD), sl: Math.sin(lat * RAD), lon: lon * RAD };
  }

  /* Ligne de latitude ou de longitude, tracée sur la face visible seulement. */
  function tracer(liste, centre, c, r) {
    var ouvert = false;
    ctx.beginPath();
    for (var i = 0; i < liste.length; i++) {
      var q = projeter(liste[i], centre);
      if (q.z < 0) { ouvert = false; continue; }
      var x = c + q.x * r, y = c - q.y * r;
      if (ouvert) ctx.lineTo(x, y); else { ctx.moveTo(x, y); ouvert = true; }
    }
    ctx.stroke();
  }

  var PARALLELES = [], MERIDIENS = [];
  [-60, -30, 0, 30, 60].forEach(function (la) {
    var l = [];
    for (var lo = -180; lo <= 180; lo += 4) l.push(pointGeo(lo, la));
    PARALLELES.push(l);
  });
  for (var lo = -180; lo < 180; lo += 30) {
    var m = [];
    for (var la = -88; la <= 88; la += 4) m.push(pointGeo(lo, la));
    MERIDIENS.push(m);
  }

  /* Arcs lumineux du repère vers quelques grandes villes (liaisons). */
  var DESTINATIONS = [[2.35, 48.86], [3.38, 6.52], [36.82, -1.29], [31.24, 30.04], [-17.45, 14.69], [28.05, -26.2], [55.27, 25.2]];
  function vecteur(lon, lat) {
    return [Math.cos(lat * RAD) * Math.cos(lon * RAD), Math.cos(lat * RAD) * Math.sin(lon * RAD), Math.sin(lat * RAD)];
  }
  function arc(a, b) {
    var va = vecteur(a[0], a[1]), vb = vecteur(b[0], b[1]);
    var omega = Math.acos(Math.max(-1, Math.min(1, va[0] * vb[0] + va[1] * vb[1] + va[2] * vb[2])));
    var liste = [], N = 48;
    for (var i = 0; i <= N; i++) {
      var t = i / N, k1 = Math.sin((1 - t) * omega) / Math.sin(omega), k2 = Math.sin(t * omega) / Math.sin(omega);
      var x = k1 * va[0] + k2 * vb[0], y = k1 * va[1] + k2 * vb[1], z = k1 * va[2] + k2 * vb[2];
      var hauteur = 1 + 0.32 * Math.sin(Math.PI * t) * Math.min(1, 0.4 + omega);
      liste.push({ cl: Math.sqrt(x * x + y * y) * hauteur, sl: z * hauteur, lon: Math.atan2(y, x) });
    }
    return liste;
  }
  var ARCS = DESTINATIONS.map(function (d) { return arc(REPERE, d); });

  function dessinerArcs(centre, c, r, instant) {
    for (var a = 0; a < ARCS.length; a++) {
      var liste = ARCS[a], decalage = a / ARCS.length;
      var avance = immobile ? 0.6 : ((instant / 4200) + decalage) % 1;
      var prec = null;
      for (var i = 0; i < liste.length; i++) {
        var q = projeter(liste[i], centre), point = { x: c + q.x * r, y: c - q.y * r, vu: q.z > -0.05 };
        if (prec && prec.vu && point.vu) {
          var t = i / (liste.length - 1), lueur = Math.max(0, 1 - Math.abs(t - avance) * 6);
          ctx.strokeStyle = "rgba(250,199,117," + (0.55 + 0.45 * lueur) + ")";
          ctx.lineWidth = (1.4 + 2.2 * lueur) * echelle;
          ctx.beginPath(); ctx.moveTo(prec.x, prec.y); ctx.lineTo(point.x, point.y); ctx.stroke();
        }
        prec = point;
      }
      var fin = projeter(liste[liste.length - 1], centre);
      if (fin.z > 0) {
        ctx.fillStyle = "rgba(255,236,200," + (0.5 + 0.5 * fin.z) + ")";
        ctx.beginPath(); ctx.arc(c + fin.x * r, c - fin.y * r, 1.8 * echelle, 0, 2 * Math.PI); ctx.fill();
      }
    }
  }

  /* Anneau incliné en orbite avec un satellite lumineux : la moitié
     arrière est tracée avant la sphère, la moitié avant après. */
  function orbite(c, r, instant, devant) {
    var angle = immobile ? 0.8 : instant / 9000, a = r * 1.16, b = r * 0.3;
    ctx.save();
    ctx.translate(c, c); ctx.rotate(-0.35);
    ctx.strokeStyle = "rgba(220,250,245," + (devant ? 0.45 : 0.18) + ")";
    ctx.lineWidth = 1.2 * echelle;
    ctx.beginPath(); ctx.ellipse(0, 0, a, b, 0, devant ? 0 : Math.PI, devant ? Math.PI : 2 * Math.PI); ctx.stroke();
    var sy = Math.sin(angle) * b;
    if ((sy >= 0) === devant) {
      ctx.fillStyle = "#ffffff";
      ctx.shadowColor = "rgba(255,255,255,0.95)"; ctx.shadowBlur = 10 * echelle;
      ctx.beginPath(); ctx.arc(Math.cos(angle) * a, sy, 2.6 * echelle, 0, 2 * Math.PI); ctx.fill();
      ctx.shadowBlur = 0;
    }
    ctx.restore();
  }

  function pastille(x, y, texte, taillePolice) {
    ctx.font = "600 " + taillePolice + "px system-ui, -apple-system, 'Segoe UI', sans-serif";
    var l = ctx.measureText(texte).width + taillePolice * 1.3, h = taillePolice * 1.9, rr = h / 2;
    var gx = Math.min(Math.max(x - l / 2, 2), toile.width - l - 2);
    ctx.fillStyle = "rgba(255,255,255,0.96)";
    ctx.beginPath();
    ctx.moveTo(gx + rr, y - h / 2);
    ctx.arcTo(gx + l, y - h / 2, gx + l, y + h / 2, rr);
    ctx.arcTo(gx + l, y + h / 2, gx, y + h / 2, rr);
    ctx.arcTo(gx, y + h / 2, gx, y - h / 2, rr);
    ctx.arcTo(gx, y - h / 2, gx + l, y - h / 2, rr);
    ctx.fill();
    ctx.fillStyle = "#123c43";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(texte, gx + l / 2, y + taillePolice * 0.05);
  }

  function dessiner(instant) {
    image = null;
    if (!cote) ajuster();
    if (depart === null) depart = instant;
    /* Au départ, le repère est face au visiteur ; la Terre tourne vers l'est. */
    var centre = REPERE[0] * RAD - (immobile ? 0 : (instant - depart) / TOUR * 2 * Math.PI);
    var c = toile.width / 2, r = toile.width * 0.42;

    ctx.clearRect(0, 0, toile.width, toile.height);

    orbite(c, r, instant, false);

    /* Atmosphère discrète, puis sphère sombre éclairée en haut à gauche. */
    var atmo = ctx.createRadialGradient(c, c, r * 0.96, c, c, r * 1.12);
    atmo.addColorStop(0, "rgba(160,235,225,0.22)");
    atmo.addColorStop(1, "rgba(160,235,225,0)");
    ctx.fillStyle = atmo;
    ctx.beginPath(); ctx.arc(c, c, r * 1.12, 0, 2 * Math.PI); ctx.fill();
    var sphere = ctx.createRadialGradient(c - r * 0.35, c - r * 0.4, r * 0.1, c, c, r);
    sphere.addColorStop(0, "rgba(16,88,96,0.95)");
    sphere.addColorStop(1, "rgba(4,32,40,0.97)");
    ctx.fillStyle = sphere;
    ctx.beginPath(); ctx.arc(c, c, r, 0, 2 * Math.PI); ctx.fill();

    /* Graticule. */
    ctx.strokeStyle = "rgba(170,230,220,0.16)";
    ctx.lineWidth = 0.8 * echelle;
    for (var g = 0; g < PARALLELES.length; g++) tracer(PARALLELES[g], centre, c, r);
    for (g = 0; g < MERIDIENS.length; g++) tracer(MERIDIENS[g], centre, c, r);

    /* Continents : face arrière à peine visible, face avant nette. */
    var taille = toile.width / 190;
    for (var i = 0; i < points.length; i++) {
      var p = points[i];
      if (!p.terre) continue;
      var q = projeter(p, centre), x = c + q.x * r, y = c - q.y * r;
      if (q.z <= 0) {
        ctx.fillStyle = "rgba(170,230,220,0.07)";
        ctx.fillRect(x - echelle / 2, y - echelle / 2, echelle, echelle);
        continue;
      }
      ctx.fillStyle = p.tchad ? "rgba(250,199,117," + (0.6 + 0.4 * q.z) + ")"
                              : "rgba(226,248,244," + (0.25 + 0.7 * q.z) + ")";
      ctx.beginPath(); ctx.arc(x, y, taille * (0.6 + 0.5 * q.z), 0, 2 * Math.PI); ctx.fill();
    }

    /* Éclairage de bord et reflet doux. */
    var bord = ctx.createRadialGradient(c, c, r * 0.78, c, c, r);
    bord.addColorStop(0, "rgba(120,230,215,0)");
    bord.addColorStop(1, "rgba(120,230,215,0.28)");
    ctx.fillStyle = bord;
    ctx.beginPath(); ctx.arc(c, c, r, 0, 2 * Math.PI); ctx.fill();
    var reflet = ctx.createRadialGradient(c - r * 0.45, c - r * 0.5, 0, c - r * 0.45, c - r * 0.5, r * 0.7);
    reflet.addColorStop(0, "rgba(255,255,255,0.14)");
    reflet.addColorStop(1, "rgba(255,255,255,0)");
    ctx.fillStyle = reflet;
    ctx.beginPath(); ctx.arc(c, c, r, 0, 2 * Math.PI); ctx.fill();
    ctx.strokeStyle = "rgba(200,245,238,0.55)";
    ctx.lineWidth = echelle;
    ctx.beginPath(); ctx.arc(c, c, r, 0, 2 * Math.PI); ctx.stroke();

    dessinerArcs(centre, c, r, instant);

    orbite(c, r, instant, true);

    /* Repère : point doré, onde douce, étiquette en pastille. */
    var t = projeter(pointGeo(REPERE[0], REPERE[1]), centre);
    if (t.z > 0.1) {
      var tx = c + t.x * r, ty = c - t.y * r, phase = immobile ? 0.4 : (instant % 2600) / 2600;
      ctx.strokeStyle = "rgba(250,199,117," + (0.8 * (1 - phase) * t.z) + ")";
      ctx.lineWidth = 1.4 * echelle;
      ctx.beginPath(); ctx.arc(tx, ty, taille * (3 + 8 * phase), 0, 2 * Math.PI); ctx.stroke();
      ctx.fillStyle = "#FAC775";
      ctx.shadowColor = "rgba(250,199,117,0.95)"; ctx.shadowBlur = 14 * echelle;
      ctx.beginPath(); ctx.arc(tx, ty, taille * 2.2, 0, 2 * Math.PI); ctx.fill();
      ctx.shadowBlur = 0;
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 1.2 * echelle;
      ctx.stroke();
      var nom = toile.getAttribute("data-etiquette");
      if (nom && t.z > 0.45) {
        ctx.globalAlpha = Math.min(1, (t.z - 0.45) * 4);
        var police = Math.round(toile.width / 30), hauteur = taille * 14;
        ctx.strokeStyle = "rgba(255,255,255,0.8)";
        ctx.lineWidth = echelle;
        ctx.beginPath(); ctx.moveTo(tx, ty - taille * 2.4); ctx.lineTo(tx, ty - hauteur + police); ctx.stroke();
        pastille(tx, ty - hauteur, nom, police);
        ctx.globalAlpha = 1;
      }
    }
    if (!immobile && visible) image = window.requestAnimationFrame(dessiner);
  }

  function relancer() {
    if (image === null) image = window.requestAnimationFrame(dessiner);
  }

  window.addEventListener("resize", function () { ajuster(); relancer(); });
  document.addEventListener("visibilitychange", function () {
    visible = !document.hidden;
    if (visible) relancer();
  });
  ajuster();
  relancer();
})();
