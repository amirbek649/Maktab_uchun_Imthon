const tState = {
  classes: [],
  selectedClassId: null,
  selectedSessionId: null,
  results: [],
};

const tEls = {
  teacherNameLabel: document.getElementById("teacher-name-label"),
  storageWarning: document.getElementById("storage-warning"),
  alertBox: document.getElementById("teacher-alert"),
  classCards: document.getElementById("class-cards"),
  sessionBanner: document.getElementById("session-banner"),
  sessionBannerTitle: document.getElementById("session-banner-title"),
  sessionBannerMeta: document.getElementById("session-banner-meta"),
  btnUpdateQuestions: document.getElementById("btn-update-questions"),
  btnCloseSession: document.getElementById("btn-close-session"),
  btnOpenNewSession: document.getElementById("btn-open-new-session"),
  resultsHeading: document.getElementById("results-heading"),
  resultsCountLabel: document.getElementById("results-count-label"),
  resultsTbody: document.getElementById("results-tbody"),
  filterSearch: document.getElementById("filter-search"),
  filterSession: document.getElementById("filter-session"),
  filterStatus: document.getElementById("filter-status"),
  btnExportXlsx: document.getElementById("btn-export-xlsx"),
  btnSyncFiles: document.getElementById("btn-sync-files"),
  btnOpenUpload: document.getElementById("btn-open-upload"),
  btnOpenPwd: document.getElementById("btn-open-pwd"),
  btnLogout: document.getElementById("btn-logout"),
  detailTitle: document.getElementById("detail-title"),
  detailBody: document.getElementById("detail-body"),
  uploadForm: document.getElementById("upload-form"),
  uploadError: document.getElementById("upload-error"),
  btnUploadSubmit: document.getElementById("btn-upload-submit"),
  newSessionModalTitle: document.getElementById("new-session-modal-title"),
  newSessionForm: document.getElementById("new-session-form"),
  newSessionTitleInput: document.getElementById("new-session-title"),
  newSessionDurationInput: document.getElementById("new-session-duration"),
  newSessionError: document.getElementById("new-session-error"),
  btnNewSessionSubmit: document.getElementById("btn-new-session-submit"),
  updateQTitle: document.getElementById("update-q-title"),
  updateQForm: document.getElementById("update-q-form"),
  updateQError: document.getElementById("update-q-error"),
  btnUpdateQSubmit: document.getElementById("btn-update-q-submit"),
  pwdForm: document.getElementById("pwd-form"),
  pwdMsg: document.getElementById("pwd-msg"),
};

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function showTeacherAlert(msg, type = "success") {
  tEls.alertBox.textContent = msg;
  tEls.alertBox.className = `alert alert-${type}`;
  tEls.alertBox.classList.remove("hidden");
  setTimeout(() => tEls.alertBox.classList.add("hidden"), 5500);
}

function openModal(id) {
  document.getElementById(id).classList.add("open");
}

window.closeModal = function (id) {
  document.getElementById(id).classList.remove("open");
};

async function apiFetch(url, options = {}) {
  const res = await fetch(url, options);
  if (res.status === 401) {
    window.location.href = "/teacher/login";
    throw new Error("Avtorizatsiya talab etiladi");
  }
  return res;
}

async function initTeacher() {
  try {
    const meRes = await apiFetch("/api/teacher/me");
    const meData = await meRes.json();
    tEls.teacherNameLabel.textContent = meData.teacher.full_name;
    await loadOverview();
    await loadResults();
  } catch (err) {
    console.error(err);
  }
}

async function loadOverview() {
  const res = await apiFetch("/api/teacher/overview");
  const data = await res.json();
  tState.classes = data.classes || [];
  if (data.storage_mode === "sqlite_ephemeral" && tEls.storageWarning) {
    tEls.storageWarning.textContent =
      "Diqqat: Hozirda Vercel'da vaqtinchalik xotira (/tmp) ishlatilmoqda. O‘quvchilar natijalari doimiy saqlanishi uchun Vercel loyihasiga PostgreSQL (masalan, Neon yoki Supabase) ulab, DATABASE_URL o‘zgaruvchisini kiriting.";
    tEls.storageWarning.classList.remove("hidden");
  }
  renderClassCards();
  renderSessionControls();
}

