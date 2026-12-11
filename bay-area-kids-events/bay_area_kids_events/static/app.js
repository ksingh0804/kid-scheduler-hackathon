const $ = (sel) => document.querySelector(sel);

async function fetchJSON(url, options) {
  const resp = await fetch(url, options);
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.detail || data.error || `HTTP ${resp.status}`);
  }
  return data;
}

function statusClass(status) {
  if (status === "APPROVED") return "ok";
  if (status === "DECLINED" || status === "TIMED_OUT" || status === "FAILED") return "bad";
  return "wait";
}

async function refreshMode() {
  try {
    const mode = await fetchJSON("/api/mode");
    const badge = $("#mode-badge");
    badge.textContent = mode.label || mode.mode;
    badge.className = `badge ${mode.mode === "durable" ? "durable" : "local"}`;

    const pill = $("#scheduler-pill");
    const ks = mode.kid_scheduler || {};
    if (ks.ok) {
      pill.textContent = `Kid Scheduler · online (${ks.latency_ms ?? "?"}ms)`;
      pill.className = "link-pill ok";
    } else {
      pill.textContent = `Kid Scheduler · offline · ${ks.target_url || ""}`;
      pill.className = "link-pill bad";
    }
  } catch (err) {
    $("#scheduler-pill").textContent = `Mode error: ${err.message}`;
  }
}

function eventCard(event) {
  const el = document.createElement("article");
  el.className = "event-card";
  el.innerHTML = `
    <h3>${escapeHtml(event.title)}</h3>
    <div class="meta">
      <span class="chip">${escapeHtml(event.city)} · ${escapeHtml(event.region)}</span>
      <span class="chip">${escapeHtml(event.day)} · ${escapeHtml(event.time_window)}</span>
      <span class="chip">Ages ${event.age_min}–${event.age_max}</span>
      <span class="chip">${event.drive_minutes_from_brentwood} min drive</span>
      <span class="chip">${escapeHtml(event.cost)}</span>
    </div>
    <p class="summary">${escapeHtml(event.summary)}</p>
    <button type="button" data-event-id="${escapeAttr(event.id)}">
      Check with Kid Scheduler (A2A) &amp; Request Parent Approval
    </button>
  `;
  el.querySelector("button").addEventListener("click", async () => {
    const btn = el.querySelector("button");
    btn.disabled = true;
    btn.textContent = "Checking schedules…";
    try {
      await fetchJSON("/api/propose", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ event_id: event.id }),
      });
      await refreshApprovals();
      $("#queue").scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (err) {
      alert(err.message);
    } finally {
      btn.disabled = false;
      btn.textContent = "Check with Kid Scheduler (A2A) & Request Parent Approval";
    }
  });
  return el;
}

async function refreshEvents() {
  const params = new URLSearchParams();
  const region = $("#filter-region").value;
  const age = $("#filter-age").value;
  const drive = $("#filter-drive").value;
  const weekend = $("#filter-weekend").checked;
  if (region) params.set("region", region);
  if (age) params.set("age", age);
  if (drive) params.set("max_drive_minutes", drive);
  if (weekend) params.set("weekend_only", "true");

  const data = await fetchJSON(`/api/events?${params.toString()}`);
  const grid = $("#event-grid");
  grid.innerHTML = "";
  if (!data.events.length) {
    grid.innerHTML = `<p class="empty">No events match those filters.</p>`;
    return;
  }
  for (const event of data.events) {
    grid.appendChild(eventCard(event));
  }
}

