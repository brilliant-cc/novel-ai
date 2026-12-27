const OBJECT_TEMPLATES = {
  character: ["身份定位", "核心矛盾", "关系网络", "外显特征", "禁忌与边界", "写法注意"],
  relation: ["关系双方", "当前状态", "张力来源", "不可说破点", "关键场景", "推进方向"],
  chapter: ["章节目标", "情绪走向", "推进内容", "涉及角色", "关联场景", "结尾落点"],
  scene: ["场景目标", "冲突点", "参与角色", "情绪温度", "关联章节", "关联关系"],
  note: ["观察", "待补充", "后续问题"],
  review: ["本轮判断", "有效之处", "风险提醒", "后续建议"],
};

const COPY = {
  emptyProfile: "作者画像会在你持续使用后逐步变得更稳定，这里只展示去重后的核心理解。",
  noPendingReviews: "当前没有待确认理解。",
  noProjectSummary: "选择作品后，这里会显示作品摘要、当前阶段和最近关注。",
  noObjectSummary: "选择作品后，这里会显示角色、关系、章节、场景等对象摘要。",
  noArchivePreview: "会话归档后，这里会显示即将写入 Obsidian vault 的结构化内容。",
  noDiscussionArchivePreview: "作品讨论归档后，这里会显示写入作品 notes 或 inbox 的结果。",
  noDraftProject: "选择作品后，这里会显示章节列表。",
  noDrafts: "暂无章节，点击“新建章节”开始。",
  noVaultFiles: "vault 中没有可导入的 Markdown 文件。",
  scanningVault: "正在扫描 vault 文件…",
  processing: "处理中…",
  discussionProcessing: "讨论进行中…",
  archiving: "正在归档…",
  discussionArchiving: "正在归档讨论…",
  archived: "会话已归档。",
  discussionArchived: "讨论已归档。",
  sessionIdle: "尚未开始会话",
  discussionIdle: "尚未开始作品讨论",
  unsaved: "未保存",
  saved: "已保存",
  saving: "保存中…",
  importedPrefix: "已导入：",
  localSingleUser: "单人本地使用",
  selectedProjectHint: "当前已绑定作品，将归档到该作品的 notes。",
  inboxHint: "当前未绑定作品，将归档到 inbox。",
  draftSelectionPrompt: "请帮我分析这段选中文本：",
  draftWholePrompt: "请帮我分析当前章节的整体状态。",
};

const state = {
  sessionId: null,
  discussionSessionId: null,
  lastUserText: "",
  projects: [],
  selectedProjectId: "",
  projectObjects: [],
  profileBundle: null,
  draftContext: null,
};

const draftState = {
  projectId: "",
  chapters: [],
  activeChapter: null,
  lastSavedContent: "",
  debounceTimer: null,
};

const nodes = {
  form: document.getElementById("chat-form"),
  composer: document.getElementById("composer"),
  messages: document.getElementById("messages"),
  inputType: document.getElementById("input-type"),
  mode: document.getElementById("mode"),
  taskType: document.getElementById("task-type"),
  allowRewrite: document.getElementById("allow-rewrite"),
  goal: document.getElementById("goal"),
  constraints: document.getElementById("constraints"),
  projectSelect: document.getElementById("project-select"),
  targetObjectType: document.getElementById("target-object-type"),
  targetObjectId: document.getElementById("target-object-id"),
  linkedObjectIds: document.getElementById("linked-object-ids"),
  profile: document.getElementById("profile"),
  reviewActions: document.getElementById("review-actions"),
  pendingProfiles: document.getElementById("pending-profiles"),
  projectSummary: document.getElementById("project-summary"),
  objectSummary: document.getElementById("object-summary"),
  archive: document.getElementById("archive"),
  closeSession: document.getElementById("close-session"),
  sessionStatus: document.getElementById("session-status"),
  discussionForm: document.getElementById("discussion-form"),
  discussionComposer: document.getElementById("discussion-composer"),
  discussionMessages: document.getElementById("discussion-messages"),
  discussionProjectSelect: document.getElementById("discussion-project-select"),
  discussionGoal: document.getElementById("discussion-goal"),
  discussionConstraints: document.getElementById("discussion-constraints"),
  discussionTargetType: document.getElementById("discussion-target-type"),
  discussionTargetObjectId: document.getElementById("discussion-target-object-id"),
  discussionLinkedObjectIds: document.getElementById("discussion-linked-object-ids"),
  discussionStatus: document.getElementById("discussion-status"),
  discussionCloseSession: document.getElementById("discussion-close-session"),
  discussionArchive: document.getElementById("discussion-archive"),
  discussionTargetHint: document.getElementById("discussion-target-hint"),
  projectForm: document.getElementById("project-form"),
  projectTitle: document.getElementById("project-title"),
  projectConcept: document.getElementById("project-concept"),
  projectStyleGoal: document.getElementById("project-style-goal"),
  objectForm: document.getElementById("object-form"),
  objectType: document.getElementById("object-type"),
  objectTitle: document.getElementById("object-title"),
  objectSummaryInput: document.getElementById("object-summary-input"),
  objectLinkedIds: document.getElementById("object-linked-ids"),
  objectTemplateFields: document.getElementById("object-template-fields"),
  contextObjectIds: document.getElementById("context-object-ids"),
  contextSourceSummary: document.getElementById("context-source-summary"),
  draftProjectSelect: document.getElementById("draft-project-select"),
  chapterList: document.getElementById("chapter-list"),
  draftEditor: document.getElementById("draft-editor"),
  chapterTitle: document.getElementById("chapter-title"),
  wordCount: document.getElementById("word-count"),
  saveStatus: document.getElementById("save-status"),
  newChapterBtn: document.getElementById("new-chapter-btn"),
  reloadDraftsBtn: document.getElementById("reload-drafts-btn"),
  importFileBtn: document.getElementById("import-file-btn"),
  importModal: document.getElementById("import-modal"),
  importModalClose: document.getElementById("import-modal-close"),
  importFileList: document.getElementById("import-file-list"),
  sendSelectionBtn: document.getElementById("send-selection-btn"),
};

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function normalizeSummaryItem(value) {
  return String(value ?? "")
    .replace(/\s+/g, "")
    .replace(/[：:；;，,。.！!？?“”"'（）()\[\]【】]/g, "")
    .toLowerCase();
}

function dedupeItems(items) {
  const seen = new Set();
  return (items || []).filter((item) => {
    const normalized = normalizeSummaryItem(item);
    if (!normalized || seen.has(normalized)) return false;
    seen.add(normalized);
    return true;
  });
}

function parseDelimited(value) {
  return String(value || "")
    .split("/")
    .map((item) => item.trim())
    .filter(Boolean);
}

function setText(node, text) {
  if (node) node.textContent = text;
}

function setHtml(node, html) {
  if (node) node.innerHTML = html;
}

function setSaveStatus(text, stateName = "") {
  if (!nodes.saveStatus) return;
  nodes.saveStatus.textContent = text;
  nodes.saveStatus.className = `save-status${stateName ? ` ${stateName}` : ""}`;
}

async function request(url, options = {}) {
  const response = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    credentials: "same-origin",
    ...options,
  });
  if (response.status === 401) {
    showLoginGate();
    const payload = await response.json().catch(() => ({}));
    throw new Error(payload.error || "unauthorized");
  }
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(payload.error || payload.summary || `Request failed: ${response.status}`);
  }
  return payload;
}