function renderClassCards() {
  const totalStudents = tState.classes.reduce((acc, c) => acc + c.students_count, 0);
  const totalSubmitted = tState.classes.reduce((acc, c) => acc + c.submitted_count, 0);

  let html = `
    <button type="button" class="class-summary-card ${tState.selectedClassId === null ? "active" : ""}" data-cid="">
      <div style="font-size:1.15rem; font-weight:700;">Barcha sinflar</div>
      <div style="font-size:0.85rem; color:var(--text-muted); margin:4px 0 10px;">
        ${tState.classes.length} ta sinf • Oxirgi faol BSB
      </div>
      <div style="display:flex; justify-content:space-between; font-size:0.9rem;">
        <span>Topshirganlar:</span>
        <strong>${totalSubmitted} / ${totalStudents}</strong>
      </div>
    </button>
  `;

  html += tState.classes
    .map((c) => {
      const active = tState.selectedClassId === c.id ? "active" : "";
      const avgText = c.avg_score !== null && c.avg_score !== undefined ? `${c.avg_score} / 50` : "—";
      const sessBadge = c.active_session
        ? `<span class="badge badge-success">Ochiq: ${escapeHtml(c.active_session.title)}</span>`
        : `<span class="badge badge-neutral">Yopiq</span>`;
      return `
        <button type="button" class="class-summary-card ${active}" data-cid="${c.id}">
          <div style="display:flex; justify-content:space-between; align-items:center; gap:6px;">
            <strong style="font-size:1.15rem;">${escapeHtml(c.name)} sinf</strong>
            ${sessBadge}
          </div>
          <div style="font-size:0.83rem; color:var(--text-muted); margin:4px 0 10px;">
            ${c.questions_count} ta faol savol
          </div>
          <div style="display:flex; justify-content:space-between; font-size:0.88rem; margin-bottom:4px;">
            <span>Topshirgan:</span>
            <strong>${c.submitted_count} / ${c.students_count}</strong>
          </div>
          <div style="display:flex; justify-content:space-between; font-size:0.88rem;">
            <span>O‘rtacha ball:</span>
            <strong>${avgText}</strong>
          </div>
        </button>
      `;
    })
    .join("");

  tEls.classCards.innerHTML = html;

  tEls.classCards.querySelectorAll(".class-summary-card").forEach((card) => {
    card.addEventListener("click", () => {
      const raw = card.dataset.cid;
      tState.selectedClassId = raw === "" ? null : Number(raw);
      tState.selectedSessionId = null;
      renderClassCards();
      renderSessionControls();
      loadResults();
    });
  });
}

function renderSessionControls() {
  if (tState.selectedClassId === null) {
    tEls.sessionBanner.classList.add("hidden");
    tEls.filterSession.classList.add("hidden");
    return;
  }

  const cls = tState.classes.find((c) => c.id === tState.selectedClassId);
  if (!cls) return;

  tEls.sessionBanner.classList.remove("hidden");
  if (cls.active_session) {
    tEls.sessionBannerTitle.textContent = `${cls.name} sinf — "${cls.active_session.title}" testi ochiq`;
    tEls.sessionBannerMeta.textContent = `Davomiyligi: ${cls.active_session.duration_minutes} daqiqa • Topshirgan: ${cls.active_session.submitted_count} / ${cls.students_count}`;
    tEls.btnCloseSession.classList.remove("hidden");
    tEls.btnOpenNewSession.classList.add("hidden");
  } else {
    tEls.sessionBannerTitle.textContent = `${cls.name} sinf — Hozirda faol test yo‘q`;
    tEls.sessionBannerMeta.textContent = `O‘quvchilar test topshira olishi uchun yangi test oching (${cls.questions_count} ta faol savol mavjud).`;
    tEls.btnCloseSession.classList.add("hidden");
    tEls.btnOpenNewSession.classList.remove("hidden");
  }

  if (cls.sessions && cls.sessions.length > 0) {
    if (
      tState.selectedSessionId === null ||
      !cls.sessions.some((s) => s.id === tState.selectedSessionId)
    ) {
      tState.selectedSessionId = cls.latest_session ? cls.latest_session.id : cls.sessions[0].id;
    }
    tEls.filterSession.innerHTML = cls.sessions
      .map((s) => {
        const label = `${s.title} (${s.is_active ? "Ochiq" : "Yopilgan"})`;
        return `<option value="${s.id}" ${s.id === tState.selectedSessionId ? "selected" : ""}>${escapeHtml(label)}</option>`;
      })
      .join("");
    tEls.filterSession.classList.remove("hidden");
  } else {
    tEls.filterSession.classList.add("hidden");
  }
}

