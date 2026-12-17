/* Tableau de bord : options des graphiques, ordre, largeur, widgets masqués. Enregistré par personne. */
(function () {
  'use strict';
  var T = window.TDB, tdb = document.getElementById('tdb'), barre = document.querySelector('.tdb-edition'), bouton = document.getElementById('perso');
  var dispo = JSON.parse(document.getElementById('disposition').textContent);
  function w(id) { return dispo.find(function (x) { return x.id === id; }); }

  function enregistrer(apres) {
    return fetch(T.url, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRFToken': T.csrf}, body: JSON.stringify({widgets: dispo})})
      .then(function (r) { return r.json(); }).then(function (j) { if (j.widgets) dispo = j.widgets; if (apres) apres(); });
  }
  // Recharge un widget (ou toute la grille) sans recharger la page.
  function rafraichir(id) {
    return fetch(location.href, {headers: {'X-Requested-With': 'fetch'}}).then(function (r) { return r.text(); }).then(function (html) {
      var doc = new DOMParser().parseFromString(html, 'text/html');
      if (id) {
        var neuf = doc.querySelector('.widget[data-id="' + id + '"]'), ancien = tdb.querySelector('.widget[data-id="' + id + '"]');
        if (neuf && ancien) { ancien.replaceWith(neuf); neuf.classList.add('maj'); }
      } else { location.reload(); }
    });
  }
  function ordreDepuisDom() {
    var vus = [].map.call(tdb.querySelectorAll('.widget'), function (s) { return s.dataset.id; });
    dispo.sort(function (a, b) {
      var ia = vus.indexOf(a.id), ib = vus.indexOf(b.id);
      return (ia < 0 ? 999 : ia) - (ib < 0 ? 999 : ib);
    });
  }

  // Options d'un graphique : barres / courbe, année précédente, budget…
  tdb.addEventListener('click', function (e) {
    var b = e.target.closest('[data-opt]'); if (!b) return;
    var s = b.closest('.widget'), x = w(s.dataset.id);
    x.options[b.dataset.opt] = b.dataset.val;
    s.classList.add('charge');
    enregistrer(function () { rafraichir(s.dataset.id); });
  });

  // Mode personnalisation.
  function mode(actif) {
    tdb.classList.toggle('edition', actif); barre.hidden = !actif; bouton.setAttribute('aria-pressed', actif ? 'true' : 'false');
    bouton.textContent = actif ? 'Terminer' : 'Personnaliser';
    tdb.querySelectorAll('.widget').forEach(function (s) { s.draggable = actif; });
  }
  bouton.addEventListener('click', function () { mode(bouton.getAttribute('aria-pressed') !== 'true'); });
  barre.querySelector('[data-terminer]').addEventListener('click', function () { mode(false); bouton.focus(); });
  barre.querySelector('[data-retablir]').addEventListener('click', function () {
    if (!confirm('Revenir à la disposition par défaut ?')) return;
    fetch(T.url, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRFToken': T.csrf}, body: JSON.stringify({retablir: true})}).then(function () { location.reload(); });
  });
  barre.querySelectorAll('[data-ajouter]').forEach(function (b) {
    b.addEventListener('click', function () {
      var x = w(b.dataset.ajouter); x.visible = true;
      dispo.splice(dispo.indexOf(x), 1); dispo.push(x);
      try { sessionStorage.setItem('tdb-edition', '1'); } catch (e) {}
      enregistrer(function () { location.reload(); });
    });
  });
  try { if (sessionStorage.getItem('tdb-edition')) { sessionStorage.removeItem('tdb-edition'); mode(true); } } catch (e) {}

  tdb.addEventListener('click', function (e) {
    var s = e.target.closest('.widget'); if (!s || !tdb.classList.contains('edition')) return;
    var x = w(s.dataset.id);
    if (e.target.closest('[data-monter]') && s.previousElementSibling) { s.parentNode.insertBefore(s, s.previousElementSibling); e.target.focus(); }
    else if (e.target.closest('[data-descendre]') && s.nextElementSibling) { s.parentNode.insertBefore(s.nextElementSibling, s); e.target.focus(); }
    else if (e.target.closest('[data-taille]')) {
      x.taille = x.taille === 2 ? 1 : 2; s.classList.toggle('large', x.taille === 2);
      e.target.textContent = x.taille === 2 ? 'Demi-largeur' : 'Pleine largeur';
    } else if (e.target.closest('[data-masquer]')) {
      x.visible = false;
      try { sessionStorage.setItem('tdb-edition', '1'); } catch (err) {}
      enregistrer(function () { location.reload(); }); return;
    } else return;
    ordreDepuisDom(); enregistrer();
  });

  // Glisser-déposer pour réordonner.
  var tire = null;
  tdb.addEventListener('dragstart', function (e) { tire = e.target.closest('.widget'); if (!tire) return; tire.classList.add('tire'); e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', tire.dataset.id); });
  tdb.addEventListener('dragover', function (e) {
    if (!tire) return; e.preventDefault();
    var cible = e.target.closest('.widget'); if (!cible || cible === tire) return;
    var r = cible.getBoundingClientRect(), apres = (e.clientY - r.top) / r.height > 0.5 || ((e.clientX - r.left) / r.width > 0.5 && Math.abs(e.clientY - (r.top + r.height / 2)) < r.height / 4);
    cible.parentNode.insertBefore(tire, apres ? cible.nextSibling : cible);
  });
  tdb.addEventListener('dragend', function () { if (!tire) return; tire.classList.remove('tire'); tire = null; ordreDepuisDom(); enregistrer(); });
})();
