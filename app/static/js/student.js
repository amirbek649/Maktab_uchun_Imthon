const STORAGE_KEY = "bsb_active_attempt_token";

const state = {
  classes: [],
  students: [],
  activeSession: null,
  selectedClassId: null,
  selectedClassName: "",
  selectedStudent: null,
  attempt: null,
  currentIndex: 0,
  timerInterval: null,
  deadlineMs: 0,
  autoSubmitting: false,
};

const els = {
  globalAlert: document.getElementById("global-alert"),
  viewSelect: document.getElementById("view-select"),
  viewTest: document.getElementById("view-test"),
  viewResult: document.getElementById("view-result"),
  classList: document.getElementById("class-list"),
  studentStep: document.getElementById("student-step"),
  selectedClassLabel: document.getElementById("selected-class-label"),
  studentSearch: document.getElementById("student-search"),
  studentList: document.getElementById("student-list"),
  alreadySubmittedBox: document.getElementById("already-submitted-box"),
  btnStartTest: document.getElementById("btn-start-test"),
  testStudentName: document.getElementById("test-student-name"),
  testClassMeta: document.getElementById("test-class-meta"),
  testTimer: document.getElementById("test-timer"),
  saveIndicator: document.getElementById("save-indicator"),
  answeredCounter: document.getElementById("answered-counter"),
  progressFill: document.getElementById("progress-fill"),
  qNavGrid: document.getElementById("q-nav-grid"),
  qNumberBadge: document.getElementById("q-number-badge"),
  qText: document.getElementById("q-text"),
  optionsContainer: document.getElementById("options-container"),
  btnPrev: document.getElementById("btn-prev"),
  btnNext: document.getElementById("btn-next"),
  btnOpenFinish: document.getElementById("btn-open-finish"),
  finishModal: document.getElementById("finish-modal"),
  finishSummaryText: document.getElementById("finish-summary-text"),
  btnCloseFinish: document.getElementById("btn-close-finish"),
  btnCancelFinish: document.getElementById("btn-cancel-finish"),
  btnConfirmFinish: document.getElementById("btn-confirm-finish"),
  resStudentMeta: document.getElementById("res-student-meta"),
  resScore: document.getElementById("res-score"),
  resPercent: document.getElementById("res-percent"),
  resCorrect: document.getElementById("res-correct"),
  resWrong: document.getElementById("res-wrong"),
  resTime: document.getElementById("res-time"),
  resultNoteBox: document.getElementById("result-note-box"),
};

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function showAlert(msg) {
  els.globalAlert.textContent = msg;
  els.globalAlert.classList.remove("hidden");
}

function hideAlert() {
  els.globalAlert.classList.add("hidden");
}

function stopTimer() {
  if (state.timerInterval) {
    clearInterval(state.timerInterval);
    state.timerInterval = null;
  }
}

function showView(name) {
  if (name !== "test") stopTimer();
  els.viewSelect.classList.toggle("hidden", name !== "select");
  els.viewTest.classList.toggle("hidden", name !== "test");
  els.viewResult.classList.toggle("hidden", name !== "result");
}