function showLoginGate() {
  let gate = document.getElementById("login-gate");
  if (!gate) {
    gate = document.createElement("div");
    gate.id = "login-gate";
    document.body.appendChild(gate);
  }
  gate.classList.remove("hidden");
  gate.style.cssText =
    "position:fixed;inset:0;background:rgba(10,10,20,0.92);backdrop-filter:blur(12px);display:flex;align-items:center;justify-content:center;z-index:9999;";
  gate.innerHTML = `
    <div id="login-form">
      <h2>登录 Literary AI</h2>
      <p id="login-error"></p>
      <input id="login-password" type="password" placeholder="应用口令" autocomplete="current-password">
      <button id="login-submit" type="button">登录</button>
    </div>
  `;
  const input = document.getElementById("login-password");
  const errBox = document.getElementById("login-error");
  const submitBtn = document.getElementById("login-submit");

  async function doLogin() {
    errBox.textContent = "";
    submitBtn.disabled = true;
    submitBtn.textContent = "登录中…";
    try {
      const response = await fetch("/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ password: input.value }),
      });
      if (response.status === 429) {
        errBox.textContent = "尝试次数过多，请稍后再试。";
        return;
      }
      if (!response.ok) {
        errBox.textContent = "口令错误，请重试。";
        return;
      }
      gate.style.display = "none";
      boot().catch((error) => {
        setText(nodes.sessionStatus, `初始化失败：${error.message}`);
      });
    } catch (error) {
      errBox.textContent = `登录失败：${error.message}`;
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = "登录";
    }
  }

  submitBtn.addEventListener("click", doLogin);
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      doLogin();
    }
  });
  input.focus();
}

async function ensureAuthenticated() {
  try {
    const status = await fetch("/auth/status", { credentials: "same-origin" }).then((r) => r.json());
    if (status.password_configured && !status.authenticated) {
      showLoginGate();
      return false;
    }
    return true;
  } catch (error) {
    return true;
  }
}

function renderMessage(targetNode, role, content, signals = []) {
  if (!targetNode) return;
  const article = document.createElement("article");
  article.className = `message ${role}`;
  article.innerHTML = `
    <small>${role === "assistant" ? "AI" : "你"}</small>
    <div>${escapeHtml(content).replaceAll("\n", "<br>")}</div>
  `;
  if (signals.length) {
    const chips = document.createElement("div");
    chips.className = "chips";
    for (const signal of dedupeItems(signals).slice(0, 4)) {
      const chip = document.createElement("span");
      chip.className = "chip";
      chip.textContent = signal;
      chips.appendChild(chip);
    }
    article.appendChild(chips);
  }
  targetNode.appendChild(article);
  targetNode.scrollTop = targetNode.scrollHeight;
}

function renderProfile(bundle) {
  if (!nodes.profile || !nodes.reviewActions) return;
  state.profileBundle = bundle;
  const profile = bundle.profile || {};
  const sections = [
    ["核心偏好", dedupeItems(bundle.core_preferences || [])],
    ["明确反感", dedupeItems(bundle.core_anti_preferences || [])],
    ["风格信号", dedupeItems(bundle.core_style_signals || [])],
    ["待确认理解", dedupeItems(bundle.recent_pending_understandings || [])],
  ];
  const recentChanges = dedupeItems(bundle.recent_profile_changes || []);
  const cards = sections
    .map(([label, items]) => {
      const value = items.length ? items.map(escapeHtml).join(" / ") : "暂无";
      return `<p><strong>${label}</strong><br>${value}</p>`;
    })
    .join("");

  setHtml(
    nodes.profile,
    `
      <p><strong>核心摘要</strong><br>${COPY.emptyProfile}</p>
      ${cards}
      <p><strong>最近变化</strong><br>${recentChanges.length ? recentChanges.map(escapeHtml).join(" / ") : "暂无"}</p>
      <p><strong>最近更新时间</strong><br>${escapeHtml(profile.updated_at || "未记录")}</p>
    `,
  );

  renderReviewActions(bundle.pending_understandings || []);
}

function renderReviewActions(reviews) {
  if (!nodes.reviewActions) return;
  if (!reviews.length) {
    setHtml(nodes.reviewActions, `<p>${COPY.noPendingReviews}</p>`);
    return;
  }
  setHtml(
    nodes.reviewActions,
    reviews
      .map(
        (record) => `
          <div class="stack" data-review-id="${escapeHtml(record.review_id)}">
            <p><strong>${escapeHtml(record.note)}</strong><br>${escapeHtml(record.related_project_id || "全局理解")}</p>
            <label>
              修正内容
              <input
                data-review-revise="${escapeHtml(record.review_id)}"
                type="text"
                placeholder="如果要修正，可以在这里写更准确的表达"
              >
            </label>
            <div class="action-row">
              <button type="button" data-review-action="confirm" data-review-id="${escapeHtml(record.review_id)}">确认</button>
              <button type="button" data-review-action="revise" data-review-id="${escapeHtml(record.review_id)}">修正</button>
              <button type="button" data-review-action="delete" data-review-id="${escapeHtml(record.review_id)}">删除</button>
            </div>
          </div>
        `,
      )
      .join(""),
  );
}

function renderPendingProfiles(pending) {
  if (!nodes.pendingProfiles) return;
  if (!pending.length) {
    setHtml(nodes.pendingProfiles, `<p>当前没有待审阅的候选画像。</p>`);
    return;
  }
  setHtml(
    nodes.pendingProfiles,
    pending
      .map((item) => {
        const preview = (item.preview || []).map((line) => escapeHtml(line)).join("<br>");
        return `
          <div class="stack" data-pending-filename="${escapeHtml(item.filename)}">
            <p><strong>候选画像（待审阅）</strong><br>
            ${escapeHtml(item.created_at || "日期未记录")} · 置信度 ${escapeHtml(item.confidence || "未记录")}</p>
            ${preview ? `<p>${preview}</p>` : ""}
            <div class="action-row">
              <button type="button" data-pending-action="accept" data-pending-filename="${escapeHtml(item.filename)}">接受并写入主画像</button>
              <button type="button" data-pending-action="reject" data-pending-filename="${escapeHtml(item.filename)}">拒绝</button>
            </div>
          </div>
        `;
      })
      .join(""),
  );
}

async function loadPendingProfiles() {
  if (!nodes.pendingProfiles) return;
  const payload = await request("/api/profile/pending");
  renderPendingProfiles(payload.pending || []);
}

