/* Client-side filters and sort for the collection index. Reads search-index.json. */
(function () {
  'use strict';
  var data = [];
  var peopleOpts = [];
  var $ = function (s) { return document.querySelector(s); };
  var list = $('#doc-list');
  var countEl = $('#results-count');
  var q = $('#q'), sort = $('#sort');
  var county = $('#filter-county'), typ = $('#filter-type'), person = $('#filter-person');
  var place = $('#filter-place'), status = $('#filter-status'), enslaved = $('#filter-enslaved');
  var eraBtns = [];

  function esc(v) {
    return String(v == null ? '' : v).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  function unique(key) {
    var s = {};
    data.forEach(function (d) {
      (d[key] || []).forEach(function (v) { if (v) s[v] = true; });
    });
    return Object.keys(s).sort();
  }
  function fillSelect(el, values, label) {
    if (!el) return;
    el.innerHTML = '';
    var o = document.createElement('option'); o.value = ''; o.textContent = 'All ' + label; el.appendChild(o);
    values.forEach(function (v) {
      var opt = document.createElement('option'); opt.value = v; opt.textContent = v; el.appendChild(opt);
    });
  }

  function activeEras() {
    var on = eraBtns.filter(function (b) { return b.getAttribute('aria-pressed') === 'true'; });
    return on.map(function (b) { return b.getAttribute('data-era'); });
  }

  function matches(d) {
    var query = (q && q.value || '').trim().toLowerCase();
    if (query) {
      var blob = [d.title, d.id, d.date, d.type, d.notes, (d.people || []).join(' '), (d.places || []).join(' '), (d.counties || []).join(' ')].join(' ').toLowerCase();
      if (blob.indexOf(query) === -1) return false;
    }
    var eras = activeEras();
    if (eras.length && eras.indexOf(d.era_id || '') === -1) return false;
    if (county && county.value && (d.counties || []).indexOf(county.value) === -1) return false;
    if (typ && typ.value && d.type !== typ.value) return false;
    if (person && person.value && (d.people || []).indexOf(person.value) === -1) return false;
    if (place && place.value && (d.places || []).indexOf(place.value) === -1) return false;
    if (status && status.value && d.status !== status.value) return false;
    if (enslaved && enslaved.checked && !d.has_enslaved) return false;
    return true;
  }

  function sorted(rows) {
    var key = sort && sort.value || 'date';
    var copy = rows.slice();
    copy.sort(function (a, b) {
      if (key === 'title') return (a.title || '').localeCompare(b.title || '');
      if (key === 'type') return (a.type || '').localeCompare(b.type || '') || (a.title || '').localeCompare(b.title || '');
      if (key === 'id') return (a.id || '').localeCompare(b.id || '');
      // date: dated first (same rule as the catalog), then undated
      var ad = /^\d{4}/.test(a.date_sortable || '') ? a.date_sortable : '9999';
      var bd = /^\d{4}/.test(b.date_sortable || '') ? b.date_sortable : '9999';
      if (ad !== bd) return ad < bd ? -1 : 1;
      return (a.title || '').localeCompare(b.title || '');
    });
    return copy;
  }

  /* Every matching document is listed (no cap). Thumbnails use loading="lazy" and decoding="async",
     with width/height attributes so unloaded images reserve their space. */
  function render() {
    if (!list) return;
    var rows = sorted(data.filter(matches));
    if (countEl) countEl.textContent = rows.length + ' of ' + data.length + ' documents';
    if (!rows.length) {
      list.innerHTML = '<li class="no-results">No documents match these filters.</li>';
      return;
    }
    var html = [];
    rows.forEach(function (d) {
      var thumb;
      if (d.thumb) {
        var dims = (d.thumb_w && d.thumb_h) ? ' width="' + d.thumb_w + '" height="' + d.thumb_h + '"' : ' width="96" height="120"';
        thumb = '<img class="index-thumb no-invert" src="' + esc(d.thumb) + '" alt=""' + dims + ' loading="lazy" decoding="async">';
      } else {
        thumb = '<div class="index-thumb placeholder-scan">No scan</div>';
      }
      var enslavedTag = d.has_enslaved ? ' <span class="enslaved-tag">Enslaved people named</span>' : '';
      html.push('<li><a class="doc-card" href="' + esc(d.href) + '">' +
        thumb +
        '<div><h2>' + esc(d.title) + '</h2>' +
        '<div class="meta">' + esc(d.date || 'Date not recorded') +
        (d.era ? ' · ' + esc(d.era) : '') +
        (d.type ? ' · ' + esc(d.type) : '') +
        ' · <span class="status-label ' + esc(d.status || 'draft') + '">' + esc(d.status_label || d.status || 'draft') + '</span>' +
        enslavedTag + '</div>' +
        '<div class="muted">' + esc((d.counties || []).join(', ')) + (d.people && d.people.length ? ' · ' + esc(d.people.slice(0, 3).join('; ')) : '') + '</div>' +
        '</div></a></li>');
    });
    list.innerHTML = html.join('');
  }

  function bind() {
    eraBtns = Array.prototype.slice.call(document.querySelectorAll('.era-chip'));
    eraBtns.forEach(function (b) {
      b.addEventListener('click', function () {
        b.setAttribute('aria-pressed', b.getAttribute('aria-pressed') === 'true' ? 'false' : 'true');
        render();
      });
    });
    [q, sort, county, typ, person, place, status].forEach(function (el) {
      if (el) el.addEventListener('input', render);
      if (el) el.addEventListener('change', render);
    });
    if (enslaved) enslaved.addEventListener('change', render);
  }

  fetch('search-index.json').then(function (r) { return r.json(); }).then(function (j) {
    data = j.documents || j;
    fillSelect(county, unique('counties'), 'counties');
    fillSelect(typ, data.map(function (d) { return d.type; }).filter(Boolean).sort().filter(function (v, i, a) { return a.indexOf(v) === i; }), 'types');
    fillSelect(place, unique('places'), 'places');
    peopleOpts = j.people || [];
    if (peopleOpts.length) {
      fillSelect(person, peopleOpts.map(function (p) { return p.value; }), 'people');
      // Replace visible labels with "Surname, Given" while keeping the original name as the value.
      if (person) {
        Array.prototype.slice.call(person.options).forEach(function (opt) {
          if (!opt.value) return;
          for (var i = 0; i < peopleOpts.length; i++) {
            if (peopleOpts[i].value === opt.value) { opt.textContent = peopleOpts[i].label || opt.value; break; }
          }
        });
      }
    } else {
      fillSelect(person, unique('people'), 'people');
    }
    bind();
    render();
  }).catch(function () {
    if (countEl) countEl.textContent = 'Could not load the search index.';
  });
})();