function formatMMSS(totalSeconds) {
  const sec = Math.max(0, Math.floor(totalSeconds));
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

function startCountdown(remainingSeconds) {
  stopTimer();
  state.autoSubmitting = false;
  state.deadlineMs = Date.now() + Math.max(0, remainingSeconds) * 1000;

  const tick = () => {
    const rem = Math.max(0, Math.ceil((state.deadlineMs - Date.now()) / 1000));
    els.testTimer.textContent = `⏱ ${formatMMSS(rem)}`;
    els.testTimer.classList.remove("warning", "danger");
    if (rem <= 60) {
      els.testTimer.classList.add("danger");
    } else if (rem <= 180) {
      els.testTimer.classList.add("warning");
    }

    if (rem <= 0 && !state.autoSubmitting) {
      state.autoSubmitting = true;
      stopTimer();
      autoFinishOnTimeout();
    }
  };

  tick();
  state.timerInterval = setInterval(tick, 1000);
}

async function autoFinishOnTimeout() {
  if (!state.attempt) return;
  closeFinishModal();
  try {
    const res = await fetch(
      `/api/attempts/${encodeURIComponent(state.attempt.attempt_token)}/submit`,
      { method: "POST" }
    );
    const data = await res.json();
    if (res.ok) {
      localStorage.removeItem(STORAGE_KEY);
      showResultView(data, true);
    }
  } catch (err) {
    showAlert("Vaqt tugadi. Natijani yuklashda xatolik yuz berdi, sahifani yangilang.");
  }
}

async function init() {
  const savedToken = localStorage.getItem(STORAGE_KEY);
  if (savedToken) {
    try {
      const res = await fetch(`/api/attempts/${encodeURIComponent(savedToken)}`);
      if (res.ok) {
        const data = await res.json();
        if (data.status === "in_progress") {
          enterTestMode(data);
          return;
        }
        if (data.status === "submitted") {
          localStorage.removeItem(STORAGE_KEY);
          showResultView(data, false);
          return;
        }
      } else {
        localStorage.removeItem(STORAGE_KEY);
      }
    } catch {
      // Fallback to selection view
    }
  }
  await loadClasses();
}

async function loadClasses() {
  hideAlert();
  try {
    const res = await fetch("/api/classes");
    const data = await res.json();
    state.classes = data.classes || [];
    renderClasses();
    showView("select");
  } catch {
    showAlert("Sinflarni yuklashda xatolik yuz berdi.");
  }
}

function renderClasses() {
  if (!state.classes.length) {
    els.classList.innerHTML = `<div class="alert alert-warning">Hozircha sinflar topilmadi.</div>`;
    return;
  }
  els.classList.innerHTML = state.classes
    .map((c) => {
      const sessLabel = c.active_session_title
        ? `${escapeHtml(c.active_session_title)} • ${c.active_duration_minutes} daq`
        : "Faol test yo‘q";
      return `
        <button type="button" class="class-pill ${state.selectedClassId === c.id ? "active" : ""}" data-id="${c.id}">
          <span class="cls-name">${escapeHtml(c.name)}</span>
          <span class="cls-meta">${c.students_count} o‘quvchi • ${sessLabel}</span>
        </button>
      `;
    })
    .join("");

  els.classList.querySelectorAll(".class-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      selectClass(Number(btn.dataset.id));
    });
  });
}

async function selectClass(classId) {
  hideAlert();
  state.selectedClassId = classId;
  const cls = state.classes.find((c) => c.id === classId);
  state.selectedClassName = cls ? cls.name : "";
  state.selectedStudent = null;
  els.btnStartTest.disabled = true;
  els.btnStartTest.textContent = "Testni boshlash →";
  els.alreadySubmittedBox.classList.add("hidden");
  els.studentSearch.value = "";
  renderClasses();

  try {
    const res = await fetch(`/api/classes/${classId}/students`);
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "O‘quvchilarni yuklab bo‘lmadi.");
    state.students = data.students || [];
    state.activeSession = data.active_session || null;
    els.selectedClassLabel.textContent = state.activeSession
      ? `${state.selectedClassName} — ${state.activeSession.title} (${state.activeSession.duration_minutes} daqiqa)`
      : state.selectedClassName;

    if (!state.activeSession) {
      els.alreadySubmittedBox.textContent =
        "Ushbu sinf uchun hozirda faol test ochilmagan. O‘qituvchi yangi test ochishini kuting.";
      els.alreadySubmittedBox.classList.remove("hidden");
    }

    els.studentStep.classList.remove("hidden");
    renderStudents();
  } catch (err) {
    showAlert(err.message);
  }
}

function renderStudents() {
  const query = els.studentSearch.value.trim().toLowerCase();
  const filtered = state.students.filter((s) =>
    s.full_name.toLowerCase().includes(query)
  );

  if (!filtered.length) {
    els.studentList.innerHTML = `<div style="padding:16px; color:var(--text-muted); text-align:center;">O‘quvchi topilmadi</div>`;
    return;
  }

  els.studentList.innerHTML = filtered
    .map((s) => {
      const isSelected = state.selectedStudent && state.selectedStudent.id === s.id;
      let statusBadge = "";
      if (s.has_submitted) {
        statusBadge = `<span class="badge badge-success">Topshirgan</span>`;
      } else if (s.in_progress) {
        statusBadge = `<span class="badge badge-warning">Davom etmoqda</span>`;
      }
      return `
        <button type="button" class="student-item ${isSelected ? "active" : ""}" data-id="${s.id}">
          <span>${s.order_num ? `${s.order_num}. ` : ""}${escapeHtml(s.full_name)}</span>
          ${statusBadge}
        </button>
      `;
    })
    .join("");

  els.studentList.querySelectorAll(".student-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = Number(btn.dataset.id);
      const student = state.students.find((s) => s.id === id);
      if (!student) return;
      state.selectedStudent = student;
      renderStudents();

      if (!state.activeSession) {
        els.alreadySubmittedBox.textContent =
          "Ushbu sinf uchun hozirda faol test ochilmagan. O‘qituvchi yangi test ochishini kuting.";
        els.alreadySubmittedBox.classList.remove("hidden");
        els.btnStartTest.disabled = true;
        return;
      }

      if (student.has_submitted) {
        els.alreadySubmittedBox.textContent =
          `${student.full_name} "${state.activeSession.title}" testini allaqachon topshirgan. Har bir testni faqat bir marta topshirish mumkin.`;
        els.alreadySubmittedBox.classList.remove("hidden");
        els.btnStartTest.disabled = true;
        els.btnStartTest.textContent = "Testni boshlash →";
      } else if (student.in_progress) {
        els.alreadySubmittedBox.classList.add("hidden");
        els.btnStartTest.disabled = false;
        els.btnStartTest.textContent = "Testni davom ettirish →";
      } else {
        els.alreadySubmittedBox.classList.add("hidden");
        els.btnStartTest.disabled = false;
        els.btnStartTest.textContent = "Testni boshlash →";
      }
    });
  });
}

