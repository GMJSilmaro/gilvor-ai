/**
 * Welcome health chips + read-only AI org snapshot.
 */
(function () {
  "use strict";

  function chip(label, ok, detail) {
    const el = document.createElement("span");
    el.className = "health-chip " + (ok ? "ok" : "off");
    el.title = detail || "";
    el.textContent = label + " · " + (ok ? "live" : "unset");
    return el;
  }

  function llmChip(health) {
    const kind = health.llm_kind || (health.llm_configured ? "cloud" : "missing");
    const el = document.createElement("span");
    const ok = kind === "ollama" || kind === "loopback" || kind === "cloud";
    el.className = "health-chip " + (ok ? "ok" : "off");
    el.title = health.llm_hint || "";
    let text = "LLM · missing";
    if (kind === "ollama") text = "LLM · Ollama";
    else if (kind === "loopback") text = "LLM · local";
    else if (kind === "cloud") text = "LLM · cloud fallback";
    el.textContent = text;
    return el;
  }

  async function boot() {
    const host = document.getElementById("healthChips");
    const orgHost = document.getElementById("welcomeOrg");
    try {
      const health = await fetch("/api/health").then(function (r) {
        return r.json();
      });
      const outlookOk = health.outlook_signin === "token_present";
      host.appendChild(chip("Vault", !health.demo, health.demo ? "Demo fixtures" : "Live vault"));
      host.appendChild(
        chip(
          "Outlook",
          outlookOk,
          health.outlook_detail || health.outlook_signin || ""
        )
      );
      host.appendChild(chip("ClickUp", !!health.clickup_token_present, "Read-only when a token is set"));
      host.appendChild(
        chip(
          "WhatsApp",
          !!health.whatsapp_configured,
          health.whatsapp_configured
            ? "Waiting for a verified webhook until texts arrive"
            : "Unset — list stays empty"
        )
      );
      host.appendChild(
        chip(
          "Voice",
          !!health.voice_configured,
          (health.voice && health.voice.detail) || "VoiceStudio loopback 127.0.0.1:3900"
        )
      );
      host.appendChild(llmChip(health));
      host.appendChild(chip("AI staff", true, "Fictional roles — not people"));
    } catch (err) {
      host.textContent = "Health unavailable.";
    }

    try {
      const staff = await fetch("/api/staff").then(function (r) {
        return r.json();
      });
      if (window.GilvorOrg) {
        window.GilvorOrg.renderTree(orgHost, staff.staff || staff || [], { interactive: false });
      }
    } catch (err) {
      orgHost.textContent = "Staff roster unavailable.";
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
