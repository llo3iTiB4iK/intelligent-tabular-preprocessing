const TomSelect = window.TomSelect;

export function updateColumnOptions(select, columns) {
  const picker = select.tomselect;
  if (!picker) return;
  picker.clearOptions();
  const options = [
    ...(select.dataset.column === "many" ? [{ value: "*", text: "All columns" }] : []),
    ...Object.entries(columns).map(([name, dtype]) => ({ value: JSON.stringify(name), text: name, dtype })),
    ...picker.items.filter((value) => value !== "*" && !Object.hasOwn(columns, JSON.parse(value)))
      .map((value) => ({ value, text: JSON.parse(value), dtype: "custom column" })),
  ];
  options.forEach((option) => {
    if (picker.options[option.value]) picker.updateOption(option.value, option);
    else picker.addOption(option);
  });
  picker.refreshOptions(false);
}

export function mountColumnSelects(root, disabled) {
  if (!TomSelect) return;
  root.querySelectorAll("select[data-column], select[data-target]").forEach((select) => {
    const target = select.hasAttribute("data-target");
    const render = (data, escape) => `<div><span class="column-option-name">${escape(data.text)}</span>${
      data.dtype ? `<span class="column-option-type">· ${escape(data.dtype)}</span>` : ""
    }</div>`;
    const picker = new TomSelect(select, {
      plugins: ["remove_button"],
      items: target ? (select.value ? [select.value] : []) : JSON.parse(select.dataset.selected),
      dropdownParent: "body",
      searchField: ["text", "dtype"],
      create: target ? false : (name) => ({ value: JSON.stringify(name), text: name, dtype: "custom column" }),
      persist: false,
      clearAfterSelect: true,
      render: { option: render, item: render },
      onItemAdd(value) {
        if (target || select.dataset.column === "one") return;
        if (value === "*") this.items.slice().filter((item) => item !== "*")
          .forEach((item) => this.removeItem(item, true));
        else if (this.items.includes("*")) this.removeItem("*", true);
      },
    });
    picker.dropdown.classList.add("column-picker-dropdown");
    if (disabled) picker.disable();
  });
}
