// Ransomware leak-site dashboard — reads everything from the local API (/api/*).
// No internet needed: d3 is bundled in vendor/.
(() => {
  const fmt = d3.format(',');
  const pct = d3.format('.1%');
  const sgn = d3.format('+.1%');
  const dayFmt = d3.utcFormat('%b %-d, %Y');
  const monthFmt = d3.utcFormat('%b %Y');
  const parseDay = (s) => new Date(String(s).slice(0, 10) + 'T00:00:00Z');
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const $ = (id) => document.getElementById(id);
  const tip = $('tip');

  // Fixed reference events drawn on the monthly chart (not data).
  const EVENTS = [['2024-02', 'Operation Cronos (LockBit takedown)', 'LockBit takedown']];

  const api = async (path) => {
    const r = await fetch('/api' + path);
    if (!r.ok) throw new Error(`${path} → HTTP ${r.status}`);
    return r.json();
  };

  const showTip = (ev, lines) => {
    tip.replaceChildren();
    lines.forEach(([cls, t]) => { const d = document.createElement('div'); d.className = cls; d.textContent = t; tip.appendChild(d); });
    tip.style.display = 'block';
    const w = tip.offsetWidth, h = tip.offsetHeight;
    tip.style.left = Math.max(4, Math.min(window.innerWidth - w - 4, ev.clientX + 12)) + 'px';
    tip.style.top = Math.max(4, ev.clientY - h - 10) + 'px';
  };
  const hideTip = () => { tip.style.display = 'none'; };
  const textW = (svg, s) => { const t = svg.append('text').attr('class', 'lab').text(s); const w = t.node().getComputedTextLength(); t.remove(); return w; };
  const cleanAxis = (g) => g.attr('font-size', null).attr('font-family', null).call(a => a.select('.domain').remove());
  const setText = (id, v) => { $(id).textContent = v; };
  const b = (txt) => { const el = document.createElement('b'); el.textContent = txt; return el; };

  let D = null;

  // ---------- header, KPIs ----------
  function drawHeader() {
    const { summary, yearly, quality, kinds, gy } = D;
    const peak = yearly.reduce((a, c) => c.victims > a.victims ? c : a);
    const prior = yearly.find(y => y.year === peak.year - 1);
    const leaderRows = gy.rows.filter(r => r.year === peak.year);
    const leader = leaderRows.length ? leaderRows.reduce((a, c) => c.victims > a.victims ? c : a) : null;
    const lede = $('lede'); lede.replaceChildren(
      b(fmt(summary.victims)), ' victims were posted to ransomware leak sites by ', b(fmt(summary.groups_with_posts)),
      ' groups between ', b(dayFmt(parseDay(summary.first_post))), ' and ', b(dayFmt(parseDay(summary.last_post))),
      '. Posting peaked in ', b(String(peak.year)), ' at ', b(fmt(peak.victims)),
      ...(leader ? [', when ', b(leader.group), ' led all groups with ', b(fmt(leader.victims))] : []), '.');

    setText('k-victims', fmt(summary.victims));
    setText('k-victims-sub', `after removing ${fmt(quality.duplicates_removed)} duplicates`);
    setText('k-groups', fmt(summary.groups_with_posts));
    setText('k-groups-sub', `${fmt(quality.captcha_groups)} hide their site behind a CAPTCHA`);
    setText('k-peak-lbl', `Peak year · ${peak.year}`);
    setText('k-peak', fmt(peak.victims));
    const sub = $('k-peak-sub'); sub.replaceChildren();
    if (prior) {
      const ch = (peak.victims - prior.victims) / prior.victims;
      const s = document.createElement('span'); s.className = ch > 0 ? 'up' : 'down'; s.textContent = sgn(ch);
      sub.append(s, ` vs ${prior.year}`);
    }
    const total = d3.sum(kinds, k => k.victims);
    const dom = kinds.find(k => k.kind === 'domain');
    setText('k-domain', dom ? pct(dom.victims / total) : '—');
    setText('k-multi', fmt(quality.multi_group_victims));

    const bd = quality.busiest_day;
    const last = parseDay(summary.last_post);
    const lastMonthEnd = new Date(Date.UTC(last.getUTCFullYear(), last.getUTCMonth() + 1, 0));
    let note = 'Counted by the day the crawler first saw the post, not the attack date.';
    if (D.backfill) {
      note += ` The busiest single day, ${dayFmt(parseDay(bd.day))} (${fmt(bd.victims)} posts from ${fmt(bd.groups)} groups), is far above normal and is most likely a crawler backfill (older posts stamped on one day), so read the trend from the month after it.`;
    }
    if (last < lastMonthEnd) note += ` The last month is partial: data stops on ${dayFmt(last)}.`;
    setText('monthly-note', note);
  }

  // ---------- monthly bars ----------
  function drawMonthly() {
    const box = $('monthly'); box.replaceChildren();
    const rows = D.monthly.map(d => ({ ...d, date: new Date(d.month + '-01T00:00:00Z') }));
    const backfillMonth = D.backfill ? D.quality.busiest_day.day.slice(0, 7) : null;
    const W = box.clientWidth, H = 260;
    const svg = d3.select(box).append('svg').attr('width', '100%').attr('viewBox', `0 0 ${W} ${H}`);
    const y = d3.scaleLinear([0, d3.max(rows, d => d.victims)], [H - 24, 18]).nice();
    const left = Math.ceil(textW(svg, fmt(y.domain()[1]))) + 10;
    const x = d3.scaleBand(rows.map(d => d.month), [left, W - 4]).padding(0.2);
    svg.append('g').attr('transform', `translate(${left},0)`)
      .call(d3.axisLeft(y).ticks(4).tickSize(-(W - left - 4)).tickFormat(fmt)).call(cleanAxis)
      .call(g => g.selectAll('text').attr('x', -8));
    const yearTicks = rows.filter(d => d.month.endsWith('-01')).map(d => d.month);
    svg.append('g').attr('transform', `translate(0,${H - 24})`)
      .call(d3.axisBottom(x).tickValues(yearTicks).tickFormat(m => m.slice(0, 4)).tickSize(0).tickPadding(8)).call(cleanAxis);
    const narrow = W < 640;
    const refs = [...(backfillMonth ? [[backfillMonth, 'Crawler backfill', 'Backfill']] : []), ...EVENTS];
    const placed = []; // [x0, x1, row] — staggers labels that would overlap
    const refG = svg.append('g'), refLabels = svg.append('g');
    refs.forEach(([m, label, short]) => {
      if (x(m) == null) return;
      const cx = x(m) + x.bandwidth() / 2;
      const t = refLabels.append('text').attr('class', 'lab').text(narrow && short ? short : label);
      const w = t.node().getComputedTextLength();
      const x0 = Math.min(W - w - 2, Math.max(left, cx + 4));
      let row = 0;
      while (placed.some(([a, b, r]) => r === row && x0 < b + 6 && x0 + w > a - 6)) row++;
      placed.push([x0, x0 + w, row]);
      t.attr('x', x0).attr('y', 10 + row * 14);
      refG.append('line').attr('x1', cx).attr('x2', cx).attr('y1', 14 + row * 14).attr('y2', H - 24)
        .attr('stroke', css('--ref')).attr('stroke-dasharray', '3 3');
    });
    svg.append('g').selectAll('rect').data(rows).join('rect')
      .attr('x', d => x(d.month)).attr('width', x.bandwidth())
      .attr('y', d => y(d.victims)).attr('height', d => y(0) - y(d.victims)).attr('rx', 2)
      .attr('fill', d => d.month === backfillMonth ? css('--barmuted') : css('--accent'))
      .on('mousemove', (ev, d) => showTip(ev, [['k', monthFmt(d.date)], ['v', `${fmt(d.victims)} victims`]]))
      .on('mouseleave', hideTip);
  }

  // ---------- top groups + active windows ----------
  function drawTop() {
    const rows = D.top.map(d => ({ ...d, first: parseDay(d.first_seen), last: parseDay(d.last_seen) }));
    const H = 420;
    const isLock = (g) => g.startsWith('lockbit');

    const box = $('topbars'); box.replaceChildren();
    const W = box.clientWidth;
    const svg = d3.select(box).append('svg').attr('width', '100%').attr('viewBox', `0 0 ${W} ${H}`);
    const left = Math.ceil(d3.max(rows, d => textW(svg, d.group))) + 10;
    const right = Math.ceil(textW(svg, fmt(d3.max(rows, d => d.victims)))) + 8;
    const x = d3.scaleLinear([0, d3.max(rows, d => d.victims)], [left, W - right]);
    const y = d3.scaleBand(rows.map(d => d.group), [0, H - 28]).padding(0.28);
    const g = svg.selectAll('g.r').data(rows).join('g');
    g.append('text').attr('class', 'lab').attr('x', left - 8).attr('y', d => y(d.group) + y.bandwidth() / 2)
      .attr('dy', '0.35em').attr('text-anchor', 'end').text(d => d.group);
    g.append('rect').attr('x', left).attr('y', d => y(d.group)).attr('height', y.bandwidth())
      .attr('width', d => Math.max(1, x(d.victims) - left)).attr('rx', 4)
      .attr('fill', d => isLock(d.group) ? css('--accent') : css('--barmuted'))
      .on('mousemove', (ev, d) => showTip(ev, [['k', d.group], ['v', `${fmt(d.victims)} victims · ${pct(d.share)} of all`]]))
      .on('mouseleave', hideTip);
    g.append('text').attr('class', 'lab').attr('x', d => x(d.victims) + 4).attr('y', d => y(d.group) + y.bandwidth() / 2)
      .attr('dy', '0.35em').text(d => fmt(d.victims));

    const sbox = $('spans'); sbox.replaceChildren();
    const SW = sbox.clientWidth;
    const ssvg = d3.select(sbox).append('svg').attr('width', '100%').attr('viewBox', `0 0 ${SW} ${H}`);
    const sl = Math.ceil(d3.max(rows, d => textW(ssvg, d.group))) + 10;
    const end = d3.utcMonth.offset(d3.utcMonth.floor(parseDay(D.summary.last_post)), 1);
    const xs = d3.scaleUtc([d3.utcYear.floor(d3.min(rows, d => d.first)), end], [sl, SW - 6]);
    ssvg.append('g').attr('transform', `translate(0,${H - 24})`)
      .call(d3.axisBottom(xs).ticks(d3.utcYear.every(1)).tickFormat(d3.utcFormat('%Y')).tickSize(-(H - 24)))
      .call(cleanAxis).call(a => a.selectAll('text').attr('dy', '1.2em'));
    const sg = ssvg.selectAll('g.r').data(rows).join('g');
    sg.append('text').attr('class', 'lab').attr('x', sl - 8).attr('y', d => y(d.group) + y.bandwidth() / 2)
      .attr('dy', '0.35em').attr('text-anchor', 'end').text(d => d.group);
    sg.append('rect').attr('x', d => xs(d.first)).attr('width', d => Math.max(4, xs(d.last) - xs(d.first)))
      .attr('y', d => y(d.group) + y.bandwidth() * 0.2).attr('height', y.bandwidth() * 0.6).attr('rx', 4)
      .attr('fill', d => isLock(d.group) ? css('--accent') : css('--accent2'))
      .on('mousemove', (ev, d) => showTip(ev, [['k', d.group], ['v', `${dayFmt(d.first)} → ${dayFmt(d.last)}`]]))
      .on('mouseleave', hideTip);
  }

  // ---------- heatmap ----------
  function drawHeat() {
    const box = $('heat'); box.replaceChildren();
    const { groups, years, rows } = D.gy;
    const lastYear = parseDay(D.summary.last_post).getUTCFullYear();
    const partial = parseDay(D.summary.last_post) < new Date(Date.UTC(lastYear, 11, 31));
    const W = box.clientWidth, cellH = 22, H = groups.length * cellH + 26;
    const svg = d3.select(box).append('svg').attr('width', '100%').attr('viewBox', `0 0 ${W} ${H}`);
    const left = Math.ceil(d3.max(groups, g => textW(svg, g))) + 12;
    const x = d3.scaleBand(years, [left, W]).padding(0.06);
    const y = d3.scaleBand(groups, [22, H]).padding(0.08);
    const max = d3.max(rows, d => d.victims);
    const c = d3.scaleSequential([0, max], d3.interpolateRgb(css('--panel'), css('--accent')));
    svg.selectAll('text.yr').data(years).join('text').attr('class', 'lab').attr('x', d => x(d) + x.bandwidth() / 2)
      .attr('y', 12).attr('text-anchor', 'middle')
      .text(d => d === lastYear && partial ? (x.bandwidth() > 90 ? `${d} (partial)` : `${d}*`) : String(d));
    svg.selectAll('text.gr').data(groups).join('text').attr('class', 'lab').attr('x', left - 8)
      .attr('y', d => y(d) + y.bandwidth() / 2).attr('dy', '0.35em').attr('text-anchor', 'end').text(d => d);
    const cell = svg.selectAll('g.c').data(rows).join('g')
      .on('mousemove', (ev, d) => showTip(ev, [['k', `${d.group} · ${d.year}`], ['v', `${fmt(d.victims)} victims`]]))
      .on('mouseleave', hideTip);
    cell.append('rect').attr('x', d => x(d.year)).attr('y', d => y(d.group)).attr('width', x.bandwidth())
      .attr('height', y.bandwidth()).attr('rx', 3).attr('fill', d => d.victims ? c(d.victims) : 'transparent')
      .attr('stroke', css('--grid'));
    cell.append('text').attr('x', d => x(d.year) + x.bandwidth() / 2).attr('y', d => y(d.group) + y.bandwidth() / 2)
      .attr('dy', '0.35em').attr('text-anchor', 'middle').style('font-size', '12px').style('font-variant-numeric', 'tabular-nums')
      .attr('fill', d => d.victims ? (d3.lab(c(d.victims)).l > 58 ? '#1f1f1d' : '#ffffff') : css('--fg'))
      .attr('fill-opacity', d => d.victims ? 1 : 0.35)
      .text(d => d.victims ? fmt(d.victims) : '·');
  }

  // ---------- year table, quality ----------
  function drawYears() {
    const tb = $('yeartable').querySelector('tbody'); tb.replaceChildren();
    const max = d3.max(D.yearly, r => r.victims);
    D.yearly.forEach(r => {
      const tr = tb.insertRow();
      tr.insertCell().textContent = String(r.year);
      const td = tr.insertCell(); const wrap = document.createElement('div'); wrap.className = 'inbar';
      const bar = document.createElement('span'); bar.className = 'bar' + (r.victims === max ? ' hi' : '');
      bar.style.width = (60 * r.victims / max) + '%';
      const t = document.createElement('span'); t.textContent = fmt(r.victims); wrap.append(bar, t); td.appendChild(wrap);
      const a = tr.insertCell(); a.className = 'num'; a.textContent = fmt(r.active_groups);
      const p = tr.insertCell(); p.className = 'num'; p.textContent = r.per_group == null ? '—' : d3.format(',.0f')(r.per_group);
    });
  }

  function drawQuality() {
    const kinds = D.kinds.filter(k => k.victims > 0);
    const tot = d3.sum(kinds, k => k.victims);
    const col = { org: css('--accent'), domain: css('--accent2') };
    const bar = $('kindbar'), leg = $('kindlegend'); bar.replaceChildren(); leg.replaceChildren();
    kinds.forEach(k => {
      const s = document.createElement('div'); s.style.width = (100 * k.victims / tot) + '%';
      s.style.background = col[k.kind] || css('--barmuted'); bar.appendChild(s);
      const item = document.createElement('span'); const i = document.createElement('i'); i.style.background = col[k.kind] || css('--barmuted');
      item.append(i, document.createTextNode(k.label + ' '), b(`${fmt(k.victims)} (${pct(k.victims / tot)})`)); leg.appendChild(item);
    });
    const q = D.quality, s = D.summary;
    const items = [
      ['Raw posts received', s.raw_posts], ['Duplicate posts removed', q.duplicates_removed], ['Posts rejected by validation', q.rejected],
      ['Victims claimed by 2+ groups', q.multi_group_victims], ['Group profiles in database', q.group_profiles],
      ['Groups needing JavaScript rendering to scrape', q.js_render_groups],
      ...(q.busiest_day ? [[`Busiest single day (${dayFmt(parseDay(q.busiest_day.day))})`, q.busiest_day.victims]] : []),
    ];
    const ul = $('qlist'); ul.replaceChildren();
    items.forEach(([label, v]) => {
      const li = document.createElement('li'); const a = document.createElement('span'); a.textContent = label;
      const c = document.createElement('span'); c.className = 'val'; c.textContent = fmt(v); li.append(a, c); ul.appendChild(li);
    });
  }

  // ---------- search ----------
  $('searchform').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const q = $('q').value.trim(); const tb = $('results').querySelector('tbody'); tb.replaceChildren();
    if (q.length < 2) return;
    try {
      const r = await api(`/search?q=${encodeURIComponent(q)}&size=100`);
      setText('search-note', `${fmt(r.results.length)} result${r.results.length === 1 ? '' : 's'} (newest first, up to 100) · search engine: ${r.engine}`);
      if (!r.results.length) { const tr = tb.insertRow(); const td = tr.insertCell(); td.colSpan = 4; td.className = 'empty'; td.textContent = 'No matches'; }
      r.results.forEach(x => {
        const tr = tb.insertRow();
        [x.discovered, x.title, x.group, x.website || ''].forEach(v => { tr.insertCell().textContent = v; });
      });
    } catch (e) { setText('search-note', 'Search failed: ' + e.message); }
  });

  // ---------- load ----------
  // Each chart draws independently, so one failing chart can't blank the others.
  const drawAll = () => {
    if (!D) return;
    const failed = [];
    [drawHeader, drawMonthly, drawTop, drawHeat, drawYears, drawQuality].forEach(fn => {
      try { fn(); } catch (e) { failed.push(fn.name); console.error(fn.name, e); }
    });
    if (failed.length) { const st = $('status'); st.textContent = 'Chart error in: ' + failed.join(', ') + ' (see browser console)'; st.classList.add('err'); }
  };

  (async () => {
    try {
      const [summary, monthly, yearly, top, gy, kinds, quality, health] = await Promise.all([
        api('/stats/summary'), api('/stats/monthly'), api('/stats/yearly'), api('/groups/top?limit=15'),
        api('/stats/group-year?top=12'), api('/stats/title-kinds'), api('/stats/quality'), api('/health')]);
      D = { summary, monthly, yearly, top, gy, kinds, quality };
      // A single day with >10x the typical daily volume is flagged as a likely crawler backfill.
      const typicalDay = (d3.median(monthly, m => m.victims) || 0) / 30;
      D.backfill = !!(quality.busiest_day && typicalDay && quality.busiest_day.victims > 10 * typicalDay);
      if (!summary.victims) { setText('lede', 'The database is empty. Run an ingest (see README.md), then reload.'); return; }
      const lastIngest = Object.entries(health.last_successful_ingest).map(([k, v]) => `${k} ${String(v).slice(0, 10)}`).join(', ');
      setText('status', `Database: ${health.db} · sources: ${summary.sources.join(', ')} · last ingest: ${lastIngest || 'never'}`);
    } catch (e) {
      const st = $('status'); st.textContent = 'Could not reach the local API: ' + e.message; st.classList.add('err');
      setText('lede', 'Start the server (start.ps1 on Windows, start.sh on macOS/Linux), then open http://localhost:8000.');
      return;
    }
    drawAll();
  })();

  let rt; window.addEventListener('resize', () => { clearTimeout(rt); rt = setTimeout(drawAll, 150); });
  window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', drawAll);
})();
