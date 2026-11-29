(() => {
  const cfg = window.APP_CONFIG || {
    maxQueryLength: 600,
    currentYear: new Date().getFullYear(),
    searchEndpoint: "/api/search",
    syncStatusEndpoint: "/api/sync-status",
    actasEndpoint: "/api/actas",
  };

  // Elementos de búsqueda
  const form = document.getElementById("searchForm");
  const queryInput = document.getElementById("queryInput");
  const queryError = document.getElementById("queryError");
  const queryCounter = document.getElementById("queryCounter");
  const yearFilter = document.getElementById("yearFilter");
  const modeFilter = document.getElementById("modeFilter");
  const limitFilter = document.getElementById("limitFilter");
  const btnSearch = document.getElementById("btnSearch");
  const syncBanner = document.getElementById("syncBanner");
  const autoSyncText = document.getElementById("autoSyncText");
  const resultsHeader = document.getElementById("resultsHeader");
  const resultsSummary = document.getElementById("resultsSummary");
  const resultsTiming = document.getElementById("resultsTiming");
  const resultsContainer = document.getElementById("resultsContainer");

  // Elementos de pestañas
  const tabButtons = document.querySelectorAll(".tab-btn");
  const tabPanels = document.querySelectorAll(".tab-panel");
  const tabCountActas = document.getElementById("tabCountActas");

  // Elementos de índice de documentos
  const docIndexSearch = document.getElementById("docIndexSearch");
  const docIndexContainer = document.getElementById("docIndexContainer");

  let lastKnownActasCount = Number(document.getElementById("statActas")?.textContent || 0);

  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text == null ? "" : String(text);
    return div.innerHTML;
  }

  function showBanner(message, isError = false) {
    syncBanner.classList.remove("hidden", "banner-error");
    if (isError) syncBanner.classList.add("banner-error");
    syncBanner.textContent = message;
  }

  function setFieldError(inputEl, errorEl, message) {
    if (!message) {
      errorEl.textContent = "";
      inputEl.classList.remove("input-invalid");
      inputEl.removeAttribute("aria-invalid");
    } else {
      errorEl.textContent = message;
      inputEl.classList.add("input-invalid");
      inputEl.setAttribute("aria-invalid", "true");
    }
  }

  function refreshDashboardMetrics(stats, years) {
    if (stats) {
      document.getElementById("statActas").textContent = stats.total_actas;
      document.getElementById("statPages").textContent = stats.total_pages;
      const activeYr = stats.active_year || cfg.currentYear;
      if (autoSyncText) {
        autoSyncText.textContent = `Monitoreo Automático · Año ${activeYr}`;
      }
      document.getElementById("statModes").innerHTML = `
        <span class="badge badge-year">Año ${escapeHtml(activeYr)}</span>
        <span class="badge badge-native">${stats.native_count} Nativo</span>
        <span class="badge badge-hybrid">${stats.hybrid_count} Híbrido</span>
        <span class="badge badge-ocr">${stats.ocr_count} OCR</span>
      `;
    }

    if (Array.isArray(years)) {
      const currentVal = yearFilter.value;
      const breakdown = stats?.years_breakdown || {};
      yearFilter.innerHTML =
        `<option value="">Todos los años (${years.length})</option>` +
        years
          .map((y) => {
            const cnt = breakdown[y] ?? breakdown[String(y)];
            const suffix = cnt != null ? ` (${cnt})` : "";
            return `<option value="${y}">${y}${suffix}</option>`;
          })
          .join("");
      if (years.map(String).includes(currentVal)) {
        yearFilter.value = currentVal;
      }
    }
  }

  function resetSearchIdleView(stats) {
    resultsHeader.classList.add("hidden");
    const totalActas = stats ? stats.total_actas : 0;
    const totalPages = stats ? stats.total_pages : 0;
    const activeYr = stats?.active_year || cfg.currentYear;
    if (totalActas === 0) {
      resultsContainer.innerHTML = `
        <div class="empty-state">
          <h2>Sincronizando repositorio institucional en segundo plano...</h2>
          <p>
            El sistema está recopilando automáticamente todos los años del historial del H. Consejo Divisional de Ingeniería (2000–2023) y monitoreando el año vigente (<strong>${escapeHtml(activeYr)}</strong>).
          </p>
        </div>
      `;
    } else {
      resultsContainer.innerHTML = `
        <div class="empty-state">
          <h2>Listo para buscar en ${totalActas} actas (${totalPages} páginas)</h2>
          <p>
            Escribe cualquier término o párrafo de hasta ${cfg.maxQueryLength} caracteres. Cada resultado abrirá el PDF directamente en la página exacta mediante <code>#page=N</code>.
          </p>
        </div>
      `;
    }
  }

  // Navegación entre pestañas
  tabButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      const targetId = btn.getAttribute("data-tab");
      tabButtons.forEach((b) => b.classList.remove("active"));
      tabPanels.forEach((p) => p.classList.add("hidden"));

      btn.classList.add("active");
      const targetPanel = document.getElementById(targetId);
      if (targetPanel) targetPanel.classList.remove("hidden");
    });
  });

  function updateCounter() {
    const len = queryInput.value.length;
    queryCounter.textContent = `${len} / ${cfg.maxQueryLength}`;
    if (len > cfg.maxQueryLength) {
      setFieldError(queryInput, queryError, `Máximo permitido: ${cfg.maxQueryLength} caracteres.`);
    } else if (queryError.textContent && len >= 2) {
      setFieldError(queryInput, queryError, "");
    }
  }

  function highlightSnippet(snippet, terms) {
    let safe = escapeHtml(snippet);
    if (!Array.isArray(terms) || terms.length === 0) return safe;

    const cleanTerms = [...new Set(terms)]
      .filter((t) => t && t.length >= 2)
      .sort((a, b) => b.length - a.length);

    for (const term of cleanTerms) {
      const escapedTerm = term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      const regex = new RegExp(`(${escapedTerm})`, "gi");
      safe = safe.replace(regex, "<mark>$1</mark>");
    }
    return safe;
  }

  function renderExtractionBadge(method) {
    if (method === "ocr") {
      return '<span class="badge badge-ocr" title="Texto extraído mediante Tesseract OCR">OCR</span>';
    }
    if (method === "hybrid") {
      return '<span class="badge badge-hybrid" title="Documento con texto nativo y OCR">Híbrido</span>';
    }
    return '<span class="badge badge-native" title="Texto nativo digital del PDF">Texto Nativo</span>';
  }

  function renderResults(data) {
    resultsHeader.classList.remove("hidden");
    resultsSummary.textContent = `Se encontraron ${data.total_matches} coincidencia(s) para "${data.query}"`;
    resultsTiming.textContent = `${data.elapsed_ms} ms`;

    if (!data.results || data.results.length === 0) {
      resultsContainer.innerHTML = `
        <div class="empty-state">
          <h2>Sin coincidencias para esta búsqueda</h2>
          <p>Intenta con otras palabras clave o cambia los filtros de año y método de extracción.</p>
        </div>
      `;
      return;
    }

    resultsContainer.innerHTML = data.results
      .map((item) => {
        const yearText = item.year ? `Año ${escapeHtml(item.year)}` : "Año no especificado";
        const highlighted = highlightSnippet(item.snippet, item.matched_terms);
        return `
          <article class="result-card">
            <div class="result-top">
              <h3 class="result-title">
                <a href="${escapeHtml(item.pdf_url)}" target="_blank" rel="noopener noreferrer">
                  ${escapeHtml(item.title)}
                </a>
              </h3>
              <div class="result-badges">
                ${item.year ? `<span class="badge badge-year">Año ${escapeHtml(item.year)}</span>` : ""}
                ${renderExtractionBadge(item.extraction_method)}
                <span class="score-pill">Relevancia: ${escapeHtml(item.score)}%</span>
              </div>
            </div>
            <div class="result-meta">
              ${yearText} · ${escapeHtml(item.session_type)} · Página <strong>${escapeHtml(item.page_number)}</strong> de ${escapeHtml(item.total_pages)} · Archivo: <code>${escapeHtml(item.filename)}</code>
            </div>
            <p class="result-snippet">${highlighted}</p>
            <div class="result-actions">
              <a class="page-link-btn" href="${escapeHtml(item.pdf_url)}" target="_blank" rel="noopener noreferrer">
                Abrir página ${escapeHtml(item.page_number)} del PDF (#page=${escapeHtml(item.page_number)})
              </a>
            </div>
          </article>
        `;
      })
      .join("");
  }

  function renderActasIndex(actas) {
    if (tabCountActas) tabCountActas.textContent = actas.length;
    if (!actas || actas.length === 0) {
      docIndexContainer.innerHTML = `
        <div class="empty-state">
          <h2>Recopilando actas automáticamente...</h2>
          <p>El índice se actualizará automáticamente en cuanto finalice la descarga e indexado inicial.</p>
        </div>
      `;
      return;
    }

    docIndexContainer.innerHTML = actas
      .map((doc) => {
        const searchData = `${doc.title} ${doc.filename} ${doc.year || ""} ${doc.session_type}`.toLowerCase();
        const yearText = doc.year ? `Año ${escapeHtml(doc.year)}` : "Año no especificado";
        return `
          <article class="doc-item" data-search="${escapeHtml(searchData)}">
            <div class="doc-item-main">
              <div class="doc-item-title-row">
                <h3 class="doc-item-title">
                  <a href="${escapeHtml(doc.pdf_url)}" target="_blank" rel="noopener noreferrer">
                    ${escapeHtml(doc.title)}
                  </a>
                </h3>
                ${doc.year ? `<span class="badge badge-year">Año ${escapeHtml(doc.year)}</span>` : ""}
                ${renderExtractionBadge(doc.extraction_mode)}
              </div>
              <div class="doc-item-meta">
                <span>${yearText}</span>
                <span>· ${escapeHtml(doc.session_type)}</span>
                <span>· <strong>${escapeHtml(doc.total_pages)}</strong> página(s)</span>
                <span>· Archivo: <code>${escapeHtml(doc.filename)}</code></span>
              </div>
            </div>
            <div class="doc-item-actions">
              <a class="page-link-btn" href="${escapeHtml(doc.pdf_url)}" target="_blank" rel="noopener noreferrer">
                Abrir PDF
              </a>
              <button type="button" class="btn btn-danger-outline btn-delete-acta" data-id="${escapeHtml(doc.id)}">
                Eliminar
              </button>
            </div>
          </article>
        `;
      })
      .join("");

    filterDocIndex();
  }

  function filterDocIndex() {
    if (!docIndexSearch) return;
    const term = docIndexSearch.value.trim().toLowerCase();
    const items = docIndexContainer.querySelectorAll(".doc-item");
    items.forEach((item) => {
      const hay = item.getAttribute("data-search") || "";
      item.classList.toggle("hidden", term !== "" && !hay.includes(term));
    });
  }

  async function executeSearch(e) {
    if (e) e.preventDefault();

    const raw = queryInput.value.trim();
    if (!raw) {
      setFieldError(queryInput, queryError, "Escribe al menos una palabra clave para realizar la búsqueda.");
      queryInput.focus();
      return;
    }
    if (raw.length > cfg.maxQueryLength) {
      setFieldError(queryInput, queryError, `La consulta supera el límite de ${cfg.maxQueryLength} caracteres.`);
      queryInput.focus();
      return;
    }

    setFieldError(queryInput, queryError, "");
    btnSearch.disabled = true;
    btnSearch.textContent = "Buscando...";

    const params = new URLSearchParams({
      q: raw,
      year: yearFilter.value,
      mode: modeFilter.value,
      limit: limitFilter.value,
    });

    try {
      const resp = await fetch(`${cfg.searchEndpoint}?${params.toString()}`);
      const payload = await resp.json();
      if (!resp.ok || !payload.ok) {
        setFieldError(queryInput, queryError, payload.error || "No se pudo procesar la consulta.");
        return;
      }
      renderResults(payload);
    } catch (err) {
      setFieldError(queryInput, queryError, "Error de conexión con el servidor Flask.");
    } finally {
      btnSearch.disabled = false;
      btnSearch.textContent = "Buscar";
    }
  }

  async function pollBackgroundSyncStatus() {
    try {
      const resp = await fetch(cfg.syncStatusEndpoint);
      const data = await resp.json();
      if (!resp.ok || !data.ok) return;

      const currentCount = Number(data.stats?.total_actas || 0);
      if (currentCount !== lastKnownActasCount) {
        lastKnownActasCount = currentCount;
        refreshDashboardMetrics(data.stats, data.years);
        if (Array.isArray(data.actas)) {
          renderActasIndex(data.actas);
        }
        if (resultsHeader.classList.contains("hidden")) {
          resetSearchIdleView(data.stats);
        }
      }
    } catch (err) {
      // Silencioso en segundo plano
    }
  }

  if (docIndexContainer) {
    docIndexContainer.addEventListener("click", async (e) => {
      const btn = e.target.closest(".btn-delete-acta");
      if (!btn) return;

      const id = btn.getAttribute("data-id");
      if (!btn.classList.contains("confirming")) {
        btn.classList.add("confirming");
        btn.textContent = "¿Confirmar eliminar?";
        setTimeout(() => {
          if (btn.isConnected && btn.classList.contains("confirming")) {
            btn.classList.remove("confirming");
            btn.textContent = "Eliminar";
          }
        }, 4000);
        return;
      }

      btn.disabled = true;
      btn.textContent = "Eliminando...";

      try {
        const resp = await fetch(`${cfg.actasEndpoint}/${encodeURIComponent(id)}`, {
          method: "DELETE",
        });
        const data = await resp.json();
        if (!resp.ok || !data.ok) {
          showBanner(data.error || "No se pudo eliminar el documento.", true);
          btn.disabled = false;
          btn.classList.remove("confirming");
          btn.textContent = "Eliminar";
          return;
        }

        lastKnownActasCount = Number(data.stats?.total_actas || 0);
        if (Array.isArray(data.actas)) {
          renderActasIndex(data.actas);
        }
        refreshDashboardMetrics(data.stats, data.years);
        resetSearchIdleView(data.stats);

        const deletedInfo = data.deleted_acta || {};
        showBanner(
          `Documento "${deletedInfo.title || deletedInfo.filename}" eliminado del índice y del almacenamiento local.`
        );
      } catch (err) {
        showBanner("Error de red al eliminar el documento.", true);
        btn.disabled = false;
        btn.classList.remove("confirming");
        btn.textContent = "Eliminar";
      }
    });
  }

  if (docIndexSearch) {
    docIndexSearch.addEventListener("input", filterDocIndex);
  }

  queryInput.addEventListener("input", updateCounter);
  queryInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      executeSearch();
    }
  });
  form.addEventListener("submit", executeSearch);

  [yearFilter, modeFilter, limitFilter].forEach((el) => {
    el.addEventListener("change", () => {
      if (queryInput.value.trim().length >= 2) {
        executeSearch();
      }
    });
  });

  updateCounter();
  setInterval(pollBackgroundSyncStatus, 15000);
})();