async function handlePendingProfileAction(event) {
  const button = event.target.closest("[data-pending-action]");
  if (!button) return;
  const action = button.getAttribute("data-pending-action");
  const filename = button.getAttribute("data-pending-filename");
  if (!action || !filename) return;
  try {
    await request(`/api/profile/pending/${encodeURIComponent(filename)}/${action}`, {
      method: "POST",
      body: JSON.stringify({}),
    });
    await Promise.all([loadProfile(), loadPendingProfiles()]);
  } catch (error) {
    setText(nodes.sessionStatus, `处理候选画像失败：${error.message}`);
  }
}

function renderProjectOptions(projects) {
  const mainValue = nodes.projectSelect?.value || state.selectedProjectId || "";
  const discussionValue = nodes.discussionProjectSelect?.value || "";
  const draftValue = nodes.draftProjectSelect?.value || draftState.projectId || "";
  const options = projects
    .map((project) => `<option value="${escapeHtml(project.project_id)}">${escapeHtml(project.title)}</option>`)
    .join("");

  if (nodes.projectSelect) {
    nodes.projectSelect.innerHTML = `<option value="">不绑定作品</option>${options}`;
    nodes.projectSelect.value = mainValue;
  }
  if (nodes.discussionProjectSelect) {
    nodes.discussionProjectSelect.innerHTML = `<option value="">暂不绑定作品</option>${options}`;
    nodes.discussionProjectSelect.value = discussionValue;
  }
  if (nodes.draftProjectSelect) {
    nodes.draftProjectSelect.innerHTML = `<option value="">选择作品</option>${options}`;
    nodes.draftProjectSelect.value = draftValue;
  }
}

function renderProjectSummary(context) {
  if (!nodes.projectSummary) return;
  if (!context || !context.project) {
    setHtml(nodes.projectSummary, `<p>${COPY.noProjectSummary}</p>`);
    return;
  }
  const { project } = context;
  const lines = [
    ["作品", project.title],
    ["风格目标", project.style_goal || "暂无"],
    ["当前阶段", project.current_stage || "暂无"],
    ["角色", (context.characters || []).join(" / ") || "暂无"],
    ["关系", (context.relations || []).join(" / ") || "暂无"],
    ["章节", (context.chapters || []).join(" / ") || "暂无"],
    ["场景", (context.scene_notes || []).join(" / ") || "暂无"],
  ];
  setHtml(
    nodes.projectSummary,
    lines.map(([label, value]) => `<p><strong>${label}</strong><br>${escapeHtml(value)}</p>`).join(""),
  );
}

function renderObjectSummary(objects) {
  if (!nodes.objectSummary) return;
  if (!objects.length) {
    setHtml(nodes.objectSummary, `<p>${COPY.noObjectSummary}</p>`);
    return;
  }
  setHtml(
    nodes.objectSummary,
    objects
      .slice(0, 12)
      .map((item) => {
        const firstTemplate = Object.entries(item.template_fields || {}).find(([, values]) => Array.isArray(values) && values.length);
        const templateText = firstTemplate ? `${firstTemplate[0]}：${firstTemplate[1].join(" / ")}` : item.object_id;
        return `
          <p>
            <strong>${escapeHtml(objectTypeLabel(item.object_type))}</strong><br>
            ${escapeHtml(item.title)}<br>
            ${escapeHtml(templateText)}
          </p>
        `;
      })
      .join(""),
  );
}

function objectTypeLabel(type) {
  const map = {
    character: "角色",
    relation: "关系",
    chapter: "章节",
    scene: "场景",
    note: "笔记",
    review: "分析",
    outline: "大纲",
    output: "输出",
  };
  return map[type] || type;
}

function renderArchive(targetNode, payload, fallbackText = COPY.noArchivePreview) {
  if (!targetNode) return;
  if (!payload) {
    setHtml(targetNode, `<p>${fallbackText}</p>`);
    return;
  }

  if (payload.planned_files) {
    const draftItems = (payload.discussion_object_drafts || [])
      .map((item) => `${objectTypeLabel(item.object_type)} / ${item.title}`)
      .map((item) => `<li>${escapeHtml(item)}</li>`)
      .join("");
    setHtml(
      targetNode,
      `
        <p><strong>会话</strong><br>${escapeHtml(payload.title || "未命名会话")}</p>
        <p><strong>关联作品</strong><br>${escapeHtml(payload.project_id || "未绑定")}</p>
        <div class="archive-block"><strong>即将写入</strong><ul class="file-list">${payload.planned_files.map((item) => `<li class="file-path">${escapeHtml(item)}</li>`).join("")}</ul></div>
        <p><strong>本轮目标需求</strong><br>${(payload.discussion_requirements || []).map(escapeHtml).join("<br>") || "暂无"}</p>
        <p><strong>建议版本摘要</strong><br>${escapeHtml(payload.suggested_revision_summary || payload.summary || payload.note || "暂无")}</p>
        ${draftItems ? `<div class="archive-block"><strong>计划生成的对象草稿</strong><ul class="file-list">${draftItems}</ul></div>` : ""}
      `,
    );
    return;
  }

  const digest = payload.latest_digest || {};
  const write = payload.latest_vault_write || {};
  const isDiscussion = Boolean(
    digest.discussion_summary ||
      (Array.isArray(write.written_files) &&
        write.written_files.some((item) => String(item).includes("\\inbox\\") || String(item).includes("/notes/"))),
  );

  if (isDiscussion) {
    const draftItems = (digest.discussion_object_drafts || [])
      .map((item) => `${objectTypeLabel(item.object_type)} / ${item.title}`)
      .map((item) => `<li>${escapeHtml(item)}</li>`)
      .join("");
    setHtml(
      targetNode,
      `
        <p><strong>归档状态</strong><br>${escapeHtml(write.summary || "尚未归档")}</p>
        <div class="archive-block"><strong>写入文件</strong><ul class="file-list">${(write.written_files || []).map((item) => `<li class="file-path">${escapeHtml(item)}</li>`).join("") || "<li>暂无</li>"}</ul></div>
        <p><strong>本轮目标需求</strong><br>${(digest.discussion_requirements || []).map(escapeHtml).join("<br>") || "暂无"}</p>
        <p><strong>讨论摘要</strong><br>${escapeHtml(digest.discussion_summary || digest.summary || "暂无")}</p>
        <p><strong>候选方案</strong><br>${(digest.discussion_options || []).map(escapeHtml).join("<br>") || "暂无"}</p>
        <p><strong>下一步问题</strong><br>${(digest.discussion_next_questions || []).map(escapeHtml).join("<br>") || "暂无"}</p>
        ${draftItems ? `<div class="archive-block"><strong>已生成草稿对象</strong><ul class="file-list">${draftItems}</ul></div>` : ""}
      `,
    );
    return;
  }

  const objectDrafts = (digest.object_drafts || [])
    .map((item) => `${objectTypeLabel(item.object_type)} / ${item.title}`)
    .map(escapeHtml)
    .join("<br>");

  setHtml(
    targetNode,
    `
      <p><strong>归档状态</strong><br>${escapeHtml(write.summary || "尚未归档")}</p>
      <div class="archive-block"><strong>写入文件</strong><ul class="file-list">${(write.written_files || []).map((item) => `<li class="file-path">${escapeHtml(item)}</li>`).join("") || "<li>暂无</li>"}</ul></div>
      <p><strong>待确认理解</strong><br>${(digest.pending_understandings || []).map(escapeHtml).join("<br>") || "暂无"}</p>
      <p><strong>沉淀对象</strong><br>${objectDrafts || "暂无"}</p>
      <p><strong>会话总结</strong><br>${escapeHtml(digest.summary || "暂无")}</p>
    `,
  );
}

