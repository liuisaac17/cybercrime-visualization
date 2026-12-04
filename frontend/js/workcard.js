// What the reader sees while a page loads (App.loading). Three honest rules:
//  * a render that finishes quickly shows nothing at all;
//  * after 400ms the page dims (so it is clear the old content is on its way out);
//  * after 1000ms a "work card" lists the real stages as they happen: the server was asked, how many answers have come back
//    of how many were asked for, and the drawing. No invented steps, no timers that advance by themselves, no fake percentages.
// Once the dim or the card is on screen it stays at least 500ms, so it never flashes; finished content is never held back.
// The first time a page is opened, grey blocks shaped like its panels fill the card's space (and only if motion is welcome).
App.loading = (() => {
  const { h, $, fmt } = App;
  const DIM_AFTER = 400, CARD_AFTER = 1000, HOLD = 500;
  let cur = null;

  function clear(job) {
    if (!job) return;
    job.timers.forEach(clearTimeout);
    job.timers = [];
  }
  function remove() {
    document.body.classList.remove("loading");
    $("#main")?.classList.remove("stale");
    const el = $("#work");
    if (el) { el.classList.add("hidden"); el.replaceChildren(); }
  }

  /** Begin tracking one render. `fresh`: the view changed (a page opened, not the same page re-drawn for a new window). */
  function start({ title, fresh }) {
    if (cur) { clear(cur); if (cur.shown) remove(); }
    const job = {
      title, fresh, requests: 0, answered: 0, drawn: false, finished: false, timers: [], dimAt: 0, cardAt: 0, shown: false, parts: null,
      req() { this.requests++; paint(this); },
      res() { this.answered++; paint(this); },
      finish(ok = true) {
        this.finished = true;
        this.drawn = ok;
        clear(this);
        if (!this.shown) return;
        paint(this);
        const left = Math.max(0, Math.max(this.dimAt, this.cardAt) + HOLD - performance.now());
        this.timers.push(setTimeout(() => { if (cur === this) { remove(); this.shown = false; } }, left));
      },
    };
    cur = job;
    job.timers.push(setTimeout(() => {
      job.shown = true; job.dimAt = performance.now();
      document.body.classList.add("loading");
    }, DIM_AFTER));
    job.timers.push(setTimeout(() => { job.shown = true; job.cardAt = performance.now(); card(job); }, CARD_AFTER));
    return job;
  }

  // Two shapes. A view change (another page, sub-tab or detail): the old page is hidden and the card takes the column where
  // <main> starts, with the skeleton under it. The same page drawn again (a new window or filter): no skeleton, just a one-line
  // strip with the rail, in main's top padding, over nothing; the page is dimmed below it. The card never covers visible old content.
  function card(job) {
    const el = $("#work");
    if (!el || job.finished) return;
    const meta = App.meta;
    const rail = h("i");
    const parts = { rail, card: null };
    if (job.fresh) {
      const step = (text) => h("li", {}, h("span", { class: "wmark", "aria-hidden": "true" }), h("span", { text }));
      Object.assign(parts, { ask: step("Asking the local server"), got: step("Answers received"), draw: step("Drawing the charts") });
      const facts = meta && meta.claims ? `${fmt.int(meta.claims)} claims${meta.news && meta.news.stories ? ` and ${fmt.int(meta.news.stories)} stories` : ""} in the database` : "";
      const skeleton = App.motion.ok()
        ? h("div", { class: "work-skel", "aria-hidden": "true" }, h("i", { class: "skel wide" }), h("i", { class: "skel" }), h("i", { class: "skel" }))
        : null;
      parts.card = h("div", { class: "work-card" },
        h("p", { class: "work-title", text: `Loading ${job.title}` }),
        h("ol", { class: "work-steps" }, parts.ask, parts.got, parts.draw),
        h("div", { class: "work-rail", "aria-hidden": "true" }, rail),
        facts ? h("p", { class: "work-facts", text: facts }) : null, skeleton);
      $("#main")?.classList.add("stale");              // no animation: the old page is simply not there any more
    } else {
      parts.line = h("p", { class: "work-line" });
      parts.card = h("div", { class: "work-card strip" }, parts.line, h("div", { class: "work-rail", "aria-hidden": "true" }, rail));
    }
    job.parts = parts;
    el.replaceChildren(parts.card);
    el.classList.remove("hidden");
    paint(job);
  }

  function paint(job) {
    const p = job.parts;
    if (!p || cur !== job) return;
    if (p.line) p.line.textContent = `Loading ${job.title} · Answers received ${job.answered} of ${job.requests}`;
    else {
      p.ask.classList.toggle("done", job.answered > 0 || job.drawn);
      p.got.lastChild.textContent = `Answers received: ${job.answered} of ${job.requests}`;
      p.got.classList.toggle("done", job.requests > 0 && job.answered >= job.requests);
      p.draw.classList.toggle("done", job.drawn);
    }
    // goal gradient: an endowed 8% at the start, then the real share of the work that is done (the +1 is the drawing)
    const share = (job.answered + (job.drawn ? 1 : 0)) / (job.requests + 1);
    p.rail.style.width = `${Math.max(8, Math.round(share * 100))}%`;
  }

  return { start };
})();