els.studentSearch.addEventListener("input", renderStudents);

els.btnStartTest.addEventListener("click", async () => {
  if (!state.selectedClassId || !state.selectedStudent) return;
  hideAlert();
  els.btnStartTest.disabled = true;
  els.btnStartTest.textContent = "Yuklanmoqda...";
  try {
    const res = await fetch("/api/attempts/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        class_id: state.selectedClassId,
        student_id: state.selectedStudent.id,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      if (res.status === 409 && data.detail && data.detail.summary) {
        showResultView(data.detail.summary, false);
        return;
      }
      const msg = (data.detail && data.detail.message) || data.detail || "Testni boshlab bo‘lmadi.";
      throw new Error(msg);
    }
    localStorage.setItem(STORAGE_KEY, data.attempt_token);
    enterTestMode(data);
  } catch (err) {
    showAlert(err.message);
    els.btnStartTest.disabled = false;
    els.btnStartTest.textContent = "Testni boshlash →";
  }
});

function enterTestMode(attemptData) {
  state.attempt = attemptData;
  state.currentIndex = Math.min(
    Math.max(attemptData.current_index || 0, 0),
    attemptData.questions.length - 1
  );
  els.testStudentName.textContent = attemptData.student_name;
  els.testClassMeta.textContent = `${attemptData.class_name} sinf • ${attemptData.session_title} • ${attemptData.subject}`;
  showView("test");
  renderQuestion();
  startCountdown(attemptData.remaining_seconds ?? attemptData.duration_minutes * 60);
}

function renderQuestion() {
  const attempt = state.attempt;
  const total = attempt.questions.length;
  const q = attempt.questions[state.currentIndex];
  const answeredCount = attempt.questions.filter((item) => item.selected_option).length;

  els.answeredCounter.textContent = `${answeredCount} / ${total} javob`;
  els.progressFill.style.width = `${Math.round((answeredCount / total) * 100)}%`;
  els.qNumberBadge.textContent = `Savol ${q.order} / ${total}`;
  els.qText.textContent = q.question_text;

  els.qNavGrid.innerHTML = attempt.questions
    .map((item, idx) => {
      const classes = ["q-nav-btn"];
      if (item.selected_option) classes.push("answered");
      if (idx === state.currentIndex) classes.push("current");
      return `<button type="button" class="${classes.join(" ")}" data-idx="${idx}">${item.order}</button>`;
    })
    .join("");

  els.qNavGrid.querySelectorAll(".q-nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      goToQuestion(Number(btn.dataset.idx));
    });
  });

  const letters = ["A", "B", "C", "D"];
  els.optionsContainer.innerHTML = letters
    .map((letter) => {
      const selected = q.selected_option === letter;
      return `
        <button type="button" class="option-btn ${selected ? "selected" : ""}" data-opt="${letter}">
          <span class="option-letter">${letter}</span>
          <span class="option-text">${escapeHtml(q.options[letter])}</span>
        </button>
      `;
    })
    .join("");

  els.optionsContainer.querySelectorAll(".option-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      selectOption(btn.dataset.opt);
    });
  });

  els.btnPrev.disabled = state.currentIndex === 0;
  if (state.currentIndex === total - 1) {
    els.btnNext.textContent = "Testni yakunlash ✓";
    els.btnNext.classList.remove("btn-primary");
    els.btnNext.classList.add("btn-success");
  } else {
    els.btnNext.textContent = "Keyingi savol →";
    els.btnNext.classList.remove("btn-success");
    els.btnNext.classList.add("btn-primary");
  }
}

