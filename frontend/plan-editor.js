export function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  })[char]);
}

export function stepSchemas(openapi) {
  const schemas = openapi.components.schemas;
  const mapping = schemas.PreprocessingParams.properties.steps.items.discriminator.mapping;
  return Object.fromEntries(Object.entries(mapping).map(([name, ref]) =>
    [name, schemas[ref.split("/").pop()]]));
}

export function columnValue(values, single) {
  if (!values.length) return "";
  if (single) return JSON.parse(values[0]);
  return JSON.stringify(values.includes("*") ? "*" : values.map((value) => JSON.parse(value)));
}

function columnControl(item, name, field, attrs, fallback, columns) {
  const raw = item.fields?.[name];
  let value;
  try {
    value = raw === undefined ? item.step[name] : raw.trim() ? parseField(raw, field) : null;
  } catch {
    return null; // Keep incomplete legacy text editable instead of discarding it.
  }
  const single = name === "column";
  if (value != null && typeof value !== "string" && !(Array.isArray(value) && value.every((v) => typeof v === "string"))) return null;
  const all = !single && value === "*";
  const selected = value == null ? [] : Array.isArray(value) ? value : [value];
  const names = [...new Set([...Object.keys(columns), ...selected.filter((name) => !all || name !== "*")])];
  const options = names.map((name) => {
    const encoded = JSON.stringify(name);
    const dtype = columns[name] || "custom column";
    return `<option value="${escapeHtml(encoded)}" data-dtype="${escapeHtml(dtype)}"${
      !all && selected.includes(name) ? " selected" : ""
    }>${escapeHtml(name)}</option>`;
  }).join("");
  const values = all ? ["*"] : selected.map((name) => JSON.stringify(name));
  return `<select ${attrs} data-column="${single ? "one" : "many"}" data-selected="${escapeHtml(JSON.stringify(values))}" data-placeholder="${escapeHtml(fallback)}"${single ? "" : " multiple"}>
    ${single ? '<option value=""></option>' : `<option value="*"${all ? " selected" : ""}>All columns</option>`}${options}
  </select>`;
}

function choices(field) {
  const variants = field.anyOf || [field];
  const values = variants.flatMap((variant) =>
    variant.enum || (variant.type === "boolean" ? [true, false] : []));
  return variants.every((variant) => variant.enum || ["boolean", "null"].includes(variant.type))
    ? values : null;
}

function textValue(value, field) {
  if (choices(field)) return JSON.stringify(value);
  return typeof value === "string" ? value : JSON.stringify(value);
}

function fieldHint(field) {
  const types = (field.anyOf || [field]).map((variant) => variant.type);
  if (types.includes("object")) return 'JSON object, e.g. {"old":"new"}';
  if (types.includes("array") && types.includes("string")) return 'Column name, *, or ["a","b"]';
  if (types.includes("array")) return 'JSON value, e.g. ["low","high"] or [true,false]';
  if (types.includes("number") || types.includes("integer")) return "Number or quoted text for a text value";
  return "";
}

export function renameRows(item) {
  if (item.renames) return item.renames;
  const mapping = item.fields?.mapping === undefined ? item.step.mapping
    : JSON.parse(item.fields.mapping || "{}");
  return Object.entries(mapping || {});
}

function scalarKind(value) {
  if (typeof value === "string") return "string";
  if (typeof value === "boolean") return "boolean";
  return Number.isInteger(value) ? "integer" : "number";
}

function readScalar([type, raw] = [], index, field) {
  const message = `Step ${index + 1}, ${field}: enter a valid ${type || "value"}.`;
  if (typeof raw !== "string") throw new Error(message);
  if (type === "string") return raw;
  if (type === "boolean") {
    if (!["true", "false"].includes(raw)) throw new Error(message);
    return raw === "true";
  }
  const number = Number(raw);
  if (!raw.trim() || !Number.isFinite(number) || type === "integer" && !Number.isInteger(number)) {
    throw new Error(message);
  }
  return number;
}

function scalarControl(value, attrs, type = scalarKind(value)) {
  return `<div class="typed-value"><select ${attrs} data-value-type aria-label="Value type">
    ${["string", "integer", "number", "boolean"].map((option) =>
      `<option value="${option}"${type === option ? " selected" : ""}>${option}</option>`).join("")}
    </select>${type === "boolean"
      ? `<select ${attrs} data-value aria-label="Value"><option value="true"${value ? " selected" : ""}>true</option><option value="false"${!value ? " selected" : ""}>false</option></select>`
      : `<input ${attrs} data-value aria-label="Value" value="${escapeHtml(
        type === "string" ? value : String(value))}">`}</div>`;
}

