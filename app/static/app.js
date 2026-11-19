const $ = (s) => document.querySelector(s);
const make = (tag, text, cls) => {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (cls) element.className = cls;
  return element;
};
const date = (s) => (s ? new Date(s).toLocaleDateString("es-ES") : "Sin fecha");
document.querySelectorAll("nav button").forEach((button) =>
  button.addEventListener("click", () => {
    document
      .querySelectorAll(".view")
      .forEach((e) => e.classList.add("hidden"));
    $("#" + button.dataset.view).classList.remove("hidden");
    document
      .querySelectorAll("nav button")
      .forEach((e) => e.classList.remove("active"));
    button.classList.add("active");
  }),
);
document.querySelectorAll(".examples button").forEach((button) =>
  button.addEventListener("click", () => {
    $("#question").value = button.textContent.replace(/\s+/g, " ").trim();
    $("#question").focus();
  }),
);
async function loadCorpus() {
  try {
    const response = await fetch("/api/corpus");
    if (!response.ok) throw Error();
    const body = await response.json();
    $("#corpus").replaceChildren();
    for (const law of body.laws) {
      const row = make("article", undefined, "library-row");
      row.append(
        make("h2", law.name),
        make(
          "p",
          `${law.id} · ${law.passages.toLocaleString("es-ES")} pasajes · Recuperado ${date(law.fetched)}`,
        ),
      );
      const a = make("a", "Abrir texto consolidado en el BOE ↗");
      a.href = "https://www.boe.es/buscar/act.php?id=" + law.id;
      a.target = "_blank";
      a.rel = "noopener";
      row.append(a);
      $("#corpus").append(row);
    }
    $("#connection").textContent =
      body.passages.toLocaleString("es-ES") + " pasajes disponibles";
  } catch {
    $("#connection").textContent = "Comprobando corpus…";
  }
}
function sourceCard(source) {
  const card = make("article", undefined, "source-card");
  card.append(
    make("strong", source.law_name),
    make(
      "p",
      source.title +
        (source.fragments > 1 ? " · " + source.fragments + " fragmentos" : ""),
    ),
  );
  const a = make("a", "Consultar artículo en el BOE ↗");
  a.href = source.url;
  a.target = "_blank";
  a.rel = "noopener";
  card.append(a);
  return card;
}
// La cita se muestra dentro de su párrafo, resaltada, para que se vea lo que
// la rodea. Se construye con nodos de texto, nunca con HTML.
function quoteInContext(claim) {
  const block = make("blockquote");
  if (claim.context === undefined) {
    block.textContent = claim.text;
    return block;
  }
  block.append(
    claim.context.slice(0, claim.start),
    make("mark", claim.context.slice(claim.start, claim.end)),
    claim.context.slice(claim.end),
  );
  return block;
}
function renderAnswer(answer) {
  $("#result").classList.remove("hidden");
  $("#result-status").textContent =
    answer.status === "grounded"
      ? "Citas verificadas"
      : "Evidencia insuficiente";
  $("#answer-message").textContent =
    answer.message +
    (answer.tool_result?.date
      ? " Fecha calculada: " + date(answer.tool_result.date + "T12:00:00") + "."
      : "");
  $("#claims").replaceChildren();
  for (const claim of answer.claims) {
    const article = make("article", undefined, "claim");
    const link = make("a", claim.law_name + " · " + claim.label + " ↗");
    link.href = claim.url;
    link.target = "_blank";
    link.rel = "noopener";
    article.append(quoteInContext(claim), link);
    $("#claims").append(article);
  }
  const grouped = new Map();
  for (const source of answer.sources) {
    const key = source.law + ":" + source.article;
    const existing = grouped.get(key);
    if (existing) existing.fragments++;
    else grouped.set(key, { ...source, fragments: 1 });
  }
  $("#sources-list").replaceChildren(
    ...Array.from(grouped.values()).map(sourceCard),
  );
  $("#result-meta").textContent =
    `${(answer.latency_ms / 1000).toFixed(1)} s · ${answer.claims.length} ${answer.claims.length === 1 ? "cita comprobada" : "citas comprobadas"} · ${answer.rejected_claims} descartadas`;
}
$("#question-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = $("#ask");
  button.disabled = true;
  button.textContent = "Consultando…";
  $("#error").classList.add("hidden");
  $("#result").classList.add("hidden");
  const steps = Array.from(document.querySelectorAll(".steps li"));
  steps.forEach((e) => e.classList.remove("done", "current"));
  steps[0].classList.add("current");
  let last = "";
  try {
    const response = await fetch("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: $("#question").value }),
    });
    if (!response.ok) {
      const error = await response.json();
      throw Error(
        typeof error.detail === "string"
          ? error.detail
          : "Revisa el texto de la consulta.",
      );
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    while (true) {
      const { done, value } = await reader.read();
      buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
      const events = buffer.split("\n\n");
      buffer = events.pop();
      for (const event of events) {
        if (!event.startsWith("data: ")) continue;
        const data = JSON.parse(event.slice(6));
        if (data.type === "error") throw Error(data.message);
        if (data.type === "step") {
          const index = steps.findIndex((e) => e.dataset.step === data.step);
          if (index >= 0)
            steps.forEach((e, i) => {
              e.classList.toggle("done", i <= index);
              e.classList.toggle("current", i === index + 1);
            });
          last = data.step;
        }
        if (data.type === "answer") {
          renderAnswer(data);
          steps.forEach((e) => {
            e.classList.remove("current");
            e.classList.add("done");
          });
        }
      }
      if (done) break;
    }
    if (last !== "verificar")
      throw Error("La consulta se interrumpió. Puedes volver a intentarlo.");
  } catch (error) {
    $("#error").textContent = error.message;
    $("#error").classList.remove("hidden");
    steps.forEach((e) => e.classList.remove("current"));
  } finally {
    button.disabled = false;
    button.textContent = "Consultar fuentes";
  }
});
$("#start").value = new Date().toLocaleDateString("en-CA");
$("#deadline-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const output = $("#deadline-result");
  try {
    const response = await fetch("/api/tools/deadline", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        start: $("#start").value,
        days: Number($("#days").value),
        business: $("#business").value === "true",
        holidays: $("#holidays").value.split(/\s+/).filter(Boolean),
      }),
    });
    const data = await response.json();
    if (!response.ok)
      throw Error(
        typeof data.detail === "string"
          ? data.detail
          : "Revisa los datos del plazo.",
      );
    output.textContent =
      "Fecha resultante: " + date(data.date + "T12:00:00") + ". " + data.scope;
  } catch (error) {
    output.textContent = error.message;
  }
});
loadCorpus();