async function loadResults() {
  const params = new URLSearchParams();
  if (tState.selectedClassId !== null) {
    params.set("class_id", String(tState.selectedClassId));
    if (tState.selectedSessionId !== null) {
      params.set("session_id", String(tState.selectedSessionId));
    }
  }
  params.set("status", tEls.filterStatus.value);
  params.set("search", tEls.filterSearch.value.trim());

  const cls = tState.classes.find((c) => c.id === tState.selectedClassId);
  tEls.resultsHeading.textContent = cls
    ? `${cls.name} sinfi natijalari`
    : "Barcha sinflar natijalari";

  const res = await apiFetch(`/api/teacher/results?${params.toString()}`);
  const data = await res.json();
  tState.results = data.results || [];
  renderResultsTable();
}

function renderResultsTable() {
  tEls.resultsCountLabel.textContent = `Jami ko‘rsatilmoqda: ${tState.results.length} ta yozuv`;

  if (!tState.results.length) {
    tEls.resultsTbody.innerHTML = `
      <tr>
        <td colspan="10" style="text-align:center; padding:24px; color:var(--text-muted);">
          Ma'lumot topilmadi
        </td>
      </tr>
    `;
    return;
  }

  tEls.resultsTbody.innerHTML = tState.results
    .map((r, idx) => {
      let badge = `<span class="badge badge-neutral">Topshirmagan</span>`;
      if (r.status === "submitted") {
        badge = `<span class="badge badge-success">Topshirgan</span>`;
      } else if (r.status === "in_progress") {
        badge = `<span class="badge badge-warning">Jarayonda</span>`;
      }

      const scoreCell =
        r.status === "submitted"
          ? `<strong>${r.score}</strong> / ${r.max_score}`
          : "—";
      const corrCell =
        r.status === "submitted"
          ? `<span style="color:var(--success); font-weight:600;">${r.correct_count}</span>`
          : "—";
      const wrongCell =
        r.status === "submitted"
          ? `<span style="color:var(--danger); font-weight:600;">${r.wrong_count}</span>`
          : "—";
      const timeCell = r.submitted_at || r.started_at || "—";
      const actionCell = r.attempt_id
        ? `<button type="button" class="btn btn-outline btn-sm" onclick="viewAttemptDetail(${r.attempt_id})">Batafsil</button>`
        : "—";

      return `
        <tr>
          <td>${idx + 1}</td>
          <td><strong>${escapeHtml(r.full_name)}</strong></td>
          <td>${escapeHtml(r.class_name)}</td>
          <td>${escapeHtml(r.session_title)}</td>
          <td>${badge}</td>
          <td>${scoreCell}</td>
          <td>${corrCell}</td>
          <td>${wrongCell}</td>
          <td>${escapeHtml(timeCell)}</td>
          <td>${actionCell}</td>
        </tr>
      `;
    })
    .join("");
}