function approvalCard(item) {
  const el = document.createElement("article");
  el.className = "approval-card";
  const event = item.event || {};
  const scheduler = item.scheduler || {};
  const waiting = item.status === "WAITING_FOR_PARENT_APPROVAL";
  el.innerHTML = `
    <div class="approval-top">
      <div>
        <h3>${escapeHtml(event.title || item.event_id)}</h3>
        <div class="meta" style="margin-top:0.4rem">
          <span class="chip">${escapeHtml(event.city || "")}</span>
          <span class="chip">${escapeHtml(event.day || "")} ${escapeHtml(event.time_window || "")}</span>
          <span class="chip">WF ${escapeHtml(item.workflow_id)}</span>
          <span class="chip">${escapeHtml(item.mode || "local")}</span>
        </div>
      </div>
      <span class="status ${statusClass(item.status)}">${escapeHtml(item.status)}</span>
    </div>
    <pre class="scheduler-report">${escapeHtml(
      scheduler.answer || scheduler.error || "No Kid Scheduler report yet."
    )}</pre>
    ${
      waiting
        ? `<div class="actions">
            <input class="note-input" type="text" placeholder="Optional note for the family calendar…" />
            <button type="button" data-act="approve-mom">Approve as Mom (Priya)</button>
            <button type="button" data-act="approve-dad">Approve as Dad (Jordan)</button>
            <button type="button" class="decline" data-act="decline">Decline</button>
          </div>`
        : `<p class="summary">${escapeHtml(
            item.decision
              ? `${item.decision.parent || "Parent"} · ${
                  item.decision.approved ? "approved" : "declined"
                }${item.decision.note ? " — " + item.decision.note : ""}`
              : ""
          )}</p>`
    }
  `;

  if (waiting) {
    const noteInput = el.querySelector(".note-input");
    el.querySelector('[data-act="approve-mom"]').addEventListener("click", () =>
      decide(item.workflow_id, true, "Priya", noteInput.value)
    );
    el.querySelector('[data-act="approve-dad"]').addEventListener("click", () =>
      decide(item.workflow_id, true, "Jordan", noteInput.value)
    );
    el.querySelector('[data-act="decline"]').addEventListener("click", () =>
      decide(item.workflow_id, false, "Parent", noteInput.value)
    );
  }
  return el;
}

async function decide(workflowId, approved, parent, note) {
  await fetchJSON(`/api/approvals/${encodeURIComponent(workflowId)}/decide`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ approved, parent, note }),
  });
  await refreshApprovals();
}

async function refreshApprovals() {
  const data = await fetchJSON("/api/approvals");
  const root = $("#approvals");
  root.innerHTML = "";
  if (!data.approvals.length) {
    root.innerHTML = `<p class="empty">No approval requests yet. Pick an event above.</p>`;
    return;
  }
  for (const item of data.approvals) {
    root.appendChild(approvalCard(item));
  }
}

async function sendChat(event) {
  event.preventDefault();
  const input = $("#chat-input");
  const text = input.value.trim();
  if (!text) return;
  const out = $("#chat-out");
  out.hidden = false;
  out.textContent = "Thinking…";
  try {
    const payload = {
      jsonrpc: "2.0",
      id: crypto.randomUUID(),
      method: "message/send",
      params: {
        message: {
          role: "user",
          messageId: crypto.randomUUID(),
          parts: [{ kind: "text", text }],
        },
      },
    };
    const resp = await fetchJSON("/", {
      method: "POST",
      headers: { "Content-Type": "application/json", "A2A-Version": "0.3" },
      body: JSON.stringify(payload),
    });
    const artifact = resp.result?.artifacts?.[0]?.parts?.[0]?.text;
    const history = resp.result?.history || [];
    const last = history[history.length - 1];
    const reply =
      artifact ||
      last?.parts?.map((p) => p.text).join("\n") ||
      JSON.stringify(resp, null, 2);
    out.textContent = reply;
    input.value = "";
    await refreshApprovals();
  } catch (err) {
    out.textContent = err.message;
  }
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function escapeAttr(value) {
  return escapeHtml(value).replaceAll("`", "&#96;");
}

$("#filters").addEventListener("submit", (event) => {
  event.preventDefault();
  refreshEvents().catch((err) => alert(err.message));
});

$("#chat-form").addEventListener("submit", sendChat);

refreshMode();
refreshEvents().catch((err) => {
  $("#event-grid").innerHTML = `<p class="empty">${escapeHtml(err.message)}</p>`;
});
refreshApprovals().catch(() => {});
setInterval(() => {
  refreshMode();
  refreshApprovals().catch(() => {});
}, 8000);