function updateDiscussionTargetHint() {
  if (!nodes.discussionTargetHint || !nodes.discussionProjectSelect) return;
  const projectId = nodes.discussionProjectSelect.value;
  if (!projectId) {
    setText(nodes.discussionTargetHint, COPY.inboxHint);
    return;
  }
  const project = state.projects.find((item) => item.project_id === projectId);
  setText(
    nodes.discussionTargetHint,
    project ? `当前已绑定《${project.title}》，将归档到该作品的 notes。` : COPY.selectedProjectHint,
  );
}

function collectContextSources() {
  const sources = Array.from(document.querySelectorAll("[data-context-source]:checked")).map((node) =>
    node.getAttribute("data-context-source"),
  );
  if ((nodes.projectSelect?.value || state.selectedProjectId) && sources.length === 0) {
    return ["project_summary", "outline"];
  }
  return sources.filter(Boolean);
}

function updateContextSourceSummary() {
  if (!nodes.contextSourceSummary) return;
  const sources = collectContextSources();
  const labels = {
    project_summary: "项目摘要",
    outline: "大纲",
    characters: "角色",
    relations: "关系",
    chapters: "章节",
    scenes: "场景",
    selected_objects: "指定对象",
    draft_editor: "当前草稿",
  };
  if (!sources.length) {
    setText(nodes.contextSourceSummary, "默认会在绑定作品时调用项目摘要和大纲。");
    return;
  }
  setText(nodes.contextSourceSummary, `当前将调用：${sources.map((item) => labels[item] || item).join(" / ")}`);
}

function renderObjectTemplateFields() {
  if (!nodes.objectTemplateFields || !nodes.objectType) return;
  const fields = OBJECT_TEMPLATES[nodes.objectType.value] || [];
  if (!fields.length) {
    setHtml(nodes.objectTemplateFields, "<p>这里会根据对象类型显示更细的模板字段。</p>");
    return;
  }
  setHtml(
    nodes.objectTemplateFields,
    fields
      .map(
        (field) => `
          <label>
            ${escapeHtml(field)}
            <input type="text" data-template-field="${escapeHtml(field)}" placeholder="填写${escapeHtml(field)}">
          </label>
        `,
      )
      .join(""),
  );
}

function collectTemplateInputs() {
  const inputs = {};
  if (!nodes.objectTemplateFields) return inputs;
  for (const input of nodes.objectTemplateFields.querySelectorAll("[data-template-field]")) {
    const key = input.getAttribute("data-template-field");
    const value = parseDelimited(input.value);
    if (key && value.length) inputs[key] = value;
  }
  return inputs;
}

function countWords(text) {
  const chinese = (String(text || "").match(/[\u4e00-\u9fff]/g) || []).length;
  const english = (String(text || "").match(/[a-zA-Z]+/g) || []).length;
  return chinese + english;
}

function renderChapterList(chapters) {
  if (!nodes.chapterList) return;
  draftState.chapters = chapters;
  if (!chapters.length) {
    setHtml(nodes.chapterList, `<p class="empty-copy">${COPY.noDrafts}</p>`);
    return;
  }

  setHtml(
    nodes.chapterList,
    chapters
      .map((chapter) => {
        const active = draftState.activeChapter === chapter.chapter_number ? " active" : "";
        return `
          <button class="chapter-item${active}" type="button" data-chapter="${chapter.chapter_number}">
            <span>${escapeHtml(chapter.title)}</span>
            <span>${chapter.word_count} 字</span>
          </button>
        `;
      })
      .join(""),
  );
}

function resetDraftEditor() {
  draftState.activeChapter = null;
  draftState.lastSavedContent = "";
  if (nodes.draftEditor) nodes.draftEditor.value = "";
  if (nodes.chapterTitle) nodes.chapterTitle.value = "";
  if (nodes.wordCount) nodes.wordCount.textContent = "0 字";
  setSaveStatus(COPY.unsaved);
}

async function loadDraftChapters(projectId) {
  draftState.projectId = projectId || "";
  if (!projectId) {
    draftState.chapters = [];
    if (nodes.chapterList) setHtml(nodes.chapterList, `<p class="empty-copy">${COPY.noDraftProject}</p>`);
    resetDraftEditor();
    return;
  }

  try {
    const payload = await request(`/api/projects/${projectId}/drafts`);
    renderChapterList(payload.chapters || []);
    if (payload.chapters?.length) {
      const preferred =
        payload.chapters.find((item) => item.chapter_number === draftState.activeChapter) || payload.chapters[0];
      await loadDraftContent(projectId, preferred.chapter_number);
    } else {
      resetDraftEditor();
    }
  } catch (error) {
    if (nodes.chapterList) {
      setHtml(nodes.chapterList, `<p class="empty-copy">加载章节失败：${escapeHtml(error.message)}</p>`);
    }
  }
}

async function loadDraftContent(projectId, chapterNumber) {
  try {
    const chapter = await request(`/api/projects/${projectId}/drafts/${chapterNumber}`);
    draftState.activeChapter = chapterNumber;
    draftState.lastSavedContent = chapter.content || "";
    if (nodes.draftEditor) nodes.draftEditor.value = chapter.content || "";
    if (nodes.chapterTitle) nodes.chapterTitle.value = chapter.title || "";
    if (nodes.wordCount) nodes.wordCount.textContent = `${chapter.word_count || countWords(chapter.content || "")} 字`;
    setSaveStatus(COPY.saved, "saved");
    renderChapterList(draftState.chapters.map((item) => (item.chapter_number === chapterNumber ? chapter : item)));
  } catch (error) {
    setSaveStatus(`加载失败：${error.message}`, "error");
  }
}

function currentDraftMeta() {
  return draftState.chapters.find((item) => item.chapter_number === draftState.activeChapter) || null;
}

function titleChanged() {
  const current = currentDraftMeta();
  return Boolean(current && nodes.chapterTitle && current.title !== nodes.chapterTitle.value);
}

