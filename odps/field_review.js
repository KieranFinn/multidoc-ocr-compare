// Items apply only to the reviewed snapshot. A subsequent workbench edit supersedes them.
const reviewFilters = [
  ["batch_applied", "本轮已采纳修改"], ["batch_resolved", "本轮已消除差异"],
  ["batch_added", "本轮新增差异"], ["batch_held", "证据不足或未通过校验"],
  ["batch_reference", "本轮书目复核"], ["batch_korean", "韩摘复核"], ["batch_abstract", "英摘复核"],
  ["batch_retried", "短字段重试"], ["batch_display", "仅修正报表显示"]
];
function reviewItem(row, i) {
  if (!row) return;
  const id = row[0] + "/" + row[1];
  if (data.currentDocuments?.[id]?.time !== row[5]) return;
  const field = fieldKeys[i];
  const latest = data.fieldReview?.items?.[id]?.[field];
  if (latest) return latest;
  const prior = data.previousFieldReview?.items?.[id]?.[field] ?? data.earlierFieldReview?.items?.[id]?.[field];
  if (prior) return {...prior, priorBatch: true};
}
function reviewMatches(entry, filter) {
  const item = reviewItem(entry.row, entry.i);
  if (!item) return false;
  if (filter === "batch_reference") return !item.priorBatch && Boolean(item.referenceRetry);
  if (filter === "batch_korean") return Boolean(item.koreanRetry);
  if (filter === "batch_abstract") return Boolean(item.abstractRetry);
  if (item.priorBatch && ["abstract_retry", "korean_abstract_retry", "reference_retry"].includes(data.metadataRefresh?.batch)) {
    if (filter === "batch_retried") return Boolean(item.retried);
    return filter === "batch_display" && Boolean(item.displayOnly);
  }
  if (item.priorBatch && (filter !== "batch_held" || data.metadataRefresh?.batch === "heading_retry")) return false;
  if (filter === "batch_retried") return Boolean(item.retried);
  if (filter === "batch_display") return Boolean(item.displayOnly);
  if (filter === "batch_applied") return Boolean(item.applied);
  if (filter === "batch_resolved") return item.change === "resolved";
  if (filter === "batch_added") return item.change === "added";
  return filter === "batch_held" && (item.relationHeld || ["defer", "rejected", "partial", "no_response"].includes(item.action));
}
function reviewDescription(item) {
  const parts = [];
  if (item.applied) {
    if (item.referenceRetry || item.action === "source_checked") parts.push("已按原刊版面修正");
    else if (item.koreanRetry) parts.push("已按原刊修正");
    else if (item.abstractRetry) parts.push("已按原刊 OCR 补全");
    else if (item.action === "printed_byline") parts.push("原刊署名核对已修正");
    else if (item.action === "corroborated") parts.push("已按原刊和 AI 复核补全署名");
    else if (item.printedCheck) parts.push("AI 补全后已按原刊核字");
    else if (item.action === "partial") parts.push("已采纳部分修改");
    else if (item.bindings && !("previous" in item)) parts.push("已更新作者与机构关联");
    else parts.push("已采纳 AI 修改");
  } else {
    const text = {keep:"AI 建议保留", defer:"证据不足，保留原值", rejected:"未通过校验，保留原值",
      corroborated:"AI 与原刊署名一致", no_response:"未收到有效答复，保留原值", derived:"按页码重算"};
    if (text[item.action]) parts.push(text[item.action]);
  }
  if (item.referenceRetry || item.abstractRetry || item.koreanRetry) {
    parts.unshift(item.referenceRetry ? "书目复核" : item.koreanRetry ? "韩摘复核" : "英摘复核");
    if (item.reviewPages?.length) parts.push("第 " + item.reviewPages.join("、") + " 页");
    if (item.reviewNote) parts.push(item.reviewNote);
  }
  if (item.retried) parts.unshift("短字段重试");
  if (item.displayOnly) parts.push("恢复已抽取的英文名显示");
  if (item.relationHeld) parts.push("机构关联未采纳");
  if (item.change) parts.push(item.change === "resolved" ? "差异已消除" : "新增差异");
  if (item.priorBatch && parts.length) parts.unshift("此前复核");
  return parts.join(" · ");
}
function reviewDetails(row, i, status, extra) {
  const item = reviewItem(row, i);
  if (!item) return;
  const note = reviewDescription(item);
  if (note) status.append(el("span", note, "pill " + (item.change === "added" ? "c-amber" : "c-blue")));
  if ("previous" in item) {
    const block = el("details", undefined, "review-prior");
    const was = item.oldState ? " · " + data.states[item.oldState] : "";
    block.append(el("summary", "查看修改前的本地值" + was), el("pre", item.previous || "原值为空"));
    extra.unshift(block);
  } else if (item.retried) {
    const previous = data.previousFieldReview?.items?.[row[0] + "/" + row[1]]?.[fieldKeys[i]];
    if (previous && "previous" in previous) {
      const block = el("details", undefined, "review-prior");
      block.append(el("summary", "查看上轮修正前的本地值"), el("pre", previous.previous || "原值为空"));
      extra.unshift(block);
    }
  }
}
