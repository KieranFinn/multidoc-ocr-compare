(() => {
  "use strict";

  const data = globalThis.kciOdpsComparison;
  delete globalThis.kciOdpsComparison;
  if (!data || !Array.isArray(data.fields) || document.getElementById("kci-odps-panel")) return;

  const host = document.createElement("span");
  host.id = "kci-odps-panel";
  const shadow = host.attachShadow({ mode: "open" });
  shadow.innerHTML = `
    <style>
      :host { display: inline-block; margin: 0 0 0 10px; vertical-align: middle; }
      button { font: inherit; cursor: pointer; }
      #open { color: #1e3a5f; background: #eff6ff; border: 1px solid #93c5fd;
        border-radius: 5px; padding: 3px 10px; font-size: 12px; font-weight: 600; white-space: nowrap; }
      #open:hover { background: #dbeafe; }
      dialog { box-sizing: border-box; width: min(880px, calc(100vw - 32px));
        max-height: calc(100vh - 40px); max-height: calc(100dvh - 40px); padding: 0;
        border: 1px solid #cbd5e1; border-radius: 10px; color: #172435; background: #fff;
        font-size: 14px; box-shadow: 0 14px 48px #0f172a50; }
      dialog::backdrop { background: #0f172a65; }
      .bar { position: sticky; top: 0; z-index: 1; padding: 16px 20px 12px; background: #fff;
        border-bottom: 1px solid #e2e8f0; }
      .heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
      h2 { margin: 0; font-size: 18px; }
      #close { color: #334155; background: #f8fafc; border: 1px solid #cbd5e1;
        border-radius: 5px; padding: 4px 10px; white-space: nowrap; }
      .meta { margin: 7px 0 0; color: #475569; font-size: 12px; overflow-wrap: anywhere; }
      #fields { padding: 12px 20px 20px; }
      details { border-bottom: 1px solid #e2e8f0; }
      summary { padding: 10px 2px; cursor: pointer; font-weight: 600; }
      .status { margin-left: 7px; padding: 2px 6px; border-radius: 4px;
        color: #1e40af; background: #eff6ff; font-size: 12px; font-weight: normal; }
      .shape { margin-left: 8px; color: #475569; font-size: 12px; font-weight: normal; }
      .values { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; padding: 0 0 12px; }
      .value { min-width: 0; padding: 9px 11px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px; }
      .value h3 { margin: 0 0 5px; color: #334155; font-size: 12px; }
      pre { margin: 0; font: inherit; white-space: pre-wrap; overflow-wrap: anywhere;
        line-height: 1.55; max-height: 17rem; overflow: auto; }
      ol { margin: 0; padding-left: 2em; max-height: 17rem; overflow: auto; }
      li { white-space: pre-wrap; overflow-wrap: anywhere; margin-bottom: .3em; }
      .empty { color: #64748b; }
      @media (max-width: 550px) {
        .values { grid-template-columns: minmax(0, 1fr); }
        .bar, #fields { padding-left: 12px; padding-right: 12px; }
      }
    </style>
    <button type="button" id="open" aria-haspopup="dialog">ODPS 字段差异</button>
    <dialog aria-labelledby="heading">
      <div class="bar">
        <div class="heading">
          <h2 id="heading">ODPS 字段差异</h2>
          <button type="button" id="close" autofocus>关闭</button>
        </div>
        <p class="meta"></p>
      </div>
      <div id="fields"></div>
    </dialog>
  `;

  function element(tag, text, className) {
    const node = document.createElement(tag);
    node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function valueBox(label, value, ordered) {
    const box = element("div", "", "value");
    if (ordered?.length) {
      const list = document.createElement("ol");
      list.tabIndex = 0;
      for (const [number, raw] of ordered) {
        const li = element("li", raw);
        li.value = number;
        list.append(li);
      }
      box.append(element("h3", label), list);
      return box;
    }
    const content = element("pre", value || "（空）", value ? "" : "empty");
    if (value && value.length > 350) content.tabIndex = 0;
    box.append(element("h3", label), content);
    return box;
  }

  const dialog = shadow.querySelector("dialog");
  const trigger = shadow.querySelector("#open");
  const fields = shadow.querySelector("#fields");
  shadow.querySelector(".meta").textContent = [
    "article_kci_id " + data.article,
    data.workspace + " / " + data.doc,
    data.basis,
    data.snapshot ? "本地快照 " + data.snapshot : "",
  ].filter(Boolean).join("　");

  for (const field of data.fields) {
    const row = document.createElement("details");
    row.dataset.field = field.key;
    const summary = element("summary", field.label);
    summary.append(element("span", field.status, "status"));
    if (field.shape) summary.append(element("span", field.shape, "shape"));
    const values = element("div", "", "values");
    values.append(valueBox("本地值", field.local, field.ordered?.local),
                  valueBox("ODPS 值", field.odps, field.ordered?.odps));
    row.append(summary, values);
    fields.append(row);
  }
  if (fields.firstElementChild) fields.firstElementChild.open = true;
  else fields.append(element("p", "这篇论文的对比字段没有差异。"));

  trigger.addEventListener("click", () => dialog.showModal());
  shadow.querySelector("#close").addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => trigger.focus());

  const header = document.querySelector("body > header");
  if (header) header.insertBefore(host, header.querySelector(":scope > nav"));
  else document.body.prepend(host);
})();