async function saveDraft() {
  if (!draftState.projectId || !draftState.activeChapter || !nodes.draftEditor || !nodes.chapterTitle) return;
  const content = nodes.draftEditor.value;
  const title = nodes.chapterTitle.value.trim();
  if (content === draftState.lastSavedContent && !titleChanged()) return;

  setSaveStatus(COPY.saving, "saving");
  try {
    const result = await request(`/api/projects/${draftState.projectId}/drafts/${draftState.activeChapter}`, {
      method: "PUT",
      body: JSON.stringify({ title, content }),
    });
    draftState.lastSavedContent = content;
    if (nodes.wordCount) nodes.wordCount.textContent = `${result.word_count ?? countWords(content)} 字`;
    setSaveStatus(COPY.saved, "saved");
    draftState.chapters = draftState.chapters.map((item) =>
      item.chapter_number === draftState.activeChapter
        ? {
            ...item,
            title: title || item.title,
            word_count: result.word_count ?? countWords(content),
            updated_at: result.updated_at || item.updated_at,
          }
        : item,
    );
    renderChapterList(draftState.chapters);
  } catch (error) {
    setSaveStatus(`保存失败：${error.message}`, "error");
  }
}

function debounceAutoSave() {
  if (draftState.debounceTimer) clearTimeout(draftState.debounceTimer);
  draftState.debounceTimer = setTimeout(() => {
    saveDraft().catch(() => {});
  }, 1200);
}

function handleEditorInput() {
  if (!nodes.draftEditor || !nodes.wordCount) return;
  nodes.wordCount.textContent = `${countWords(nodes.draftEditor.value)} 字`;
  debounceAutoSave();
}

async function createNewChapter() {
  if (!draftState.projectId) {
    setSaveStatus("请先选择作品，再创建章节。", "error");
    return;
  }
  try {
    const nextNumber = draftState.chapters.length + 1;
    const chapter = await request(`/api/projects/${draftState.projectId}/drafts`, {
      method: "POST",
      body: JSON.stringify({ title: `第${nextNumber}章` }),
    });
    await loadDraftChapters(draftState.projectId);
    await loadDraftContent(draftState.projectId, chapter.chapter_number);
  } catch (error) {
    setSaveStatus(`创建失败：${error.message}`, "error");
  }
}

async function openImportModal() {
  if (!draftState.projectId) {
    setSaveStatus("请先选择作品，再导入文件。", "error");
    return;
  }
  if (!nodes.importModal || !nodes.importFileList) return;
  nodes.importModal.classList.remove("hidden");
  setHtml(nodes.importFileList, `<p>${COPY.scanningVault}</p>`);
  try {
    const payload = await request("/api/vault/files");
    const files = payload.files || [];
    if (!files.length) {
      setHtml(nodes.importFileList, `<p>${COPY.noVaultFiles}</p>`);
      return;
    }
    setHtml(
      nodes.importFileList,
      files
        .map(
          (file) => `
            <div class="file-item">
              <div>
                <strong>${escapeHtml(file.title)}</strong>
                <span class="file-path">${escapeHtml(file.path)}</span>
              </div>
              <button class="ghost" type="button" data-import-path="${escapeHtml(file.path)}">导入</button>
            </div>
          `,
        )
        .join(""),
    );
  } catch (error) {
    setHtml(nodes.importFileList, `<p>扫描失败：${escapeHtml(error.message)}</p>`);
  }
}

async function importFile(sourcePath) {
  if (!draftState.projectId || !nodes.importModal) return;
  try {
    const chapter = await request(`/api/projects/${draftState.projectId}/drafts/import`, {
      method: "POST",
      body: JSON.stringify({ source_path: sourcePath }),
    });
    nodes.importModal.classList.add("hidden");
    await loadDraftChapters(draftState.projectId);
    await loadDraftContent(draftState.projectId, chapter.chapter_number);
    setSaveStatus(`${COPY.importedPrefix}${chapter.title}`, "saved");
  } catch (error) {
    setSaveStatus(`导入失败：${error.message}`, "error");
  }
}

function sendSelectionToAI() {
  if (!nodes.draftEditor || !nodes.composer) return;
  const editor = nodes.draftEditor;
  const selected = editor.value.slice(editor.selectionStart, editor.selectionEnd).trim();
  const whole = editor.value.trim();
  if (!selected && !whole) return;
  state.draftContext = whole || null;
  nodes.composer.value = selected ? `${COPY.draftSelectionPrompt}\n\n${selected}` : COPY.draftWholePrompt;
  nodes.composer.focus();
}

function renderToolResult(title, data) {
  const container = document.getElementById("literary-tool-results");
  if (!container) return;
  container.classList.remove("hidden");

  let body = "";
  if (data.summary) {
    body += `<p><strong>摘要</strong><br>${escapeHtml(data.summary)}</p>`;
  }
  if (data.planted?.length) {
    body += `<p><strong>已铺设伏笔</strong></p><ul>${data.planted.map((item) => `<li>第${item.chapter}章：${escapeHtml(item.excerpt)} — ${escapeHtml(item.hint)}</li>`).join("")}</ul>`;
  }
  if (data.paid_off?.length) {
    body += `<p><strong>已回收伏笔</strong></p><ul>${data.paid_off.map((item) => `<li>第${item.planted_at}章铺 → 第${item.paid_at}章收：${escapeHtml(item.note)}</li>`).join("")}</ul>`;
  }
  if (data.dangling?.length) {
    body += `<p><strong>悬而未决</strong></p><ul>${data.dangling.map((item) => `<li>第${item.planted_at}章：${escapeHtml(item.risk)}</li>`).join("")}</ul>`;
  }
  if (data.suggestions?.length) {
    body += `<p><strong>建议</strong></p><ul>${data.suggestions.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul>`;
  }
  if (data.scenes?.length) {
    body += `<p><strong>场景切分</strong></p><ul>${data.scenes.map((item) => `<li>段落 ${item.start}-${item.end}：${escapeHtml(item.mode)}，情绪强度 ${item.intensity}/10</li>`).join("")}</ul>`;
  }
  if (data.bottlenecks?.length) {
    body += `<p><strong>节奏瓶颈</strong></p><ul>${data.bottlenecks.map((item) => `<li>${escapeHtml(item.range)}：${escapeHtml(item.reason)} → ${escapeHtml(item.suggestion)}</li>`).join("")}</ul>`;
  }
  if (data.curve?.length) {
    body += `<p><strong>情绪曲线</strong><br>${data.curve.join(" → ")}</p>`;
  }

  if (!body) {
    body = `<p>${escapeHtml(data.summary || "分析完成，无特殊发现。")}</p>`;
  }

  container.innerHTML = `
    <div class="tool-result-card">
      <div class="panel-heading">
        <div><p class="section-tag">Tool Result</p><h3>${escapeHtml(title)}</h3></div>
        <button class="ghost" type="button" onclick="this.closest('.tool-results').classList.add('hidden')">关闭</button>
      </div>
      ${body}
    </div>
  `;
}