window.viewAttemptDetail = async function (attemptId) {
  const res = await apiFetch(`/api/teacher/attempts/${attemptId}`);
  if (!res.ok) return;
  const data = await res.json();
  tEls.detailTitle.textContent = `${data.student_name} (${data.class_name} • ${data.session_title}) — ${data.score} / ${data.max_score} ball`;

  const rowsHtml = data.questions
    .map((q) => {
      const badge =
        q.is_correct === 1
          ? `<span class="badge badge-success">To‘g‘ri</span>`
          : q.is_correct === 0
          ? `<span class="badge badge-danger">Noto‘g‘ri</span>`
          : `<span class="badge badge-neutral">Jarayonda</span>`;

      const opts = ["A", "B", "C", "D"]
        .map((letter) => {
          const text = q[`option_${letter.toLowerCase()}`];
          const isCorr = q.correct_option === letter;
          const isSel = q.selected_option === letter;
          let style = "padding:4px 8px; border-radius:6px; margin-top:4px; font-size:0.88rem;";
          if (isCorr) style += " background:#ecfdf5; border:1px solid #6ee7b7;";
          else if (isSel && !isCorr) style += " background:#fef2f2; border:1px solid #fca5a5;";
          return `<div style="${style}"><strong>${letter})</strong> ${escapeHtml(text)} ${
            isSel ? "<em>(Tanlangan)</em>" : ""
          } ${isCorr ? "✓" : ""}</div>`;
        })
        .join("");

      return `
        <div style="border:1px solid var(--border); border-radius:10px; padding:12px; margin-bottom:10px;">
          <div style="display:flex; justify-content:space-between; gap:8px; margin-bottom:6px;">
            <strong>${q.question_order}. ${escapeHtml(q.question_text)}</strong>
            ${badge}
          </div>
          ${opts}
        </div>
      `;
    })
    .join("");

  tEls.detailBody.innerHTML = `
    <div style="margin-bottom:14px; font-size:0.9rem; color:var(--text-muted);">
      Boshlangan: ${escapeHtml(data.started_at)} • Topshirilgan: ${escapeHtml(data.submitted_at || "Hali yakunlanmagan")}
    </div>
    ${rowsHtml}
  `;
  openModal("detail-modal");
};

