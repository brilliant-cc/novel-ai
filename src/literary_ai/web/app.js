const ICONS = { book: "▣", library: "▤", plus: "＋", grid: "⌂", settings: "⚙", tree: "⌘", pen: "✎", spark: "✦", archive: "▣", folder: "▰", refresh: "↻", panel: "‹", chat: "☏", sun: "☼" };
const KIND = { volume: "卷", arc: "篇章", chapter: "章节", scene: "场景" };
const LABEL = { generate: "正文创作", rewrite: "改写片段", analyze: "分析片段", brainstorm: "头脑风暴", project_discussion: "作品讨论", discuss: "作者画像对话", agent: "Agent" };
const SOURCES = [["project_summary", "作品设定"], ["outline", "大纲"], ["characters", "角色"], ["relations", "关系"], ["chapter", "当前章节"], ["scene", "当前场景"], ["profile", "作者画像"], ["draft_editor", "当前草稿"]];
const savedView = localStorage.getItem("literary-ai-workspace-view") || "ai";
const state = { csrfToken: null, projects: [], projectId: localStorage.getItem("literary-ai-project") || "", view: ["ai", "write", "settings"].includes(savedView) ? savedView : "ai", archiveView: localStorage.getItem("literary-ai-archive-view") || "sessions", data: null, plans: [], drafts: [], chapter: null, revision: null, selectedPlan: localStorage.getItem("literary-ai-plan") || null, candidates: [], candidateId: null, candidate: null, source: new Set(["project_summary", "outline", "characters", "relations", "chapter", "scene", "profile", "draft_editor"]), contextObjectIds: new Set(), objects: [], objectType: "character", sessionId: null, session: null, migrationPreview: null };
const $ = (id) => document.getElementById(id);
const $$ = (query) => [...document.querySelectorAll(query)];
function esc(value) { return String(value ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#039;"); }
function text(id, value) { if ($(id)) $(id).textContent = value ?? ""; }
function html(id, value) { if ($(id)) $(id).innerHTML = value ?? ""; }
function toast(message) { const node = $("toast"); text("toast", message); node.classList.remove("hidden"); clearTimeout(toast.timer); toast.timer = setTimeout(() => node.classList.add("hidden"), 2800); }
async function request(url, options = {}) { const method = (options.method || "GET").toUpperCase(); const headers = { "Content-Type": "application/json", ...(options.headers || {}) }; if (["POST", "PUT", "DELETE"].includes(method) && state.csrfToken && !headers["X-CSRF-Token"]) headers["X-CSRF-Token"] = state.csrfToken; const response = await fetch(url, { credentials: "same-origin", ...options, headers }); const payload = await response.json().catch(() => ({})); if (payload.csrf_token) state.csrfToken = payload.csrf_token; if (response.status === 401) { state.csrfToken = null; showLoginGate(); throw Error(payload.message || "请先登录"); } if (!response.ok) throw Object.assign(Error(payload.message || payload.error || "请求失败"), { code: payload.error }); return payload; }
function hideLoginGate() { $("login-gate")?.classList.add("hidden"); $("app-panel")?.classList.remove("hidden"); }
function showLoginGate() { state.csrfToken = null; $("login-gate")?.classList.remove("hidden"); $("app-panel")?.classList.add("hidden"); const form = $("login-form"); if (!form) return; form.onsubmit = async (event) => { event.preventDefault(); const button = $("login-submit"); button.disabled = true; try { await request("/auth/login", { method: "POST", body: JSON.stringify({ password: $("login-password").value }) }); hideLoginGate(); await boot(true); } catch (error) { text("login-error", error.message); } finally { button.disabled = false; } }; }
async function ensureAuthenticated() { const status = await request("/auth/status"); if (status.password_configured && !status.authenticated) { showLoginGate(); return false; } hideLoginGate(); return true; }
function iconize() { $$('[data-icon]').forEach((node) => { if (!node.textContent.trim()) node.textContent = ICONS[node.dataset.icon] || "·"; }); }
function selectedProject() { return state.projects.find((project) => project.project_id === state.projectId); }
const narrow = matchMedia("(max-width: 1200px)");
const chapterKey = () => `literary-ai-chapter-${state.projectId}`;
function setView(view) {
  state.view = view;
  localStorage.setItem("literary-ai-workspace-view", view);
  $$('[role="tabpanel"]').forEach(panel => panel.classList.toggle("hidden", panel.id !== view));
  $$('[role="tab"]').forEach(tab => tab.setAttribute("aria-selected", String(tab.getAttribute("aria-controls") === view)));
  $("advanced-menu").open = ["home", "plan", "archive"].includes(view);
  text("heading", { home: "创作总览", settings: "作品资料", plan: "结构规划", write: "正文", ai: "快速创作", archive: "资料与归档" }[view]);
  if (!state.projectId) return;
  if (view === "home") renderHome();
  if (view === "settings") renderSettings();
  if (view === "plan") renderPlans();
  if (view === "write") renderWrite();
  if (view === "ai") {
    renderAI();
    if (state.sessionId && !state.session) loadSession(state.sessionId).catch(error => toast(error.message));
  }
  if (view === "archive") void showArchiveTab(state.archiveView);
}
function chooseProject(id) {
  state.projectId = id;
  state.chapter = state.revision = state.session = state.selectedPlan = state.migrationPreview = null;
  state.contextObjectIds.clear();
  $("ai-form").reset();
  text("model-result", "");
  text("task-error", "");
  $("context-options").open = false;
  html("inbox", "");
  html("candidate", "");
  html("conversation", "");
  clearCandidate();
  state.view = "ai";
  fillProjects();
}
function fillProjects() {
  if (!selectedProject()) state.projectId = state.projects[0]?.project_id || "";
  html("project", state.projects.map(project => `<option value="${esc(project.project_id)}">${esc(project.title)}</option>`).join(""));
  $("project").value = state.projectId;
  state.sessionId = localStorage.getItem(`literary-ai-session-${state.projectId}`) || null;
  localStorage.setItem("literary-ai-project", state.projectId);
  $("empty").classList.toggle("hidden", Boolean(state.projectId));
  for (const id of ["pages", "rail"]) $(id).classList.toggle("hidden", !state.projectId);
  $("rail").classList.toggle("collapsed", narrow.matches);
}
async function loadWorkspace({ chapterNumber, reload = false } = {}) {
  const id = state.projectId;
  if (!id) return setView("ai");
  const data = await request(`/api/workspace/${encodeURIComponent(id)}`);
  if (state.projectId !== id) return;
  state.data = data;
  state.plans = data.plans || [];
  state.drafts = data.drafts || [];
  state.candidates = data.candidates || [];
  state.objects = data.objects || [];
  text("active-model", data.model || "本地模式");
  $("test-model").classList.toggle("hidden", !data.model);
  const saved = chapterNumber ?? state.chapter?.chapter_number ?? Number(localStorage.getItem(chapterKey()));
  const number = state.drafts.some(d => d.chapter_number === saved) ? saved : data.recent_chapter;
  if (!hasUnsavedDraft()) {
    if (!number) {
      state.chapter = state.revision = null;
      localStorage.removeItem(chapterKey());
    } else if (reload || number !== state.chapter?.chapter_number) {
      await loadDraft(number);
      if (state.projectId !== id) return;
    }
  }
  renderOutline();
  if (state.view !== "ai") renderAI();
  setView(state.view);
}
async function boot(afterLogin = false) {
  if (!afterLogin) {
    applyTheme(); iconize(); bind();
    if (!(await ensureAuthenticated())) return;
  }
  await refresh();
}
function renderOutline() { const nodes = state.plans.slice().sort((a, b) => a.order - b.order); html("outline", nodes.map((node) => `<button class="outline-item ${node.plan_id === state.selectedPlan ? "current" : ""} ${node.parent_id ? "outline-indent" : ""}" data-select-plan="${esc(node.plan_id)}">${esc(KIND[node.kind])} · ${esc(node.title)}</button>`).join("")); }
function metrics() { const stats = state.data?.stats || {}; return `<div class="metric"><strong>${stats.words || 0}</strong><span>正文总字数</span></div><div class="metric"><strong>${stats.chapter || 0}</strong><span>章节计划</span></div><div class="metric"><strong>${stats.scene || 0}</strong><span>场景计划</span></div><div class="metric"><strong>${stats.pending || 0}</strong><span>待审阅候选</span></div>`; }
function renderHome() { const project = selectedProject(); if (!project) return; text("book-title", project.title); text("synopsis", project.concept || "可以直接开始写，简介随时可以补充。"); text("stage", project.current_stage || "CURRENT STAGE / 创作进行中"); html("stats", metrics()); const drafts = state.drafts.slice().sort((a, b) => String(b.updated_at).localeCompare(String(a.updated_at))); html("recent", drafts.length ? drafts.map((draft) => `<div class="list-item"><i data-icon="pen"></i><div><div class="title">${esc(draft.title)}</div><div class="sub">${draft.word_count || 0} 字 · ${esc(draft.updated_at || "")}</div></div><span class="spacer"></span><button data-open-chapter="${draft.chapter_number}">打开 →</button></div>`).join("") : `<div class="list-item"><span class="muted">还没有章节草稿。</span></div>`); const total = state.plans.length; const done = state.plans.filter((node) => node.status === "done").length; html("progress", `<div class="row"><strong>${done} / ${total || 0}</strong><span class="spacer"></span><span class="muted">规划节点已完成</span></div><div class="progress"><i style="width:${total ? done / total * 100 : 0}%"></i></div>`); iconize(); }
function renderSettings() { const project = selectedProject(); if (!project) return; const form = $("settings-form"); ["concept", "style_goal", "current_stage", "world_summary", "character_summary", "outline_summary"].forEach((key) => { if (form.elements[key]) form.elements[key].value = project[key] || ""; }); const types = [["character", "角色"], ["relation", "关系"], ["outline", "大纲"], ["scene", "场景"], ["chapter", "章节"], ["note", "笔记"]]; html("object-types", types.map(([key, label]) => `<button class="${state.objectType === key ? "active" : ""}" data-object-type="${key}">${label}</button>`).join("")); const objects = state.objects.filter((object) => object.object_type === state.objectType); html("objects", objects.length ? objects.map((object) => `<div class="object-card"><strong>${esc(object.title)}</strong><p>${esc(object.summary || "暂无摘要")}</p><span class="fine">${esc(object.object_id)}</span></div>`).join("") : `<div class="list-item"><span class="muted">该类型还没有对象。</span></div>`); }
function renderPlans() {
  const children = (parent = null) => state.plans.filter((node) => (node.parent_id || null) === parent).sort((a, b) => a.order - b.order).map((node) => `<div class="plan-row ${state.selectedPlan === node.plan_id ? "plan-selected" : ""}" draggable="true" data-plan-drag="${esc(node.plan_id)}"><span class="kind">${KIND[node.kind]}</span><button class="icon" data-select-plan="${esc(node.plan_id)}">${esc(node.title)}</button><span class="summary">${esc(node.summary || "")}</span><span class="spacer"></span><button data-plan-move="${esc(node.plan_id)}" data-direction="up" title="上移">↑</button><button data-plan-move="${esc(node.plan_id)}" data-direction="down" title="下移">↓</button><button data-edit-plan="${esc(node.plan_id)}">编辑</button></div><div class="tree-child">${children(node.plan_id)}</div>`).join("");
  html("plan-tree", state.plans.length ? children() : `<div class="list-item"><span class="muted">先创建卷、篇章、章节或场景计划。</span></div>`);
  const node = state.plans.find((item) => item.plan_id === state.selectedPlan);
  html("node-card", node ? `<h2>${esc(KIND[node.kind])} · ${esc(node.title)}</h2><p>${esc(node.summary || "暂无摘要")}</p><div class="fine">状态：${esc(node.status)} · 顺序：${node.order}</div><div class="actions"><button data-edit-plan="${esc(node.plan_id)}">编辑规划</button><button class="danger" data-plan-delete="${esc(node.plan_id)}">删除规划</button></div>` : "");
  $("node-card")?.classList.toggle("hidden", !node);
  html("legacy", (state.data?.legacy || []).length ? state.data.legacy.map((item) => `<div class="list-item"><span>${KIND[item.kind]} · ${esc(item.title)}</span><span class="spacer"></span><span class="fine">只读兼容 · ${esc(item.source)}</span></div>`).join("") : `<div class="list-item"><span class="muted">没有旧对象。</span></div>`);
}
function setSave(value, className = "") { text("save-status", value); $("save-status").className = `fine ${className}`; }
function hasUnsavedDraft() {
  return state.chapter && ($("draft-editor").value !== state.chapter.content || $("chapter-title").value !== state.chapter.title);
}
function canLeaveDraft() {
  if (!hasUnsavedDraft()) return true;
  if (narrow.matches) $("rail").classList.add("collapsed");
  toast("正文有未保存修改，请先保存后再继续。");
  setView("write");
  return false;
}
function draftOptions() {
  return state.drafts.map(d => `<option value="${d.chapter_number}">${esc(d.title)}</option>`).join("");
}
function renderWrite() {
  html("chapter", draftOptions());
  $("chapter").disabled = !state.chapter;
  $("manuscript").classList.toggle("hidden", !state.chapter);
  $("no-draft").classList.toggle("hidden", Boolean(state.chapter));
  const scenes = state.plans.filter(node => node.kind === "scene" && node.parent_id === state.selectedPlan);
  $("scene-list").classList.toggle("hidden", !state.chapter || !scenes.length);
  html("chapter-scenes", scenes.map(node => `<div class="list-item"><strong>${esc(node.title)}</strong><span class="fine">${esc(node.summary)}</span></div>`).join(""));
  if (state.chapter) $("chapter").value = state.chapter.chapter_number;
}
async function loadDraft(number) {
  const id = state.projectId;
  const draft = await request(`/api/projects/${id}/drafts/${number}`);
  if (id !== state.projectId) return;
  state.chapter = draft;
  state.revision = draft.revision;
  state.selectedPlan = state.plans.find(node => node.kind === "chapter" && node.chapter_number === number)?.plan_id || null;
  localStorage.setItem(chapterKey(), number);
  // Only replace the editor on a real chapter load, not when switching tabs.
  $("chapter-title").value = draft.title;
  $("draft-editor").value = draft.content;
  text("words", `${draft.word_count || 0} 字`);
  text("version", `版本 ${draft.revision.slice(0, 8)}`);
  setSave("已加载", "success");
  renderWrite();
}
function renderContext() {
  html("sources", SOURCES.map(([key, label]) => `<label class="context-check"><input type="checkbox" data-source="${key}" ${state.source.has(key) ? "checked" : ""}> ${label}</label>`).join(""));
  html("source-objects", state.objects.length ? state.objects.slice(0, 40).map((object) => `<label class="context-check"><input type="checkbox" data-context-object="${esc(object.object_id)}" ${state.contextObjectIds.has(object.object_id) ? "checked" : ""}> ${esc(object.object_type)} · ${esc(object.title)}</label>`).join("") : `<p class="fine">暂无可指定对象。</p>`);
  text("context-summary", `${state.source.size} 个上下文来源 · ${state.contextObjectIds.size} 个指定对象`);
}
function renderConversation() { const messages = state.session?.messages || []; html("conversation", messages.length ? messages.map((message) => `<div class="conversation-message ${message.role === "assistant" ? "assistant" : "user"}"><span class="fine">${message.role === "assistant" ? "AI" : "我"}</span><p>${esc(message.content)}</p></div>`).join("") : `<p class="fine">新对话尚未有消息。</p>`); }
function renderAI() {
  const scenes = state.plans.filter((node) => node.kind === "scene"); $("scene").innerHTML = `<option value="">不指定场景计划（快速生成）</option>` + scenes.map((node) => `<option value="${esc(node.plan_id)}">${esc(node.title)}</option>`).join("");
  html("target", draftOptions() || '<option value="">确认后自动创建第一章</option>');
  if (state.chapter) $("target").value = state.chapter.chapter_number;
  updateTask();
  $("discussion-target").innerHTML = `<option value="">不指定对象</option>` + state.objects.map((object) => `<option value="${esc(object.object_id)}">${esc(object.object_type)} · ${esc(object.title)}</option>`).join("");
  const pending = state.candidates.filter((candidate) => candidate.status === "pending"); $("candidate").innerHTML = `<option value="">选择候选结果</option>` + pending.map((candidate) => `<option value="${esc(candidate.candidate_id)}">${esc(LABEL[candidate.operation] || candidate.operation)} · ${esc(candidate.preview)}</option>`).join(""); if (state.candidateId) $("candidate").value = state.candidateId;
  text("pending-count", pending.length ? `· ${pending.length}` : ""); text("review-count", pending.length || ""); text("agent-hint", state.data?.agent_available ? "Agent 已启用。" : "当前为本地 heuristic：可验证普通流程，Agent 需要远程模型。");
  html("inbox", pending.slice(0, 4).map((candidate) => `<div class="candidate-item" data-candidate="${candidate.candidate_id}"><strong>${LABEL[candidate.operation] || candidate.operation}</strong><small>${esc(candidate.preview)}</small></div>`).join("") || `<p class="fine">暂无待审阅候选。</p>`); renderContext(); renderConversation();
}
function openRail(tab) {
  for (const id of ["tools", "review", "context"]) $(id).classList.toggle("hidden", tab !== id);
  $("rail").classList.remove("collapsed");
  $("rail").scrollTop = 0;
}
function clearCandidate() {
  state.candidate = state.candidateId = null;
  $("candidate").value = "";
  html("review-body", "");
  openRail("tools");
  if (narrow.matches) $("rail").classList.add("collapsed");
}
async function showCandidate(id) {
  renderCandidate(await request(`/api/candidates/${id}`));
}
function renderCandidate(candidate) {
  const id = candidate.candidate_id;
  if (candidate.project_id !== state.projectId || candidate.status !== "pending") return;
  state.candidate = candidate;
  state.candidateId = id;
  $("candidate").value = id;
  const target = state.drafts.find(d => d.chapter_number === candidate.chapter_number);
  const first = !candidate.chapter_number && !state.drafts.length;
  const destination = target ? `追加到《${esc(target.title)}》` : candidate.chapter_number ? "原章节不存在，请核对正文。"
    : first ? "确认后创建第一章" : `<label>追加到 <select id="review-target">${draftOptions()}</select></label>`;
  const reviewOnly = first && !["generate", "rewrite"].includes(candidate.operation);
  html("review-body", `
    <strong>${reviewOnly ? "仅标为已阅，不写入正文" : destination}</strong>
    <textarea id="candidate-text" aria-label="编辑候选正文" rows="14">${esc(candidate.content)}</textarea>
    <p id="review-warning" class="fine hidden" role="alert"></p>
    <div class="actions"><button data-candidate-action="reject">拒绝</button>
    <button class="primary" data-candidate-action="apply" ${candidate.chapter_number && !target ? "disabled" : ""}>
      ${reviewOnly ? "标为已阅" : first ? "确认写入第一章" : "确认追加"}</button></div>`);
  if ($("review-target") && state.chapter) $("review-target").value = state.chapter.chapter_number;
  openRail("review");
}
async function loadSession(id) {
  const project = state.projectId;
  const session = await request(`/api/sessions/${encodeURIComponent(id)}`);
  if (project !== state.projectId || state.sessionId !== id) return;
  state.session = session;
  renderConversation();
}
async function openVaultFile(path) { const response = await request("/api/vault/read", { method: "POST", body: JSON.stringify({ path }) }); modal(`Vault · ${path}`, `<pre>${esc(response.content)}</pre>`, async () => {}); }
async function openSession(id) { const session = await request(`/api/sessions/${encodeURIComponent(id)}`); modal(session.title || "会话详情", `<div class="conversation-preview">${(session.messages || []).map((message) => `<div><strong>${message.role === "assistant" ? "AI" : "我"}</strong><p>${esc(message.content)}</p></div>`).join("")}</div>`, async () => {}); }
async function previewSession(id) { const response = await request("/api/vault/sync-preview", { method: "POST", body: JSON.stringify({ session_id: id }) }); modal("归档预览", `<p class="fine">${esc(response.note || "")}</p><pre>${esc(JSON.stringify(response, null, 2))}</pre>`, async () => {}); }
async function closeSession(id) { modal("确认归档会话", "<p>归档后摘要、证据和画像候选才会写入 Vault，原始会话仍保存在应用数据中。</p>", async () => { await request(`/api/chat/session/${encodeURIComponent(id)}/close`, { method: "POST", body: "{}" }); state.sessionId = null; state.session = null; await loadWorkspace(); toast("会话已归档"); }); }
function renderSessions() { const sessions = state.data?.sessions || []; return `<h2>会话归档</h2><p class="fine">作品讨论会持续保存在会话中，确认归档后才写入 Vault。</p>${sessions.length ? sessions.map((session) => `<div class="list-item"><div><strong>${esc(session.title || "未命名会话")}</strong><div class="fine">${esc(session.task_type || "讨论")} · ${esc(session.status)} · ${esc(session.updated_at || "")}</div></div><span class="spacer"></span><button data-session-action="open" data-session-id="${esc(session.session_id)}">查看</button><button data-session-action="preview" data-session-id="${esc(session.session_id)}">预览</button>${session.status === "active" ? `<button data-session-action="close" data-session-id="${esc(session.session_id)}">归档</button>` : ""}</div>`).join("") : `<p class="muted">暂无会话。你可以在快速创作中发起作品讨论。</p>`}`; }
async function loadProfileArchive() { const response = await request("/api/profile/pending"); const pending = response.pending || []; const current = await request("/api/profile/current").catch(() => ({})); html("records", `<div class="paper stack"><h2>作者画像</h2><p class="fine">画像更新先进入待审阅区，接受或拒绝后才改变长期画像。</p><pre>${esc(JSON.stringify(current.profile?.preferences || {}, null, 2))}</pre></div>`); html("pending-profiles", `<div class="paper stack"><h2>待审阅作者画像</h2>${pending.length ? pending.map((item) => `<div class="list-item"><div><strong>${esc(item.filename)}</strong><small>${esc((item.preview || []).join(" "))}</small></div><span class="spacer"></span><button data-profile-action="accept" data-profile-file="${esc(item.filename)}">接受</button><button class="danger" data-profile-action="reject" data-profile-file="${esc(item.filename)}">拒绝</button></div>`).join("") : `<p class="muted">暂无待审阅画像。</p>`}</div>`); }
async function previewMigration() { const preview = await request(`/api/projects/${state.projectId}/migration/preview`, { method: "POST", body: "{}" }); state.migrationPreview = preview; html("records", `<div class="paper stack"><h2>规划迁移预览</h2><p>将新增 ${preview.proposed.length} 个规划文件；不会移动、删除或覆盖旧 Markdown。</p><div class="actions"><button data-action="apply-migration" ${preview.proposed.length ? "class=primary" : "disabled"}>确认新增规划</button><button data-action="refresh-migration">重新预览</button></div><pre>${esc(JSON.stringify({ proposed: preview.proposed, conflicts: preview.conflicts, skipped: preview.skipped }, null, 2))}</pre></div>`); html("pending-profiles", ""); }
function renderArchiveTabs() { const tabs = [["sessions", "会话归档"], ["files", "Vault 文件"], ["profile", "作者画像"], ["migration", "规划迁移"]]; html("archive-tabs", tabs.map(([key, label]) => `<button class="${state.archiveView === key ? "active" : ""}" data-archive="${key}">${label}</button>`).join("")); }
async function showArchiveTab(view) { state.archiveView = view || "sessions"; localStorage.setItem("literary-ai-archive-view", state.archiveView); renderArchiveTabs(); html("records", `<div class="paper stack"><p class="muted">正在读取……</p></div>`); html("pending-profiles", ""); try { if (state.archiveView === "sessions") html("records", `<div class="paper stack">${renderSessions()}</div>`); if (state.archiveView === "files") { const response = await request("/api/vault/files"); html("records", `<div class="paper stack"><h2>Vault 文件</h2><div class="list">${(response.files || []).map((file) => `<button class="list-item" data-file="${esc(file.path)}"><span>${esc(file.title)}</span><span class="spacer"></span><span class="fine">${esc(file.path)}</span></button>`).join("") || `<p class="muted">暂无 Markdown 文件。</p>`}</div></div>`); } if (state.archiveView === "profile") await loadProfileArchive(); if (state.archiveView === "migration") await previewMigration(); } catch (error) { toast(error.message); } }
function applyTheme() { if (localStorage.getItem("literary-ai-theme") === "dark") document.body.dataset.theme = "dark"; }
function modal(title, body, submit) { $("modal-title").textContent = title; $("modal-body").innerHTML = body; $("modal-error").textContent = ""; $("modal").showModal(); $("modal-form").onsubmit = async (event) => { event.preventDefault(); try { await submit(new FormData($("modal-form"))); $("modal").close(); await loadWorkspace(); } catch (error) { $("modal-error").textContent = error.message; } }; }
function newProject() {
  if (!canLeaveDraft()) return;
  modal("新建作品", `<label>作品标题<input name="title" required autofocus></label>
    <details class="optional-context"><summary>简介和风格（选填）</summary>
    <label>作品简介<textarea name="concept"></textarea></label><label>风格目标<input name="style_goal"></label></details>`, async form => {
    const project = await request("/api/projects", { method: "POST", body: JSON.stringify(Object.fromEntries(form)) });
    state.projects.push(project);
    chooseProject(project.project_id);
  });
}
function planOptions(currentId, kind) { const allowed = new Set({ volume: [], arc: ["volume"], chapter: ["volume", "arc"], scene: ["chapter"] }[kind] || []); return [`<option value="">无上级</option>`, ...state.plans.filter((node) => node.plan_id !== currentId && allowed.has(node.kind)).sort((a, b) => a.order - b.order).map((node) => `<option value="${esc(node.plan_id)}">${esc(KIND[node.kind])} · ${esc(node.title)}</option>`)].join(""); }
function planFormData(form, node = null) { const data = Object.fromEntries(form); if (data.order !== undefined) data.order = Number(data.order || 0); if (!data.parent_id) data.parent_id = null; data.linked_object_ids = String(data.linked_object_ids || "").split(",").map((value) => value.trim()).filter(Boolean); if (data.chapter_number) data.chapter_number = Number(data.chapter_number); else delete data.chapter_number; if (node) data.kind = node.kind; return data; }
function planFormBody(node = null) { const current = node || { kind: "volume", title: "", summary: "", parent_id: "", status: "planned", order: state.plans.length + 1, chapter_number: "", linked_object_ids: [] }; return `<label>类型<select name="kind" ${node ? "disabled" : ""}>${Object.entries(KIND).map(([key, label]) => `<option value="${key}" ${current.kind === key ? "selected" : ""}>${label}</option>`).join("")}</select></label><label>标题<input name="title" value="${esc(current.title)}" required></label><label>摘要<textarea name="summary">${esc(current.summary || "")}</textarea></label><label>上级规划<select name="parent_id">${planOptions(node?.plan_id, current.kind)}</select></label><div class="pair"><label>状态<select name="status">${["planned", "in_progress", "done", "blocked", "archived"].map((status) => `<option value="${status}" ${current.status === status ? "selected" : ""}>${status}</option>`).join("")}</select></label><label>顺序<input name="order" type="number" min="0" value="${current.order}"></label></div><label>绑定草稿章节号（仅章节）<input name="chapter_number" type="number" min="1" value="${current.chapter_number || ""}"></label><label>关联对象 ID（逗号分隔）<input name="linked_object_ids" value="${esc((current.linked_object_ids || []).join(", "))}"></label>`; }
function newPlan() { modal("新建规划", planFormBody(), async (form) => { await request(`/api/projects/${state.projectId}/plans`, { method: "POST", body: JSON.stringify(planFormData(form)) }); }); const kind = $("modal-form").querySelector('select[name="kind"]'); kind.addEventListener("change", () => { const parent = $("modal-form").querySelector('select[name="parent_id"]'); parent.innerHTML = planOptions(null, kind.value); }); }
function editPlan(id) { const node = state.plans.find((item) => item.plan_id === id); if (!node) return toast("未找到规划。"); modal("编辑规划", planFormBody(node) + `<button type="button" class="danger" data-plan-delete="${esc(id)}">删除此规划</button>`, async (form) => { await request(`/api/projects/${state.projectId}/plans/${encodeURIComponent(id)}`, { method: "PUT", body: JSON.stringify(planFormData(form, node)) }); }); $("modal-form").querySelector('select[name="parent_id"]').value = node.parent_id || ""; }
function deletePlan(id) { if ($("modal").open) $("modal").close(); modal("删除规划", "<p>只会删除 plans 中的规划文件，不会删除旧对象或正文。存在下级节点时后端会拒绝操作。</p>", async () => { await request(`/api/projects/${state.projectId}/plans/${encodeURIComponent(id)}`, { method: "DELETE", body: "{}" }); state.selectedPlan = null; }); }
async function movePlan(id, direction) { const node = state.plans.find((item) => item.plan_id === id); if (!node) return; const siblings = state.plans.filter((item) => (item.parent_id || null) === (node.parent_id || null)).sort((a, b) => a.order - b.order); const index = siblings.findIndex((item) => item.plan_id === id); const other = siblings[index + (direction === "up" ? -1 : 1)]; if (!other) return; await request(`/api/projects/${state.projectId}/plans/${encodeURIComponent(node.plan_id)}`, { method: "PUT", body: JSON.stringify({ order: other.order }) }); await request(`/api/projects/${state.projectId}/plans/${encodeURIComponent(other.plan_id)}`, { method: "PUT", body: JSON.stringify({ order: node.order }) }); await loadWorkspace(); }
async function reorderPlan(sourceId, targetId) { if (!sourceId || !targetId || sourceId === targetId) return; const source = state.plans.find((node) => node.plan_id === sourceId); const target = state.plans.find((node) => node.plan_id === targetId); if (!source || !target || (source.parent_id || null) !== (target.parent_id || null)) return toast("只能在同一层级内调整顺序。"); const siblings = state.plans.filter((node) => (node.parent_id || null) === (source.parent_id || null)).sort((a, b) => a.order - b.order); const reordered = siblings.filter((node) => node.plan_id !== sourceId); const index = reordered.findIndex((node) => node.plan_id === targetId); reordered.splice(index, 0, source); for (let position = 0; position < reordered.length; position += 1) { const node = reordered[position]; if (node.order !== position + 1) await request(`/api/projects/${state.projectId}/plans/${encodeURIComponent(node.plan_id)}`, { method: "PUT", body: JSON.stringify({ order: position + 1 }) }); } await loadWorkspace(); }
function newObject() { modal("新建对象", `<label>类型<select name="object_type"><option value="character">角色</option><option value="relation">关系</option><option value="scene">场景</option><option value="note">笔记</option></select></label><label>标题<input name="title" required></label><label>摘要<textarea name="summary"></textarea></label>`, async (form) => request(`/api/projects/${state.projectId}/objects`, { method: "POST", body: JSON.stringify(Object.fromEntries(form)) })); }
const isChat = task => ["project_discussion", "discuss", "agent"].includes(task);
function setTask(task) {
  text("task-error", "");
  $("task").value = task;
  setView("ai");
  if (narrow.matches) $("rail").classList.add("collapsed");
  $("prompt").focus();
}
function updateTask() {
  const task = $("task").value;
  const chat = isChat(task);
  $("scene-field").classList.toggle("hidden", task !== "generate");
  $("target-field").classList.toggle("hidden", !["generate", "rewrite", "analyze"].includes(task));
  $("context-options").classList.toggle("hidden", chat);
  for (const id of ["discussion-fields", "conversation", "new-session", "preview-session"]) $(id).classList.toggle("hidden", !chat);
  const scene = task === "generate" && state.plans.find(node => node.plan_id === $("scene").value);
  const binding = scene && state.plans.find(node => node.plan_id === scene.parent_id)?.chapter_number;
  if (binding) $("target").value = binding;
  else if ($("target").disabled && state.chapter) $("target").value = state.chapter.chapter_number;
  $("target").disabled = Boolean(binding) || !state.drafts.length;
  text("send", chat ? "发送消息" : "生成候选");
}
function deleteDraft() { if (!state.chapter) return; const chapterNumber = state.chapter.chapter_number; modal("删除章节", `<p>确认删除《${esc(state.chapter.title)}》吗？该操作只删除 drafts 中的章节文件，不会删除规划或旧对象。</p>`, async () => { await request(`/api/projects/${state.projectId}/drafts/${chapterNumber}`, { method: "DELETE", body: "{}" }); state.chapter = null; state.revision = null; }); }
async function testModel() {
  const projectId = state.projectId;
  const button = $("test-model");
  if (button.disabled || $("send").disabled) return;
  button.disabled = $("send").disabled = true;
  text("task-error", "");
  text("model-result", "正在发送固定测试短句，不含作品内容…");
  try {
    const result = await request("/api/model/test", { method: "POST", body: "{}" });
    if (projectId === state.projectId) text("model-result", result.message);
  } catch (error) {
    if (projectId !== state.projectId) return;
    text("model-result", "");
    text("task-error", `短句测试失败：${error.message}`);
  } finally {
    button.disabled = $("send").disabled = false;
  }
}
async function sendTask(event) {
  event.preventDefault();
  if ($("send").disabled) return;
  text("model-result", "");
  const task = $("task").value, projectId = state.projectId;
  const content = $("prompt").value;
  text("task-error", "");
  if (!content.trim()) return toast("请先输入要求或片段。");
  const chat = isChat(task);
  const payload = { project_id: projectId, content, context_sources: [...state.source], context_object_ids: [...state.contextObjectIds] };
  if (chat) {
    const object = state.objects.find(item => item.object_id === $("discussion-target").value);
    Object.assign(payload, {
      task_type: task === "project_discussion" ? task : "discuss", mode: task === "agent" ? "agent" : "reader",
      session_id: state.sessionId || undefined, goal: $("goal").value,
      constraints: $("constraints").value.split("/").map(value => value.trim()).filter(Boolean),
      target_object_type: object?.object_type, target_object_id: object?.object_id,
    });
  } else {
    payload.operation = task;
    if (task === "generate" && $("scene").value) payload.scene_plan_id = $("scene").value;
    if (task !== "brainstorm" && $("target").value) payload.chapter_number = Number($("target").value);
  }
  $("test-model").disabled = $("send").disabled = true;
  text("send", chat ? "发送中…" : "生成中…");
  try {
    const url = chat ? "/api/chat/message" : `/api/projects/${projectId}/generation/task`;
    const response = await request(url, { method: "POST", body: JSON.stringify(payload) });
    if (state.projectId !== projectId) return;
    if (response.session?.session_id) {
      state.sessionId = response.session.session_id;
      state.session = response.session;
      localStorage.setItem(`literary-ai-session-${projectId}`, state.sessionId);
    }
    const candidate = response.candidate || response;
    await loadWorkspace();
    if (state.projectId !== projectId) return;
    if (candidate.candidate_id) renderCandidate(candidate);
    if ($("prompt").value === content) $("prompt").value = "";
  } catch (error) {
    if (state.projectId !== projectId) return;
    if (error.code?.startsWith("provider_") && $("task").value === task) {
      text("task-error", error.message);
    } else toast(error.message);
  } finally { $("test-model").disabled = $("send").disabled = false; updateTask(); }
}
async function saveDraft() {
  const chapter = state.chapter;
  if (!chapter) return;
  const title = $("chapter-title").value, content = $("draft-editor").value;
  setSave("保存中…");
  try {
    const result = await request(`/api/projects/${state.projectId}/drafts/${chapter.chapter_number}`, {
      method: "PUT", body: JSON.stringify({ title, content, revision: state.revision }),
    });
    if (chapter !== state.chapter) return;
    state.revision = result.revision;
    const saved = { title: title.trim() || chapter.title, word_count: result.word_count, updated_at: result.updated_at };
    Object.assign(chapter, saved, { revision: result.revision, content });
    const summary = state.drafts.find(d => d.chapter_number === chapter.chapter_number);
    if (summary) Object.assign(summary, saved);
    if ($("chapter-title").value === title) $("chapter-title").value = saved.title;
    renderWrite();
    text("version", `版本 ${state.revision.slice(0, 8)}`);
    if (hasUnsavedDraft()) return setSave("有未保存修改");
    text("words", `${result.word_count} 字`);
    setSave("已保存", "success");
  } catch (error) { setSave(error.message, "error"); }
}
async function createDraft() {
  if (!canLeaveDraft()) return;
  const draft = await request(`/api/projects/${state.projectId}/drafts`, { method: "POST", body: "{}" });
  await loadWorkspace({ chapterNumber: draft.chapter_number });
  setView("write");
}
async function applyCandidate(action) {
  const candidate = state.candidate;
  if (!candidate || candidate.project_id !== state.projectId) return;
  const applying = action === "apply";
  if (applying && !canLeaveDraft()) return;
  const body = { project_id: state.projectId };
  if (applying) {
    body.content = $("candidate-text").value;
    const target = candidate.chapter_number || Number($("review-target")?.value);
    if (target) {
      body.chapter_number = target;
      body.revision = candidate.source_context.draft_revision || (state.chapter?.chapter_number === target ? state.revision : undefined);
    } else if (!["generate", "rewrite"].includes(candidate.operation)) body.mode = "review";
  }
  const buttons = $$("[data-candidate-action]");
  buttons.forEach(button => button.disabled = true);
  try {
    const result = await request(`/api/candidates/${candidate.candidate_id}/${action}`, { method: "POST", body: JSON.stringify(body) });
    if (state.projectId !== candidate.project_id) return;
    if (candidate === state.candidate) clearCandidate();
    const written = applying && result.application?.mode !== "review";
    await loadWorkspace(written ? { chapterNumber: result.chapter_number, reload: true } : {});
    if (written && state.projectId === candidate.project_id) {
      setView("write");
      toast(`已写入《${state.chapter.title}》`);
    } else toast(applying ? "已标为已阅" : "候选已拒绝");
  } catch (error) {
    if (error.code !== "draft_changed" || state.candidate !== candidate) return toast(error.message);
    // Never retry silently. Show the new ending before a second explicit confirmation.
    if (body.chapter_number) {
      const targetDraft = await request(`/api/projects/${candidate.project_id}/drafts/${body.chapter_number}`);
      if (state.candidate !== candidate) return;
      candidate.source_context.draft_revision = targetDraft.revision;
      text("review-warning", `章节已变化，请核对最新结尾后再确认：${targetDraft.content.slice(-140)}`);
    } else {
      await loadWorkspace({ reload: true });
      if (state.candidate !== candidate) return;
      renderCandidate({ ...candidate, content: body.content });
      text("review-warning", "已有新章节，请核对写入位置后再确认。");
    }
    $("review-warning").classList.remove("hidden");
  } finally { buttons.forEach(button => button.disabled = false); }
}
async function refresh() {
  const response = await request("/api/projects");
  state.projects = response.projects || [];
  if (state.projectId && !selectedProject()) chooseProject(state.projects[0]?.project_id || "");
  else fillProjects();
  await loadWorkspace({ reload: true });
}
async function saveSettings(event) { event.preventDefault(); await request(`/api/projects/${state.projectId}`, { method: "PUT", body: JSON.stringify(Object.fromEntries(new FormData($("settings-form")))) }); toast("设定已保存"); await loadWorkspace(); }
function bind() {
  $$('[role="tab"]').forEach((tab) => tab.addEventListener("click", () => setView(tab.id.replace("tab-", ""))));
  $("project").addEventListener("change", async event => {
    if (!canLeaveDraft()) { $("project").value = state.projectId; return; }
    chooseProject(event.target.value);
    try { await loadWorkspace(); } catch (error) { toast(error.message); }
  });
  $("task").addEventListener("change", () => { text("task-error", ""); updateTask(); });
  $("scene").addEventListener("change", updateTask);
  $("ai-form").addEventListener("submit", sendTask);
  $("test-model").addEventListener("click", testModel);
  $("settings-form").addEventListener("submit", saveSettings);
  $("chapter").addEventListener("change", async event => {
    if (!canLeaveDraft()) return;
    try { await loadDraft(Number(event.target.value)); } catch (error) { renderWrite(); toast(error.message); }
  });
  $("draft-editor").addEventListener("input", () => { text("words", `${$("draft-editor").value.length} 字`); setSave("有未保存修改"); });
  $("account").addEventListener("click", async () => { await request("/auth/logout", { method: "POST" }); location.reload(); }); $("candidate").addEventListener("change", (event) => { if (event.target.value) showCandidate(event.target.value).catch(error => toast(error.message)); else clearCandidate(); });
  document.addEventListener("change", (event) => { const target = event.target; if (target.matches("[data-source]")) { target.checked ? state.source.add(target.dataset.source) : state.source.delete(target.dataset.source); renderContext(); } if (target.matches("[data-context-object]")) { target.checked ? state.contextObjectIds.add(target.dataset.contextObject) : state.contextObjectIds.delete(target.dataset.contextObject); renderContext(); } });
  let draggedPlanId = null;
  document.addEventListener("dragstart", (event) => { const row = event.target.closest("[data-plan-drag]"); if (!row) return; draggedPlanId = row.dataset.planDrag; event.dataTransfer.effectAllowed = "move"; event.dataTransfer.setData("text/plain", draggedPlanId); row.classList.add("dragging"); });
  document.addEventListener("dragend", (event) => { event.target.closest("[data-plan-drag]")?.classList.remove("dragging"); $$(".plan-drop-target").forEach((node) => node.classList.remove("plan-drop-target")); draggedPlanId = null; });
  document.addEventListener("dragover", (event) => { const row = event.target.closest("[data-plan-drag]"); if (row && draggedPlanId) { event.preventDefault(); row.classList.add("plan-drop-target"); event.dataTransfer.dropEffect = "move"; } });
  document.addEventListener("dragleave", (event) => { event.target.closest("[data-plan-drag]")?.classList.remove("plan-drop-target"); });
  document.addEventListener("drop", async (event) => { const row = event.target.closest("[data-plan-drag]"); if (!row || !draggedPlanId) return; event.preventDefault(); const sourceId = draggedPlanId; draggedPlanId = null; try { await reorderPlan(sourceId, row.dataset.planDrag); } catch (error) { toast(error.message); } });
  document.addEventListener("click", async (event) => {
    const target = event.target.closest("[data-action],[data-view],[data-task],[data-open-chapter],[data-candidate],[data-candidate-action],[data-object-type],[data-archive],[data-rail],[data-select-plan],[data-tool],[data-edit-plan],[data-plan-delete],[data-plan-move],[data-session-action],[data-profile-action],[data-file]"); if (!target) return;
    try {
      if (target.dataset.view) return setView(target.dataset.view); if (target.dataset.action === "cancel") return $("modal").close();
      if (target.dataset.rail) return openRail(target.dataset.rail);
      if (target.dataset.action === "new-project") return newProject(); if (target.dataset.action === "new-plan") return newPlan(); if (target.dataset.action === "new-object") return newObject(); if (target.dataset.action === "new-draft") return await createDraft(); if (target.dataset.action === "delete-draft") return deleteDraft(); if (target.dataset.action === "refresh") return await refresh();
      if (target.dataset.action === "continue") return setView(state.chapter ? "write" : "ai"); if (target.dataset.action === "save") return saveDraft(); if (target.dataset.action === "reload-draft" && state.chapter) return await loadDraft(state.chapter.chapter_number);
      if (target.dataset.action === "new-session") { state.sessionId = null; state.session = null; localStorage.removeItem(`literary-ai-session-${state.projectId}`); renderConversation(); return toast("已开始新对话"); } if (target.dataset.action === "preview-session") { if (!state.sessionId) return toast("当前还没有可预览的会话。"); return previewSession(state.sessionId); }
      if (target.dataset.action === "apply-migration") { const preview = state.migrationPreview; if (!preview) return previewMigration(); return modal("确认规划迁移", `<p>将新增 ${preview.proposed.length} 个 plans 文件，不会删除旧文件。</p>`, async () => { await request(`/api/projects/${state.projectId}/migration/apply`, { method: "POST", body: JSON.stringify({ preview_id: preview.preview_id }) }); toast("规划已迁移"); }); } if (target.dataset.action === "refresh-migration") return previewMigration();
      if (target.dataset.action === "theme") { document.body.dataset.theme = document.body.dataset.theme === "dark" ? "" : "dark"; localStorage.setItem("literary-ai-theme", document.body.dataset.theme || "light"); return; } if (target.dataset.action === "rail") return $("rail").classList.toggle("collapsed"); if (target.dataset.task) return setTask(target.dataset.task);
      if (target.dataset.openChapter) { if (!canLeaveDraft()) return; await loadDraft(Number(target.dataset.openChapter)); return setView("write"); } if (target.dataset.selectPlan) { state.selectedPlan = target.dataset.selectPlan; localStorage.setItem("literary-ai-plan", state.selectedPlan); renderOutline(); renderPlans(); renderWrite(); return; }
      if (target.dataset.candidate) return await showCandidate(target.dataset.candidate); if (target.dataset.candidateAction) return await applyCandidate(target.dataset.candidateAction); if (target.dataset.objectType) { state.objectType = target.dataset.objectType; return renderSettings(); } if (target.dataset.archive) { setView("archive"); return showArchiveTab(target.dataset.archive); }
      if (target.dataset.editPlan) return editPlan(target.dataset.editPlan); if (target.dataset.planDelete) return deletePlan(target.dataset.planDelete); if (target.dataset.planMove) return movePlan(target.dataset.planMove, target.dataset.direction);
      if (target.dataset.sessionAction === "open") return openSession(target.dataset.sessionId); if (target.dataset.sessionAction === "preview") return previewSession(target.dataset.sessionId); if (target.dataset.sessionAction === "close") return closeSession(target.dataset.sessionId);
      if (target.dataset.profileAction) { await request(`/api/profile/pending/${encodeURIComponent(target.dataset.profileFile)}/${target.dataset.profileAction}`, { method: "POST", body: "{}" }); toast(target.dataset.profileAction === "accept" ? "画像已接受" : "画像已拒绝"); return showArchiveTab("profile"); } if (target.dataset.file) return openVaultFile(target.dataset.file);
      if (target.dataset.tool) { const result = await request(`/api/tools/${target.dataset.tool}`, { method: "POST", body: JSON.stringify({ project_id: state.projectId, chapter_number: state.chapter?.chapter_number, chapter_numbers: state.drafts.map((draft) => draft.chapter_number) }) }); html("review-body", `<pre>${esc(JSON.stringify(result, null, 2))}</pre>`); openRail("review"); }
    } catch (error) { toast(error.message); }
  });
  $("theme-toggle").addEventListener("click", () => { document.body.dataset.theme = document.body.dataset.theme === "dark" ? "" : "dark"; localStorage.setItem("literary-ai-theme", document.body.dataset.theme || "light"); }); $("modal").addEventListener("click", (event) => { if (event.target.id === "modal") $("modal").close(); }); updateTask();
}
boot().catch((error) => toast(`初始化失败：${error.message}`));