async function runForeshadowingTool() {
  const projectId = nodes.projectSelect?.value || state.selectedProjectId;
  if (!projectId) {
    renderToolResult("伏笔检查", { summary: "请先选择一个作品。" });
    return;
  }
  const chapterNumbers = draftState.chapters.map((ch) => ch.chapter_number);
  if (!chapterNumbers.length) {
    renderToolResult("伏笔检查", { summary: "当前作品没有章节草稿，请先创建或导入章节。" });
    return;
  }
  try {
    const data = await request("/api/tools/foreshadowing", {
      method: "POST",
      body: JSON.stringify({ project_id: projectId, chapter_numbers: chapterNumbers }),
    });
    renderToolResult("伏笔检查", data);
  } catch (error) {
    renderToolResult("伏笔检查", { summary: `请求失败：${error.message}` });
  }
}


async function runPacingTool() {
  const projectId = nodes.projectSelect?.value || state.selectedProjectId;
  const chapterNumber = draftState.activeChapter;
  const chapterText = nodes.draftEditor?.value?.trim();
  if (!chapterText) {
    renderToolResult("节奏分析", { summary: "请先打开一个章节并在编辑器中写入内容。" });
    return;
  }
  try {
    const data = await request("/api/tools/pacing", {
      method: "POST",
      body: JSON.stringify({
        project_id: projectId || null,
        chapter_number: chapterNumber,
        chapter_text: chapterText,
      }),
    });
    renderToolResult(`节奏分析 — 第${chapterNumber || "?"}章`, data);
  } catch (error) {
    renderToolResult("节奏分析", { summary: `请求失败：${error.message}` });
  }
}

function renderAgentResult(result) {
  const container = document.getElementById("agent-result");
  if (!container || !result) return;
  container.classList.remove("hidden");

  let stepsHtml = "";
  if (result.steps?.length) {
    stepsHtml = result.steps.map((step, i) => {
      let traceHtml = "";
      if (step.tool_trace?.length) {
        traceHtml = `<ul class="tool-trace">${step.tool_trace.map((t) => `<li>调用 <code>${escapeHtml(t.tool)}</code> → ${t.result?.error ? `<span class="error">${escapeHtml(t.result.error)}</span>` : "成功"}</li>`).join("")}</ul>`;
      }
      return `
        <details${i === result.steps.length - 1 ? " open" : ""}>
          <summary>步骤 ${i + 1}：${escapeHtml(step.goal)}</summary>
          <p>${escapeHtml(step.output || "无产出").replaceAll("\n", "<br>")}</p>
          ${traceHtml}
        </details>
      `;
    }).join("");
  }

  container.innerHTML = `
    <div class="tool-result-card">
      <div class="panel-heading">
        <div>
          <p class="section-tag">Agent Result</p>
          <h3>${result.passed ? "完成" : "部分完成"}${result.retries ? `（重试 ${result.retries} 次）` : ""}</h3>
        </div>
        <button class="ghost" type="button" onclick="this.closest('.agent-result').classList.add('hidden')">关闭</button>
      </div>
      ${result.plan_summary ? `<p><strong>规划</strong><br>${escapeHtml(result.plan_summary)}</p>` : ""}
      ${stepsHtml}
      ${result.issues?.length ? `<p><strong>问题</strong><br>${result.issues.map(escapeHtml).join("<br>")}</p>` : ""}
    </div>
  `;
}

async function loadProfile() {
  const bundle = await request("/api/profile/current");
  renderProfile(bundle);
  await loadPendingProfiles();
}

async function loadProjects() {
  const payload = await request("/api/projects");
  state.projects = payload.projects || [];
  renderProjectOptions(state.projects);
  updateDiscussionTargetHint();
  if (state.selectedProjectId) {
    await Promise.all([loadProjectContext(state.selectedProjectId), loadObjects(state.selectedProjectId)]);
  } else {
    renderProjectSummary(null);
    renderObjectSummary([]);
  }
}

async function loadProjectContext(projectId) {
  if (!projectId) {
    state.selectedProjectId = "";
    renderProjectSummary(null);
    return;
  }
  const context = await request(`/api/projects/${projectId}`);
  state.selectedProjectId = projectId;
  renderProjectSummary(context);
}

async function loadObjects(projectId) {
  if (!projectId) {
    state.projectObjects = [];
    renderObjectSummary([]);
    return;
  }
  const types = ["character", "relation", "chapter", "scene", "note", "review"];
  const collections = await Promise.all(types.map((type) => request(`/api/projects/${projectId}/objects/${type}`)));
  state.projectObjects = collections.flatMap((item) => item.objects || []);
  renderObjectSummary(state.projectObjects);
}

function buildChatPayload({ content, sessionId, projectId, taskType, inputType, mode, goal, constraints, allowRewrite }) {
  const contextSources = collectContextSources();
  const contextObjectIds = parseDelimited(nodes.contextObjectIds?.value || "");
  if (state.draftContext && !contextSources.includes("draft_editor")) {
    contextSources.push("draft_editor");
  }
  return {
    session_id: sessionId,
    content,
    input_type: inputType,
    mode,
    task_type: taskType,
    allow_rewrite: allowRewrite,
    project_id: projectId || null,
    goal: goal || "",
    constraints,
    target_object_type: nodes.targetObjectType?.value || null,
    target_object_id: nodes.targetObjectId?.value.trim() || null,
    linked_object_ids: parseDelimited(nodes.linkedObjectIds?.value || ""),
    context_sources: contextSources,
    context_object_ids: contextObjectIds,
    draft_context: state.draftContext || null,
  };
}

async function refreshProjectPanels(projectId) {
  if (!projectId) return;
  await Promise.all([loadProjectContext(projectId), loadObjects(projectId)]);
}

async function handleChatSubmit(event) {
  event.preventDefault();
  if (!nodes.composer || !nodes.messages) return;
  const content = nodes.composer.value.trim();
  if (!content) return;

  const isAgentMode = document.getElementById("agent-mode")?.checked;
  state.lastUserText = content;
  renderMessage(nodes.messages, "user", content);
  nodes.composer.value = "";
  setText(nodes.sessionStatus, isAgentMode ? "Agent 执行中…" : COPY.processing);

  try {
    if (isAgentMode) {
      const payload = await request("/api/chat/message", {
        method: "POST",
        body: JSON.stringify({
          content,
          mode: "agent",
          session_id: state.sessionId,
          project_id: nodes.projectSelect?.value || state.selectedProjectId || null,
          goal: nodes.goal?.value.trim() || "",
        }),
      });
      state.sessionId = payload.session.session_id;
      state.selectedProjectId = payload.session.project_id || nodes.projectSelect?.value || "";
      setText(nodes.sessionStatus, `当前会话：${payload.session.title}`);
      renderAgentResult(payload.agent_result);
      renderMessage(nodes.messages, "assistant", payload.agent_result.final_reply);
      await refreshProjectPanels(state.selectedProjectId);
      return;
    }

    const payload = await request("/api/chat/message", {
      method: "POST",
      body: JSON.stringify(
        buildChatPayload({
          content,
          sessionId: state.sessionId,
          projectId: nodes.projectSelect?.value || state.selectedProjectId,
          taskType: nodes.taskType?.value || "discuss",
          inputType: nodes.inputType?.value || "literature_chat",
          mode: nodes.mode?.value || "reader",
          goal: nodes.goal?.value.trim(),
          constraints: parseDelimited(nodes.constraints?.value || ""),
          allowRewrite: Boolean(nodes.allowRewrite?.checked),
        }),
      ),
    });

    state.sessionId = payload.session.session_id;
    state.selectedProjectId = payload.session.project_id || nodes.projectSelect?.value || "";
    state.draftContext = null;
    setText(nodes.sessionStatus, `当前会话：${payload.session.title}`);
    renderMessage(nodes.messages, "assistant", payload.assistant_message.content, payload.lightweight_signals);

    const preview = await request("/api/vault/sync-preview", {
      method: "POST",
      body: JSON.stringify({ session_id: state.sessionId }),
    });
    renderArchive(nodes.archive, preview, COPY.noArchivePreview);

    if (state.selectedProjectId && nodes.projectSelect) {
      nodes.projectSelect.value = state.selectedProjectId;
      await refreshProjectPanels(state.selectedProjectId);
    }
  } catch (error) {
    setText(nodes.sessionStatus, `请求失败：${error.message}`);
  }
}