tEls.btnCloseSession.addEventListener("click", async () => {
  const cls = tState.classes.find((c) => c.id === tState.selectedClassId);
  if (!cls || !cls.active_session) return;
  if (
    !confirm(
      `${cls.name} sinfidagi "${cls.active_session.title}" testini yopasizmi? Yopilgandan keyin o‘quvchilar bu testga kira olmaydi (jarayondagi testlar yakunlanadi).`
    )
  ) {
    return;
  }
  try {
    const res = await apiFetch(`/api/teacher/sessions/${cls.active_session.id}/close`, {
      method: "POST",
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Testni yopib bo‘lmadi.");
    showTeacherAlert(
      `"${cls.active_session.title}" testi yopildi. Endi istalgan vaqt yangi test ochishingiz mumkin.`,
      "success"
    );
    await loadOverview();
    await loadResults();
  } catch (err) {
    showTeacherAlert(err.message, "error");
  }
});

tEls.btnOpenNewSession.addEventListener("click", () => {
  const cls = tState.classes.find((c) => c.id === tState.selectedClassId);
  if (!cls) return;
  const nextNum = (cls.sessions ? cls.sessions.length : 0) + 1;
  tEls.newSessionModalTitle.textContent = `${cls.name} sinf uchun yangi test ochish`;
  tEls.newSessionTitleInput.value = `${nextNum}-BSB`;
  tEls.newSessionDurationInput.value = "20";
  tEls.newSessionError.classList.add("hidden");
  openModal("new-session-modal");
});

tEls.newSessionForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (tState.selectedClassId === null) return;
  tEls.newSessionError.classList.add("hidden");
  tEls.btnNewSessionSubmit.disabled = true;

  try {
    const res = await apiFetch("/api/teacher/sessions/open", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        class_id: tState.selectedClassId,
        title: tEls.newSessionTitleInput.value.trim(),
        duration_minutes: Number(tEls.newSessionDurationInput.value),
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Test ochishda xatolik.");
    closeModal("new-session-modal");
    tState.selectedSessionId = data.session.id;
    showTeacherAlert(
      `${data.session.class_name} sinfi uchun "${data.session.title}" (${data.session.duration_minutes} daqiqa) ochildi!`,
      "success"
    );
    await loadOverview();
    await loadResults();
  } catch (err) {
    tEls.newSessionError.textContent = err.message;
    tEls.newSessionError.classList.remove("hidden");
  } finally {
    tEls.btnNewSessionSubmit.disabled = false;
  }
});

tEls.btnUpdateQuestions.addEventListener("click", () => {
  const cls = tState.classes.find((c) => c.id === tState.selectedClassId);
  if (!cls) return;
  tEls.updateQTitle.textContent = `${cls.name} sinf savollarini yangilash`;
  tEls.updateQError.classList.add("hidden");
  tEls.updateQForm.reset();
  openModal("update-q-modal");
});

tEls.updateQForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (tState.selectedClassId === null) return;
  tEls.updateQError.classList.add("hidden");
  tEls.btnUpdateQSubmit.disabled = true;

  const formData = new FormData();
  formData.append("question_file", document.getElementById("update-q-file").files[0]);
  try {
    const res = await apiFetch(`/api/teacher/classes/${tState.selectedClassId}/questions`, {
      method: "POST",
      body: formData,
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Savollarni yangilashda xatolik.");
    closeModal("update-q-modal");
    showTeacherAlert(
      `${data.updated.class_name} sinfi savollar bazasi yangilandi (${data.updated.questions_total} ta savol).`,
      "success"
    );
    await loadOverview();
  } catch (err) {
    tEls.updateQError.textContent = err.message;
    tEls.updateQError.classList.remove("hidden");
  } finally {
    tEls.btnUpdateQSubmit.disabled = false;
  }
});

tEls.filterSearch.addEventListener("input", () => {
  loadResults();
});

tEls.filterSession.addEventListener("change", () => {
  tState.selectedSessionId = Number(tEls.filterSession.value);
  loadResults();
});

tEls.filterStatus.addEventListener("change", () => {
  loadResults();
});

tEls.btnExportXlsx.addEventListener("click", () => {
  const params = new URLSearchParams();
  if (tState.selectedClassId !== null) {
    params.set("class_id", String(tState.selectedClassId));
    if (tState.selectedSessionId !== null) {
      params.set("session_id", String(tState.selectedSessionId));
    }
  }
  params.set("status", tEls.filterStatus.value);
  window.location.href = `/api/teacher/export.xlsx?${params.toString()}`;
});

tEls.btnSyncFiles.addEventListener("click", async () => {
  tEls.btnSyncFiles.disabled = true;
  try {
    const res = await apiFetch("/api/teacher/sync", { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Sinxronlashda xatolik");
    showTeacherAlert(
      `Excel fayllari sinxronlandi (${data.synced.length} ta sinf tekshirildi).`,
      "success"
    );
    await loadOverview();
    await loadResults();
  } catch (err) {
    showTeacherAlert(err.message, "error");
  } finally {
    tEls.btnSyncFiles.disabled = false;
  }
});

tEls.btnOpenUpload.addEventListener("click", () => {
  tEls.uploadError.classList.add("hidden");
  tEls.uploadForm.reset();
  openModal("upload-modal");
});

tEls.uploadForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  tEls.uploadError.classList.add("hidden");
  tEls.btnUploadSubmit.disabled = true;

  const formData = new FormData();
  formData.append("class_name", document.getElementById("upload-class-name").value.trim());
  formData.append("student_file", document.getElementById("upload-student-file").files[0]);
  formData.append("question_file", document.getElementById("upload-question-file").files[0]);

  try {
    const res = await apiFetch("/api/teacher/classes/upload", {
      method: "POST",
      body: formData,
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Yuklashda xatolik");
    closeModal("upload-modal");
    showTeacherAlert(
      `${data.class.class_name} sinfi yuklandi: ${data.class.students_total} o‘quvchi, ${data.class.questions_total} savol.`,
      "success"
    );
    await loadOverview();
    await loadResults();
  } catch (err) {
    tEls.uploadError.textContent = err.message;
    tEls.uploadError.classList.remove("hidden");
  } finally {
    tEls.btnUploadSubmit.disabled = false;
  }
});

tEls.btnOpenPwd.addEventListener("click", () => {
  tEls.pwdMsg.classList.add("hidden");
  tEls.pwdForm.reset();
  openModal("pwd-modal");
});

tEls.pwdForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  tEls.pwdMsg.classList.add("hidden");
  try {
    const res = await apiFetch("/api/teacher/change-password", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        current_password: document.getElementById("cur-pwd").value,
        new_password: document.getElementById("new-pwd").value,
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Xatolik");
    tEls.pwdMsg.textContent = data.message;
    tEls.pwdMsg.className = "alert alert-success";
    tEls.pwdMsg.classList.remove("hidden");
    tEls.pwdForm.reset();
  } catch (err) {
    tEls.pwdMsg.textContent = err.message;
    tEls.pwdMsg.className = "alert alert-error";
    tEls.pwdMsg.classList.remove("hidden");
  }
});

tEls.btnLogout.addEventListener("click", async () => {
  await fetch("/api/teacher/logout", { method: "POST" });
  window.location.href = "/teacher/login";
});

initTeacher();
