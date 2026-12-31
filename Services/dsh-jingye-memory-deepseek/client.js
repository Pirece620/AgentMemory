window.__ModuleLoader__.load({
  id: "dsh-jingye-memory-deepseek",
  factory(require) {
    const React = require("react");
    const h = React.createElement;
    const { useState, useEffect, useCallback } = React;

    // ------------------------------------------------------------------ 样式
    if (typeof document !== "undefined" && !document.getElementById("jym-style")) {
      const st = document.createElement("style");
      st.id = "jym-style";
      st.textContent = [
        ".jym-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin-top:18px}",
        "@media (max-width:760px){.jym-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}",
        "@media (max-width:480px){.jym-grid{grid-template-columns:minmax(0,1fr)}}",
        ".jym-card{display:flex;align-items:center;gap:14px;width:100%;min-height:92px;box-sizing:border-box;padding:12px 14px;text-align:left;font-family:inherit;cursor:pointer;border:1px solid var(--dsw-alias-border-l4,rgba(0,0,0,.16));border-radius:12px;background:var(--dsw-alias-bg-base,#fff);box-shadow:0 2px 8px rgba(0,0,0,.05);transition:transform .2s ease,box-shadow .2s ease}",
        ".jym-card:hover{transform:translateY(-4px);box-shadow:0 10px 24px rgba(0,0,0,.09)}",
        ".jym-card:hover .jym-title{color:var(--dsw-alias-state-business-primary,#4084ff)}",
        ".jym-card:focus-visible{outline:2px solid var(--dsw-alias-state-business-primary,#4084ff);outline-offset:2px}",
        ".jym-tile{display:inline-flex;align-items:center;justify-content:center;width:44px;height:44px;flex:0 0 auto;border-radius:12px;background:rgba(64,132,255,.08);font-size:22px;line-height:1}",
        ".jym-back{align-self:flex-start;display:inline-flex;align-items:center;gap:6px;padding:4px 8px;margin-left:-8px;border:none;border-radius:8px;background:transparent;cursor:pointer;font-family:inherit;font-size:12px;color:var(--dsw-alias-label-secondary,#6b7280)}",
        ".jym-back:hover{background:rgba(0,0,0,.05)}",
        ".jym-btn{display:inline-flex;align-items:center;gap:6px;padding:6px 12px;border:1px solid var(--dsw-alias-border-l4,rgba(0,0,0,.16));border-radius:8px;background:var(--dsw-alias-bg-base,#fff);color:var(--dsw-alias-label-primary,#111827);font-family:inherit;font-size:12px;cursor:pointer}",
        ".jym-btn:hover{border-color:var(--dsw-alias-state-business-primary,#4084ff);color:var(--dsw-alias-state-business-primary,#4084ff)}",
        ".jym-btn:disabled{opacity:.55;cursor:not-allowed}",
        ".jym-item{display:block;width:100%;text-align:left;font-family:inherit;padding:10px 12px;border:1px solid var(--dsw-alias-border-l4,rgba(0,0,0,.12));border-radius:10px;background:var(--dsw-alias-bg-base,#fff);cursor:pointer}",
        ".jym-item:hover{border-color:var(--dsw-alias-state-business-primary,#4084ff)}",
      ].join("\n");
      document.head.appendChild(st);
    }

    const C = {
      primary: "var(--dsw-alias-label-primary,#111827)",
      secondary: "var(--dsw-alias-label-secondary,#6b7280)",
      accent: "var(--dsw-alias-state-business-primary,#4084ff)",
      border: "var(--dsw-alias-border-l4,rgba(0,0,0,.16))",
      bg: "var(--dsw-alias-bg-base,#fff)",
    };
    const preStyle = {
      margin: 0, padding: 12, borderRadius: 10, border: "1px solid " + C.border,
      background: "rgba(0,0,0,.03)", color: C.primary, fontSize: 13, lineHeight: 1.75,
      whiteSpace: "pre-wrap", wordBreak: "break-word", maxHeight: 560, overflow: "auto",
      fontFamily: "inherit",
    };
    const pill = {
      display: "inline-block", padding: "1px 8px", borderRadius: 999, fontSize: 11,
      background: "rgba(64,132,255,.09)", color: C.accent, lineHeight: 1.7,
    };

    function fmtTime(v) {
      try {
        const d = new Date(v);
        if (isNaN(d.getTime())) return String(v || "");
        return d.toLocaleString("zh-CN", { hour12: false });
      } catch { return String(v || ""); }
    }
    function errText(msg) {
      return h("div", { style: { color: "#b91c1c", fontSize: 13, marginTop: 12 } }, "读取失败：" + msg);
    }
    function api(path) {
      return fetch("/jingye-memory/api/" + path, { credentials: "same-origin", headers: { Accept: "application/json" } })
        .then(async res => {
          const body = await res.json().catch(() => null);
          if (!res.ok || !body || body.error) throw new Error((body && body.error) || ("HTTP " + res.status));
          return body;
        });
    }

    // ------------------------------------------------------- 心跳（前台可见会话）
    function Current({ sessionId }) {
      React.useEffect(() => {
        if (typeof sessionId !== "string" || !sessionId) return;
        let busy = false, stopped = false, last = 0;
        async function beat() {
          if (busy || stopped || document.visibilityState !== "visible" || !document.hasFocus() || Date.now() - last < 4000) return;
          busy = true; last = Date.now();
          try {
            await fetch("/jingye-memory/visible", { method: "POST", headers: { "Content-Type": "application/json", "X-Jingye-View": "1" },
              body: JSON.stringify({ sessionId }), signal: AbortSignal.timeout(30000) });
          } catch {} finally { busy = false; }
        }
        beat();
        const timer = setInterval(beat, 30000);
        window.addEventListener("focus", beat); document.addEventListener("visibilitychange", beat);
        return () => { stopped = true; clearInterval(timer); window.removeEventListener("focus", beat); document.removeEventListener("visibilitychange", beat); };
      }, [sessionId]);
      return null;
    }

    // --------------------------------------------------------------- 详情子页
    function useFile() {
      const [name, setName] = useState("");
      const [text, setText] = useState("");
      const [loading, setLoading] = useState(false);
      const [error, setError] = useState("");
      const open = useCallback((n) => {
        setName(n); setText(""); setError(""); setLoading(true);
        api("file?name=" + encodeURIComponent(n))
          .then(d => { setText(d.text || ""); setLoading(false); })
          .catch(e => { setError(String(e && e.message || e)); setLoading(false); });
      }, []);
      return { name, text, loading, error, open };
    }

    function Memories({ data }) {
      const [openId, setOpenId] = useState(null);
      const [detail, setDetail] = useState(null);
      const [err, setErr] = useState("");
      const toggle = (id) => {
        if (openId === id) { setOpenId(null); setDetail(null); return; }
        setOpenId(id); setDetail(null); setErr("");
        api("record?id=" + encodeURIComponent(id)).then(setDetail).catch(e => setErr(String(e && e.message || e)));
      };
      return h("div", { style: { display: "flex", flexDirection: "column", gap: 8, marginTop: 12 } },
        h("div", { style: { fontSize: 12, color: C.secondary } }, "最近 " + data.recent.length + " 条有效记忆（新的在前）。点开看全文与来源。"),
        (data.recent || []).map(r => {
          const open = openId === r.id;
          return h("div", { key: r.id, style: { border: "1px solid " + C.border, borderRadius: 10, background: C.bg, overflow: "hidden" } },
            h("button", { type: "button", className: "jym-item", style: { border: "none", borderRadius: 0 }, onClick: () => toggle(r.id) },
              h("div", { style: { display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", fontSize: 12, color: C.secondary } },
                h("span", { style: pill }, r.project),
                h("span", null, r.kind),
                h("span", null, r.agent),
                h("span", null, fmtTime(r.created)),
                r.layer ? h("span", null, r.layer + (r.scope ? " · " + r.scope : "")) : null,
                r.status && r.status !== "active" ? h("span", { style: { color: "#b45309" } }, r.status) : null,
                r.protected ? h("span", { style: { color: "#047857" } }, "保护") : null,
              ),
              h("div", { style: { fontSize: 13, color: C.primary, marginTop: 6, lineHeight: 1.6, whiteSpace: "pre-wrap" } },
                open && detail ? detail.body : (r.excerpt || "") + (r.body_length > (r.excerpt || "").length ? " …" : "")),
            ),
            open && detail ? h("div", { style: { padding: "0 12px 12px", fontSize: 12, color: C.secondary, lineHeight: 1.8 } },
              h("div", null, "ID：" + detail.id),
              detail.source ? h("div", null, "来源：" + detail.source) : null,
              detail.policy ? h("div", null, "主题：" + (detail.policy.topic || "—") + " · 层：" + detail.policy.layer + " · 范围：" + detail.policy.scope) : null,
              detail.lifecycle ? h("div", null, "状态：" + detail.lifecycle.status + " · 最近确认：" + fmtTime(detail.lifecycle.verified_at) + (detail.lifecycle.fresh_until ? " · 保鲜至：" + fmtTime(detail.lifecycle.fresh_until) : " · 永久") + (detail.lifecycle.sealed_reason ? " · 原因：" + detail.lifecycle.sealed_reason : "")) : null,
              detail.meta && detail.meta.conditions ? h("div", null, "生效条件：" + detail.meta.conditions) : null,
              detail.meta && detail.meta.not_for ? h("div", null, "不适用：" + detail.meta.not_for) : null,
              detail.meta && detail.meta.verify ? h("div", null, "验证方式：" + detail.meta.verify) : null,
              detail.meta && detail.meta.aliases && detail.meta.aliases !== "[]" ? h("div", null, "别名：" + detail.meta.aliases) : null,
            ) : null,
            open && !detail && !err ? h("div", { style: { padding: "0 12px 12px", fontSize: 12, color: C.secondary } }, "读取中…") : null,
            open && err ? h("div", { style: { padding: "0 12px 12px", fontSize: 12, color: "#b91c1c" } }, err) : null,
          );
        }),
      );
    }

    function Persona({ data }) {
      const p = data.persona || {};
      if (p.error) return errText(p.error);
      return h("div", { style: { display: "flex", flexDirection: "column", gap: 12, marginTop: 12 } },
        h("div", { style: { display: "flex", gap: 8, flexWrap: "wrap", fontSize: 12, color: C.secondary } },
          h("span", { style: pill }, "主控：" + (p.name || "—")),
          p.source ? h("span", { style: pill }, "来源：" + p.source) : null,
          Array.isArray(p.former_names) && p.former_names.length ? h("span", { style: pill }, "旧名：" + p.former_names.join(" / ")) : null,
        ),
        h("div", { style: { fontSize: 12, color: C.secondary } }, "人格提示词（每轮注入 systemPrompt；来自 .\\Optional\\activity.db）"),
        h("pre", { style: preStyle }, p.role || ""),
        p.goal ? h("div", null,
          h("div", { style: { fontSize: 12, color: C.secondary, marginBottom: 6 } }, "工作目标（goal）"),
          h("pre", { style: preStyle }, p.goal)) : null,
      );
    }

    function Profile({ data }) {
      const list = data.profile || [];
      return h("div", { style: { display: "flex", flexDirection: "column", gap: 10, marginTop: 12 } },
        data.profile_error ? errText(data.profile_error) : null,
        h("div", { style: { fontSize: 12, color: C.secondary } }, "来自 .\\Optional\\用户档案.md（memory_profile 表）"),
        list.length === 0 ? h("div", { style: { fontSize: 13, color: C.secondary } }, "还没有档案条目。") : null,
        list.map(it => h("div", { key: it.key, style: { border: "1px solid " + C.border, borderRadius: 10, background: C.bg, padding: "10px 12px" } },
          h("div", { style: { display: "flex", gap: 8, alignItems: "baseline" } },
            h("span", { style: { fontSize: 13, fontWeight: 600, color: C.primary } }, it.key),
            h("span", { style: { fontSize: 11, color: C.secondary } }, it.updated ? fmtTime(it.updated) : ""),
          ),
          h("div", { style: { fontSize: 13, color: C.primary, marginTop: 4, lineHeight: 1.7 } }, it.value),
          it.evidence ? h("div", { style: { fontSize: 12, color: C.secondary, marginTop: 4 } }, "依据：" + it.evidence) : null,
        )),
      );
    }

    function Projects({ data }) {
      const list = data.projects || [];
      return h("div", { style: { display: "flex", flexDirection: "column", gap: 10, marginTop: 12 } },
        data.projects_error ? errText(data.projects_error) : null,
        h("div", { style: { fontSize: 12, color: C.secondary } }, "来自 .\\Optional\\项目档案.md；共 " + list.length + " 个项目。"),
        list.map(p => h("div", { key: p.project, style: { border: "1px solid " + C.border, borderRadius: 10, background: C.bg, padding: "10px 12px" } },
          h("div", { style: { display: "flex", gap: 8, alignItems: "baseline", flexWrap: "wrap" } },
            h("span", { style: { fontSize: 13, fontWeight: 600, color: C.primary } }, p.project),
            h("span", { style: pill }, (p.record_count || 0) + " 条有效"),
            p.last_activity ? h("span", { style: { fontSize: 11, color: C.secondary } }, "最近：" + fmtTime(p.last_activity)) : null,
          ),
          p.summary ? h("div", { style: { fontSize: 13, color: C.primary, marginTop: 4, lineHeight: 1.7 } }, p.summary) : null,
          p.details ? h("div", { style: { fontSize: 12, color: C.secondary, marginTop: 4, lineHeight: 1.7, whiteSpace: "pre-wrap" } }, p.details) : null,
        )),
      );
    }

    function Reports({ data }) {
      const f = useFile();
      const files = [
        ...(data.daily || []).map(x => ({ path: "每日整理/" + x.name, name: x.name, size: x.size })),
        ...(data.weekly || []).map(x => ({ path: "每周复盘/" + x.name, name: x.name, size: x.size })),
      ];
      return h("div", { style: { display: "flex", flexDirection: "column", gap: 10, marginTop: 12 } },
        h("div", { style: { fontSize: 12, color: C.secondary } }, "每晚 18:00 的每日整理与每周复盘（.\\Optional）。点开读原文。"),
        files.length === 0 ? h("div", { style: { fontSize: 13, color: C.secondary } }, "还没有整理文件。") : null,
        files.map(x => h("button", { key: x.path, type: "button", className: "jym-item", onClick: () => f.open(x.path) },
          h("div", { style: { fontSize: 13, color: C.primary, fontWeight: 600 } }, x.path),
          h("div", { style: { fontSize: 11, color: C.secondary, marginTop: 2 } }, (x.size || 0) + " 字节"),
        )),
        f.name ? h("div", { style: { marginTop: 6 } },
          h("div", { style: { fontSize: 12, color: C.secondary, marginBottom: 6 } }, f.name),
          f.loading ? h("div", { style: { fontSize: 12, color: C.secondary } }, "读取中…") : null,
          f.error ? errText(f.error) : null,
          f.text ? h("pre", { style: preStyle }, f.text) : null,
        ) : null,
      );
    }

    function IndexFiles({ data }) {
      const f = useFile();
      const files = data.files || [];
      return h("div", { style: { display: "flex", flexDirection: "column", gap: 10, marginTop: 12 } },
        h("div", { style: { fontSize: 12, color: C.secondary } }, "分层索引：Optional\\记忆索引.md（总入口）→ 记忆索引\\<项目>.md → am://record/<id>。点开读原文。"),
        files.length === 0 ? h("div", { style: { fontSize: 13, color: C.secondary } }, "还没有生成索引文件。") : null,
        h("div", { style: { display: "flex", gap: 8, flexWrap: "wrap" } },
          files.map(x => h("button", { key: x.name, type: "button", className: "jym-btn", onClick: () => f.open(x.name) }, x.name)),
        ),
        f.name ? h("div", { style: { marginTop: 6 } },
          h("div", { style: { fontSize: 12, color: C.secondary, marginBottom: 6 } }, f.name),
          f.loading ? h("div", { style: { fontSize: 12, color: C.secondary } }, "读取中…") : null,
          f.error ? errText(f.error) : null,
          f.text ? h("pre", { style: preStyle }, f.text) : null,
        ) : null,
      );
    }

    function Dispatch({ data }) {
      const d = data.dispatch || {};
      const st = data.status || {};
      return h("div", { style: { display: "flex", flexDirection: "column", gap: 12, marginTop: 12 } },
        h("div", { style: { display: "flex", gap: 8, flexWrap: "wrap", fontSize: 12 } },
          h("span", { style: pill }, "自动记忆：" + (st.enabled ? "开启" : "关闭")),
          st.project ? h("span", { style: pill }, "默认项目：" + st.project) : null,
          h("span", { style: pill }, "在线：" + ((d.online || []).map(x => x.client).join("、") || "无")),
        ),
        h("div", { style: { fontSize: 12, color: C.secondary } }, "全局开关与项目队列来自 memory.db 的 am_* 表；在线状态由前台心跳 / report_poll 登记。"),
        h("div", { style: { fontSize: 13, fontWeight: 600, color: C.primary } }, "复盘任务队列"),
        (d.jobs || []).length === 0 ? h("div", { style: { fontSize: 12, color: C.secondary } }, "暂无任务。") : null,
        (d.jobs || []).map(j => h("div", { key: j.day, style: { border: "1px solid " + C.border, borderRadius: 10, background: C.bg, padding: "10px 12px", fontSize: 12, color: C.primary, lineHeight: 1.8 } },
          h("div", { style: { fontWeight: 600 } }, j.day + " · " + j.state + (j.owner ? " · " + j.owner : "")),
          j.updated ? h("div", { style: { color: C.secondary } }, "更新：" + fmtTime(new Date(j.updated * 1000).toISOString())) : null,
          j.detail ? h("div", { style: { color: C.secondary } }, j.detail) : null,
          j.answer ? h("div", null, "回执：" + j.answer) : null,
        )),
        Object.keys(d.meta || {}).length ? h("div", null,
          h("div", { style: { fontSize: 13, fontWeight: 600, color: C.primary, marginBottom: 6 } }, "调度元数据"),
          h("pre", { style: preStyle }, JSON.stringify(d.meta, null, 2)),
        ) : null,
      );
    }

    function Tasks({ data }) {
      const g = data.governance || {};
      const list = g.tasks || [];
      return h("div", { style: { display: "flex", flexDirection: "column", gap: 10, marginTop: 12 } },
        h("div", { style: { fontSize: 12, color: C.secondary } }, "任务台账（am_tasks）：open / active / blocked / done / dropped；由 jingye_memory 的 tasks 事件维护，start 自动带入未完成任务。"),
        list.length === 0 ? h("div", { style: { fontSize: 13, color: C.secondary } }, "还没有任务。") : null,
        list.map(t => h("div", { key: t.id, style: { border: "1px solid " + C.border, borderRadius: 10, background: C.bg, padding: "10px 12px" } },
          h("div", { style: { display: "flex", gap: 8, alignItems: "baseline", flexWrap: "wrap" } },
            h("span", { style: pill }, t.status),
            h("span", { style: { fontSize: 13, fontWeight: 600, color: C.primary } }, t.name),
            h("span", { style: { fontSize: 11, color: C.secondary } }, "更新：" + fmtTime(t.updated)),
          ),
          t.goal ? h("div", { style: { fontSize: 13, color: C.primary, marginTop: 4, lineHeight: 1.7 } }, "目标：" + t.goal) : null,
          Array.isArray(t.plan) && t.plan.length ? h("div", { style: { fontSize: 12, color: C.secondary, marginTop: 4, lineHeight: 1.7, whiteSpace: "pre-wrap" } }, "计划：\n" + t.plan.map((x, i) => (i + 1) + ". " + x).join("\n")) : null,
          t.acceptance ? h("div", { style: { fontSize: 12, color: C.secondary, marginTop: 4 } }, "验收：" + t.acceptance) : null,
          t.result ? h("div", { style: { fontSize: 12, color: C.secondary, marginTop: 4 } }, "结果：" + t.result) : null,
        )),
      );
    }

    function Team({ data }) {
      const t = data.team || {};
      if (t.error) return h("div", { style: { fontSize: 12, color: C.secondary, marginTop: 12 } }, "分工数据读取失败：" + t.error);
      const libs = t.libraries || [];
      const deleg = t.delegations || [];
      const cards = t.cards || [];
      const box = { border: "1px solid " + C.border, borderRadius: 10, background: C.bg, padding: "10px 12px" };
      return h("div", { style: { display: "flex", flexDirection: "column", gap: 10, marginTop: 12 } },
        h("div", { style: { fontSize: 12, color: C.secondary } }, "主控可看所有库、分任务、收卡片（预算硬截断）并裁决；子人格一人一库（Shared\\personas\\<名字>.db），只读写自己的库。"),
        h("div", { style: { display: "flex", gap: 8, flexWrap: "wrap", fontSize: 12 } },
          h("span", { style: pill }, "库：" + libs.length),
          h("span", { style: pill }, "待领任务：" + (t.open_delegations || 0)),
          h("span", { style: pill }, "待收卡片：" + (t.pending_cards || 0)),
        ),
        h("div", { style: { fontSize: 13, fontWeight: 600, color: C.primary } }, "人格记忆库"),
        libs.map(l => h("div", { key: l.owner, style: box },
          h("div", { style: { display: "flex", gap: 8, alignItems: "baseline", flexWrap: "wrap" } },
            h("span", { style: pill }, l.is_main ? "主控库" : "独立库"),
            h("span", { style: { fontSize: 13, fontWeight: 600, color: C.primary } }, l.owner),
            h("span", { style: { fontSize: 11, color: C.secondary } }, l.records + " 条记录"),
          ),
          h("div", { style: { fontSize: 11, color: C.secondary, marginTop: 4, wordBreak: "break-all" } }, l.path),
        )),
        h("div", { style: { fontSize: 13, fontWeight: 600, color: C.primary } }, "任务分派（最近 " + deleg.length + " 条）"),
        deleg.length === 0 ? h("div", { style: { fontSize: 12, color: C.secondary } }, "还没有分派任务。") : null,
        deleg.slice(0, 10).map(d => h("div", { key: d.id, style: box },
          h("div", { style: { display: "flex", gap: 8, alignItems: "baseline", flexWrap: "wrap" } },
            h("span", { style: pill }, "#" + d.id + " · " + d.status),
            h("span", { style: { fontSize: 13, fontWeight: 600, color: C.primary } }, d.title),
            h("span", { style: { fontSize: 11, color: C.secondary } }, "负责：" + d.owner + " · 项目：" + (d.project || "—")),
          ),
          d.brief ? h("div", { style: { fontSize: 12, color: C.primary, marginTop: 4, lineHeight: 1.7 } }, d.brief) : null,
          d.acceptance ? h("div", { style: { fontSize: 12, color: C.secondary, marginTop: 4 } }, "验收：" + d.acceptance) : null,
        )),
        h("div", { style: { fontSize: 13, fontWeight: 600, color: C.primary } }, "回流卡片（最近 " + cards.length + " 张）"),
        cards.length === 0 ? h("div", { style: { fontSize: 12, color: C.secondary } }, "还没有回流卡片。") : null,
        cards.slice(0, 10).map(c => h("div", { key: c.id, style: box },
          h("div", { style: { display: "flex", gap: 8, alignItems: "baseline", flexWrap: "wrap" } },
            h("span", { style: pill }, c.status),
            h("span", { style: { fontSize: 13, fontWeight: 600, color: C.primary } }, c.title),
            h("span", { style: { fontSize: 11, color: C.secondary } }, "来自：" + c.from_persona + (c.verdict_by ? " · 裁决：" + c.verdict_by : "")),
          ),
          h("div", { style: { fontSize: 12, color: C.primary, marginTop: 4, lineHeight: 1.7 } }, c.conclusion),
          c.unresolved ? h("div", { style: { fontSize: 12, color: C.secondary, marginTop: 4 } }, "未决：" + c.unresolved) : null,
        )),
      );
    }

    function Growth({ data }) {
      const g = data.governance || {};
      const diaries = g.diaries || [];
      const traits = g.traits || [];
      const prefs = g.preferences || [];
      const pol = g.dispatch_policy || {};
      let fallback = [];
      try { fallback = JSON.parse(pol.fallback_agents || "[]"); } catch { fallback = []; }
      const box = { border: "1px solid " + C.border, borderRadius: 10, background: C.bg, padding: "10px 12px" };
      return h("div", { style: { display: "flex", flexDirection: "column", gap: 10, marginTop: 12 } },
        h("div", { style: { fontSize: 12, color: C.secondary } }, "人格日记由每日整理自动生成（Optional\\人格日记\\YYYY-MM-DD.md）；观察攒够 ≥3 条独立证据（跨 2 个场合或跨 3 天）才成为候选，用户确认后才 durable；偏好候选确认后才写入用户档案。"),
        h("div", { style: { display: "flex", gap: 8, flexWrap: "wrap", fontSize: 12 } },
          h("span", { style: pill }, "默认 Agent：" + (pol.preferred_agent || "未指定")),
          h("span", { style: pill }, "备用：" + (fallback.length ? fallback.join("、") : "无")),
          h("span", { style: pill }, "日报/周报/人格日记共用单 winner 领取"),
        ),
        h("div", { style: { fontSize: 13, fontWeight: 600, color: C.primary } }, "人格日记（最近 " + diaries.length + " 篇）"),
        diaries.length === 0 ? h("div", { style: { fontSize: 12, color: C.secondary } }, "还没有人格日记。") : null,
        diaries.slice(0, 5).map(d => h("div", { key: d.day + (d.persona || ""), style: box },
          h("div", { style: { display: "flex", gap: 8, alignItems: "baseline", flexWrap: "wrap" } },
            h("span", { style: { fontSize: 13, fontWeight: 600, color: C.primary } }, d.day),
            h("span", { style: pill }, d.kind === "agent" ? "Agent 写" : "本地生成"),
            h("span", { style: { fontSize: 11, color: C.secondary } }, d.persona || ""),
          ),
          h("div", { style: { fontSize: 13, color: C.primary, marginTop: 4, lineHeight: 1.7, whiteSpace: "pre-wrap" } }, (d.lines || "").split("\n").map(l => "· " + l).join("\n")),
        )),
        h("div", { style: { fontSize: 13, fontWeight: 600, color: C.primary } }, "人格观察与成长（" + traits.length + "）"),
        traits.length === 0 ? h("div", { style: { fontSize: 12, color: C.secondary } }, "还没有人格观察。") : null,
        traits.map(t => h("div", { key: t.id, style: box },
          h("div", { style: { display: "flex", gap: 8, alignItems: "baseline", flexWrap: "wrap" } },
            h("span", { style: pill }, t.status === "durable" ? "已确认" : t.status === "ready" ? "候选（待确认）" : t.status === "retired" ? "已退休" : "观察中"),
            h("span", { style: { fontSize: 13, fontWeight: 600, color: C.primary } }, t.text),
            h("span", { style: { fontSize: 11, color: C.secondary } }, "证据 " + (t.hits || 0) + " 条" + ((t.scenes || []).length ? " · 场合：" + t.scenes.join("、") : "")),
          ),
          t.status === "ready" ? h("div", { style: { fontSize: 11, color: C.secondary, marginTop: 4 } }, "达到门槛，等用户用 jingye_memory event=growth op=confirm 确认（确认后才注入）") : null,
        )),
        h("div", { style: { fontSize: 13, fontWeight: 600, color: C.primary } }, "偏好候选（" + prefs.filter(p => p.status === "candidate").length + " 条待确认）"),
        prefs.length === 0 ? h("div", { style: { fontSize: 12, color: C.secondary } }, "暂无偏好候选。") : null,
        prefs.slice(0, 12).map(p => h("div", { key: p.id, style: box },
          h("div", { style: { display: "flex", gap: 8, alignItems: "baseline", flexWrap: "wrap" } },
            h("span", { style: pill }, p.status === "confirmed" ? "已写入档案" : p.status === "rejected" ? "已忽略" : "候选"),
            h("span", { style: { fontSize: 13, color: C.primary } }, p.text),
          ),
          p.key ? h("div", { style: { fontSize: 11, color: C.secondary, marginTop: 2 } }, "档案键：" + p.key) : null,
        )),
      );
    }

    function Errors({ data }) {
      const g = data.governance || {};
      const list = g.errors || [];
      return h("div", { style: { display: "flex", flexDirection: "column", gap: 10, marginTop: 12 } },
        h("div", { style: { fontSize: 12, color: C.secondary } }, "错误记忆（am_errors）：报错签名 → 原因 → 修复 → 验证；用 jingye_memory 的 errors 事件查询或录入，命中会累计次数。"),
        list.length === 0 ? h("div", { style: { fontSize: 13, color: C.secondary } }, "还没有错误记忆。") : null,
        list.map(e => h("div", { key: e.id, style: { border: "1px solid " + C.border, borderRadius: 10, background: C.bg, padding: "10px 12px" } },
          h("div", { style: { display: "flex", gap: 8, alignItems: "baseline", flexWrap: "wrap" } },
            h("span", { style: pill }, e.project),
            h("span", { style: { fontSize: 13, fontWeight: 600, color: C.primary } }, e.signature),
            h("span", { style: { fontSize: 11, color: C.secondary } }, "命中 " + (e.hits || 0) + " 次"),
          ),
          e.symptom ? h("div", { style: { fontSize: 12, color: C.secondary, marginTop: 4 } }, "现象：" + e.symptom) : null,
          e.cause ? h("div", { style: { fontSize: 12, color: C.secondary, marginTop: 4 } }, "原因：" + e.cause) : null,
          h("div", { style: { fontSize: 13, color: C.primary, marginTop: 4, lineHeight: 1.7, whiteSpace: "pre-wrap" } }, "修复：" + e.fix),
          e.verify ? h("div", { style: { fontSize: 12, color: C.secondary, marginTop: 4 } }, "验证：" + e.verify) : null,
        )),
      );
    }

    function Injections({ data }) {
      const g = data.governance || {};
      const list = g.injections || [];
      const stale = g.stale || [];
      return h("div", { style: { display: "flex", flexDirection: "column", gap: 10, marginTop: 12 } },
        h("div", { style: { display: "flex", gap: 8, flexWrap: "wrap", fontSize: 12 } },
          h("span", { style: pill }, "在用：" + ((g.statuses || {}).active || 0)),
          h("span", { style: pill }, "已归档/取代：" + (((g.statuses || {}).archived || 0) + ((g.statuses || {}).superseded || 0))),
          h("span", { style: pill }, "过期未复核：" + (g.stale_count || 0)),
        ),
        stale.length ? h("div", null,
          h("div", { style: { fontSize: 13, fontWeight: 600, color: C.primary, marginBottom: 6 } }, "保鲜期已过（只标记，不自动消失；verify 确认仍有效）"),
          stale.map(s => h("div", { key: s.id, style: { border: "1px solid " + C.border, borderRadius: 10, background: C.bg, padding: "8px 12px", marginBottom: 6 } },
            h("div", { style: { fontSize: 12, color: C.secondary } }, s.project + " · " + s.kind + (s.layer ? " / " + s.layer : "") + " · 保鲜至 " + fmtTime(s.fresh_until)),
            h("div", { style: { fontSize: 13, color: C.primary, marginTop: 4, lineHeight: 1.6 } }, s.body || ""),
          )),
        ) : null,
        h("div", { style: { fontSize: 13, fontWeight: 600, color: C.primary } }, "注入日志（最近 30 条，只记 ID/条数/字符数，不存正文）"),
        list.length === 0 ? h("div", { style: { fontSize: 12, color: C.secondary } }, "还没有注入记录。") : null,
        list.map(x => h("div", { key: x.id, style: { border: "1px solid " + C.border, borderRadius: 10, background: C.bg, padding: "8px 12px", fontSize: 12, color: C.secondary, lineHeight: 1.8 } },
          h("span", { style: { color: C.primary, fontWeight: 600 } }, x.project || "（未分项目）") + " · " + (x.trigger || "—") + " · " + (x.items || 0) + " 条 · " + (x.chars || 0) + " 字 · " + fmtTime(x.ts),
          x.session ? h("div", null, "会话：" + String(x.session).slice(0, 24) + "…") : null,
        )),
      );
    }

    function Knowledge({ data }) {
      const k = ((data.governance || {}).knowledge) || {};
      const files = k.files || [];
      const f = useFile();
      const [q, setQ] = useState("");
      const [res, setRes] = useState(null);
      const [searching, setSearching] = useState(false);
      const [serr, setSerr] = useState("");
      const box = { border: "1px solid " + C.border, borderRadius: 10, background: C.bg, padding: "10px 12px" };
      const search = () => {
        const query = q.trim();
        if (!query) return;
        setSearching(true); setSerr(""); setRes(null);
        fetch("/jingye-memory/api/knowledge?q=" + encodeURIComponent(query) + "&limit=8", { credentials: "same-origin", headers: { Accept: "application/json" } })
          .then(async r => { const b = await r.json().catch(() => null); if (!r.ok || !b || b.error) throw new Error((b && b.error) || ("HTTP " + r.status)); return b; })
          .then(b => { setRes(b); setSearching(false); })
          .catch(e => { setSerr(String(e && e.message || e)); setSearching(false); });
      };
      return h("div", { style: { display: "flex", flexDirection: "column", gap: 10, marginTop: 12 } },
        h("div", { style: { display: "flex", gap: 8, flexWrap: "wrap", fontSize: 12 } },
          h("span", { style: pill }, "目录：" + (k.dir || ".\\知识库")),
          h("span", { style: pill }, "向量模型：" + (k.model || "未建")),
          h("span", { style: pill }, "向量块：" + (k.chunks || 0)),
          k.built ? h("span", { style: { fontSize: 11, color: C.secondary } }, "更新：" + fmtTime(k.built)) : null,
        ),
        h("div", { style: { fontSize: 12, color: C.secondary } }, "知识库是记忆治理流程的副产品：只收 active 的 fact（已验证知识）与 practice（可复用经验，带六要素），按项目写成 知识库\\<项目>-知识.md；不含日报周报、任务、错误、注入、绑定、档案与人格成长。索引在 .index\\kb.db（BGE 向量；缺模型时退回哈希向量）。"),
        h("div", { style: { display: "flex", gap: 8 } },
          h("input", { value: q, onChange: e => setQ(e.target.value), onKeyDown: e => { if (e.key === "Enter") search(); }, placeholder: "按语义搜知识库，例如：发布前要做什么", style: { flex: 1, padding: "6px 10px", borderRadius: 8, border: "1px solid " + C.border, background: C.bg, color: C.primary, fontFamily: "inherit", fontSize: 12 } }),
          h("button", { type: "button", className: "jym-btn", onClick: search, disabled: searching }, searching ? "检索中…" : "检索"),
        ),
        serr ? errText(serr) : null,
        res ? ((res.results || []).length
          ? h("div", { style: { display: "flex", flexDirection: "column", gap: 6 } }, (res.results || []).map((r, i) => h("div", { key: i, style: box },
            h("div", { style: { fontSize: 12, color: C.secondary } }, r.file + " · 相似度 " + r.score),
            h("div", { style: { fontSize: 13, color: C.primary, whiteSpace: "pre-wrap", lineHeight: 1.7, marginTop: 4 } }, r.text),
          )))
          : h("div", { style: { fontSize: 12, color: C.secondary } }, "没有命中。")) : null,
        h("div", { style: { fontSize: 13, fontWeight: 600, color: C.primary } }, "分类文件（" + files.length + "）"),
        files.length === 0 ? h("div", { style: { fontSize: 12, color: C.secondary } }, "还没有知识库文件；运行 jingye_memory event=knowledge data={op:\"build\"} 生成。") : null,
        files.map(x => h("button", { key: x.name, type: "button", className: "jym-item", onClick: () => f.open("知识库/" + x.name) },
          h("div", { style: { fontSize: 13, color: C.primary, fontWeight: 600 } }, x.name + " · " + x.title),
          h("div", { style: { fontSize: 11, color: C.secondary, marginTop: 2 } }, (x.chunks || 0) + " 块 · " + (x.size || 0) + " 字节"),
        )),
        f.name ? h("div", { style: { marginTop: 6 } },
          h("div", { style: { fontSize: 12, color: C.secondary, marginBottom: 6 } }, f.name),
          f.loading ? h("div", { style: { fontSize: 12, color: C.secondary } }, "读取中…") : null,
          f.error ? errText(f.error) : null,
          f.text ? h("pre", { style: preStyle }, f.text) : null,
        ) : null,
      );
    }

    // ------------------------------------------------------------- 面板首页
    const HUB = [
      { id: "memories", glyph: "🪶", title: "记忆库", Comp: Memories, desc: "事实、决定、经历与交接记录；最近写入与全文。" },
      { id: "persona", glyph: "🎭", title: "人格", Comp: Persona, desc: "当前主控、人格提示词与来源（来自 .）。" },
      { id: "profile", glyph: "🧭", title: "用户档案", Comp: Profile, desc: "偏好、决策习惯与协作规则，每条都带依据。" },
      { id: "growth", glyph: "🌱", title: "人格日记与成长", Comp: Growth, desc: "人格日记、证据制观察、偏好候选与统一执行策略。" },
      { id: "projects", glyph: "📚", title: "项目档案", Comp: Projects, desc: "各项目的有效记忆数、最近活动与摘要。" },
      { id: "reports", glyph: "📝", title: "日报与周报", Comp: Reports, desc: "每晚 18:00 的每日整理与每周复盘。" },
      { id: "index", glyph: "🗂", title: "索引与图谱", Comp: IndexFiles, desc: "记忆索引、用户/项目档案与关系图谱原文。" },
      { id: "knowledge", glyph: "📖", title: "知识库", Comp: Knowledge, desc: "日报周报与记忆的分类汇总 .md；单独文件夹 + 本地向量索引，可语义检索。" },
      { id: "tasks", glyph: "✅", title: "任务台账", Comp: Tasks, desc: "跨会话的任务目标、计划、验收与阻塞；start 自动带入未完成任务。" },
      { id: "team", glyph: "🐋", title: "分工与人格库", Comp: Team, desc: "主控看所有库、分任务、收卡片并裁决；子人格一人一库（Shared\\personas\\*.db），只读写自己的库。" },
      { id: "errors", glyph: "🩹", title: "错误记忆", Comp: Errors, desc: "踩过的报错、原因、修复办法与验证方式；命中累计次数。" },
      { id: "injections", glyph: "🫧", title: "保鲜与注入日志", Comp: Injections, desc: "记忆状态分布、过期未复核条目与自动注入记录。" },
      { id: "dispatch", glyph: "📡", title: "中转状态", Comp: Dispatch, desc: "全局自动记忆开关、在线客户端与复盘任务。" },
    ];

    function MemoryPage() {
      const [page, setPage] = useState(null);
      const [data, setData] = useState(null);
      const [loading, setLoading] = useState(false);
      const [error, setError] = useState("");
      const load = useCallback(() => {
        setLoading(true); setError("");
        api("overview").then(d => { setData(d); setLoading(false); }).catch(e => { setError(String(e && e.message || e)); setLoading(false); });
      }, []);
      useEffect(() => { load(); }, [load]);

      const wrap = { maxWidth: 1180, width: "100%", margin: "0 auto", padding: "8px 4px 48px", boxSizing: "border-box" };

      if (page) {
        const item = HUB.find(x => x.id === page);
        return h("div", { style: wrap },
          h("button", { type: "button", className: "jym-back", onClick: () => setPage(null) }, "← 小七记忆"),
          h("div", { style: { display: "flex", alignItems: "center", gap: 10, marginTop: 6 } },
            h("span", { className: "jym-tile", style: { width: 32, height: 32, fontSize: 16, borderRadius: 9 } }, item.glyph),
            h("span", { style: { fontSize: 16, fontWeight: 600, color: C.primary } }, item.title),
            h("span", { style: { flex: 1 } }),
            h("button", { type: "button", className: "jym-btn", onClick: load, disabled: loading }, loading ? "刷新中…" : "刷新"),
          ),
          !data ? (loading ? h("div", { style: { fontSize: 12, color: C.secondary, marginTop: 12 } }, "正在读取 . …") : (error ? errText(error) : null)) : h(item.Comp, { data }),
        );
      }

      return h("div", { style: wrap },
        h("div", { style: { display: "flex", alignItems: "baseline", gap: 10, flexWrap: "wrap" } },
          h("span", { style: { fontSize: 18, fontWeight: 600, letterSpacing: ".01em", color: C.primary } }, "小七记忆"),
          h("span", { style: { fontSize: 12, color: C.secondary } }, "AgentMemory · . · 本地共享记忆"),
          h("span", { style: { flex: 1 } }),
          h("button", { type: "button", className: "jym-btn", onClick: load, disabled: loading }, loading ? "读取中…" : "刷新"),
        ),
        h("div", { style: { fontSize: 13, color: C.secondary, marginTop: 6, lineHeight: 1.6 } },
          "已就绪：人格 " + ((data && data.persona && data.persona.name) || "—") + " · 存储 " + ((data && data.root) || ".") + " · " + ((data && data.stats && data.stats.active) || 0) + " 条有效记忆 / " + ((data && data.stats && data.stats.records) || 0) + " 条总记录 · 安装即用，不需要先配置。点开哪块就看哪块（只读）。"),
        error ? errText(error) : null,
        data ? h("div", { className: "jym-grid" },
          HUB.map(it => {
            const desc = it.id === "memories" && data.stats && !data.stats.error
              ? "当前 " + data.stats.active + " 条有效 / " + data.stats.records + " 条总记录；最近写入与全文。"
              : it.desc;
            return h("button", { key: it.id, type: "button", className: "jym-card", onClick: () => setPage(it.id) },
              h("span", { className: "jym-tile" }, it.glyph),
              h("span", { style: { display: "flex", flexDirection: "column", gap: 4, minWidth: 0 } },
                h("span", { className: "jym-title", style: { fontSize: 14, fontWeight: 600, color: C.primary } }, it.title),
                h("span", { style: { fontSize: 12, color: C.secondary, lineHeight: 1.5 } }, desc),
              ),
            );
          }),
        ) : (loading ? h("div", { style: { fontSize: 12, color: C.secondary, marginTop: 16 } }, "正在读取 . …") : null),
      );
    }

    // 侧栏图标：一本带书签的记忆册
    function MemoryIcon(props) {
      const size = (props && props.size) || 18;
      return h("svg", {
        width: size, height: size, viewBox: "0 0 24 24", fill: "none",
        stroke: "currentColor", strokeWidth: 1.6, strokeLinecap: "round", strokeLinejoin: "round",
        "aria-hidden": "true",
      },
        h("path", { d: "M6 4h9a3 3 0 0 1 3 3v13H9a3 3 0 0 1-3-3V4z" }),
        h("path", { d: "M6 17a3 3 0 0 1 3-3h9" }),
        h("path", { d: "M10 8h4" }),
      );
    }

    return {
      inject: ["slots"],
      apply(ctx) {
        const header = "conversation.session.header.utilities";
        ctx.effect(() => ctx.slots.inject(header, () => ctx.slots.register({ name: header, id: "jingye-memory-deepseek-visible", order: 100 }, Current)));
        try {
          ctx.slots.inject("main", () => ctx.slots.register({ name: "main", key: "jingye-memory", inject: () => ({}) }, MemoryPage));
          ctx.slots.inject("sidebar.panellist", () => ctx.slots.register({ name: "sidebar.panellist", id: "jingye-memory", order: 7, label: () => "小七记忆" }, MemoryIcon));
        } catch (err) {
          console.error("[jingye-memory-deepseek] 面板注册失败", err);
        }
      },
    };
  },
});

// Copyright © 风无忧 · AgentMemory
// 项目署名：风无忧。第三方代码及资源的权利归各自权利人所有。