function typedRows(rows, name, index, addAction, removeAction, orderActions = false) {
  return `<div class="structured-rows">${rows.map(([type, raw], row) => {
    const value = type === "boolean" ? raw === "true" : raw;
    return `<div class="structured-row" data-row="${row}">
    ${scalarControl(value, `data-structured="${name}" data-step-index="${index}" data-row-index="${row}"`, type)}
    ${orderActions ? `<button type="button" data-action="value-up" data-row-index="${row}"${row === 0 ? " disabled" : ""}>Up</button>
    <button type="button" data-action="value-down" data-row-index="${row}"${row === rows.length - 1 ? " disabled" : ""}>Down</button>` : ""}
    <button type="button" data-action="${removeAction}" data-row-index="${row}">Remove</button>
  </div>`;
  }).join("")}</div><button type="button" data-action="${addAction}">Add value</button>`;
}

export function categoryRows(item) {
  if (item.categoryValues) return item.categoryValues;
  const values = item.fields?.categories === undefined ? item.step.categories
    : JSON.parse(item.fields.categories || "[]");
  return (values || []).map((value) => [scalarKind(value), String(value)]);
}

export function fillRows(item) {
  if (item.fillRows) return item.fillRows;
  const value = item.fields?.value === undefined ? item.step.value : JSON.parse(item.fields.value || "null");
  if (!value || typeof value !== "object" || Array.isArray(value)) return [];
  return Object.entries(value).map(([column, entry]) => [column, scalarKind(entry), String(entry)]);
}

export function sortDirections(item) {
  if (item.sortDirections) return item.sortDirections;
  const columns = item.fields?.by === undefined ? item.step.by
    : parseField(item.fields.by || "[]", { anyOf: [{ type: "string" }, { type: "array" }] });
  const ascending = item.fields?.ascending === undefined ? item.step.ascending
    : JSON.parse(item.fields.ascending || "true");
  const names = Array.isArray(columns) ? columns : columns ? [columns] : [];
  return Object.fromEntries(names.map((column, index) =>
    [column, Array.isArray(ascending) ? ascending[index] !== false : ascending !== false]));
}

export function columnSuggestions(draft, index, operations, sourceColumns = {}) {
  let columns = { ...sourceColumns };
  for (const item of draft.slice(0, index)) {
    if (item.enabled === false) continue;
    let step;
    try { step = readPlan([item], operations)[0]?.step; } catch { break; }
    if (!step) continue;
    const names = (value) => value === "*" ? Object.keys(columns)
      : typeof value === "string" ? [value] : value || [];
    if (step.operation === "rename_columns") {
      if (Object.keys(step.mapping).some((name) => !Object.hasOwn(columns, name))) break;
      const entries = Object.entries(columns).map(([name, dtype]) => [step.mapping[name] || name, dtype]);
      if (new Set(entries.map(([name]) => name)).size !== entries.length) break;
      columns = Object.fromEntries(entries);
    } else if (step.operation === "select_columns") {
      const selected = names(step.columns);
      if (!selected.length || new Set(selected).size !== selected.length
          || selected.some((name) => !Object.hasOwn(columns, name))) break;
      columns = Object.fromEntries(selected.map((name) => [name, columns[name]]));
    } else if (step.operation === "drop_columns" || step.operation === "set_index") {
      const selected = names(step.columns);
      if (!selected.length || new Set(selected).size !== selected.length
          || selected.some((name) => !Object.hasOwn(columns, name))) break;
      const next = { ...columns };
      for (const name of selected) delete next[name];
      if (!Object.keys(next).length) break;
      columns = next;
    } else if (["convert_numeric", "convert_datetime", "convert_category", "ordinal_encode", "scale_numeric"].includes(step.operation)) {
      const selected = step.column ? [step.column] : names(step.columns || "*");
      for (const name of selected) if (Object.hasOwn(columns, name)) columns[name] = "dtype not inferred";
    }
  }
  return columns;
}

function relevantField(item, schema, name, field) {
  if (item.step.operation !== "scale_numeric") return true;
  const method = item.fields?.method ? JSON.parse(item.fields.method)
    : item.step.method || schema.properties.method.default;
  const only = field.description?.match(/^(\w+) only/);
  return !only || only[1] === method;
}

