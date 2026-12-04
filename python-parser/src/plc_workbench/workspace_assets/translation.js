/* Local derived wording. Original source and engineering forms stay untouched. */
(() => {
  "use strict";
  const modes = new Set(["original", "english", "both"]);
  const modeOf = (result) => modes.has(result?.presentation_mode) ? result.presentation_mode : "original";
  const el = (tag, text, cls) => {
    const n = document.createElement(tag);
    if (text !== undefined) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  };
  // Local vectors also work on Windows installations without flag emoji fonts.
  function flag(language) {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('viewBox', '0 0 30 20');
    svg.setAttribute('class', 'translation-flag');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('focusable', 'false');
    const shape = (tag, attributes) => {
      const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
      Object.entries(attributes).forEach(([key, value]) => node.setAttribute(key, value));
      svg.append(node);
    };
    if (language === 'original') {
      shape('rect', {width: 30, height: 20, fill: '#fff'});
      shape('rect', {width: 10, height: 20, fill: '#002654'});
      shape('rect', {x: 20, width: 10, height: 20, fill: '#ed2939'});
    } else {
      svg.setAttribute('viewBox', '0 0 40 20');
      shape('rect', {width: 40, height: 20, fill: '#fff'});
      shape('rect', {width: 10, height: 20, fill: '#d80621'});
      shape('rect', {x: 30, width: 10, height: 20, fill: '#d80621'});
      shape('path', {d: 'M20 3L21.2 5.5L22.2 5L21.7 8.6L24.1 6.8L24.4 8.2L26.5 7.8L25.8 10.2L26.8 10.8L22.1 14.6L22.5 16L20.4 15.6V18H19.6V15.6L17.5 16L17.9 14.6L13.2 10.8L14.2 10.2L13.5 7.8L15.6 8.2L15.9 6.8L18.3 8.6L17.8 5L18.8 5.5Z', fill: '#d80621'});
    }
    return svg;
  }

  function renderProse(root, original, entry, mode = "original") {
    root.replaceChildren();
    if (!root.className.split(" ").includes("translation-prose-root")) root.className += " translation-prose-root";
    if (!original) return;
    const source = el("div", original, "source-comment translation-original");
    if (!modes.has(mode) || mode === "original") {
      root.append(source);
      return;
    }
    const english = el("div", undefined, "translation-english");
    const available = ["translated", "needs_review"].includes(entry?.status)
      && entry.failed !== true && typeof entry.text === 'string' && entry.text.trim();
    const caption = el('span', '', 'translation-caption');
    if (available) {
      const text = el("div", entry.text, "source-comment");
      if (entry.status === 'translated') text.lang = "en";
      english.append(text);
      caption.textContent = entry.interrupted === true ? 'Saved wording · retry interrupted'
        : entry.last_attempt_failed === true ? 'Saved wording · latest retry failed'
        : entry.partial === true ? 'English partial · untranslated portions kept in original wording'
        : entry.unchanged === true ? 'Wording unchanged · saved locally'
        : entry.status === 'needs_review' ? 'English wording · review required' : 'English · review wording';
    } else {
      // Missing wording must not hide the comment behind another disclosure.
      english.append(source);
      caption.textContent = entry?.interrupted === true ? 'Original shown · translation interrupted, retry manually'
        : entry?.failed === true ? 'Original shown · English unavailable, attempt saved'
        : 'Original shown · English not ready';
      caption.className += ' translation-gap';
    }
    caption.title = entry?.warning || (available ? 'Compare translated wording with the original source.' : 'English wording is not ready. The original remains visible.');
    english.append(caption);
    if (!available) {
      root.append(english);
    } else if (mode === "both") {
      const originalBlock = el("div", undefined, "translation-original-block");
      originalBlock.append(el("strong", "Original wording"), source);
      root.append(originalBlock, english);
    } else {
      const originalBlock = el("details", undefined, "translation-original-disclosure");
      originalBlock.append(el("summary", "Original wording"), source);
      root.append(english, originalBlock);
    }
  }

  function duration(seconds) {
    if (!Number.isFinite(seconds) || seconds < 0) return null;
    const total = Math.round(seconds);
    if (total < 60) return `${total}s`;
    const minutes = Math.floor(total / 60);
    return minutes < 60 ? `${minutes}m ${total % 60}s` : `${Math.floor(minutes / 60)}h ${minutes % 60}m`;
  }

  function mount(container, api, onChange = () => {}, shortcuts = null) {
    const title = el("strong", "Source language");
    const label = el("p", "Display comments and descriptions", 'translation-label');
    const mode = el('div', undefined, 'translation-mode');
    const languageButtons = [];
    function addLanguageButtons(root, compact = false) {
      root.setAttribute('role', 'group');
      root.setAttribute('aria-label', 'Source language');
      for (const [value, code, name] of [['original', 'FR', 'French'], ['english', 'EN', 'English']]) {
        const button = el('button', undefined, `translation-language translation-choice-${value}`);
        button.type = 'button';
        button.setAttribute('aria-label', name);
        button.title = name === 'French' ? 'French — source wording, including any mixed-language text' : 'English — locally translated wording';
        button.append(flag(value), el('strong', code));
        if (!compact) button.append(el('span', name));
        button.addEventListener('click', () => configure(value, value !== 'original'));
        languageButtons.push({value, button, compact}); root.append(button);
      }
    }
    addLanguageButtons(mode);
    if (shortcuts) addLanguageButtons(shortcuts, true);
    const both = el('button', 'Show both languages', 'translation-both');
    both.type = 'button';
    both.addEventListener('click', () => configure(modeOf(last) === 'both' ? 'english' : 'both', true));
    languageButtons.push({value: 'both', button: both, compact: false});
    // Both footer flags are active for bilingual display; either selects that
    // single language through this same controller and request guard.
    const paintMode = value => languageButtons.forEach(control => control.button.setAttribute('aria-pressed',
      String(control.value === value || (control.compact && value === 'both'))));
    paintMode('original');
    const status = el("p", "Checking local translation setup…", "translation-status");
    status.setAttribute("role", "status");
    status.setAttribute("aria-live", "polite");
    const coverage = el("p", "", "translation-coverage");
    coverage.hidden = true;
    const prepare = el("button", "Prepare all English", "translation-prepare");
    prepare.type = "button";
    prepare.disabled = true;
    const retry = el("button", "Retry incomplete translations", "translation-retry");
    retry.type = "button";
    retry.hidden = true;
    const retryStatus = el("button", "Retry status", "translation-retry-status");
    retryStatus.type = "button";
    retryStatus.hidden = true;
    const report = el("a", "Open analysis report", "translation-report");
    report.href = "/analysis?language=original";
    report.target = "_blank";
    report.rel = "noopener";
    const help = el("details");
    const coverageDetails = el("p", "", "translation-coverage-details");
    coverageDetails.hidden = true;
    help.append(el("summary", "How English analysis works"),
      coverageDetails,
      el("p", "Prepare all English translates every available comment and description in this imported L5X analysis on this PC. The first pass can take several minutes. You can keep reviewing or switch to FR / French while preparation continues. No full parser rerun is needed."),
      el("p", "FR / French shows source wording, including any English or mixed-language comments already present. EN / English shows accepted translations and retains original portions where translation is unavailable, with a visible note. Show both languages keeps complete versions together. Names, addresses, logic, and saved review decisions stay as entered. Retry incomplete translations retries partial, unavailable, interrupted and unchanged wording; complete cached translations are reused."),
      el("p", "Every attempted text is saved locally, including partial results and original wording retained after a failed attempt. These are not pending work and do not restart automatically. New or changed wording is prepared separately; changing the model or translation rules starts a new cache version. Wording that already was English may correctly remain unchanged. Review translations against their originals; abbreviations and mixed-language comments may need correction."),
      el("p", "Review packages include saved English where available. Reviewers do not need to install translation software. Ask the project coordinator to prepare missing wording before sending an updated package; the original remains available meanwhile."),
      el("p", "The coordinator sets up the optional French-to-English model using the project's translation setup guide. Preparation runs locally without an internet connection after setup and does not send comments anywhere. The analysis report follows your selected language; reopen it to include newly prepared wording."));
    container.append(title, label, mode, both, status, coverage, prepare, retry, retryStatus, report, help);
    let current = null, last = null, timer = null, serial = 0, stopped = false, configuring = false;
    let consecutiveErrors = 0;

    function paint(result) {
      const previous = last;
      last = result;
      consecutiveErrors = 0;
      retryStatus.hidden = true;
      paintMode(modeOf(result));
      const running = result.state === "running";
      prepare.disabled = configuring || running || !result.available || !result.run_id;
      retry.hidden = !result.available || running || !(result.failed || result.partial || result.interrupted || result.unchanged || result.retry_failed || result.state === "error");
      const total = Number(result.total || 0), completed = Number(result.completed || 0);
      const remaining = Math.max(0, total - completed);
      const counts = `${completed} / ${total} unique texts`;
      const notes = [result.cached ? `${result.cached} reused from before this pass` : "", remaining ? `${remaining} pending` : "",
        result.new_texts ? `${result.new_texts} new this pass` : "", result.retry_texts ? `${result.retry_texts} explicitly retried` : "",
        result.needs_review ? `${result.needs_review} need wording review` : "", result.partial ? `${result.partial} partial` : "",
        result.failed ? `${result.failed} unavailable` : "", result.interrupted ? `${result.interrupted} interrupted` : "",
        result.retry_failed ? `${result.retry_failed} retries failed; saved wording retained` : "",
        result.unchanged ? `${result.unchanged} wording unchanged` : ""].filter(Boolean);
      const elapsed = duration(result.elapsed_seconds), eta = duration(result.remaining_seconds);
      const timing = [elapsed && `elapsed ${elapsed}`, running && (eta ? `about ${eta} remaining` : "estimating remaining time")].filter(Boolean);
      status.textContent = !result.available ? result.message || "Install the local translation model to prepare English."
        : running ? `Preparing English locally · ${counts}${notes.length ? " · " + notes.join(" · ") : ""}${timing.length ? " · " + timing.join(" · ") : ""}. You can keep reviewing.`
        : result.state === "error" ? result.message || "Translation stopped. Retry incomplete translations to continue."
        : result.state === "complete" ? `Pass complete · ${counts}${notes.length ? " · " + notes.join(" · ") : ""}${elapsed ? " · elapsed " + elapsed : ""}. All results are saved, including incomplete wording; nothing will retry automatically.`
        : "Choose Prepare all English to translate this imported analysis once. Original wording is always retained.";
      const catalog = result.catalog_coverage;
      if (catalog && typeof catalog === "object") {
        const kinds = {comment: "comments", description: "descriptions", text_box: "text boxes", structured_text_comment: "separate code comments"};
        const parts = Object.entries(catalog.by_kind || {}).map(([key, count]) => `${count} ${kinds[key] || key.replaceAll("_", " ")}`);
        coverage.textContent = `${catalog.annotations || 0} source annotations · ${catalog.unique_texts || 0} unique texts.`;
        coverageDetails.textContent = parts.length ? "Coverage: " + parts.join(", ") + "." : "";
        if (Array.isArray(result.limitations) && result.limitations.length)
          coverageDetails.textContent += " " + result.limitations.join(" ");
      } else {
        coverage.textContent = typeof catalog === "string" ? catalog : "";
        coverageDetails.textContent = "";
      }
      coverage.hidden = !coverage.textContent;
      coverageDetails.hidden = !coverageDetails.textContent;
      const partial = remaining > 0 || Boolean(result.failed || result.needs_review);
      report.href = "/analysis?language=" + modeOf(result);
      report.textContent = modeOf(result) === "original" ? "Open French analysis report"
        : `Open ${modeOf(result) === "english" ? "English" : "both-language"} analysis report${partial ? " (wording gaps marked)" : ""}`;
      clearTimeout(timer);
      // Presentation is independent of preparation: Original never stops a job.
      timer = !stopped && running ? setTimeout(refresh, 1200) : null;
      if (previous && (modeOf(previous) !== modeOf(result) || previous.write_generation !== result.write_generation || previous.run_id !== result.run_id))
        onChange({ presentation_mode: modeOf(result), write_generation: result.write_generation, run_id: result.run_id });
    }
    function paintFields(result, selection) {
      for (const [key, output] of selection.outputs) {
        let value = result.fields?.[key];
        if (!value) value = {warning: !result.available ? result.message
          : result.state === "running" ? "This wording is queued while the whole source is prepared. It appears when the batch reaches this text; you can keep reviewing."
          : selection.historical ? "No saved English version for this earlier source. Open Original wording to inspect it."
          : "English wording is not ready. Open Original wording to inspect the source."};
        selection.entries.set(key, value);
        const signature = JSON.stringify([modeOf(result), value]);
        // Preserve expanded original disclosures during unrelated batch updates.
        if (selection.signatures.get(key) === signature) continue;
        selection.signatures.set(key, signature);
        renderProse(output, selection.source[key], value, modeOf(result));
      }
    }
    async function refresh() {
      if (stopped || configuring || !container.isConnected) { clearTimeout(timer); return; }
      clearTimeout(timer);
      const request = ++serial;
      const selection = current?.root.isConnected ? current : null;
      const query = new URLSearchParams();
      if (selection) {
        query.set("source_id", selection.id);
        if (selection.run) query.set("run_id", selection.run);
      }
      try {
        const result = await api("/api/translation" + (query.size ? "?" + query : ""));
        if (request !== serial || stopped || !container.isConnected) return;
        paint(result);
        if (selection && selection === current && selection.root.isConnected) paintFields(result, selection);
      } catch (error) {
        if (request !== serial || stopped || !container.isConnected) return;
        consecutiveErrors += 1;
        const autoRetry = consecutiveErrors <= 3;
        const recovery = autoRetry ? "Retrying status in 5 seconds." : "Use Retry status to reconnect.";
        status.textContent = "Translation status connection interrupted. " + error.message + " " + recovery;
        retryStatus.hidden = false;
        if (selection && selection === current && selection.root.isConnected && modeOf(last) !== "original") {
          for (const [key, output] of selection.outputs) {
            const saved = selection.entries.get(key);
            if (saved?.status === "translated" || saved?.status === "needs_review") continue;
            const warning = {warning: "Live translation status is interrupted; completion cannot be checked yet. " + recovery + " The original wording is still available."};
            selection.signatures.set(key, JSON.stringify([modeOf(last), warning]));
            renderProse(output, selection.source[key], warning, modeOf(last));
          }
        }
        clearTimeout(timer);
        timer = autoRetry ? setTimeout(refresh, 5000) : null;
      }
    }
    async function configure(selectedMode, prepareAll = false, retryMissing = false) {
      if (!last || configuring) return;
      configuring = true;
      languageButtons.forEach(({button}) => { button.disabled = true; });
      prepare.disabled = retry.disabled = true;
      const request = ++serial;
      clearTimeout(timer);
      try {
        const result = await api("/api/translation", { presentation_mode: selectedMode, prepare: prepareAll, run_id: last.run_id, retry: retryMissing });
        if (stopped || request !== serial) return;
        paint(result);
      } catch (error) {
        if (stopped || request !== serial) return;
        paintMode(modeOf(last));
        status.textContent = error.message;
      } finally {
        configuring = false;
        languageButtons.forEach(({button}) => { button.disabled = false; });
        retry.disabled = false;
        prepare.disabled = !last?.available || !last?.run_id || last?.state === "running";
      }
      // A failed POST may still have reached the server. Re-read status rather
      // than repeating the mutation, and restore polling for any running job.
      if (!stopped && request === serial) await refresh();
    }
    prepare.addEventListener("click", () => configure(modeOf(last), true));
    retry.addEventListener("click", () => configure(modeOf(last), true, true));
    retryStatus.addEventListener("click", () => { consecutiveErrors = 0; return refresh(); });
    return {
      refresh,
      mode: () => modeOf(last),
      show(root, data) {
        const outputs = new Map();
        for (const key of ["comment", "description"]) {
          if (!data.source[key]) continue;
          const block = el("div", undefined, "translation-pair");
          const output = el("div", undefined, "translation-prose");
          block.append(el("strong", key === "comment" ? "Source comment" : "Source description"), output);
          root.append(block);
          renderProse(output, data.source[key], data.wording?.[key], modeOf(last));
          outputs.set(key, output);
        }
        current = { root, id: data.source.id, run: data.run_id, historical: data.historical, source: data.source, outputs, signatures: new Map(),
          entries: new Map(Object.entries(data.wording || {})) };
        refresh();
      },
      destroy() { stopped = true; ++serial; clearTimeout(timer); },
    };
  }
  window.PLCTranslation = { mount, renderProse };
})();
