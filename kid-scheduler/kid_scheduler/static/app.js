const $ = (sel) => document.querySelector(sel);

async function api(path, opts) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(opts?.headers || {}) },
    ...opts,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || res.statusText || "Request failed");
  return data;
}

function addBubble(role, text) {
  const el = document.createElement("div");
  el.className = `bubble ${role}`;
  el.textContent = text;
  const box = $("#transcript");
  box.appendChild(el);
  box.scrollTop = box.scrollHeight;
  return el;
}

function addCrewDiscussion(payload) {
  const steps = payload.crew_steps || [];
  if (!steps.length) {
    addBubble("agent", payload.answer || "(empty)");
    return;
  }
  const wrap = document.createElement("details");
  wrap.className = "crew-discussion";
  wrap.open = true;
  const summary = document.createElement("summary");
  summary.textContent = "Crew Discussion (3 agents)";
  wrap.appendChild(summary);

  for (const step of steps) {
    const block = document.createElement("div");
    block.className = "crew-step-block";
    const h = document.createElement("h4");
    h.textContent = `${step.step || "?"}. ${step.name || step.role || step.agent}`;
    const p = document.createElement("p");
    p.textContent = step.task_summary || step.task || "";
    const pre = document.createElement("pre");
    pre.textContent = step.output || "";
    block.append(h, p, pre);
    wrap.appendChild(block);
  }

  const final = document.createElement("div");
  final.className = "final-decision";
  final.textContent =
    "Final Crew Decision\n\n" + (payload.crew_decision || payload.answer || "");
  wrap.appendChild(final);

  const box = $("#transcript");
  box.appendChild(wrap);
  box.scrollTop = box.scrollHeight;
}

function setTrace(obj) {
  $("#trace").textContent = typeof obj === "string" ? obj : JSON.stringify(obj, null, 2);
}

function renderMode(mode) {
  const badge = $("#mode-badge");
  badge.textContent = mode.label;
  badge.className = `mode-badge ${mode.mode}`;
  $("#mode-detail").textContent = mode.detail;
}

function renderCrew(roster) {
  const root = $("#crew-pipeline");
  if (!roster?.length) {
    root.innerHTML = "";
    return;
  }
  root.innerHTML = roster
    .map(
      (a, i) => `<div class="crew-step" style="animation-delay:${i * 0.05}s">
        <div class="step-num">Agent ${a.step}</div>
        <strong>${a.name}</strong>
        <span>${a.task_summary}</span>
      </div>`
    )
    .join("");
}

function renderStats(stats) {
  const kids = stats.labels?.find((l) => l.label === "Child")?.count ?? "—";
  const acts = stats.labels?.find((l) => l.label === "Activity")?.count ?? "—";
  $("#graph-stats").innerHTML = `
    <div class="stat"><b>${stats.nodes}</b><span>nodes</span></div>
    <div class="stat"><b>${stats.relationships}</b><span>relationships</span></div>
    <div class="stat"><b>${kids}/${acts}</b><span>kids / activities</span></div>
  `;
}

function renderSchedule(payload) {
  const rows = payload.schedule || [];
  $("#schedule").innerHTML = rows
    .map(
      (r) => `<div class="row">
        <div class="day">${r.day}</div>
        <div>
          <strong>${r.activity}</strong>
          <div class="meta">${r.child} · ${r.start}–${r.end} · ${r.venue}</div>
        </div>
      </div>`
    )
    .join("");
}

function renderScenarios(scenarios) {
  const root = $("#scenarios");
  root.innerHTML = "";
  for (const s of scenarios) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "scenario";
    btn.innerHTML = `<strong>${s.title}</strong><span>${s.blurb}</span>`;
    btn.addEventListener("click", () => runScenario(s.id));
    root.appendChild(btn);
  }
}

async function boot() {
  const [mode, scenarios, stats, schedule, crew] = await Promise.all([
    api("/api/mode"),
    api("/api/scenarios"),
    api("/api/graph/stats"),
    api("/api/schedule"),
    api("/api/crew"),
  ]);
  renderMode(mode);
  renderCrew(crew.roster || mode.crew || []);
  renderScenarios(scenarios.scenarios || scenarios);
  renderStats(stats);
  renderSchedule(schedule);
  addBubble(
    "meta",
    "Ready. 3-agent crew: Analyst → Policy Specialist → Coordinator. Offline scenarios always work."
  );
}

async function runScenario(id) {
  const send = $("#send-btn");
  send.disabled = true;
  addBubble("meta", `Running scenario: ${id}…`);
  try {
    const data = await api(`/api/demo/${id}`, { method: "POST", body: "{}" });
    if (data.prompt) addBubble("user", data.prompt);
    addCrewDiscussion(data);
    setTrace({
      mode: data.mode,
      crew_steps: data.crew_steps,
      trace: data.trace,
    });
  } catch (err) {
    addBubble("agent", `Error: ${err.message}`);
  } finally {
    send.disabled = false;
  }
}

$("#chat-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const input = $("#prompt");
  const prompt = input.value.trim();
  if (!prompt) return;
  input.value = "";
  addBubble("user", prompt);
  const send = $("#send-btn");
  send.disabled = true;
  try {
    const data = await api("/api/chat", {
      method: "POST",
      body: JSON.stringify({ prompt }),
    });
    addCrewDiscussion(data);
    setTrace({
      mode: data.mode,
      crew_steps: data.crew_steps,
      trace: data.trace || data.toolCalls || [],
    });
  } catch (err) {
    addBubble("agent", `Error: ${err.message}`);
  } finally {
    send.disabled = false;
  }
});

boot().catch((err) => {
  addBubble("agent", `Boot failed: ${err.message}`);
});