export function stepFields(item, schema, index, columns = {}) {
  const fields = Object.entries(schema.properties).filter(([name, field]) =>
    name !== "operation" && relevantField(item, schema, name, field));
  const controls = fields.map(([name, field]) => {
    if (item.step.operation === "rename_columns" && name === "mapping") {
      let rows;
      try { rows = renameRows(item); } catch { /* Keep invalid legacy JSON editable below. */ }
      if (rows) return `<div class="rename-editor"><span>Rename columns *</span><div class="rename-rows">${
        rows.map(([from, to], row) => `<div class="rename-row" data-rename-row="${row}">
          ${columnControl({ step: { column: from || null } }, "column", { type: "string" },
            'data-rename="0" aria-label="Column to rename"', "Choose a column", columns)}
          <input data-rename="1" aria-label="New column name" value="${escapeHtml(to)}" placeholder="New name">
          <button type="button" data-action="remove-rename" data-rename-index="${row}">Remove</button>
        </div>`).join("")
      }</div><button type="button" data-action="add-rename">Add rename</button></div>`;
    }
    if (item.step.operation === "ordinal_encode" && name === "categories") {
      let values;
      try { values = categoryRows(item); } catch { /* Keep invalid legacy JSON editable below. */ }
      if (values) return `<div class="structured-editor"><span>Category order *</span>${
        typedRows(values, "categories", index, "add-category", "remove-category", true)
      }</div>`;
    }
    if (item.step.operation === "fill_missing" && name === "value") {
      let rows;
      try { rows = fillRows(item); } catch { /* Keep invalid legacy JSON editable below. */ }
      if (rows) {
        const raw = item.fields?.value === undefined ? item.step.value : JSON.parse(item.fields.value || "null");
        const mode = item.fillMode || (raw && typeof raw === "object" && !Array.isArray(raw) ? "columns" : "single");
        return `<div class="fill-editor"><span>Replacement value *</span>
          <select data-structured="fill-mode" aria-label="Replacement value mode">
            <option value="single"${mode === "single" ? " selected" : ""}>One value</option>
            <option value="columns"${mode === "columns" ? " selected" : ""}>Per column</option>
          </select>
          ${mode === "single" ? scalarControl(
            item.fillSingle ? item.fillSingle[0] === "boolean" ? item.fillSingle[1] === "true" : item.fillSingle[1]
              : raw != null && (typeof raw !== "object" || Array.isArray(raw)) ? raw : "",
            `data-structured="fill-single" data-step-index="${index}"`,
            item.fillSingle?.[0] || (raw != null && (typeof raw !== "object" || Array.isArray(raw)) ? scalarKind(raw) : "string"))
            : rows.map(([column, type, value], row) => `<div class="structured-row" data-fill-row="${row}">
              ${columnControl({ step: { column } }, "column", { type: "string" },
                `data-structured="fill-column" data-step-index="${index}" data-row-index="${row}" aria-label="Column to fill"`,
                "Choose a column", columns)}
              ${scalarControl(type === "boolean" ? value === "true" : value,
                `data-structured="fill-value" data-step-index="${index}" data-row-index="${row}"`, type)}
              <button type="button" data-action="remove-fill-row" data-row-index="${row}">Remove</button>
            </div>`).join("")}
          ${mode === "columns" ? '<button type="button" data-action="add-fill-row">Add column</button>' : ""}
        </div>`;
      }
    }
    if (item.step.operation === "sort_rows" && name === "ascending") {
      let directions;
      try { directions = sortDirections(item); } catch { /* Keep invalid legacy JSON editable below. */ }
      if (directions) {
        const ordered = Object.keys(directions);
        return `<div class="sort-directions"><span>Sort direction by column</span>${
          ordered.length ? ordered.map((column) => `<label>${column === "*" ? "All selected columns" : escapeHtml(column)}
            <select data-structured="sort-direction" data-sort-column="${escapeHtml(column)}">
              <option value="true"${directions[column] ? " selected" : ""}>Ascending</option>
              <option value="false"${!directions[column] ? " selected" : ""}>Descending</option>
            </select></label>`).join("") : "<small>Select sort columns to set direction.</small>"
        }</div>`;
      }
    }
    const required = schema.required?.includes(name);
    const raw = item.fields?.[name] ?? (name in item.step ? textValue(item.step[name], field) : "");
    const id = `step-${index}-${name}`;
    const attrs = `id="${id}" data-field="${name}"`;
    const options = choices(field);
    const fallback = required ? "Choose a value" : "default" in field
      ? `Default: ${JSON.stringify(field.default)}` : "Default";
    const column = ["column", "columns", "subset", "by"].includes(name)
      ? columnControl(item, name, field, attrs, fallback, columns) : null;
    const control = column || (options
      ? `<select ${attrs}><option value="">${escapeHtml(fallback)}</option>${options.map((value) => {
        const encoded = JSON.stringify(value);
        return `<option value="${escapeHtml(encoded)}"${raw === encoded ? " selected" : ""}>${escapeHtml(String(value))}</option>`;
      }).join("")}</select>`
      : `<input ${attrs} type="text" value="${escapeHtml(raw)}" placeholder="${escapeHtml(
        required ? fieldHint(field) : `${fallback}${fieldHint(field) ? ` · ${fieldHint(field)}` : ""}`
      )}">`);
    return `<label for="${id}">${escapeHtml(name)}${required ? " *" : ""}${control}
      ${field.description ? `<small>${escapeHtml(field.description)}</small>` : ""}</label>`;
  });
  if (item.step.operation !== "scale_numeric") return controls.join("");
  const advanced = fields.map(([name], i) => !["columns", "method"].includes(name) ? controls[i] : "").join("");
  const common = fields.map(([name], i) => ["columns", "method"].includes(name) ? controls[i] : "").join("");
  return common + (advanced ? `<details><summary>Scaling settings (optional)</summary>${advanced}</details>` : "");
}

