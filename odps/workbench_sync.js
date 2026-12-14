globalThis.kciApplyOdpsUpdates = function (data) {
  "use strict";
  const updates = globalThis.kciOdpsWorkbenchUpdates;
  if (!updates) return;

  const coverage = new Map(data.coverage.map(row => [row.ws, row]));
  let changed = 0;
  let latest = "";
  for (const row of data.records) {
    const key = row[0] + "/" + row[1];
    const change = updates[key];
    if (!change || change.snapshot < row[5]) continue;
    row[3] = change.title;
    row[5] = change.snapshot;
    for (const [index, cell] of change.cells) row[6][index] = cell;
    row[7] = change.titles;
    if (change.viewer) data.viewers[key] = change.viewer;
    const workspace = coverage.get(row[0]);
    if (workspace && change.snapshot > workspace.last) workspace.last = change.snapshot;
    if (change.snapshot > latest) latest = change.snapshot;
    changed++;
  }
  if (changed) {
    const status = document.createElement("p");
    status.textContent = `工作台已同步 ${changed.toLocaleString("zh-CN")} 篇，最新快照 ${latest}。源字段覆盖表使用基础报告快照。`;
    document.getElementById("coverage-info")?.append(status);
  }
};
