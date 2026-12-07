/* 识字拼音课文工作台前端增强：
 * - 词表录入：按字数动态生成逐字读音框，多组读音
 * - 课文点选：指定模式下选择同一段内的字位区间
 * - 模态框：为片段选择词/读音，支持新建与对失效选择的重选
 * - 删除确认、首页示例填充
 * 所有写操作仍是原生表单 POST（PRG），JS 只负责采集与交互。
 */
(function () {
  "use strict";

  const HAN_RANGE = /[㐀-䶿一-鿿豈-﫿]/;
  const hanCount = (s) => Array.from(s || "").filter((c) => HAN_RANGE.test(c)).length;

  function el(tag, attrs, children) {
    const node = document.createElement(tag);
    if (attrs) {
      Object.entries(attrs).forEach(([k, v]) => {
        if (k === "class") node.className = v;
        else if (k === "text") node.textContent = v;
        else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2), v);
        else node.setAttribute(k, v);
      });
    }
    (children || []).forEach((c) => node.appendChild(c));
    return node;
  }

  function showInlineError(form, message) {
    let box = form.querySelector(".js-form-error");
    if (!box) {
      box = el("div", { class: "flash flash-error js-form-error", role: "alert" });
      form.prepend(box);
    }
    box.textContent = message;
    box.hidden = false;
    box.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  /* ---------------- 删除确认（所有 data-confirm 表单） ---------------- */
  document.addEventListener("submit", (event) => {
    const form = event.target.closest("form[data-confirm]");
    if (form && !window.confirm(form.dataset.confirm || "确定执行该操作吗？")) {
      event.preventDefault();
    }
  });

  /* ---------------- 首页：填入示例内容 ---------------- */
  document.addEventListener("click", (event) => {
    const btn = event.target.closest("[data-fill-example]");
    if (!btn) return;
    const card = btn.closest(".card") || document;
    const title = card.querySelector('input[name="title"]');
    const content = card.querySelector('textarea[name="content"]');
    if (title && !title.value.trim()) title.value = "示例课：明天我们学习汉字";
    if (content) {
      content.value = "明天我们学习汉字。";
      content.focus();
    }
  });

  /* ---------------- 词表：动态逐字读音组 ---------------- */
  const wordForm = document.getElementById("word-form");
  if (wordForm) {
    const wordInput = document.getElementById("word-input");
    const groupsBox = document.getElementById("reading-groups");
    const addGroupBtn = document.getElementById("add-group-btn");
    const jsonHidden = document.getElementById("readings-json");

    function buildGroup(groupEl, n, values) {
      const charsBox = groupEl.querySelector(".group-chars");
      charsBox.innerHTML = "";
      for (let i = 0; i < n; i += 1) {
        const input = el("input", {
          type: "text",
          class: "group-reading-input",
          maxlength: "24",
          autocomplete: "off",
          placeholder: `第${i + 1}字读音`,
          "aria-label": `第 ${i + 1} 个字的读音`,
        });
        if (values && values[i] != null) input.value = values[i];
        const charLabel = el("span", { class: "group-char-hz", text: "" });
        const wrap = el("label", { class: "group-char" }, [charLabel, input]);
        // 字标签由词面按位置给出
        charLabel.textContent = Array.from(wordInput.value.trim())[i] || "";
        charsBox.appendChild(wrap);
      }
    }

    function refreshGroups() {
      const n = hanCount(wordInput.value);
      const groups = Array.from(groupsBox.querySelectorAll(".reading-group"));
      if (groups.length === 0) {
        groupsBox.appendChild(createGroup(n, []));
        return;
      }
      groups.forEach((g) => {
        const oldValues = Array.from(g.querySelectorAll(".group-reading-input")).map((i) => i.value);
        buildGroup(g, n, oldValues);
        g.querySelector(".group-index").textContent = `读音组 ${groups.indexOf(g) + 1}`;
      });
      addGroupBtn.disabled = n === 0;
      addGroupBtn.textContent = n === 0 ? "先输入词语，再填写逐字读音" : "＋ 添加一组读音";
    }

    function createGroup(n, values) {
      const group = el("div", { class: "reading-group" });
      const head = el("div", { class: "reading-group-head" });
      const idx = el("span", { class: "group-index", text: "读音组 1" });
      const del = el("button", {
        type: "button",
        class: "btn btn-tiny btn-danger js-remove-group",
        text: "删除该组",
      });
      del.addEventListener("click", () => {
        group.remove();
        renumberGroups();
      });
      head.appendChild(idx);
      head.appendChild(del);
      const charsBox = el("div", { class: "group-chars" });
      group.appendChild(head);
      group.appendChild(charsBox);
      buildGroup(group, n, values);
      return group;
    }

    function renumberGroups() {
      const groups = Array.from(groupsBox.querySelectorAll(".reading-group"));
      groups.forEach((g, i) => {
        g.querySelector(".group-index").textContent = `读音组 ${i + 1}`;
        g.querySelector(".js-remove-group").style.visibility = groups.length > 1 ? "visible" : "hidden";
      });
    }

    wordInput.addEventListener("input", refreshGroups);
    addGroupBtn.addEventListener("click", () => {
      const n = hanCount(wordInput.value);
      if (n === 0) {
        showInlineError(wordForm, "请先输入由汉字组成的词语。");
        wordInput.focus();
        return;
      }
      groupsBox.appendChild(createGroup(n, []));
      renumberGroups();
      const lastInputs = groupsBox.querySelectorAll(".reading-group:last-child .group-reading-input");
      if (lastInputs.length) lastInputs[0].focus();
    });

    wordForm.addEventListener("submit", (event) => {
      const word = wordInput.value.trim();
      const n = hanCount(word);
      const groupEls = Array.from(groupsBox.querySelectorAll(".reading-group"));
      const collected = [];
      for (const g of groupEls) {
        const inputs = Array.from(g.querySelectorAll(".group-reading-input"));
        const vals = inputs.map((i) => i.value.trim());
        if (vals.length !== n) {
          showInlineError(wordForm, `词语「${word}」有 ${n} 个汉字，但有一组读音的输入框数量不对。`);
          event.preventDefault();
          return;
        }
        if (vals.some((v) => !v)) {
          showInlineError(wordForm, `请把「${word}」每个字的读音都填完整（每组 ${n} 个音节）。`);
          event.preventDefault();
          return;
        }
        collected.push(vals);
      }
      if (collected.length === 0) {
        const bulk = wordForm.querySelector('textarea[name="readings_text"]');
        if (!bulk || !bulk.value.trim()) {
          showInlineError(wordForm, "请至少填写一组逐字读音。");
          event.preventDefault();
          return;
        }
        return; // 交给原生批量文本域提交
      }
      jsonHidden.value = JSON.stringify(collected);
    });

    refreshGroups();
    renumberGroups();
  }

  /* ---------------- 已有词：追加读音组的逐字表单 ---------------- */
  document.querySelectorAll("form.per-char-form").forEach((form) => {
    form.addEventListener("submit", (event) => {
      const inputs = Array.from(form.querySelectorAll(".per-char-input"));
      const join = form.querySelector(".per-char-join");
      const values = inputs.map((i) => i.value.trim());
      if (values.some((v) => !v)) {
        showInlineError(form, "请为每个字填写读音。");
        event.preventDefault();
        return;
      }
      join.value = values.join(" ");
    });
  });

  /* ---------------- 指定模式 + 模态框 ---------------- */
  const sheet = document.getElementById("text-sheet");
  const modal = document.getElementById("pick-modal");
  if (sheet && modal) {
    const textId = document.querySelector(".workbench")?.dataset.textId || "";
    const bootstrapNode = document.getElementById("lesson-bootstrap");
    const boot = bootstrapNode ? JSON.parse(bootstrapNode.textContent) : { words: [], selections: [] };

    const toggleBtn = document.getElementById("pick-toggle");
    const pickHint = document.getElementById("pick-hint");
    const pickBar = document.getElementById("pick-bar");
    const rangeText = document.getElementById("pick-range-text");
    const openBtn = document.getElementById("pick-open");
    const resetBtn = document.getElementById("pick-reset");
    const exitBtn = document.getElementById("pick-exit");

    const form = document.getElementById("pick-form");
    const startInput = document.getElementById("pick-start");
    const endInput = document.getElementById("pick-end");
    const spanTextNode = document.getElementById("pick-span-text");
    const wordSelect = document.getElementById("pick-word");
    const readingSelect = document.getElementById("pick-reading");
    const warningBox = document.getElementById("pick-warning");
    const cancelModalBtn = document.getElementById("pick-cancel-modal");

    let picking = false;
    let firstHi = null;
    let lastHi = null;
    let firstRun = null;
    let modalContext = null; // {mode:'create'|'edit', sid?:number}

    const cellByHi = (hi) => document.getElementById(`han-${hi}`);

    function currentRange() {
      if (firstHi === null || lastHi === null) return null;
      const lo = Math.min(firstHi, lastHi);
      const hi = Math.max(firstHi, lastHi) + 1;
      return { start: lo, end: hi };
    }

    function rangeLabel(start, end) {
      let text = "";
      for (let hi = start; hi < end; hi += 1) {
        const c = cellByHi(hi);
        text += c ? c.dataset.ch : "?";
      }
      return text;
    }

    function paintRange() {
      sheet.querySelectorAll(".han-cell.pick-range").forEach((c) => c.classList.remove("pick-range"));
      const range = currentRange();
      if (!range) {
        rangeText.textContent = "";
        openBtn.disabled = true;
        return;
      }
      for (let hi = range.start; hi < range.end; hi += 1) {
        cellByHi(hi)?.classList.add("pick-range");
      }
      rangeText.textContent = `「${rangeLabel(range.start, range.end)}」（字位 ${range.start + 1}–${range.end}）`;
      openBtn.disabled = false;
    }

    function setPicking(on) {
      picking = on;
      sheet.classList.toggle("picking", on);
      toggleBtn.setAttribute("aria-pressed", String(on));
      toggleBtn.textContent = on ? "✓ 退出指定模式" : "✎ 指定某处用词/读音";
      pickHint.hidden = on ? true : false;
      pickBar.hidden = !on;
      if (!on) {
        firstHi = lastHi = firstRun = null;
        paintRange();
      }
    }

    toggleBtn.addEventListener("click", () => setPicking(!picking));
    resetBtn.addEventListener("click", () => {
      firstHi = lastHi = firstRun = null;
      paintRange();
    });
    exitBtn.addEventListener("click", () => setPicking(false));

    sheet.addEventListener("click", (event) => {
      if (!picking) return;
      const cell = event.target.closest(".han-cell");
      if (!cell || !sheet.contains(cell)) return;
      const hi = Number(cell.dataset.hi);
      const run = Number(cell.dataset.run);
      if (firstHi === null || run !== firstRun) {
        firstHi = hi;
        lastHi = hi;
        firstRun = run;
      } else {
        lastHi = hi;
      }
      paintRange();
    });

    function setWarning(msg) {
      if (msg) {
        warningBox.textContent = msg;
        warningBox.hidden = false;
      } else {
        warningBox.hidden = true;
        warningBox.textContent = "";
      }
    }

    function fillReadingOptions(wordId, preferredReadingId, hadSnapshot) {
      readingSelect.innerHTML = "";
      const word = boot.words.find((w) => w.id === Number(wordId));
      if (!word) {
        readingSelect.appendChild(el("option", { value: "", text: "（请先选择用词）" }));
        return;
      }
      word.readings.forEach((r, idx) => {
        const opt = el("option", {
          value: String(r.id),
          text: `第${idx + 1}组：${r.pinyin.join(" ")}`,
        });
        readingSelect.appendChild(opt);
      });
      const wordOnly = el("option", { value: "", text: "仅指定用词（不固定读音）" });
      readingSelect.appendChild(wordOnly);

      if (preferredReadingId != null && word.readings.some((r) => r.id === Number(preferredReadingId))) {
        readingSelect.value = String(preferredReadingId);
      } else if (hadSnapshot) {
        // 原读音已删除：提示并默认第一组（没有则落到仅用词）
        setWarning("原来选择的读音组已不在词表中，请重新选择一组读音，或选择「仅指定用词」。");
        readingSelect.value = word.readings.length ? String(word.readings[0].id) : "";
      } else {
        readingSelect.value = word.readings.length ? String(word.readings[0].id) : "";
      }
    }

    function openModal(ctx) {
      modalContext = ctx;
      form.action = ctx.mode === "create"
        ? `/texts/${textId}/selections`
        : `/selections/${ctx.sid}/update`;
      startInput.value = String(ctx.start);
      endInput.value = String(ctx.end);
      const slice = rangeLabel(ctx.start, ctx.end);
      spanTextNode.textContent = `「${slice}」`;
      setWarning("");

      wordSelect.innerHTML = "";
      const candidates = boot.words.filter((w) => w.text === slice);
      if (candidates.length === 0) {
        const opt = el("option", { value: "", text: `词表中没有与「${slice}」同字的词` });
        wordSelect.appendChild(opt);
        wordSelect.disabled = true;
        readingSelect.innerHTML = "";
        readingSelect.appendChild(el("option", { value: "", text: "—" }));
        setWarning(`请先在左侧词表添加词「${slice}」并填写至少一组逐字读音，然后再指定；也可以关闭本框后取消已有指定。`);
      } else {
        wordSelect.disabled = false;
        candidates.forEach((w) => {
          wordSelect.appendChild(el("option", {
            value: String(w.id),
            text: `${w.text}（${w.readings.length} 组读音）`,
          }));
        });
        let preWord = ctx.wordId != null ? Number(ctx.wordId) : candidates[0].id;
        if (!candidates.some((w) => w.id === preWord)) preWord = candidates[0].id;
        wordSelect.value = String(preWord);
        fillReadingOptions(wordSelect.value, ctx.readingId, ctx.hadReadingSnapshot);
        if (ctx.wordMissing) {
          setWarning(`原选用词已从词表删除；若你已重新添加「${slice}」，请在上面选择新词，否则请取消该指定。`);
        }
      }
      modal.hidden = false;
      wordSelect.focus();
    }

    function closeModal() {
      modal.hidden = true;
      modalContext = null;
    }

    openBtn.addEventListener("click", () => {
      const range = currentRange();
      if (!range) return;
      openModal({ mode: "create", start: range.start, end: range.end });
    });

    document.addEventListener("click", (event) => {
      const btn = event.target.closest("[data-reselect]");
      if (!btn) return;
      const sid = Number(btn.dataset.reselect);
      const sel = boot.selections.find((s) => s.id === sid);
      if (!sel) return;
      openModal({
        mode: "edit",
        sid,
        start: sel.han_start,
        end: sel.han_end,
        wordId: sel.word_id,
        readingId: sel.reading_id,
        hadReadingSnapshot: sel.issue_kind === "reading_deleted",
        wordMissing: sel.issue_kind === "word_deleted" || sel.word_id == null,
      });
    });

    wordSelect.addEventListener("change", () => {
      setWarning("");
      fillReadingOptions(wordSelect.value, null, false);
    });

    cancelModalBtn.addEventListener("click", closeModal);
    modal.addEventListener("click", (event) => {
      if (event.target === modal) closeModal();
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && !modal.hidden) closeModal();
    });

    form.addEventListener("submit", (event) => {
      if (wordSelect.disabled || !wordSelect.value) {
        event.preventDefault();
        setWarning("请先选择一个与片段同字的词；若词表中没有，请先添加词表。");
      }
    });
  }

  /* ---------------- 预习推荐工作台：最多 6 篇 + 勾选采集 ---------------- */
  const prepForm = document.getElementById("prep-config-form");
  if (prepForm) {
    const maxLessons = Number(prepForm.dataset.maxLessons || 6);
    const checks = Array.from(prepForm.querySelectorAll(".prep-lesson-check"));
    const counter = document.getElementById("prep-selected-count");

    function refreshPrepSelection() {
      const selected = checks.filter((c) => c.checked);
      if (counter) counter.textContent = String(selected.length);
      checks.forEach((c) => {
        const row = c.closest(".prep-lesson-row");
        if (row) row.classList.toggle("is-checked", c.checked);
        // 达到上限后禁止再勾未选项（已选的仍可取消）
        c.disabled = !c.checked && selected.length >= maxLessons;
      });
    }

    checks.forEach((c) => {
      c.addEventListener("change", () => {
        const selected = checks.filter((x) => x.checked);
        if (selected.length > maxLessons) {
          c.checked = false;
          showInlineError(prepForm, `一次最多选择 ${maxLessons} 篇自读课文，请先取消其他课文。`);
        }
        refreshPrepSelection();
      });
    });

    const selectPrintable = document.getElementById("prep-select-printable");
    if (selectPrintable) {
      selectPrintable.addEventListener("click", () => {
        checks.forEach((c) => {
          const row = c.closest(".prep-lesson-row");
          const badge = row ? row.querySelector(".badge-ok") : null;
          if (badge && checks.filter((x) => x.checked).length < maxLessons) c.checked = true;
        });
        refreshPrepSelection();
      });
    }
    const clearAll = document.getElementById("prep-clear-all");
    if (clearAll) {
      clearAll.addEventListener("click", () => {
        checks.forEach((c) => { c.checked = false; });
        refreshPrepSelection();
      });
    }
    refreshPrepSelection();
  }

  const taughtForm = document.getElementById("taught-form");
  if (taughtForm) {
    const taughtJson = document.getElementById("taught-json");
    const taughtChecks = Array.from(taughtForm.querySelectorAll(".teach-check"));

    const syncTaughtJson = () => {
      if (!taughtJson) return;
      taughtJson.value = JSON.stringify(
        taughtChecks
          .filter((c) => c.checked)
          .map((c) => ({ ch: c.dataset.ch, pinyin: c.dataset.py }))
      );
    };
    taughtForm.addEventListener("submit", syncTaughtJson);
    const allBtn = document.getElementById("taught-all");
    const noneBtn = document.getElementById("taught-none");
    if (allBtn) allBtn.addEventListener("click", () => {
      taughtChecks.forEach((c) => { c.checked = true; });
    });
    if (noneBtn) noneBtn.addEventListener("click", () => {
      taughtChecks.forEach((c) => { c.checked = false; });
    });
  }
})();