async function selectOption(letter) {
  const attempt = state.attempt;
  const q = attempt.questions[state.currentIndex];
  q.selected_option = letter;
  renderQuestion();

  els.saveIndicator.textContent = "Saqlanmoqda...";
  els.saveIndicator.className = "badge badge-warning";
  try {
    const res = await fetch(
      `/api/attempts/${encodeURIComponent(attempt.attempt_token)}/answer`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          question_order: q.order,
          selected_option: letter,
          current_index: state.currentIndex,
        }),
      }
    );
    const data = await res.json();
    if (!res.ok) {
      if (res.status === 409 && data.detail && data.detail.summary) {
        localStorage.removeItem(STORAGE_KEY);
        showResultView(data.detail.summary, true);
        return;
      }
      throw new Error((data.detail && data.detail.message) || data.detail || "Javob saqlanmadi");
    }
    els.saveIndicator.textContent = "Saqlandi ✓";
    els.saveIndicator.className = "badge badge-success";
  } catch {
    els.saveIndicator.textContent = "Saqlashda xatolik";
    els.saveIndicator.className = "badge badge-danger";
  }
}

function goToQuestion(idx) {
  const total = state.attempt.questions.length;
  if (idx < 0 || idx >= total) return;
  state.currentIndex = idx;
  renderQuestion();
  fetch(`/api/attempts/${encodeURIComponent(state.attempt.attempt_token)}/navigate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ current_index: idx }),
  }).catch(() => {});
}

els.btnPrev.addEventListener("click", () => {
  goToQuestion(state.currentIndex - 1);
});

els.btnNext.addEventListener("click", () => {
  const total = state.attempt.questions.length;
  if (state.currentIndex === total - 1) {
    openFinishModal();
  } else {
    goToQuestion(state.currentIndex + 1);
  }
});

function openFinishModal() {
  const total = state.attempt.questions.length;
  const answered = state.attempt.questions.filter((q) => q.selected_option).length;
  const unanswered = total - answered;
  if (unanswered > 0) {
    els.finishSummaryText.textContent =
      `Siz ${total} ta savoldan ${answered} tasiga javob belgiladingiz (${unanswered} ta savol javobsiz qolgan). Yakunlagandan so‘ng javoblarni o‘zgartirib va qayta topshirib bo‘lmaydi.`;
  } else {
    els.finishSummaryText.textContent =
      `Barcha ${total} ta savolga javob belgilandi. Yakunlashni tasdiqlaysizmi?`;
  }
  els.finishModal.classList.add("open");
}

function closeFinishModal() {
  els.finishModal.classList.remove("open");
}

els.btnOpenFinish.addEventListener("click", openFinishModal);
els.btnCloseFinish.addEventListener("click", closeFinishModal);
els.btnCancelFinish.addEventListener("click", closeFinishModal);

els.btnConfirmFinish.addEventListener("click", async () => {
  els.btnConfirmFinish.disabled = true;
  els.btnConfirmFinish.textContent = "Hisoblanmoqda...";
  try {
    const res = await fetch(
      `/api/attempts/${encodeURIComponent(state.attempt.attempt_token)}/submit`,
      { method: "POST" }
    );
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Testni yakunlashda xatolik.");
    localStorage.removeItem(STORAGE_KEY);
    closeFinishModal();
    showResultView(data, false);
  } catch (err) {
    closeFinishModal();
    showAlert(err.message);
  } finally {
    els.btnConfirmFinish.disabled = false;
    els.btnConfirmFinish.textContent = "Ha, yakunlash";
  }
});

function showResultView(summary, timedOut) {
  els.resStudentMeta.textContent = `${summary.student_name} • ${summary.class_name} sinf (${summary.session_title || "BSB"})`;
  els.resScore.textContent = `${summary.score} / ${summary.max_score}`;
  const pct = summary.max_score ? Math.round((summary.score / summary.max_score) * 100) : 0;
  els.resPercent.textContent = `Natija: ${pct}%`;
  els.resCorrect.textContent = `${summary.correct_count} ta`;
  els.resWrong.textContent = `${summary.wrong_count} ta`;
  els.resTime.textContent = summary.submitted_at || "—";
  els.resultNoteBox.textContent = timedOut
    ? "Ajratilgan vaqt tugaganligi sababli test avtomatik yakunlandi va natijangiz o‘qituvchi paneliga saqlandi."
    : "Natijangiz bazaga saqlandi va o‘qituvchi paneliga yuborildi. Testni faqat bir marta topshirish mumkin.";
  showView("result");
}

init();