function parseField(raw, field) {
  const variants = field.anyOf || [field];
  const types = variants.map((variant) => variant.type);
  if (choices(field)) return JSON.parse(raw);
  if (field.type === "string") return raw;
  if (types.every((type) => ["string", "array", "null"].includes(type))
      && types.includes("string") && !/^\s*[\["]/.test(raw) && raw !== "null") return raw;
  try {
    return JSON.parse(raw);
  } catch {
    if (types.includes("string") && !/^\s*[\[{"]/.test(raw)) return raw;
    throw new Error("Enter a valid JSON value.");
  }
}

export function readPlan(draft, operations) {
  return draft.flatMap((item, index) => {
    if (item.enabled === false) return [];
    const schema = operations[item.step.operation];
    if (!schema) throw new Error(`Step ${index + 1}: unsupported operation.`);
    const step = { operation: item.step.operation };
    for (const [name, field] of Object.entries(schema.properties)) {
      if (name === "operation") continue;
      if (!relevantField(item, schema, name, field)) continue;
      if (item.step.operation === "ordinal_encode" && name === "categories" && item.categoryValues) {
        step.categories = item.categoryValues.map((pair) => readScalar(pair, index, name));
        if (!step.categories.length) throw new Error(`Step ${index + 1}, categories: add at least one value.`);
        if (new Set(step.categories.map((value) => `${typeof value}:${JSON.stringify(value)}`)).size !== step.categories.length) {
          throw new Error(`Step ${index + 1}, categories: category values must be distinct.`);
        }
        continue;
      }
      if (item.step.operation === "fill_missing" && name === "value" && item.fillMode) {
        if (item.fillMode === "single") {
          step.value = readScalar(item.fillSingle, index, name);
        } else {
          if (!item.fillRows?.length) throw new Error(`Step ${index + 1}, value: add a column and replacement value.`);
          step.value = {};
          for (const [column, type, value] of item.fillRows) {
            if (!column || (!value.trim() && type !== "string") || Object.hasOwn(step.value, column)) {
              throw new Error(`Step ${index + 1}, value: choose unique columns and enter each replacement value.`);
            }
            const parsed = readScalar([type, value], index, name);
            Object.defineProperty(step.value, column, { value: parsed, enumerable: true });
          }
        }
        continue;
      }
      if (item.step.operation === "sort_rows" && name === "ascending" && item.sortDirections) {
        const by = item.fields?.by === undefined ? item.step.by : parseField(item.fields.by, schema.properties.by);
        const names = by === "*" ? Object.keys(item.sortDirections)
          : typeof by === "string" ? [by] : by || [];
        const directions = names.map((column) => item.sortDirections[column] !== false);
        if (by === "*" && names.length === 1 && names[0] === "*") step.ascending = directions[0];
        else if (directions.some((ascending) => !ascending)) step.ascending = directions;
        else if ("ascending" in item.step || "ascending" in (item.fields || {})) step.ascending = true;
        continue;
      }
      if (name === "mapping" && item.renames) {
        const mapping = {};
        for (const [from, to] of item.renames) {
          if (!from || !to) throw new Error(`Step ${index + 1}, mapping: choose a column and enter its new name.`);
          if (Object.hasOwn(mapping, from)) throw new Error(`Step ${index + 1}, mapping: ${from} is renamed more than once.`);
          Object.defineProperty(mapping, from, { value: to, enumerable: true });
        }
        if (!item.renames.length) throw new Error(`Step ${index + 1}, mapping: add at least one rename.`);
        step.mapping = mapping;
        continue;
      }
      if (!(name in (item.fields || {}))) {
        if (name in item.step) step[name] = item.step[name];
        else if (schema.required?.includes(name)) throw new Error(`Step ${index + 1}: ${name} is required.`);
        continue;
      }
      const raw = item.fields[name];
      if (!raw.trim()) {
        if (schema.required?.includes(name)) throw new Error(`Step ${index + 1}: ${name} is required.`);
        continue;
      }
      try {
        step[name] = parseField(raw, field);
      } catch (error) {
        throw new Error(`Step ${index + 1}, ${name}: ${error.message}`);
      }
    }
    return { step, ...(item.explanation ? { explanation: item.explanation } : {}) };
  });
}