async function handleDiscussionSubmit(event) {
  event.preventDefault();
  if (!nodes.discussionComposer || !nodes.discussionMessages) return;
  const content = nodes.discussionComposer.value.trim();
  if (!content) return;

  renderMessage(nodes.discussionMessages, "user", content);
  nodes.discussionComposer.value = "";
  setText(nodes.discussionStatus, COPY.discussionProcessing);

  try {
    const payload = await request("/api/chat/message", {
      method: "POST",
      body: JSON.stringify({
        session_id: state.discussionSessionId,
        content,
        input_type: "literature_chat",
        mode: "reader",
        task_type: "project_discussion",
        project_id: nodes.discussionProjectSelect?.value || null,
        goal: nodes.discussionGoal?.value.trim() || "",
        constraints: parseDelimited(nodes.discussionConstraints?.value || ""),
        target_object_type: nodes.discussionTargetType?.value || "auto",
        target_object_id: nodes.discussionTargetObjectId?.value.trim() || null,
        linked_object_ids: parseDelimited(nodes.discussionLinkedObjectIds?.value || ""),
      }),
    });

    state.discussionSessionId = payload.session.session_id;
    setText(nodes.discussionStatus, `当前讨论：${payload.session.title}`);
    renderMessage(nodes.discussionMessages, "assistant", payload.assistant_message.content, payload.lightweight_signals);

    const preview = await request("/api/vault/sync-preview", {
      method: "POST",
      body: JSON.stringify({ session_id: state.discussionSessionId }),
    });
    renderArchive(nodes.discussionArchive, preview, COPY.noDiscussionArchivePreview);
  } catch (error) {
    setText(nodes.discussionStatus, `讨论失败：${error.message}`);
  }
}

async function handleCloseSession() {
  if (!state.sessionId) return;
  setText(nodes.sessionStatus, COPY.archiving);
  try {
    const payload = await request(`/api/chat/session/${state.sessionId}/close`, {
      method: "POST",
      body: "{}",
    });
    setText(nodes.sessionStatus, COPY.archived);
    renderArchive(nodes.archive, payload, COPY.noArchivePreview);

    if (nodes.allowRewrite?.checked && state.lastUserText) {
      const rewrite = await request("/api/analysis/rewrite", {
        method: "POST",
        body: JSON.stringify({
          content: state.lastUserText,
          project_id: state.selectedProjectId || null,
          styles: ["克制版", "留白版", "张力强化版"],
        }),
      });
      renderMessage(
        nodes.messages,
        "assistant",
        rewrite.summary,
        (rewrite.rewrite_versions || []).map((item) => item.label),
      );
    }

    await Promise.all([loadProfile(), loadProjects()]);
  } catch (error) {
    setText(nodes.sessionStatus, `归档失败：${error.message}`);
  }
}

async function handleCloseDiscussion() {
  if (!state.discussionSessionId) return;
  setText(nodes.discussionStatus, COPY.discussionArchiving);
  try {
    const payload = await request(`/api/chat/session/${state.discussionSessionId}/close`, {
      method: "POST",
      body: "{}",
    });
    setText(nodes.discussionStatus, COPY.discussionArchived);
    renderArchive(nodes.discussionArchive, payload, COPY.noDiscussionArchivePreview);
    await Promise.all([loadProfile(), loadProjects()]);
  } catch (error) {
    setText(nodes.discussionStatus, `归档失败：${error.message}`);
  }
}

async function handleProjectCreate(event) {
  event.preventDefault();
  if (!nodes.projectTitle?.value.trim()) return;
  try {
    const project = await request("/api/projects", {
      method: "POST",
      body: JSON.stringify({
        title: nodes.projectTitle.value.trim(),
        concept: nodes.projectConcept?.value.trim() || "",
        style_goal: nodes.projectStyleGoal?.value.trim() || "",
      }),
    });

    if (nodes.projectTitle) nodes.projectTitle.value = "";
    if (nodes.projectConcept) nodes.projectConcept.value = "";
    if (nodes.projectStyleGoal) nodes.projectStyleGoal.value = "";

    state.selectedProjectId = project.project_id;
    await loadProjects();

    if (nodes.projectSelect) nodes.projectSelect.value = project.project_id;
    if (nodes.discussionProjectSelect) nodes.discussionProjectSelect.value = project.project_id;
    if (nodes.draftProjectSelect) nodes.draftProjectSelect.value = project.project_id;

    updateDiscussionTargetHint();
    await loadDraftChapters(project.project_id);
  } catch (error) {
    setText(nodes.sessionStatus, `创建作品失败：${error.message}`);
  }
}

async function handleObjectCreate(event) {
  event.preventDefault();
  if (!state.selectedProjectId || !nodes.objectTitle?.value.trim()) return;
  try {
    await request(`/api/projects/${state.selectedProjectId}/objects`, {
      method: "POST",
      body: JSON.stringify({
        object_type: nodes.objectType?.value || "note",
        title: nodes.objectTitle.value.trim(),
        summary: nodes.objectSummaryInput?.value.trim() || "",
        linked_object_ids: parseDelimited(nodes.objectLinkedIds?.value || ""),
        template_inputs: collectTemplateInputs(),
      }),
    });
    nodes.objectTitle.value = "";
    if (nodes.objectSummaryInput) nodes.objectSummaryInput.value = "";
    if (nodes.objectLinkedIds) nodes.objectLinkedIds.value = "";
    renderObjectTemplateFields();
    await refreshProjectPanels(state.selectedProjectId);
  } catch (error) {
    setText(nodes.sessionStatus, `创建对象失败：${error.message}`);
  }
}

