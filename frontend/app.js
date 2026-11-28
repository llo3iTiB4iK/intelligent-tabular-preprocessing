import { escapeHtml, stepSchemas, stepFields, readPlan, columnValue, renameRows, categoryRows, fillRows, sortDirections, columnSuggestions } from "./plan-editor.js";
import { mountColumnSelects, updateColumnOptions } from "./column-select.js";

(() => {
  const $ = (selector) => document.querySelector(selector);
  const input = $("#fileInput");
  const dropZone = $("#dropZone");
  const importOptions = $("#importOptions");
  const separatorInput = $("#separatorInput");
  const customSeparatorField = $("#customSeparatorField");
  const customSeparatorInput = $("#customSeparatorInput");
  const sqliteTableNameInput = $("#sqliteTableNameInput");
  const decimalInput = $("#decimalInput");
  const thousandsInput = $("#thousandsInput");
  const sheetModeInput = $("#sheetModeInput");
  const sheetNameInput = $("#sheetNameInput");
  const uploadSelectedButton = $("#uploadSelectedButton");
  const requestInput = $("#requestInput");
  const analysisTaskInput = $("#analysisTaskInput");
  const targetColumnInput = $("#targetColumnInput");
  const planButton = $("#planButton");
  const applyButton = $("#applyButton");
  const draftSteps = $("#draftSteps");
  const operationSelect = $("#operationSelect");
  const sourceMount = $("#sourceMount");
  const uploadError = $("#uploadError");
  const planError = $("#planError");
  const results = $("#results");
  const planList = $("#planList");
  const resultMetadata = $("#resultMetadata");
  const downloadButton = $("#downloadButton");
  const downloadError = $("#downloadError");
  const reportButton = $("#reportButton");
  const reportError = $("#reportError");
  const outputReportContext = $("#outputReportContext");
  const inputReportButton = $("#inputReportButton");
  const inputReportError = $("#inputReportError");
  const reportSettings = $("#reportSettings");
  const conversationStatus = $("#conversationStatus");
  const clearConversationButton = $("#clearConversationButton");
  const reportBasicStatsInput = $("#reportBasicStatsInput");
  const reportVisualizationsInput = $("#reportVisualizationsInput");
  const reportDpiInput = $("#reportDpiInput");
  const reportThemeInput = $("#reportThemeInput");
  const reportShowTimeInput = $("#reportShowTimeInput");
  const libraryList = $("#libraryList");
  const libraryMessage = $("#libraryMessage");

  // Keep dataset references and small working contexts in this browser only.
  const libraryKey = "dataset-prep-library";
  let library = { version: 1, active: { sourceId: null, resultId: null }, entries: [] };
  let source = null;
  let selectedFile = null;
  let prepared = null;
  let lastResult = null;
  let draft = [];
  let conversation = [];
  let operations = null;
  let undoHistory = [];
  let previousPlanContext = null;
  let typingGroup = null;
  let typingTimer = null;
  let busy = { upload: false, plan: false, apply: false, download: false, report: false, delete: false };
  const undoHistoryLimit = 30;
  let conversationMessageLimit = 32_000;

  function copy(value) {
    return JSON.parse(JSON.stringify(value));
  }

  function selectedPlanContext() {
    return {
      analysis_task: analysisTaskInput.value || null,
      target_col: targetColumnInput.value || null
    };
  }

  function recordUndo(group = null, context = selectedPlanContext()) {
    if (group && group === typingGroup) {
      clearTimeout(typingTimer);
      typingTimer = window.setTimeout(() => { typingGroup = null; }, 700);
      return;
    }
    clearTimeout(typingTimer);
    const snapshot = { steps: copy(draft), ...copy(context) };
    if (JSON.stringify(snapshot) !== JSON.stringify(undoHistory.at(-1))) {
      undoHistory.push(snapshot);
      if (undoHistory.length > undoHistoryLimit) undoHistory.shift();
    }
    typingGroup = group;
    if (group) typingTimer = window.setTimeout(() => {
      if (typingGroup === group) typingGroup = null;
    }, 700);
    $("#undoButton").disabled = !undoHistory.length;
  }

  function undoDraft() {
    typingGroup = null;
    clearTimeout(typingTimer);
    if (!undoHistory.length || busy.plan || busy.apply) return;
    const snapshot = undoHistory.pop();
    draft = snapshot.steps;
    analysisTaskInput.value = snapshot.analysis_task || "";
    targetColumnInput.value = snapshot.target_col || "";
    previousPlanContext = selectedPlanContext();
    renderTargetOptions();
    saveSession();
    renderDraft();
  }

  function enabledIndices() {
    return draft.flatMap((item, index) => item.enabled === false ? [] : [index]);
  }

  function replaceEnabledPlan(existing, generated) {
    let next = 0;
    const merged = [];
    for (const item of existing) {
      if (item.enabled === false) merged.push(item);
      else if (next < generated.length) merged.push(generated[next++]);
    }
    return merged.concat(generated.slice(next));
  }

  function currentInputs() {
    return { request: requestInput.value.trim() };
  }

  function currentPlan(steps) {
    return { ...selectedPlanContext(), steps };
  }

  function conversationProblem() {
    if (!Array.isArray(conversation) || conversation.length % 2 !== 0) {
      return "Saved conversation history is invalid. Clear it before generating another plan.";
    }
    for (let index = 0; index < conversation.length; index++) {
      const message = conversation[index];
      if (message?.role !== (index % 2 === 0 ? "user" : "assistant")
          || typeof message.content !== "string" || !message.content.trim()
          || message.content.length > conversationMessageLimit) {
        return "Saved conversation history is invalid. Clear it before generating another plan.";
      }
    }
    return "";
  }

  function updateConversationStatus() {
    const problem = conversationProblem();
    const turns = Array.isArray(conversation) ? Math.floor(conversation.length / 2) : 0;
    conversationStatus.textContent = problem || `Conversation: ${turns} ${turns === 1 ? "turn" : "turns"}`;
    clearConversationButton.disabled = (Array.isArray(conversation) && conversation.length === 0)
      || busy.plan || busy.apply || busy.delete;
  }

  function datasetEntry(dataset) {
    return library.entries.find((entry) => entry.id === dataset?.id);
  }

  function registerDataset(dataset, { name, sourceId = null, addedAt } = {}) {
    if (!dataset?.id || !dataset?.key) return null;
    let entry = datasetEntry(dataset);
    if (!entry) {
      entry = {
        id: dataset.id,
        key: dataset.key,
        name: name || dataset.file?.name || dataset.name || "Dataset",
        file: dataset.file ? { name: dataset.file.name, size: dataset.file.size ?? null } : null,
        metadata: dataset.metadata || {},
        addedAt: addedAt || new Date().toISOString(),
        sourceId,
        resultId: null,
        context: { draft: [], inputs: {}, history: [], resultId: null },
        applied: null
      };
      library.entries.push(entry);
    } else {
      entry.key = dataset.key;
      entry.metadata = dataset.metadata || entry.metadata || {};
      if (name) entry.name = name;
      if (dataset.file) entry.file = { name: dataset.file.name, size: dataset.file.size ?? null };
      if (sourceId !== null) entry.sourceId = sourceId;
      if (addedAt && !entry.addedAt) entry.addedAt = addedAt;
    }
    return entry;
  }

  function datasetFromEntry(entry) {
    if (!entry) return null;
    return {
      id: entry.id,
      key: entry.key,
      metadata: entry.metadata || {},
      file: entry.file || { name: entry.name || "Dataset", size: null },
      name: entry.name
    };
  }

  function resultFromEntry(entry) {
    if (!entry?.applied) return null;
    return {
      dataset_id: entry.sourceId || undefined,
      new_dataset_id: entry.id,
      new_dataset_access_key: entry.key,
      metadata: entry.metadata || {},
      target_col: entry.applied.target_col,
      plan: {
        analysis_task: entry.applied.inputs?.analysis_task || null,
        target_col: entry.applied.inputs?.target_col || null,
        steps: entry.applied.plan || []
      },
      request: entry.applied.inputs?.request || ""
    };
  }

  function renderLibrary() {
    if (!library.entries.length) {
      libraryList.innerHTML = '<p class="library-empty">No datasets yet. Upload a table to add it here.</p>';
      return;
    }
    const activeIds = new Set([library.active.sourceId, library.active.resultId].filter(Boolean));
    libraryList.innerHTML = library.entries.map((entry) => {
      const parent = datasetEntry({ id: entry.sourceId });
      const relation = entry.sourceId
        ? `Prepared from ${parent?.name || "a deleted source"}`
        : entry.resultId ? "Source table" : "Uploaded dataset";
      const date = new Date(entry.addedAt);
      const added = Number.isNaN(date.getTime()) ? "Date unavailable" : date.toLocaleDateString();
      const metadata = entry.metadata || {};
      const rows = Number(metadata.num_rows ?? 0).toLocaleString();
      const columns = Number(metadata.num_columns ?? Object.keys(metadata.columns || {}).length).toLocaleString();
      const active = activeIds.has(entry.id);
      return `<article class="library-entry${active ? " is-active" : ""}" data-entry="${escapeHtml(entry.id)}">
        <div>
          <div class="library-entry-name">${escapeHtml(entry.name || "Dataset")}</div>
          <div class="library-entry-details">${rows} rows · ${columns} columns · Added ${escapeHtml(added)} · ${escapeHtml(relation)}</div>
        </div>
        <div class="library-entry-actions">
          <button type="button" data-library-action="open" data-id="${escapeHtml(entry.id)}">Open</button>
          <button class="delete-button" type="button" data-library-action="delete" data-id="${escapeHtml(entry.id)}">Delete permanently</button>
        </div>
      </article>`;
    }).join("");
  }

  function saveSession() {
    try {
      if (source) {
        const entry = registerDataset(source);
        const resultEntry = lastResult ? registerDataset({
          id: lastResult.new_dataset_id,
          key: lastResult.new_dataset_access_key,
          metadata: lastResult.metadata
        }, {
          name: `${source.name || source.file?.name || "Dataset"} (prepared)`,
          sourceId: source.id
        }) : null;
        entry.resultId = resultEntry?.id || null;
        entry.context = {
          draft: copy(draft),
          inputs: { ...currentInputs(), ...selectedPlanContext() },
          history: copy(conversation),
          resultId: resultEntry?.id || null
        };
        if (resultEntry) resultEntry.applied = {
          plan: copy(lastResult.plan?.steps || []),
          inputs: {
            request: lastResult.request || "",
            analysis_task: lastResult.plan?.analysis_task || null,
            target_col: lastResult.plan?.target_col || null
          },
          target_col: lastResult.target_col
        };
      }
      library.active = {
        sourceId: source?.id || null,
        resultId: lastResult?.new_dataset_id || null
      };
      localStorage.setItem(libraryKey, JSON.stringify(library));
      renderLibrary();
    } catch (error) {
      showMessage(libraryMessage, "Browser storage is unavailable. Dataset access and working context may not persist.");
    }
  }

  const formatBytes = (size) => {
    if (size < 1024) return `${size} B`;
    if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
    return `${(size / (1024 * 1024)).toFixed(1)} MB`;
  };

  function clearMessage(node) {
    node.hidden = true;
    node.textContent = "";
    node.classList.remove("success");
  }

  function showMessage(node, text, success = false) {
    node.textContent = text;
    node.hidden = false;
    node.classList.toggle("success", success);
  }

  function clearImportSelection() {
    selectedFile = null;
    importOptions.hidden = true;
    $("#delimitedOptions").hidden = true;
    $("#excelOptions").hidden = true;
    $("#sqliteOptions").hidden = true;
    $("#numberOptions").hidden = true;
    $("#customSeparatorField").hidden = true;
    separatorInput.value = "";
    customSeparatorInput.value = "";
    decimalInput.value = "";
    thousandsInput.value = "";
    sheetModeInput.value = "name";
    sheetNameInput.value = "";
    sqliteTableNameInput.value = "";
    uploadSelectedButton.disabled = false;
  }

  function selectFile(file) {
    if (!file || busy.upload || busy.plan || busy.apply || busy.delete) return;
    clearMessage(uploadError);
    const extension = file.name.split(".").pop().toLowerCase();
    if (!["csv", "tsv", "xls", "xlsx", "db", "sqlite", "sqlite3"].includes(extension)) {
      clearImportSelection();
      return uploadFile(file);
    }

    selectedFile = file;
    separatorInput.value = "";
    customSeparatorInput.value = "";
    decimalInput.value = "";
    thousandsInput.value = "";
    sheetModeInput.value = "name";
    sheetNameInput.value = "";
    sqliteTableNameInput.value = "";
    $("#selectedFileName").textContent = file.name;
    $("#delimitedOptions").hidden = !["csv", "tsv"].includes(extension);
    $("#excelOptions").hidden = !["xls", "xlsx"].includes(extension);
    $("#sqliteOptions").hidden = !["db", "sqlite", "sqlite3"].includes(extension);
    $("#numberOptions").hidden = ["db", "sqlite", "sqlite3"].includes(extension);
    customSeparatorField.hidden = true;
    uploadSelectedButton.disabled = false;
    importOptions.hidden = false;
    input.value = "";
  }

  function loadingOptions() {
    const options = {};
    const extension = selectedFile.name.split(".").pop().toLowerCase();
    if (["db", "sqlite", "sqlite3"].includes(extension)) {
      if (!sqliteTableNameInput.value) {
        throw new Error("Enter the exact SQLite table name before uploading.");
      }
      options.table_name = sqliteTableNameInput.value;
      return options;
    }
    if (["csv", "tsv"].includes(extension)) {
      const separator = separatorInput.value === "custom"
        ? customSeparatorInput.value : separatorInput.value;
      if (separatorInput.value === "custom" && Array.from(separator).length !== 1) {
        throw new Error("Enter exactly one character for the custom separator.");
      }
      if (separator) options.separator = separator;
    }
    if (decimalInput.value) options.decimal = decimalInput.value;
    if (thousandsInput.value) options.thousands = thousandsInput.value;
    if (["xls", "xlsx"].includes(extension) && sheetNameInput.value !== "") {
      if (sheetModeInput.value === "index") {
        if (!/^\d+$/.test(sheetNameInput.value)) {
          throw new Error("Enter a zero-based whole number for the sheet index.");
        }
        options.sheet_name = Number(sheetNameInput.value);
      } else {
        options.sheet_name = sheetNameInput.value;
      }
    }
    return options;
  }

  function clearFieldErrors() {
    draftSteps.querySelectorAll(".inline-error").forEach((node) => node.remove());
    draftSteps.querySelectorAll(".field-error, .step-error").forEach((node) => {
      node.classList.remove("field-error", "step-error");
      node.removeAttribute("aria-invalid");
      node.removeAttribute("aria-describedby");
    });
  }

  function showPlanError(message, submittedIndices = enabledIndices()) {
    clearFieldErrors();
    showMessage(planError, message);
    const local = message.match(/^Step (\d+)(?:,\s*([a-z_]+))?:/i);
    const api = message.match(/body\.(?:steps|current_plan(?:\.steps)?)\.(\d+)((?:\.[a-z_\d]+)*)/i);
    const visibleIndex = local ? Number(local[1]) - 1
      : api ? submittedIndices[Number(api[1])] : undefined;
    if (visibleIndex === undefined) return;
    const step = draftSteps.querySelector(`[data-step="${visibleIndex}"]`);
    if (!step) return;
    step.classList.add("step-error");
    const field = local?.[2] || (local ? message.match(/:\s*([a-z_]+) is required/)?.[1] : null)
      || api?.[2]?.split(".").find((part) => part in (operations?.[draft[visibleIndex]?.step.operation]?.properties || {}));
    const selector = field === "mapping" ? ".rename-editor"
      : field === "categories" ? '[data-structured="categories"]'
        : field === "value" ? ".fill-editor"
          : field === "ascending" ? ".sort-directions"
            : field ? `[data-field="${field}"]` : null;
    const control = selector ? step.querySelector(selector) : null;
    const errorText = document.createElement("small");
    errorText.className = "inline-error";
    errorText.textContent = message;
    errorText.id = `step-error-${visibleIndex}`;
    if (control) {
      control.classList.add("field-error");
      control.setAttribute("aria-invalid", "true");
      control.setAttribute("aria-describedby", errorText.id);
      (control.closest("label") || control.parentElement).append(errorText);
      control.closest("details")?.setAttribute("open", "");
      control.scrollIntoView({ block: "center", behavior: "smooth" });
      control.focus?.();
    } else {
      step.append(errorText);
      step.scrollIntoView({ block: "center", behavior: "smooth" });
    }
  }

  async function usefulError(response) {
    if (response.status === 404) {
      resetAll();
      return "The saved dataset is no longer available. Upload the table again.";
    }
    let message = `Request failed (${response.status}).`;
    try {
      const body = await response.clone().json();
      const detail = body?.detail ?? body?.message;
      if (typeof detail === "string") message = detail;
      else if (Array.isArray(detail)) {
        message = detail.map((error) => `${(error.loc || []).join(".")}: ${error.msg}`).join(" · ");
      }
      else if (detail && typeof detail === "object") {
        message = detail.details || detail.message || Object.entries(detail)
          .map(([key, value]) => `${key}: ${Array.isArray(value) ? value.join(", ") : String(value)}`)
          .join(" · ");
      } else if (body?.message) message = body.message;
    } catch {
      try {
        const text = await response.text();
        if (text.trim()) message = text.trim().slice(0, 500);
      } catch {
        // Retain the status message when the response body is unavailable.
      }
    }
    return message;
  }

  function metadataMarkup(metadata) {
    const columns = Object.entries(metadata?.columns || {});
    return `<div class="metadata">
      <p class="metadata-label">Table structure</p>
      <div class="stats-line">
        <span class="stat"><b>${Number(metadata?.num_rows ?? 0).toLocaleString()}</b> rows</span>
        <span class="stat"><b>${Number(metadata?.num_columns ?? columns.length).toLocaleString()}</b> columns</span>
      </div>
      <div class="column-list">${columns.map(([name, dtype]) =>
        `<span class="column-chip">${escapeHtml(name)} <i>· ${escapeHtml(dtype)}</i></span>`
      ).join("")}</div>
    </div>`;
  }

  function renderSource() {
    renderTargetOptions();
    inputReportButton.hidden = !source;
    if (!source) {
      sourceMount.innerHTML = "";
      $("#dropMain").textContent = "Choose a table to begin";
      $("#dropHint").innerHTML = 'Drop it here, or <strong>browse files</strong>';
      $("#stepMarker").textContent = "Step 1 of 3 · Source";
      updatePlanButton();
      return;
    }
    $("#dropMain").textContent = "Table ready";
    $("#dropHint").textContent = "Choose another file to replace this source";
    $("#stepMarker").textContent = "Step 2 of 3 · Plan";
    sourceMount.innerHTML = `<div class="source-card">
      <div class="file-row">
        <div class="file-stamp">${escapeHtml((source.file.name.split(".").pop() || "DATA").slice(0, 5).toUpperCase())}</div>
        <div class="file-info"><span class="file-name" title="${escapeHtml(source.file.name)}">${escapeHtml(source.file.name)}</span><div class="file-meta">${Number.isFinite(source.file.size) ? `${formatBytes(source.file.size)} · ` : ""}Ready to prepare</div></div>
        <div class="file-actions">
          <button class="text-button" id="removeSource" type="button" aria-label="Clear table from this page" title="Clears page state only; the stored dataset remains">Clear</button>
          <button class="text-button delete-button" id="deleteSourceButton" type="button">Delete from server</button>
        </div>
      </div>
      ${metadataMarkup(source.metadata)}
    </div>`;
    $("#removeSource").addEventListener("click", resetAll);
    $("#deleteSourceButton").addEventListener("click", () => deleteStoredDataset(source, "source"));
    updatePlanButton();
  }

  function renderTargetOptions() {
    const selected = targetColumnInput.value;
    targetColumnInput.tomselect?.destroy();
    const noTarget = document.createElement("option");
    noTarget.value = "";
    noTarget.textContent = "No target specified";
    targetColumnInput.replaceChildren(noTarget);

    for (const [name, dtype] of Object.entries(source?.metadata?.columns || {})) {
      const option = document.createElement("option");
      option.value = name;
      option.textContent = name;
      option.dataset.dtype = dtype;
      targetColumnInput.append(option);
    }
    targetColumnInput.value = selected && Object.hasOwn(source?.metadata?.columns || {}, selected)
      ? selected : "";
    if (analysisTaskInput.value === "clusterization") targetColumnInput.value = "";
    targetColumnInput.disabled = !source || busy.plan || busy.apply || analysisTaskInput.value === "clusterization";
    analysisTaskInput.disabled = !source || busy.plan || busy.apply;
    mountColumnSelects(document.querySelector(".plan-context"), targetColumnInput.disabled);
  }

  function updatePlanButton() {
    const working = busy.plan || busy.apply || busy.upload || busy.download || busy.report || busy.delete;
    const historyBlocked = Boolean(conversationProblem());
    planButton.disabled = !source || !requestInput.value.trim() || working || !operations || historyBlocked;
    applyButton.disabled = !source || working || !operations;
    operationSelect.disabled = !source || working || !operations;
    $("#addStepButton").disabled = !source || working || !operations;
    $("#resetButton").disabled = working;
    $("#undoButton").disabled = working || !undoHistory.length;
    const removeSource = $("#removeSource");
    const deleteSource = $("#deleteSourceButton");
    if (removeSource) removeSource.disabled = working;
    if (deleteSource) deleteSource.disabled = working;
    $("#deletePreparedButton").disabled = !prepared || working;
    downloadButton.disabled = !prepared || working;
    reportButton.disabled = !prepared || working;
    inputReportButton.disabled = !source || working;
    $("#planButtonLabel").textContent = busy.plan ? "Generating plan…"
      : historyBlocked ? "Clear conversation to continue"
        : enabledIndices().length ? "Refine plan" : "Generate plan";
    $("#applyButtonLabel").textContent = busy.apply ? "Applying plan…" : "Apply plan";
    updateConversationStatus();
    updateDraftStatus();
  }

  function setPlanBusy() {
    const working = busy.plan || busy.apply || busy.delete;
    requestInput.disabled = working;
    analysisTaskInput.disabled = working || !source;
    targetColumnInput.disabled = working || !source || analysisTaskInput.value === "clusterization";
    if (targetColumnInput.tomselect) {
      targetColumnInput.tomselect[working || !source || analysisTaskInput.value === "clusterization" ? "disable" : "enable"]();
    }
    input.disabled = working || busy.upload;
    renderDraft();
    if (working) draftSteps.querySelectorAll("input, select, button").forEach((control) => { control.disabled = true; });
    $("#stepMarker").textContent = busy.apply ? "Step 3 of 3 · Applying" : source ? "Step 2 of 3 · Plan" : "Step 1 of 3 · Source";
    updatePlanButton();
  }

  function matchesApplied(steps) {
    return lastResult && JSON.stringify(steps.map((item) => item.step))
      === JSON.stringify((lastResult.plan?.steps || []).map((item) => item.step))
      && selectedPlanContext().target_col === lastResult.plan?.target_col;
  }

  function updateDraftStatus() {
    let message = "Upload a table to start a plan.";
    if (source && !operations) message = "Loading operation fields…";
    if (source && operations) {
      try {
        const plan = readPlan(draft, operations);
        message = matchesApplied(plan) ? "This plan matches the last applied result."
          : lastResult ? "Draft changed. The result below still shows the last applied plan."
          : enabledIndices().length ? "Draft only. Apply the plan when it is ready."
          : "No steps yet. Add or generate steps, or apply an unchanged copy.";
      } catch (error) {
        message = error.message + (lastResult ? " The last applied result is unchanged." : "");
      }
    }
    $("#draftStatus").textContent = message;
  }

  function renderDraft() {
    draftSteps.querySelectorAll("select[data-column]").forEach((control) => control.tomselect?.destroy());
    draftSteps.innerHTML = draft.map((item, index) => {
      const options = Object.keys(operations || {}).map((name) =>
        `<option value="${name}"${name === item.step.operation ? " selected" : ""}>${escapeHtml(name.replaceAll("_", " "))}</option>`
      ).join("");
      const disabled = item.enabled === false;
      const columns = columnSuggestions(draft, index, operations || {}, source?.metadata?.columns);
      return `<li data-step="${index}" class="${disabled ? "step-disabled" : ""}">
        <div class="draft-step-head"><label>Step ${index + 1}
          <select data-field="operation" aria-label="Step ${index + 1} operation">${options}</select></label>
          <div class="draft-step-actions">
            <button type="button" data-action="up"${index === 0 ? " disabled" : ""} aria-label="Move step ${index + 1} up">Up</button>
            <button type="button" data-action="down"${index === draft.length - 1 ? " disabled" : ""} aria-label="Move step ${index + 1} down">Down</button>
            <button type="button" data-action="duplicate" aria-label="Duplicate step ${index + 1}">Duplicate</button>
            <button type="button" data-action="toggle" aria-label="${disabled ? "Enable" : "Disable"} step ${index + 1}">${disabled ? "Enable" : "Disable"}</button>
            <button type="button" data-action="remove" aria-label="Remove step ${index + 1}">Remove</button>
          </div>
        </div>
        ${disabled ? '<p class="disabled-note">Not included in generation or application.</p>' : ""}
        <div class="draft-step-fields">${operations?.[item.step.operation] ? stepFields(
          item, operations[item.step.operation], index, columns
        ) : ""}</div>
        ${item.explanation ? `<p class="operation-explanation">${escapeHtml(item.explanation)}</p>` : ""}
      </li>`;
    }).join("");
    mountColumnSelects(draftSteps, busy.plan || busy.apply || busy.upload);
    updatePlanButton();
  }

  async function loadOperations() {
    try {
      const response = await fetch("/openapi.json");
      if (!response.ok) throw new Error("Operation fields could not be loaded. Reload the page to retry.");
      const openapi = await response.json();
      operations = stepSchemas(openapi);
      conversationMessageLimit = openapi.components.schemas.AIConversationMessage.properties.content.maxLength;
      operationSelect.innerHTML = Object.keys(operations).map((name) =>
        `<option value="${name}">${escapeHtml(name.replaceAll("_", " "))}</option>`).join("");
      renderDraft();
    } catch (error) {
      showMessage(planError, error.message || "Operation fields could not be loaded. Reload the page to retry.");
    }
  }

  async function uploadFile(file, options = null) {
    clearMessage(uploadError);
    clearMessage(planError);
    clearMessage(downloadError);
    clearMessage(reportError);
    clearMessage(inputReportError);
    if (!file || busy.upload || busy.plan || busy.apply || busy.delete) return;
    source = null;
    prepared = null;
    lastResult = null;
    draft = [];
    conversation = [];
    undoHistory = [];
    typingGroup = null;
    clearTimeout(typingTimer);
    saveSession();
    results.hidden = true;
    renderSource();
    renderDraft();
    busy.upload = true;
    input.disabled = true;
    $("#dropMain").textContent = "Reading table structure…";
    $("#dropHint").textContent = "Uploading your file";
    updatePlanButton();

    const form = new FormData();
    form.append("file", file);
    if (options && Object.keys(options).length) form.append("options", JSON.stringify(options));
    uploadSelectedButton.disabled = true;
    importOptions.querySelectorAll("input, select, button").forEach((control) => {
      control.disabled = true;
    });
    try {
      const response = await fetch("/datasets", { method: "POST", body: form });
      if (!response.ok) throw new Error(await usefulError(response));
      const payload = await response.json();
      source = {
        id: payload.dataset_id, key: payload.access_key, metadata: payload.metadata,
        file: { name: file.name, size: file.size }
      };
      registerDataset(source, { name: file.name });
      clearImportSelection();
      requestInput.value = "";
      analysisTaskInput.value = "";
      targetColumnInput.value = "";
      previousPlanContext = selectedPlanContext();
      $("#charCount").textContent = "0 / 2,000";
      renderSource();
      saveSession();
    } catch (error) {
      $("#dropMain").textContent = "Choose a table to begin";
      $("#dropHint").innerHTML = 'Drop it here, or <strong>browse files</strong>';
      showMessage(uploadError, error.message || "The table could not be uploaded. Try again.");
    } finally {
      busy.upload = false;
      importOptions.querySelectorAll("input, select, button").forEach((control) => {
        control.disabled = false;
      });
      uploadSelectedButton.disabled = false;
      input.disabled = busy.plan || busy.apply;
      updatePlanButton();
      input.value = "";
    }
  }

  function renderPlan(payload) {
    clearMessage(reportError);
    const taskLabels = {
      regression: "Regression",
      classification: "Classification",
      clusterization: "Clustering"
    };
    const task = payload.plan?.analysis_task;
    const hasTask = Object.hasOwn(taskLabels, task);
    const taskLabel = hasTask ? taskLabels[task] : "General analysis";
    const target = payload.target_col ?? payload.plan?.target_col;
    outputReportContext.textContent = `Last applied: ${taskLabel}`
      + (hasTask && target !== undefined && target !== null && target !== ""
        ? ` · target: ${target}` : "");
    prepared = {
      id: payload.new_dataset_id,
      key: payload.new_dataset_access_key,
      metadata: payload.metadata,
      target: payload.target_col
    };
    const steps = Array.isArray(payload.plan?.steps) ? payload.plan.steps : [];
    if (!steps.length) {
      planList.innerHTML = '<li class="no-steps">No transformations were proposed. The prepared dataset is an unchanged copy of your source table.</li>';
    } else {
      planList.innerHTML = steps.map((item, index) => {
        const operation = item?.step?.operation || "Transformation";
        const args = { ...(item?.step || {}) };
        delete args.operation;
        const detail = Object.keys(args).length ? JSON.stringify(args) : "No additional parameters";
        return `<li class="plan-item">
          <span class="plan-number">${String(index + 1).padStart(2, "0")}</span>
          <div><div class="operation-name">${escapeHtml(operation.replaceAll("_", " "))}</div>
            <code class="operation-json">${escapeHtml(detail)}</code>
            <p class="operation-explanation">${escapeHtml(item?.explanation || "Manually configured step.")}</p>
          </div>
        </li>`;
      }).join("");
    }
    resultMetadata.innerHTML = metadataMarkup(payload.metadata);
    $("#resultCaption").textContent = source
      ? "Your source is unchanged. The prepared table is a separate dataset."
      : "The source was deleted. This prepared dataset remains stored.";
    const verification = "The plan matched the supported operation schema and all steps completed against a copy. "
      + "The result was not independently checked against the analytical goal.";
    $("#verification").innerHTML = `<strong>Verification note</strong> ${escapeHtml(verification)}`;
    results.hidden = false;
    $("#stepMarker").textContent = "Step 3 of 3 · Result ready";
    results.scrollIntoView();
  }

  async function createPlan() {
    if (!source || !requestInput.value.trim() || busy.plan || busy.apply || busy.delete || !operations) return;
    const historyProblem = conversationProblem();
    if (historyProblem) {
      showPlanError(historyProblem);
      return;
    }
    clearMessage(planError);
    clearMessage(downloadError);
    clearMessage(reportError);
    busy.plan = true;
    clearFieldErrors();
    setPlanBusy();
    let submittedIndices = [];
    try {
      const body = currentInputs();
      body.history = copy(conversation);
      const current = readPlan(draft, operations);
      submittedIndices = enabledIndices();
      body.current_plan = currentPlan(current.map((item) => item.step));
      const response = await fetch(`/datasets/${encodeURIComponent(source.id)}/plan`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Dataset-Token": source.key },
        body: JSON.stringify(body)
      });
      if (!response.ok) throw new Error(await usefulError(response));
      const plan = await response.json();
      const tasks = ["regression", "classification", "clusterization"];
      const sourceColumns = source.metadata?.columns || {};
      if (!plan || typeof plan !== "object" || Array.isArray(plan)
          || !Object.hasOwn(plan, "analysis_task") || !Object.hasOwn(plan, "target_col")
          || !Array.isArray(plan.steps)
          || (plan.analysis_task !== null && !tasks.includes(plan.analysis_task))
          || (plan.target_col !== null && (typeof plan.target_col !== "string"
            || !Object.hasOwn(sourceColumns, plan.target_col)))
          || (plan.analysis_task === "clusterization" && plan.target_col !== null)) {
        throw new Error("The service returned an invalid plan.");
      }
      const assistantMessage = JSON.stringify(plan);
      if (assistantMessage.length > conversationMessageLimit) {
        throw new Error("The plan is too large to retain in conversation history. Your current draft was left unchanged.");
      }
      recordUndo();
      draft = replaceEnabledPlan(draft, plan.steps);
      analysisTaskInput.value = plan.analysis_task || "";
      targetColumnInput.value = plan.target_col || "";
      previousPlanContext = selectedPlanContext();
      renderTargetOptions();
      conversation.push(
        { role: "user", content: body.request },
        { role: "assistant", content: assistantMessage },
      );
      saveSession();
      renderDraft();
    } catch (error) {
      showPlanError(error.message || "The plan could not be generated. Your draft is unchanged.", submittedIndices);
    } finally {
      busy.plan = false;
      setPlanBusy();
      if (!planError.hidden) showPlanError(planError.textContent, submittedIndices);
    }
  }

  async function applyPlan() {
    if (!source || busy.plan || busy.apply || busy.delete || !operations) return;
    clearMessage(planError);
    clearFieldErrors();
    busy.apply = true;
    setPlanBusy();
    const submittedIndices = enabledIndices();
    try {
      const plan = readPlan(draft, operations);
      const inputs = currentInputs();
      if (matchesApplied(plan)) {
        lastResult.plan.analysis_task = analysisTaskInput.value || null;
        lastResult.request = inputs.request;
        saveSession();
        renderPlan(lastResult);
        return;
      }
      const execution = { steps: plan.map((item) => item.step) };
      if (targetColumnInput.value) execution.target_col = targetColumnInput.value;
      const applied = await fetch(`/datasets/${encodeURIComponent(source.id)}/preprocess`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Dataset-Token": source.key },
        body: JSON.stringify(execution)
      });
      if (!applied.ok) throw new Error(await usefulError(applied));
      const payload = await applied.json();
      if (!payload.new_dataset_id || !payload.new_dataset_access_key || !payload.metadata) {
        throw new Error("The service returned an incomplete prepared dataset. Your source table is unchanged.");
      }
      payload.plan = currentPlan(plan);
      payload.request = inputs.request;
      lastResult = payload;
      saveSession();
      renderPlan(payload);
    } catch (error) {
      showPlanError(error.message || "The plan could not be applied. Your source table is unchanged.", submittedIndices);
    } finally {
      busy.apply = false;
      setPlanBusy();
      if (!planError.hidden) showPlanError(planError.textContent, submittedIndices);
    }
  }

  function filenameFromHeader(header, fallback) {
    const value = header?.match(/filename\*=UTF-8''([^;]+)|filename="?([^";]+)"?/i);
    if (!value) return fallback;
    try { return decodeURIComponent(value[1] || value[2]); } catch { return value[2] || fallback; }
  }

  async function downloadResult() {
    if (!prepared || busy.download || busy.delete || busy.report) return;
    clearMessage(downloadError);
    busy.download = true;
    updatePlanButton();
    $("#downloadLabel").innerHTML = '<span class="busy-label"><span class="busy-dot"></span>Preparing download…</span>';
    const format = $("#formatSelect").value;
    try {
      const response = await fetch(`/datasets/${encodeURIComponent(prepared.id)}/download?format=${encodeURIComponent(format)}`, {
        headers: { "X-Dataset-Token": prepared.key }
      });
      if (!response.ok) throw new Error(await usefulError(response));
      const blob = await response.blob();
      const extension = { excel: "xlsx", pickle: "pkl" }[format] || format;
      const fallback = `prepared-table.${extension}`;
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = filenameFromHeader(response.headers.get("Content-Disposition"), fallback);
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) {
      showMessage(downloadError, error.message || "The prepared table could not be downloaded.");
    } finally {
      busy.download = false;
      $("#downloadLabel").textContent = "Download prepared table";
      updatePlanButton();
    }
  }

  function reportSettingsParams() {
    const dpi = Number(reportDpiInput.value);
    if (!reportDpiInput.value || !Number.isSafeInteger(dpi) || dpi < 1) {
      throw new Error("DPI must be a positive whole number.");
    }
    const params = new URLSearchParams();
    if (!reportBasicStatsInput.checked) params.set("include_basic_stats", "false");
    if (!reportVisualizationsInput.checked) params.set("include_visualizations", "false");
    if (dpi !== 200) params.set("dpi", String(dpi));
    if (reportThemeInput.value !== "light") params.set("theme", reportThemeInput.value);
    if (!reportShowTimeInput.checked) params.set("show_time", "false");
    return params;
  }

  async function downloadReport(dataset, button, errorNode, filename) {
    if (!dataset || busy.report || busy.download || busy.delete) return;
    clearMessage(errorNode);
    let params;
    try {
      params = reportSettingsParams();
    } catch (error) {
      reportSettings.open = true;
      reportDpiInput.focus?.();
      showMessage(errorNode, error.message);
      return;
    }
    const isOutput = dataset === prepared;
    const context = isOutput ? lastResult.plan || {} : selectedPlanContext();
    const task = context.analysis_task;
    const target = isOutput ? dataset.target ?? context.target_col : context.target_col;
    if ((task === "classification" || task === "regression") && !target) {
      const action = isOutput ? "Select a target column and apply the plan again" : "Select a target column";
      showMessage(errorNode, `${action} to download a ${task} report.`);
      return;
    }
    busy.report = true;
    updatePlanButton();
    const label = button.textContent;
    button.textContent = "Preparing PDF report…";
    try {
      if (task) params.set("analysis_task", task);
      if (target) params.set("target_col", target);
      const query = params.size ? `?${params}` : "";
      const response = await fetch(`/datasets/${encodeURIComponent(dataset.id)}/report${query}`, {
        headers: { "X-Dataset-Token": dataset.key }
      });
      if (!response.ok) throw new Error(await usefulError(response));
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) {
      showMessage(errorNode, error.message || "The PDF report could not be downloaded.");
    } finally {
      busy.report = false;
      button.textContent = label;
      updatePlanButton();
    }
  }

  function openLibraryDataset(entry) {
    if (!entry || busy.upload || busy.plan || busy.apply || busy.delete || busy.download || busy.report) return;
    clearMessage(libraryMessage);
    clearMessage(uploadError);
    clearMessage(planError);
    source = datasetFromEntry(entry);
    prepared = null;
    draft = copy(entry.context?.draft || []);
    conversation = copy(entry.context?.history || []);
    const inputs = entry.context?.inputs || {};
    requestInput.value = inputs.request || "";
    analysisTaskInput.value = ["regression", "classification", "clusterization"].includes(inputs.analysis_task)
      ? inputs.analysis_task : "";
    targetColumnInput.value = inputs.target_col || "";
    lastResult = resultFromEntry(datasetEntry({ id: entry.context?.resultId || entry.resultId }));
    undoHistory = [];
    typingGroup = null;
    clearTimeout(typingTimer);
    clearImportSelection();
    results.hidden = true;
    renderSource();
    previousPlanContext = selectedPlanContext();
    targetColumnInput.tomselect?.setValue(targetColumnInput.value, true);
    $("#charCount").textContent = `${requestInput.value.length.toLocaleString()} / 2,000`;
    if (lastResult) renderPlan(lastResult);
    renderDraft();
    saveSession();
    window.scrollTo(0, 0);
  }

  function removeLibraryDataset(datasetId) {
    library.entries = library.entries.filter((entry) => entry.id !== datasetId);
    for (const entry of library.entries) {
      if (entry.resultId === datasetId) {
        entry.resultId = null;
        if (entry.context) entry.context.resultId = null;
      }
    }
  }

  async function deleteStoredDataset(dataset, kind) {
    if (!dataset || busy.upload || busy.plan || busy.apply || busy.download || busy.report || busy.delete) return;
    const isSource = source?.id === dataset.id;
    const isPrepared = prepared?.id === dataset.id;
    const entry = datasetEntry(dataset);
    const description = isSource ? "the source table" : isPrepared ? "the prepared dataset" : `"${entry?.name || "this dataset"}"`;
    const remaining = isSource && prepared ? " The prepared dataset will remain stored." : "";
    if (!window.confirm(`Permanently delete ${description} from server storage? This cannot be undone.${remaining}`)) return;

    const errorNode = isSource ? uploadError : isPrepared ? planError : libraryMessage;
    clearMessage(errorNode);
    busy.delete = true;
    setPlanBusy();
    try {
      const response = await fetch(`/datasets/${encodeURIComponent(dataset.id)}`, {
        method: "DELETE",
        headers: { "X-Dataset-Token": dataset.key }
      });
      if (response.status === 404) {
        throw new Error("The dataset was not found or its access key was invalid.");
      }
      if (!response.ok) throw new Error(await usefulError(response));

      removeLibraryDataset(dataset.id);
      if (isSource) {
        source = null;
        clearImportSelection();
        draft = [];
        conversation = [];
        undoHistory = [];
        typingGroup = null;
        clearTimeout(typingTimer);
        if (!lastResult) {
          requestInput.value = "";
          analysisTaskInput.value = "";
          targetColumnInput.value = "";
          results.hidden = true;
          $("#charCount").textContent = "0 / 2,000";
        }
        renderSource();
        renderDraft();
        if (lastResult) $("#resultCaption").textContent = "The source was deleted. This prepared dataset remains stored.";
        saveSession();
        showMessage(uploadError, lastResult
          ? "Source dataset deleted. The prepared dataset remains stored."
          : "Source dataset deleted.", true);
      } else if (isPrepared) {
        prepared = null;
        lastResult = null;
        results.hidden = true;
        saveSession();
        showMessage(planError, source
          ? "Prepared dataset deleted. Your source and draft remain."
          : "Prepared dataset deleted.", true);
      } else {
        saveSession();
        showMessage(libraryMessage, "Dataset permanently deleted.", true);
      }
    } catch (error) {
      showMessage(errorNode, `Deletion was not confirmed, so this dataset remains in your library. ${error.message || "The server did not confirm the request."} Retry deletion from this entry after checking the server.`);
    } finally {
      busy.delete = false;
      setPlanBusy();
    }
  }

  function resetAll() {
    if (busy.delete) return;
    source = null;
    clearImportSelection();
    prepared = null;
    lastResult = null;
    draft = [];
    conversation = [];
    undoHistory = [];
    typingGroup = null;
    clearTimeout(typingTimer);
    saveSession();
    busy = { upload: false, plan: false, apply: false, download: false, report: false, delete: false };
    requestInput.value = "";
    analysisTaskInput.value = "";
    targetColumnInput.value = "";
    input.value = "";
    results.hidden = true;
    clearMessage(uploadError);
    clearMessage(planError);
    clearMessage(downloadError);
    clearMessage(reportError);
    clearMessage(inputReportError);
    renderSource();
    renderDraft();
    $("#charCount").textContent = "0 / 2,000";
    $("#stepMarker").textContent = "Step 1 of 3 · Source";
    $("#downloadLabel").textContent = "Download prepared table";
    updatePlanButton();
    window.scrollTo(0, 0);
  }

  input.addEventListener("change", (event) => selectFile(event.target.files?.[0]));
  uploadSelectedButton.addEventListener("click", () => {
    if (!selectedFile || busy.upload) return;
    try {
      return uploadFile(selectedFile, loadingOptions());
    } catch (error) {
      showMessage(uploadError, error.message);
    }
  });
  $("#cancelImportButton").addEventListener("click", () => {
    clearImportSelection();
    clearMessage(uploadError);
  });
  separatorInput.addEventListener("change", () => {
    customSeparatorField.hidden = separatorInput.value !== "custom";
    clearMessage(uploadError);
  });
  [customSeparatorInput, decimalInput, thousandsInput, sheetModeInput, sheetNameInput, sqliteTableNameInput]
    .forEach((control) => control.addEventListener("input", () => clearMessage(uploadError)));
  reportDpiInput.addEventListener("input", () => {
    clearMessage(reportError);
    clearMessage(inputReportError);
  });
  requestInput.addEventListener("input", () => {
    $("#charCount").textContent = `${requestInput.value.length.toLocaleString()} / 2,000`;
    saveSession();
    updatePlanButton();
  });
  [analysisTaskInput, targetColumnInput].forEach((control) => control.addEventListener("focus", () => {
    previousPlanContext = selectedPlanContext();
  }));
  [analysisTaskInput, targetColumnInput].forEach((control) => control.addEventListener("change", () => {
    const before = previousPlanContext || selectedPlanContext();
    recordUndo(null, before);
    if (control === analysisTaskInput) {
      if (analysisTaskInput.value === "clusterization") targetColumnInput.value = "";
      renderTargetOptions();
    }
    previousPlanContext = selectedPlanContext();
    clearMessage(inputReportError);
    saveSession();
    updatePlanButton();
    renderDraft();
  }));
  planButton.addEventListener("click", createPlan);
  applyButton.addEventListener("click", applyPlan);
  $("#addStepButton").addEventListener("click", () => {
    if (!source || busy.plan || busy.apply || !operations?.[operationSelect.value]) return;
    recordUndo();
    draft.push({ step: { operation: operationSelect.value } });
    saveSession();
    renderDraft();
  });
  draftSteps.addEventListener("input", (event) => {
    const name = event.target.dataset.field;
    const row = event.target.closest("[data-step]");
    if (!row || busy.plan || busy.apply) return;
    const index = Number(row.dataset.step);
    const structured = event.target.dataset.structured;
    if (structured) {
      const group = `${index}:${structured}:${event.target.dataset.rowIndex ?? ""}`;
      recordUndo(group);
      clearFieldErrors();
      const item = draft[index];
      delete item.explanation;
      const pair = (typeControl, valueControl) => {
        const type = row.querySelector(typeControl)?.value || "string";
        return [type, row.querySelector(valueControl)?.value ?? ""];
      };
      if (structured === "categories") {
        item.categoryValues ||= categoryRows(item);
        const rowIndex = Number(event.target.dataset.rowIndex);
        const values = item.categoryValues[rowIndex];
        if (event.target.hasAttribute("data-value-type")) {
          values[0] = event.target.value;
          if (values[0] === "boolean") values[1] = "true";
          saveSession();
          renderDraft();
          return;
        }
        else values[1] = event.target.value;
      } else if (structured === "fill-mode") {
        const previous = item.fields?.value === undefined ? item.step.value : JSON.parse(item.fields.value || "null");
        if (event.target.value === "single") {
          if (!item.fillSingle) item.fillSingle = previous != null && (typeof previous !== "object" || Array.isArray(previous))
            ? [typeof previous === "string" ? "string" : typeof previous === "boolean" ? "boolean"
              : Number.isInteger(previous) ? "integer" : "number", String(previous)]
            : ["string", ""];
        } else item.fillRows ||= fillRows(item);
        item.fillMode = event.target.value;
        delete item.explanation;
        saveSession();
        renderDraft();
        return;
      } else if (structured === "fill-single") {
        item.fillSingle = pair('[data-structured="fill-single"][data-value-type]',
          '[data-structured="fill-single"][data-value]');
        item.fillMode = "single";
        if (event.target.hasAttribute("data-value-type")) {
          if (item.fillSingle[0] === "boolean") item.fillSingle[1] = "true";
          saveSession();
          renderDraft();
          return;
        }
      } else if (structured === "fill-column") {
        const rowIndex = Number(event.target.dataset.rowIndex);
        item.fillRows ||= fillRows(item);
        item.fillRows[rowIndex][0] = columnValue(event.target.tomselect.items, true);
        item.fillMode = "columns";
      } else if (structured === "fill-value") {
        const rowIndex = Number(event.target.dataset.rowIndex);
        item.fillRows ||= fillRows(item);
        const fillRow = event.target.closest("[data-fill-row]");
        item.fillRows[rowIndex][1] = fillRow.querySelector('[data-structured="fill-value"][data-value-type]').value;
        item.fillRows[rowIndex][2] = fillRow.querySelector('[data-structured="fill-value"][data-value]').value;
        item.fillMode = "columns";
        if (event.target.hasAttribute("data-value-type")) {
          if (item.fillRows[rowIndex][1] === "boolean") item.fillRows[rowIndex][2] = "true";
          saveSession();
          renderDraft();
          return;
        }
      } else if (structured === "sort-direction") {
        item.sortDirections ||= sortDirections(item);
        item.sortDirections[event.target.dataset.sortColumn] = event.target.value === "true";
      }
      delete item.explanation;
      row.querySelector(".operation-explanation")?.remove();
      saveSession();
      updatePlanButton();
      return;
    }
    if (event.target.dataset.rename !== undefined) {
      clearFieldErrors();
      recordUndo(`${index}:rename:${event.target.dataset.rename}`);
      const rows = renameRows(draft[index]);
      rows[Number(event.target.closest("[data-rename-row]").dataset.renameRow)][Number(event.target.dataset.rename)] =
        event.target.dataset.column ? columnValue(event.target.tomselect.items, true) : event.target.value;
      draft[index].renames = rows;
      delete draft[index].explanation;
      row.querySelector(".operation-explanation")?.remove();
      saveSession();
      updatePlanButton();
      return;
    }
    if (!name) return;
    clearFieldErrors();
    if (name === "by") recordUndo();
    else recordUndo(`${index}:${name}`);
    if (name === "operation") {
      const enabled = draft[index].enabled;
      draft[index] = { step: { operation: event.target.value }, ...(enabled === false ? { enabled } : {}) };
      renderDraft();
    } else {
      const directions = name === "by" ? sortDirections(draft[index]) : null;
      const value = event.target.dataset.column
        ? columnValue(event.target.tomselect.items, event.target.dataset.column === "one") : event.target.value;
      draft[index].fields = { ...draft[index].fields, [name]: value };
      if (name === "by") {
        const selected = value ? JSON.parse(value) : [];
        const names = selected === "*" ? ["*"]
          : typeof selected === "string" ? [selected] : selected;
        draft[index].sortDirections = Object.fromEntries(names.map((column) =>
          [column, directions[column] !== false]));
      }
      delete draft[index].explanation;
      row.querySelector(".operation-explanation")?.remove();
      updatePlanButton();
      if (name === "method" || name === "by") renderDraft();
    }
    saveSession();
  });
  draftSteps.addEventListener("click", (event) => {
    const action = event.target.dataset.action;
    const row = event.target.closest("[data-step]");
    if (!row || !action || busy.plan || busy.apply) return;
    clearFieldErrors();
    const index = Number(row.dataset.step);
    typingGroup = null;
    const destination = action === "up" ? index - 1 : index + 1;
    recordUndo();
    if (action === "toggle") {
      draft[index].enabled = draft[index].enabled === false;
    } else if (action === "duplicate") {
      draft.splice(index + 1, 0, copy(draft[index]));
    } else if (action === "add-category" || action === "remove-category"
      || action === "value-up" || action === "value-down") {
      draft[index].categoryValues ||= categoryRows(draft[index]);
      const values = draft[index].categoryValues;
      if (action === "add-category") values.push(["string", ""]);
      else if (action === "remove-category") values.splice(Number(event.target.dataset.rowIndex), 1);
      else {
        const current = Number(event.target.dataset.rowIndex);
        const next = current + (action === "value-up" ? -1 : 1);
        if (next >= 0 && next < values.length) [values[current], values[next]] = [values[next], values[current]];
      }
    } else if (action === "add-fill-row" || action === "remove-fill-row") {
      draft[index].fillMode = "columns";
      draft[index].fillRows ||= fillRows(draft[index]);
      if (action === "add-fill-row") draft[index].fillRows.push(["", "string", ""]);
      else draft[index].fillRows.splice(Number(event.target.dataset.rowIndex), 1);
    } else if (action === "add-rename" || action === "remove-rename") {
      const rows = renameRows(draft[index]);
      if (action === "add-rename") rows.push(["", ""]);
      else rows.splice(Number(event.target.dataset.renameIndex), 1);
      draft[index].renames = rows;
      delete draft[index].explanation;
    } else if (action === "remove") draft.splice(index, 1);
    else if (destination >= 0 && destination < draft.length) {
      [draft[index], draft[destination]] = [draft[destination], draft[index]];
    }
    if (["add-category", "remove-category", "value-up", "value-down",
      "add-fill-row", "remove-fill-row", "add-rename", "remove-rename"].includes(action)) {
      delete draft[index]?.explanation;
    }
    saveSession();
    renderDraft();
  });
  $("#undoButton").addEventListener("click", undoDraft);
  clearConversationButton.addEventListener("click", () => {
    if (busy.plan || busy.apply || busy.delete
        || (Array.isArray(conversation) && conversation.length === 0)) return;
    if (!window.confirm("Clear this dataset's conversation history? The current draft and dataset will stay.")) return;
    conversation = [];
    saveSession();
    clearMessage(planError);
    updatePlanButton();
  });
  draftSteps.addEventListener("focusin", (event) => {
    const row = event.target.closest("[data-step]");
    if (!row || !operations) return;
    const columns = columnSuggestions(draft, Number(row.dataset.step), operations, source?.metadata?.columns);
    row.querySelectorAll("select[data-column]").forEach((select) => {
      if (select.tomselect?.wrapper.contains(event.target)) updateColumnOptions(select, columns);
    });
  });
  downloadButton.addEventListener("click", downloadResult);
  reportButton.addEventListener("click", () =>
    downloadReport(prepared, reportButton, reportError, "output-report.pdf"));
  inputReportButton.addEventListener("click", () =>
    downloadReport(source, inputReportButton, inputReportError, "input-report.pdf"));
  $("#deletePreparedButton").addEventListener("click", () => deleteStoredDataset(prepared, "prepared"));
  $("#resetButton").addEventListener("click", resetAll);
  $("#clearPageButton").addEventListener("click", resetAll);
  libraryList.addEventListener("click", (event) => {
    const button = event.target.closest("[data-library-action]");
    if (!button) return;
    const entry = datasetEntry({ id: button.dataset.id });
    if (!entry) return;
    if (button.dataset.libraryAction === "open") return openLibraryDataset(entry);
    else if (button.dataset.libraryAction === "delete") {
      const dataset = datasetFromEntry(entry);
      return deleteStoredDataset(dataset, entry.sourceId ? "prepared" : "source");
    }
  });
  document.querySelectorAll(".example").forEach((button) => {
    button.addEventListener("click", () => {
      requestInput.value = button.dataset.prompt || "";
      requestInput.dispatchEvent(new Event("input", { bubbles: true }));
      requestInput.focus();
    });
  });

  ["dragenter", "dragover"].forEach((name) => dropZone.addEventListener(name, (event) => {
    event.preventDefault();
    dropZone.classList.add("is-over");
  }));
  ["dragleave", "drop"].forEach((name) => dropZone.addEventListener(name, (event) => {
    event.preventDefault();
    dropZone.classList.remove("is-over");
  }));
  dropZone.addEventListener("drop", (event) => {
    const file = event.dataTransfer?.files?.[0];
    if (file) selectFile(file);
  });
  dropZone.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      input.click();
    }
  });

  function loadLibraryState() {
    localStorage.removeItem("dataset-prep-current-run");
    const storedLibrary = JSON.parse(localStorage.getItem(libraryKey) || "null");
    if (storedLibrary && Array.isArray(storedLibrary.entries)) {
      library = {
        version: 1,
        active: storedLibrary.active && typeof storedLibrary.active === "object"
          ? storedLibrary.active : { sourceId: null, resultId: null },
        entries: storedLibrary.entries.filter((entry) => entry?.id && entry?.key)
      };
      library.active.sourceId ||= null;
      library.active.resultId ||= null;
    }
  }

  function restoreActiveLibraryState() {
    const active = library.active;
    const sourceEntry = datasetEntry({ id: active.sourceId });
    const resultEntry = datasetEntry({ id: active.resultId })
      || datasetEntry({ id: sourceEntry?.context?.resultId || sourceEntry?.resultId });
    let savedInputs = {};
    if (sourceEntry) {
      source = datasetFromEntry(sourceEntry);
      const context = sourceEntry.context || {};
      draft = copy(context.draft || []);
      conversation = copy(context.history || []);
      savedInputs = context.inputs || {};
      lastResult = resultFromEntry(resultEntry);
    } else if (active.resultId) {
      lastResult = resultFromEntry(resultEntry);
      if (lastResult) savedInputs = {
        request: lastResult.request,
        ...lastResult.plan
      };
    }
    return savedInputs;
  }

  let savedInputs = {};
  try {
    loadLibraryState();
    savedInputs = restoreActiveLibraryState();
  } catch {
    showMessage(libraryMessage, "The saved dataset library could not be restored. Check browser storage or upload the table again.");
  }
  requestInput.value = savedInputs.request || "";
  analysisTaskInput.value = ["regression", "classification", "clusterization"].includes(savedInputs.analysis_task)
    ? savedInputs.analysis_task : "";
  targetColumnInput.value = savedInputs.target_col || "";
  previousPlanContext = selectedPlanContext();
  renderSource();
  previousPlanContext = selectedPlanContext();
  targetColumnInput.tomselect?.setValue(targetColumnInput.value, true);
  $("#charCount").textContent = `${requestInput.value.length.toLocaleString()} / 2,000`;
  if (lastResult) renderPlan(lastResult);
  renderLibrary();
  saveSession();
  renderDraft();
  loadOperations();
})();
