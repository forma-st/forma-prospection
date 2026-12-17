/* Agenda : création au clic, fiche d'un événement, glisser-déposer, durée, raccourcis. Sans dépendance. */
(function () {
  'use strict';
  var A = window.AGENDA, OCCS = JSON.parse(document.getElementById('occs').textContent);
  var pre = document.getElementById('prerempli'), PRE = pre ? JSON.parse(pre.textContent) : null;
  var dlg = document.getElementById('ev-dlg'), form = document.getElementById('ev-form'), suppr = document.getElementById('ev-suppr');
  var toastEl = document.querySelector('.toast');
  var PAS = 15; // minutes

  // Sur un téléphone, la semaine est trop dense : on ouvre la vue Jour, sauf choix explicite.
  if (window.innerWidth < 760 && !/[?&]vue=/.test(location.search) && A.vue === 'semaine') {
    var u = new URL(location.href); u.searchParams.set('vue', 'jour'); location.replace(u); return;
  }

  function deux(n) { return (n < 10 ? '0' : '') + n; }
  function hm(d) { return deux(d.getHours()) + ':' + deux(d.getMinutes()); }
  function ymd(d) { return d.getFullYear() + '-' + deux(d.getMonth() + 1) + '-' + deux(d.getDate()); }
  function local(iso) { return new Date(iso.slice(0, 19)); } // heure locale de Paris, sans conversion
  function isoLocal(d) { return ymd(d) + 'T' + hm(d) + ':00'; }
  function toast(t) { toastEl.textContent = t; toastEl.hidden = false; clearTimeout(toast.t); toast.t = setTimeout(function () { toastEl.hidden = true; }, 4000); }
  function champ(n) { return form.elements[n]; }

  // ---- Fiche (création / modification) ----
  function majVisibilite() {
    var jr = champ('journee').checked;
    form.querySelectorAll('.heure').forEach(function (l) { l.hidden = jr; l.querySelector('input').required = !jr; });
    form.querySelector('.fin-j').hidden = !jr;
    form.querySelector('.rep-fin').hidden = !champ('repetition').value;
  }
  form.addEventListener('change', majVisibilite);

  function lie(o) {
    var p = form.querySelector('.lie'), bits = [];
    if (o.compte_url) bits.push('<a href="' + o.compte_url + '">' + echap(o.compte_nom) + '</a>');
    else if (o.compte_nom) bits.push(echap(o.compte_nom));
    if (o.affaire_url) bits.push('<a href="' + o.affaire_url + '">affaire</a>');
    else if (o.affaire_nom) bits.push('affaire « ' + echap(o.affaire_nom) + ' »');
    p.innerHTML = bits.length ? 'Lié à ' + bits.join(', ') + ' <button type="button" class="lien" data-delier>retirer</button>' : '';
    p.hidden = !bits.length;
  }
  function echap(t) { var d = document.createElement('div'); d.textContent = t || ''; return d.innerHTML; }
  form.addEventListener('click', function (e) {
    if (e.target.matches('[data-delier]')) { champ('compte').value = ''; champ('affaire').value = ''; lie({}); }
  });

  function ouvrir(o, nouveau) {
    form.reset();
    var titre = document.getElementById('ev-dlg-t'), lecture = o.masque || o.modifiable === false;
    titre.textContent = nouveau ? 'Nouvel événement' : (lecture ? (o.masque ? 'Occupé' : o.titre) : 'Modifier l\u2019événement');
    var info = form.querySelector('.masque-info');
    info.hidden = !lecture;
    info.textContent = o.masque ? 'Événement personnel de ' + o.qui + '.' : (lecture ? 'Événement personnel de ' + o.qui + ' : seul son auteur peut le modifier.' : '');
    form.querySelector('.champs').hidden = !!o.masque;
    form.querySelectorAll('input,select,textarea').forEach(function (el) { if (el.type !== 'hidden') el.disabled = lecture; });
    form.querySelector('[data-enreg]').hidden = lecture;
    var d = local(o.debut), f = local(o.fin);
    champ('pk').value = o.pk || ''; champ('occurrence').value = o.occurrence || '';
    champ('titre').value = o.titre || '';
    var t = form.querySelector('input[name=type][value="' + (o.type || 'rdv') + '"]'); if (t) t.checked = true;
    champ('jour').value = ymd(d); champ('heure_debut').value = hm(d); champ('heure_fin').value = hm(f);
    champ('journee').checked = !!o.journee;
    if (o.journee) { var fj = new Date(f.getTime() - 86400000); champ('jour_fin').value = ymd(fj < d ? d : fj); }
    champ('lieu').value = o.lieu || ''; champ('notes').value = o.notes || '';
    champ('repetition').value = o.repetition || ''; champ('repetition_fin').value = o.repetition_fin || '';
    champ('rappel').value = (o.rappel === undefined || o.rappel === null) ? (nouveau ? '30' : '') : String(o.rappel);
    champ('compte').value = o.compte || ''; champ('affaire').value = o.affaire || '';
    form.querySelectorAll('input[name=participants]').forEach(function (c) { c.checked = (o.participants || []).indexOf(+c.value) >= 0; });
    form.querySelector('.portee').hidden = !(o.pk && o.repetition && !lecture);
    var s = form.querySelector('[data-suppr]'), ics = form.querySelector('[data-ics]');
    s.hidden = !o.pk || lecture; ics.hidden = !o.pk || !!o.masque;
    if (o.pk) {
      suppr.action = A.supprimer.replace('/0/', '/' + o.pk + '/');
      suppr.elements.occurrence.value = o.occurrence || '';
      ics.href = o.ics;
      s.onclick = function (e) {
        var serie = o.repetition && form.querySelector('input[name=portee][value=serie]').checked;
        suppr.elements.portee.value = o.repetition && !serie ? 'occurrence' : 'serie';
        if (!confirm(o.repetition ? (serie ? 'Supprimer toute la série ?' : 'Supprimer cette occurrence ?') : 'Supprimer cet événement ?')) e.preventDefault();
      };
    }
    lie(o);
    majVisibilite();
    if (typeof dlg.showModal === 'function') dlg.showModal(); else dlg.setAttribute('open', '');
    if (!lecture) setTimeout(function () { champ('titre').focus(); if (nouveau) champ('titre').select(); }, 30);
  }
  function fermer() { if (dlg.close) dlg.close(); else dlg.removeAttribute('open'); }
  dlg.querySelectorAll('[data-fermer]').forEach(function (b) { b.addEventListener('click', fermer); });
  dlg.addEventListener('click', function (e) { if (e.target === dlg) fermer(); });

  function nouveau(jour, heure, extra) {
    var d = new Date(jour + 'T' + (heure || '10:00') + ':00'), f = new Date(d.getTime() + 3600000);
    var o = {debut: isoLocal(d), fin: isoLocal(f), type: 'rdv'};
    for (var k in (extra || {})) o[k] = extra[k];
    ouvrir(o, true);
  }
  document.querySelectorAll('[data-nouveau]').forEach(function (b) {
    b.addEventListener('click', function () { nouveau(A.ref === ymd(new Date()) || A.vue !== 'jour' ? ymd(new Date()) : A.ref, prochaineDemiHeure()); });
  });
  function prochaineDemiHeure() { var n = new Date(); n.setMinutes(n.getMinutes() < 30 ? 30 : 60, 0, 0); return hm(n); }

  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-cle]');
    if (b && !b.dataset.glisse) { var o = OCCS[b.dataset.cle]; if (o) ouvrir(o, false); }
  });
  // Mois : clic dans une case vide.
  document.querySelectorAll('.cm-j').forEach(function (c) {
    c.addEventListener('click', function (e) { if (e.target === c) nouveau(c.dataset.jour, '10:00'); });
  });
  // Journée entière : clic dans la case.
  document.querySelectorAll('.cj').forEach(function (c) {
    c.addEventListener('click', function (e) { if (e.target === c) nouveau(c.dataset.jour, '00:00', {journee: true, fin: c.dataset.jour + 'T23:59:00'}); });
  });

  // ---- Grille horaire ----
  var cal = document.querySelector('.cal');
  if (cal) {
    var h0 = +cal.dataset.h0, h1 = +cal.dataset.h1, total = (h1 - h0) * 60;
    var minutesA = function (col, y) {
      var r = col.getBoundingClientRect(), m = (y - r.top) / r.height * total;
      return Math.max(0, Math.min(total - PAS, Math.round(m / PAS) * PAS));
    };
    var brut = function (col, y) { var r = col.getBoundingClientRect(); return (y - r.top) / r.height * total; };
    var versHeure = function (m) { var t = h0 * 60 + m; return deux(Math.floor(t / 60)) + ':' + deux(t % 60); };

    // Ligne de l'heure actuelle.
    var auj = cal.querySelector('.col.auj');
    if (auj) {
      var ligne = document.createElement('div'); ligne.className = 'maintenant'; ligne.setAttribute('aria-hidden', 'true'); auj.appendChild(ligne);
      var place = function () { var n = new Date(), m = (n.getHours() - h0) * 60 + n.getMinutes(); ligne.hidden = m < 0 || m > total; ligne.style.top = (m / total * 100) + '%'; };
      place(); setInterval(place, 60000);
    }

    // Clic dans un créneau vide : nouvel événement d'une heure, à la demi-heure.
    cal.querySelectorAll('.col').forEach(function (col) {
      col.addEventListener('click', function (e) {
        if (e.target !== col) return;
        var m = Math.floor(minutesA(col, e.clientY) / 30) * 30;
        nouveau(col.dataset.jour, versHeure(m));
      });
    });

    // Glisser pour déplacer, tirer la poignée pour la durée.
    var g = null;
    cal.addEventListener('pointerdown', function (e) {
      var ev = e.target.closest('.ev'); if (!ev || ev.classList.contains('masque') || e.button !== 0) return;
      var o = OCCS[ev.dataset.cle]; if (!o || o.modifiable === false) return;
      var col = ev.parentNode, d = local(o.debut), f = local(o.fin);
      g = {el: ev, o: o, col: col, x: e.clientX, y: e.clientY, bouge: false, taille: e.target.classList.contains('poignee'),
           debutMin: (d.getHours() - h0) * 60 + d.getMinutes(), duree: (f - d) / 60000,
           decal: minutesA(col, e.clientY) - ((d.getHours() - h0) * 60 + d.getMinutes())};
      g.decalFin = g.debutMin + g.duree - brut(col, e.clientY);
      ev.setPointerCapture(e.pointerId);
    });
    cal.addEventListener('pointermove', function (e) {
      if (!g) return;
      if (!g.bouge && Math.abs(e.clientX - g.x) + Math.abs(e.clientY - g.y) < 5) return;
      g.bouge = true; g.el.classList.add('glisse'); g.el.dataset.glisse = '1';
      if (g.taille) {
        var fin = Math.min(total, Math.round((brut(g.col, e.clientY) + g.decalFin) / PAS) * PAS);
        g.duree = Math.max(PAS, fin - g.debutMin);
        g.el.style.height = (g.duree / total * 100) + '%';
      } else {
        var cible = document.elementsFromPoint(e.clientX, e.clientY).find(function (x) { return x.classList && x.classList.contains('col'); });
        if (cible && cible !== g.el.parentNode) { cible.appendChild(g.el); }
        g.col = g.el.parentNode;
        g.nouveauDebut = Math.max(0, Math.min(total - PAS, minutesA(g.col, e.clientY) - g.decal));
        g.nouveauDebut = Math.round(g.nouveauDebut / PAS) * PAS;
        g.el.style.top = (g.nouveauDebut / total * 100) + '%';
        g.el.style.setProperty('--col', 0); g.el.style.setProperty('--nb', 1);
      }
      var deb = g.taille ? g.debutMin : (g.nouveauDebut === undefined ? g.debutMin : g.nouveauDebut);
      g.el.querySelector('.h').textContent = versHeure(deb) + ' – ' + versHeure(deb + g.duree);
    });
    var lacher = function () {
      if (!g) return;
      var x = g; g = null;
      if (!x.bouge) return;
      setTimeout(function () { delete x.el.dataset.glisse; }, 0);
      var debMin = x.taille ? x.debutMin : x.nouveauDebut, jour = x.col.dataset.jour;
      var d = new Date(jour + 'T' + versHeure(debMin) + ':00'), f = new Date(d.getTime() + x.duree * 60000);
      fetch(A.deplacer.replace('/0/', '/' + x.o.pk + '/'), {
        method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRFToken': A.csrf},
        body: JSON.stringify({debut: isoLocal(d), fin: isoLocal(f), origine: x.o.debut.slice(0, 19)})
      }).then(function (r) { return r.json().then(function (j) { return [r.ok, j]; }); })
        .then(function (rj) { sessionStorage.setItem('agenda-toast', rj[0] ? rj[1].message : rj[1].erreur); location.reload(); })
        .catch(function () { toast('Déplacement impossible : vérifiez la connexion.'); setTimeout(function () { location.reload(); }, 1500); });
    };
    cal.addEventListener('pointerup', lacher);
    cal.addEventListener('pointercancel', function () { if (g) { g = null; location.reload(); } });

    // Défiler la grille jusqu'à 8 h ou à l'heure actuelle.
    var corps = cal.querySelector('.cal-corps');
    if (corps && corps.scrollHeight > corps.clientHeight) {
      var n = new Date(), cibleH = auj ? Math.max(h0, n.getHours() - 1) : 8;
      corps.scrollTop = (cibleH - h0) / (h1 - h0) * corps.scrollHeight;
    }
  }

  try { var t = sessionStorage.getItem('agenda-toast'); if (t) { sessionStorage.removeItem('agenda-toast'); toast(t); } } catch (e) {}

  // ---- Raccourcis ----
  document.addEventListener('keydown', function (e) {
    if (dlg.open || e.ctrlKey || e.metaKey || e.altKey) return;
    var tag = (document.activeElement || {}).tagName || '';
    if (/INPUT|TEXTAREA|SELECT/.test(tag)) return;
    if (e.key === 'n' || e.key === 'N') { e.preventDefault(); document.querySelector('[data-nouveau]').click(); }
    else if (e.key === 't' || e.key === 'T') { var a = document.querySelectorAll('.agenda-actions nav')[0].children[1]; location.href = a.href; }
    else if (e.key === 'ArrowLeft') { location.href = document.querySelectorAll('.agenda-actions nav')[0].children[0].href; }
    else if (e.key === 'ArrowRight') { location.href = document.querySelectorAll('.agenda-actions nav')[0].children[2].href; }
  });

  // ---- Pré-remplissage : « Planifier un RDV » depuis une fiche ou une affaire ----
  if (PRE) {
    var dem = new Date(); dem.setDate(dem.getDate() + 1);
    var jour = A.ref > ymd(new Date()) ? A.ref : ymd(dem);
    nouveau(jour, '10:00', PRE);
  }
})();