async function handleReviewAction(event) {
  const button = event.target.closest("[data-review-action]");
  if (!button) return;
  const action = button.getAttribute("data-review-action");
  const reviewId = button.getAttribute("data-review-id");
  const input = nodes.reviewActions?.querySelector(`[data-review-revise="${reviewId}"]`);
  try {
    await request(`/api/profile/reviews/${reviewId}`, {
      method: "POST",
      body: JSON.stringify({
        action,
        revised_note: input ? input.value.trim() : "",
      }),
    });
    await loadProfile();
  } catch (error) {
    setText(nodes.sessionStatus, `更新待确认理解失败：${error.message}`);
  }
}

function bindDraftArea() {
  if (nodes.draftEditor) {
    nodes.draftEditor.addEventListener("input", handleEditorInput);
    nodes.draftEditor.addEventListener("keydown", (event) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
        event.preventDefault();
        if (draftState.debounceTimer) clearTimeout(draftState.debounceTimer);
        saveDraft().catch(() => {});
      }
    });
  }

  nodes.chapterList?.addEventListener("click", async (event) => {
    const item = event.target.closest("[data-chapter]");
    if (!item || !draftState.projectId) return;
    const chapterNumber = Number(item.getAttribute("data-chapter"));
    if (draftState.activeChapter && nodes.draftEditor?.value !== draftState.lastSavedContent) {
      await saveDraft();
    }
    await loadDraftContent(draftState.projectId, chapterNumber);
  });

  nodes.chapterTitle?.addEventListener("input", debounceAutoSave);
  nodes.newChapterBtn?.addEventListener("click", () => {
    createNewChapter().catch(() => {});
  });
  nodes.reloadDraftsBtn?.addEventListener("click", () => {
    if (!draftState.projectId) return;
    loadDraftChapters(draftState.projectId).catch(() => {});
  });
  nodes.importFileBtn?.addEventListener("click", () => {
    openImportModal().catch(() => {});
  });
  nodes.importModalClose?.addEventListener("click", () => {
    nodes.importModal?.classList.add("hidden");
  });
  nodes.importModal?.addEventListener("click", (event) => {
    if (event.target === nodes.importModal) {
      nodes.importModal.classList.add("hidden");
    }
  });
  nodes.importFileList?.addEventListener("click", (event) => {
    const button = event.target.closest("[data-import-path]");
    if (!button) return;
    importFile(button.getAttribute("data-import-path")).catch(() => {});
  });
  nodes.sendSelectionBtn?.addEventListener("click", sendSelectionToAI);
}

function bindForms() {
  nodes.form?.addEventListener("submit", handleChatSubmit);
  nodes.discussionForm?.addEventListener("submit", handleDiscussionSubmit);
  nodes.projectForm?.addEventListener("submit", handleProjectCreate);
  nodes.objectForm?.addEventListener("submit", handleObjectCreate);
}

function bindSelectors() {
  nodes.objectType?.addEventListener("change", renderObjectTemplateFields);
  document.querySelectorAll("[data-context-source]").forEach((node) => {
    node.addEventListener("change", updateContextSourceSummary);
  });
  nodes.projectSelect?.addEventListener("change", async () => {
    const projectId = nodes.projectSelect.value;
    try {
      await Promise.all([loadProjectContext(projectId), loadObjects(projectId)]);
      updateContextSourceSummary();
    } catch (error) {
      setText(nodes.sessionStatus, `加载作品失败：${error.message}`);
    }
  });
  nodes.discussionProjectSelect?.addEventListener("change", updateDiscussionTargetHint);
  nodes.draftProjectSelect?.addEventListener("change", async () => {
    const projectId = nodes.draftProjectSelect.value;
    await loadDraftChapters(projectId);
    if (projectId) {
      state.selectedProjectId = projectId;
      if (nodes.projectSelect) nodes.projectSelect.value = projectId;
      await refreshProjectPanels(projectId);
    }
  });
}

function bindActions() {
  nodes.closeSession?.addEventListener("click", () => {
    handleCloseSession().catch(() => {});
  });
  nodes.discussionCloseSession?.addEventListener("click", () => {
    handleCloseDiscussion().catch(() => {});
  });
  nodes.reviewActions?.addEventListener("click", (event) => {
    handleReviewAction(event).catch(() => {});
  });
  nodes.pendingProfiles?.addEventListener("click", (event) => {
    handlePendingProfileAction(event).catch(() => {});
  });
  document.getElementById("tool-foreshadowing")?.addEventListener("click", () => {
    runForeshadowingTool().catch(() => {});
  });

  document.getElementById("tool-pacing")?.addEventListener("click", () => {
    runPacingTool().catch(() => {});
  });
}

function preflightDom() {
  const required = [
    "chat-form",
    "composer",
    "messages",
    "discussion-form",
    "discussion-composer",
    "discussion-messages",
    "project-select",
    "discussion-project-select",
    "draft-project-select",
    "draft-editor",
  ];
  const missing = required.filter((id) => !document.getElementById(id));
  if (missing.length) {
    throw new Error(`关键节点缺失：${missing.join(", ")}`);
  }
}

function initTheme() {
  const saved = localStorage.getItem("literary-ai-theme");
  if (saved === "dark") {
    document.documentElement.setAttribute("data-theme", "dark");
  }
  const btn = document.getElementById("theme-toggle");
  if (btn) {
    updateThemeIcon();
    btn.addEventListener("click", () => {
      const isDark = document.documentElement.getAttribute("data-theme") === "dark";
      if (isDark) {
        document.documentElement.removeAttribute("data-theme");
        localStorage.setItem("literary-ai-theme", "light");
      } else {
        document.documentElement.setAttribute("data-theme", "dark");
        localStorage.setItem("literary-ai-theme", "dark");
      }
      updateThemeIcon();
    });
  }
}

function updateThemeIcon() {
  const isDark = document.documentElement.getAttribute("data-theme") === "dark";
  const icon = document.querySelector(".theme-icon");
  if (icon) icon.textContent = isDark ? "☀" : "☽";
}

async function boot() {
  const ok = await ensureAuthenticated();
  if (!ok) return;
  preflightDom();
  renderObjectTemplateFields();
  renderArchive(nodes.archive, null, COPY.noArchivePreview);
  renderArchive(nodes.discussionArchive, null, COPY.noDiscussionArchivePreview);
  setText(nodes.sessionStatus, COPY.sessionIdle);
  setText(nodes.discussionStatus, COPY.discussionIdle);
  updateContextSourceSummary();
  if (nodes.chapterList) setHtml(nodes.chapterList, `<p class="empty-copy">${COPY.noDraftProject}</p>`);
  bindForms();
  bindSelectors();
  bindActions();
  bindDraftArea();
  await Promise.all([loadProfile(), loadProjects()]);
}

window.addEventListener("beforeunload", () => {
  if (draftState.projectId && draftState.activeChapter && nodes.draftEditor?.value !== draftState.lastSavedContent) {
    saveDraft().catch(() => {});
  }
});

initTheme();

boot().catch((error) => {
  setText(nodes.sessionStatus, `初始化失败：${error.message}`);
  setText(nodes.discussionStatus, `初始化失败：${error.message}`);
});
