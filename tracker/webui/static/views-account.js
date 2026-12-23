/* The two pages about accounts rather than data: your own, and the admin page.
 *
 * Kept out of app.js because they share nothing with the dataset views but the
 * design system, and a reader of one should not have to scroll past the other. `api` is passed in rather than re-implemented, so a
 * signed-out session sends these pages to the gate exactly as it does the rest.
 *
 * What the server decides and these pages only reflect:
 *   - changing your own password asks for nothing but the new one, and signs out
 *     every other device (`Handler._own_password`);
 *   - the admin page is drawn for `account.admin` but every route re-checks it, so
 *     hiding the button is courtesy, not the control;
 *   - an admin cannot disable or delete their own account here, and nobody can
 *     grant admin from a browser — `tracker users admin`, on the host;
 *   - an API key is shown once, when it is made, and only its hash is kept
 *     (`tracker/apikeys.py`); disabling an account switches its keys off.
 */

import { ChecksPanel } from "/static/views-checks.js";
import { PageHead as Heading } from "/static/ui.js";

const html = htm.bind(React.createElement);
const { useState, useEffect, useCallback } = React;
const NS = window.MeridianDesignSystem_6e9015 || {};
const {
  Button, Card, Input, Switch, Alert, EmptyState,
  Table, TableHeader, TableBody, TableRow, TableHead,
} = NS;


function Notice({ tone, children }) {
  if (!children) return null;
  return html`<${Alert} variant=${tone}><div class="mrd-alert-desc">${children}</div><//>`;
}

const label = { fontSize: 12, fontWeight: 500, color: "var(--muted-foreground)" };
const pad = { display: "grid", gap: 12, padding: "16px 20px" };

/* Two fields that must match, and the button. Shared by your own password and an
   admin setting somebody else's, so the two cannot drift in what they accept. */
function PasswordForm({ onSubmit, cta, idBase = "pw" }) {
  const [first, setFirst] = useState("");
  const [second, setSecond] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const mismatch = second && first !== second;
  const submit = async (event) => {
    event.preventDefault();
    if (!first || first !== second) return;
    setBusy(true);
    setError(null);
    try {
      await onSubmit(first);
      setFirst("");
      setSecond("");
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  return html`
    <form onSubmit=${submit} style=${{ display: "grid", gap: 10, maxWidth: 360 }}>
      <label style=${label} htmlFor=${`${idBase}-1`}>new password</label>
      <${Input} id=${`${idBase}-1`} type="password" autoComplete="new-password" value=${first}
                onChange=${(e) => setFirst(e.target.value)} />
      <label style=${label} htmlFor=${`${idBase}-2`}>again</label>
      <${Input} id=${`${idBase}-2`} type="password" autoComplete="new-password" value=${second}
                onChange=${(e) => setSecond(e.target.value)} />
      ${mismatch && html`<span style=${{ fontSize: 12, color: "var(--danger)" }}>those do not match</span>`}
      <${Notice} tone="danger">${error}<//>
      <div><${Button} type="submit" size="sm" disabled=${busy || !first || first !== second}>
        ${busy ? "Saving…" : cta}<//></div>
    </form>`;
}

export function AccountView({ data, api }) {
  const [done, setDone] = useState(null);
  const account = data.account;
  if (!account) {
    return html`<div class="dc-view" style=${{ padding: "22px 26px 60px" }}>
      <${EmptyState} variant="dashed" title="This console has no accounts"
        description="There is nobody signed in, so there is no password to change." /></div>`;
  }
  return html`
    <div class="dc-view dc-rise" style=${{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)",
                                            gap: 16, padding: "22px 26px 60px" }}>
      <${Heading} figure="your account" title=${account.name || account.email}>
        Signed in as ${account.email}.
      <//>
      <div class="dc-flow">
      <${Card}>
        <div style=${pad}>
          <div style=${{ fontWeight: 600 }}>Change your password</div>
          <p style=${{ margin: 0, fontSize: 13, color: "var(--muted-foreground)", lineHeight: "20px" }}>
            Being signed in is enough — your current password is not asked for. Every other
            device signed in to this account is signed out; this one stays signed in.
          </p>
          <${Notice} tone="success">${done}<//>
          <${PasswordForm} cta="Change password" idBase="own-pw" onSubmit=${async (password) => {
            setDone(null);
            const reply = await api("/api/account/password", { method: "POST", body: { password } });
            setDone(reply.note || "Password changed.");
          }} />
        </div>
      <//>
      <${ApiKeys} api=${api} />
      </div>
    </div>`;
}

/* Keys for the read-only public API (`tracker/apikeys.py`, `webui/publicapi.py`).
 *
 * A new key is shown exactly once, in the reply that made it: the server keeps only
 * its hash, so there is nothing to fetch it back from. The list shows a key's name
 * and first characters, which is enough to tell keys apart and to match one in a
 * log, and never enough to use. */
function ApiKeys({ api }) {
  const [state, setState] = useState({ keys: null, allowed: true, max: 5, base: "", docs: "/help", error: null });
  const [name, setName] = useState("");
  const [fresh, setFresh] = useState(null);
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);

  const load = useCallback(async () => {
    try {
      const reply = await api("/api/account/keys");
      setState({ keys: reply.keys, allowed: reply.allowed !== false, max: reply.max_active,
                 base: reply.api, docs: reply.docs, error: null });
    } catch (e) {
      setState((s) => ({ ...s, error: e.message }));
    }
  }, [api]);
  useEffect(() => { load(); }, [load]);

  const create = async (event) => {
    event.preventDefault();
    setBusy(true);
    setFresh(null);
    setCopied(false);
    try {
      const reply = await api("/api/account/keys/create", { method: "POST", body: { name } });
      setFresh(reply);
      setName("");
      await load();
    } catch (e) {
      setState((s) => ({ ...s, error: e.message }));
    } finally {
      setBusy(false);
    }
  };

  const revoke = async (key) => {
    if (!window.confirm(`Revoke "${key.name}" (${key.prefix}…)? Anything using it stops working.`)) return;
    try {
      await api("/api/account/keys/revoke", { method: "POST", body: { id: key.id } });
      if (fresh && fresh.api_key.id === key.id) setFresh(null);
      await load();
    } catch (e) {
      setState((s) => ({ ...s, error: e.message }));
    }
  };

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(fresh.key);
      setCopied(true);
    } catch (_) {
      setCopied(false);
    }
  };

  const active = (state.keys || []).filter((k) => !k.revoked_at).length;
  const mono = { fontFamily: "var(--font-mono)", fontSize: 12.5 };
  return html`
    <${Card}>
      <div style=${pad}>
        <div style=${{ fontWeight: 600 }}>API keys</div>
        <p style=${{ margin: 0, fontSize: 13, color: "var(--muted-foreground)", lineHeight: "20px" }}>
          A key lets a program read the tracker through the API${state.base && html` at
          ${" "}<code style=${mono}>${state.base}</code>`}. It reads what you read, and nothing
          it does changes any data. Send it as <code style=${mono}>${"Authorization: Bearer <key>"}</code>.
          ${" "}<a href=${state.docs} class="dc-link">How to use the API</a>.
        </p>

        ${fresh && html`
          <${Alert} variant="success">
            <div class="mrd-alert-desc" style=${{ display: "grid", gap: 8 }}>
              <div><b>Copy your new key now.</b> It is not stored, so it cannot be shown again.</div>
              <code style=${{ ...mono, wordBreak: "break-all", padding: "8px 10px", borderRadius: 8,
                              background: "var(--muted)", userSelect: "all" }}>${fresh.key}</code>
              <div><${Button} size="sm" variant="outline" onClick=${copy}>${copied ? "Copied" : "Copy"}<//></div>
            </div>
          <//>`}
        <${Notice} tone="danger">${state.error}<//>
        ${!state.allowed && html`<${Notice} tone="warning">
          API access is off for your account, so your keys do not work and you cannot make new ones.
          An administrator can turn it on; your keys work again as they are.<//>`}

        ${state.allowed && html`<form onSubmit=${create} style=${{ display: "flex", gap: 8, alignItems: "end", flexWrap: "wrap" }}>
          <div style=${{ display: "grid", gap: 6, flex: "1 1 220px", maxWidth: 360 }}>
            <label style=${label} htmlFor="api-key-name">name, so you can tell it apart</label>
            <${Input} id="api-key-name" value=${name} maxLength=${60} placeholder="e.g. analysis notebook"
                      onChange=${(e) => setName(e.target.value)} />
          </div>
          <${Button} type="submit" size="sm" disabled=${busy || !name.trim() || active >= state.max}>
            ${busy ? "Creating…" : "Create key"}<//>
        </form>`}
        ${state.allowed && active >= state.max && html`<span style=${{ fontSize: 12, color: "var(--muted-foreground)" }}>
          You have ${state.max} active keys, the most an account can hold. Revoke one to make another.</span>`}

        ${state.keys && state.keys.length > 0 && html`
          <div style=${{ display: "grid", gap: 0, borderTop: "1px solid var(--border)" }}>
            ${state.keys.map((k) => html`
              <div key=${k.id} style=${{ display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap",
                                        padding: "10px 0", borderBottom: "1px solid var(--border)",
                                        opacity: k.revoked_at ? 0.55 : 1 }}>
                <div style=${{ flex: "1 1 200px", display: "grid", gap: 2 }}>
                  <span style=${{ fontWeight: 500 }}>${k.name}</span>
                  <span style=${{ ...mono, color: "var(--muted-foreground)" }}>${k.prefix}…</span>
                </div>
                <span style=${{ fontSize: 12, color: "var(--muted-foreground)", minWidth: 200 }}>
                  made ${when(k.created_at)} · used ${when(k.last_used_at)}
                </span>
                ${k.revoked_at
                  ? html`<span style=${{ fontSize: 12, color: "var(--muted-foreground)" }}>revoked ${when(k.revoked_at)}</span>`
                  : html`<${Button} size="sm" variant="outline" onClick=${() => revoke(k)}>Revoke<//>`}
              </div>`)}
          </div>`}
        ${state.keys && state.keys.length === 0 && html`
          <span style=${{ fontSize: 13, color: "var(--muted-foreground)" }}>No keys yet.</span>`}
      </div>
    <//>`;
}

function when(value) {
  return value ? value.slice(0, 16).replace("T", " ") : "never";
}

/* What the console could not show its readers (`webui/faults.py`): a page it cannot
   build, or projects shown with a part missing. Nearly always empty, and then nothing
   is drawn. The administrators were emailed once about each; this stands until it is
   mended. */
function Faults({ rows }) {
  if (!rows.length) return null;
  return html`
    <${Card}>
      <div style=${pad}>
        <div style=${{ fontWeight: 600, fontSize: 15 }}>
          What the console cannot show <span style=${{ color: "var(--muted-foreground)", fontWeight: 400 }}>${rows.length}</span>
        </div>
        ${rows.map((f) => html`
          <div key=${f.id} style=${{ display: "grid", gap: 4, paddingTop: 8, borderTop: "1px solid var(--border)" }}>
            <div style=${{ fontWeight: 600, color: "var(--danger)" }}>${f.title}</div>
            <div style=${{ fontSize: 13 }}>${f.why}</div>
            <div style=${{ fontFamily: "var(--font-mono)", fontSize: 12, overflowWrap: "anywhere" }}>${f.said}</div>
            <div style=${{ fontSize: 12, color: "var(--muted-foreground)" }}>
              since ${when(f.since)} UTC · ${f.told ? `emailed ${when(f.told)} UTC` : "not emailed yet"}
            </div>
          </div>`)}
      </div>
    <//>`;
}

/* `accounts.status`, in words and a colour. */
const STATUS_WORDS = {
  active: "active", disabled: "disabled",
  pending: "waiting for approval", unconfirmed: "email not confirmed",
};
const STATUS_TONE = {
  disabled: "var(--danger)", pending: "var(--warning)", unconfirmed: "var(--muted-foreground)",
};

/* Sign-ups that confirmed their address and are waiting for an admin. Approving
   emails them; turning one down deletes the request. The AI panels are a separate
   choice because they spend tokens on every click. */
function Waiting({ rows, act }) {
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  if (!rows.length) return null;
  const run = async (a, verb, body, confirmText) => {
    if (confirmText && !window.confirm(confirmText)) return;
    setBusy(a.id);
    setError(null);
    try {
      await act(verb, { id: a.id, ...body });
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(null);
    }
  };
  return html`
    <${Card}>
      <div style=${pad}>
        <div style=${{ fontWeight: 600, fontSize: 15 }}>
          Waiting for approval <span style=${{ color: "var(--muted-foreground)", fontWeight: 400 }}>${rows.length}</span>
        </div>
        <${Notice} tone="danger">${error}<//>
        ${rows.map((a) => html`
          <div key=${a.id} style=${{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: "8px 14px",
                                     paddingTop: 8, borderTop: "1px solid var(--border)" }}>
            <div style=${{ flex: "1 1 220px", minWidth: 0 }}>
              <div style=${{ fontWeight: 600, overflowWrap: "anywhere" }}>${a.email}</div>
              <div style=${{ fontSize: 12, color: "var(--muted-foreground)" }}>
                ${a.name ? `${a.name} · ` : ""}signed up ${when(a.created_at)} · confirmed ${when(a.email_verified_at)}
              </div>
            </div>
            <div style=${{ display: "flex", flexWrap: "wrap", gap: 8 }}>
              <${Button} size="sm" disabled=${busy === a.id} onClick=${() => run(a, "approve", {})}>Approve<//>
              <${Button} size="sm" variant="outline" disabled=${busy === a.id}
                onClick=${() => run(a, "approve", { ai: true })}>Approve with AI panels<//>
              <${Button} size="sm" variant="ghost" disabled=${busy === a.id} style=${{ color: "var(--danger)" }}
                onClick=${() => run(a, "delete", {}, `Turn down ${a.email}? Their request is deleted.`)}>
                Turn down<//>
            </div>
          </div>`)}
      </div>
    <//>`;
}

/* Whether a sign-up waits for an admin — the same switch as `tracker users
   approval`. Switching it off lets in everyone already confirmed and waiting, so
   that is asked before it happens, with the count. */
function ApprovalSwitch({ approval, waiting, api, onChanged }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);
  const [error, setError] = useState(null);
  if (approval == null) return null;
  const on = approval === "on";
  const flip = async (next) => {
    if (!next && waiting > 0 && !window.confirm(
      `Let new accounts in without approval? The ${waiting} waiting now get in too, and are emailed.`)) return;
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const reply = await api("/api/admin/signups/approval", { method: "POST", body: { required: next } });
      const n = reply.admitted.length;
      setMessage(next ? "New sign-ups now wait for an admin."
        : `New sign-ups now get in once they confirm their email.${n ? ` Let in ${n} who were waiting.` : ""}`);
      await onChanged();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  return html`
    <${Card}>
      <div style=${pad}>
        <${Switch} size="sm" label="New sign-ups wait for an admin to approve them"
                   checked=${on} disabled=${busy} onCheckedChange=${(v) => flip(!!v)} />
        <div style=${{ fontSize: 13, color: "var(--muted-foreground)", maxWidth: "70ch" }}>
          ${on ? "Someone who signs up confirms their email, then waits here until an admin approves them."
               : "Someone who signs up is in as soon as they confirm their email. Admins are emailed about each one."}
          ${" "}Invite codes skip the wait either way.
        </div>
        <${Notice} tone="success">${message}<//>
        <${Notice} tone="danger">${error}<//>
      </div>
    <//>`;
}

function Row({ a, active, onPick }) {
  return html`
    <tr class="dc-row" role="button" tabindex="0" aria-pressed=${active}
        style=${active ? { background: "var(--muted)" } : undefined}
        onClick=${() => onPick(a.id)}
        onKeyDown=${(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onPick(a.id); } }}>
      <td class="dc-cell" style=${{ fontWeight: 600 }}>${a.email}</td>
      <td class="dc-cell">${a.name || ""}</td>
      <td class="dc-cell">${a.admin ? "admin" : ""}</td>
      <td class="dc-cell" style=${{ color: STATUS_TONE[a.status] }}>${STATUS_WORDS[a.status]}</td>
      <td class="dc-cell">${a.watch_all ? "everything" : `${a.watches} watched`}</td>
      <td class="dc-cell" style=${a.api ? undefined : { color: "var(--muted-foreground)" }}>${a.api ? "on" : "off"}</td>
      <td class="dc-cell dc-num" style=${{ fontSize: 12 }}>${when(a.last_seen_at)}</td>
    </tr>`;
}

/* One account, editable. The form holds its own draft and is keyed on the id, so
   picking another row starts from that row's values rather than the last one's. */
function Editor({ a, self, act, onDeleted }) {
  const [email, setEmail] = useState(a.email);
  const [name, setName] = useState(a.name || "");
  const [watchAll, setWatchAll] = useState(!!a.watch_all);
  const [ai, setAi] = useState(!!a.ai);
  const [apiOn, setApiOn] = useState(!!a.api);
  const [message, setMessage] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  const run = async (path, body, ok) => {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const reply = await act(path, { id: a.id, ...body });
      if (reply.deleted) return onDeleted(reply.deleted);
      const said = reply.changes && reply.changes.length ? reply.changes.join("; ") : ok;
      setMessage(said);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  const dirty = email.trim() !== a.email || (name.trim() || null) !== (a.name || null)
    || watchAll !== !!a.watch_all || ai !== !!a.ai || apiOn !== !!a.api;

  return html`
    <${Card}>
      <div style=${pad}>
        <div style=${{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "baseline" }}>
          <span style=${{ fontSize: 17, fontWeight: 600 }}>${a.email}</span>
          ${a.admin && html`<span style=${{ fontSize: 12, color: "var(--muted-foreground)" }}>admin</span>`}
          ${self && html`<span style=${{ fontSize: 12, color: "var(--muted-foreground)" }}>(you)</span>`}
        </div>
        <div style=${{ display: "grid", gridTemplateColumns: "max-content 1fr", gap: "4px 14px",
                       fontSize: 13 }}>
          <span style=${label}>status</span>
          <span>${a.disabled ? `disabled since ${when(a.disabled_at)}` : STATUS_WORDS[a.status]}</span>
          <span style=${label}>joined</span><span>${a.joined}</span>
          <span style=${label}>created</span><span>${when(a.created_at)}</span>
          <span style=${label}>last signed in</span><span>${when(a.last_seen_at)}</span>
          <span style=${label}>last changed</span><span>${when(a.updated_at)}</span>
          <span style=${label}>watchlist</span><span>${a.watches} entr${a.watches === 1 ? "y" : "ies"}</span>
        </div>
        <${Notice} tone="success">${message}<//>
        <${Notice} tone="danger">${error}<//>

        <div style=${{ display: "grid", gap: 10, maxWidth: 420, paddingTop: 6 }}>
          <label style=${label} htmlFor=${`acct-${a.id}-email`}>sign-in email</label>
          <${Input} id=${`acct-${a.id}-email`} value=${email} onChange=${(e) => setEmail(e.target.value)} />
          <label style=${label} htmlFor=${`acct-${a.id}-name`}>display name</label>
          <${Input} id=${`acct-${a.id}-name`} value=${name} placeholder="none"
                    onChange=${(e) => setName(e.target.value)} />
          <${Switch} size="sm" label="Sees the whole database" checked=${watchAll}
                     onCheckedChange=${(v) => setWatchAll(!!v)} />
          <${Switch} size="sm" label="May use the AI panels (they spend tokens)" checked=${ai}
                     onCheckedChange=${(v) => setAi(!!v)} />
          <${Switch} size="sm" label="May use the API (off pauses their keys)"
                     checked=${apiOn} onCheckedChange=${(v) => setApiOn(!!v)} />
          <div><${Button} size="sm" disabled=${busy || !dirty}
            onClick=${() => run("update", { email: email.trim(), name, watch_all: watchAll, ai, api: apiOn }, "saved")}>
            Save changes<//></div>
        </div>

        <div style=${{ paddingTop: 8, display: "grid", gap: 8 }}>
          <div style=${{ fontWeight: 600, fontSize: 14 }}>Set a new password</div>
          <${PasswordForm} cta="Set password" idBase=${`acct-${a.id}-pw`}
            onSubmit=${(password) => run("password", { password }, "password set")} />
        </div>

        <div style=${{ display: "flex", flexWrap: "wrap", gap: 8, paddingTop: 10 }}>
          <${Button} size="sm" variant="outline" disabled=${busy}
            onClick=${() => run("signout", {}, "signed out everywhere")}>
            ${self ? "Sign out my other devices" : "Sign out everywhere"}<//>
          ${!self && html`
            <${Button} size="sm" variant="outline" disabled=${busy}
              onClick=${() => run(a.disabled ? "enable" : "disable", {}, a.disabled ? "enabled" : "disabled")}>
              ${a.disabled ? "Enable" : "Disable"}<//>
            <${Button} size="sm" variant="ghost" disabled=${busy} style=${{ color: "var(--danger)" }}
              onClick=${() => {
                if (window.confirm(`Delete ${a.email} and their watchlist? This cannot be undone.`)) {
                  run("delete", {}, "deleted");
                }
              }}>Delete<//>`}
        </div>
      </div>
    <//>`;
}

export function AdminView({ data, api }) {
  const [state, setState] = useState({ accounts: null, invites: [], approval: null, faults: [], error: null });
  const [picked, setPicked] = useState(null);
  const me = data.account;

  const load = useCallback(() => api("/api/admin/users")
    .then((reply) => setState({ accounts: reply.accounts, invites: reply.invites,
                                approval: reply.approval ?? null, faults: reply.faults || [], error: null }))
    .catch((e) => setState({ accounts: null, invites: [], approval: null, faults: [], error: e.message })), [api]);
  useEffect(() => { if (me && me.admin) load(); }, [me, load]);

  if (!me || !me.admin) {
    return html`<div class="dc-view" style=${{ padding: "22px 26px 60px" }}>
      <${EmptyState} variant="dashed" title="The admin page is for admins"
        description="An admin is made at the host's terminal, with tracker users admin." /></div>`;
  }

  /* Every change re-reads the list, so the table never shows a row as it was
     before the edit the panel just reported. */
  const act = async (verb, body) => {
    const reply = await api(`/api/admin/users/${verb}`, { method: "POST", body });
    await load();
    return reply;
  };
  const accounts = state.accounts || [];
  const current = accounts.find((a) => a.id === picked);

  return html`
    <div class="dc-view dc-rise" style=${{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)",
                                            gap: 16, padding: "22px 26px 60px" }}>
      <${Heading} figure="fig. 07 — admin" title="Spot checks, sign-ups and accounts" />
      <${Faults} rows=${state.faults} />
      <${ChecksPanel} api=${api} />
      <h2 class="dc-sec-title" style=${{ margin: "8px 0 0" }}>Accounts</h2>
      <${Notice} tone="danger">${state.error}<//>
      <${ApprovalSwitch} approval=${state.approval} api=${api} onChanged=${load}
        waiting=${accounts.filter((a) => a.status === "pending").length} />
      <${Waiting} rows=${accounts.filter((a) => a.status === "pending")} act=${act} />
      <${Card}>
        ${/* Scrolls inside its card on a phone rather than widening the page. */ ""}
        <div style=${{ overflowX: "auto" }}>
        <${Table} density="compact">
          <${TableHeader}><${TableRow}>
            <${TableHead}>email<//><${TableHead}>name<//><${TableHead}>role<//>
            <${TableHead}>status<//><${TableHead}>sees<//><${TableHead}>API<//><${TableHead}>last signed in<//>
          <//><//>
          <${TableBody}>
            ${accounts.map((a) => html`
              <${Row} key=${a.id} a=${a} active=${a.id === picked} onPick=${setPicked} />`)}
          <//>
        <//>
        </div>
        ${state.invites.length > 0 && html`
          <p style=${{ margin: 0, padding: "10px 16px", fontSize: 12, color: "var(--muted-foreground)" }}>
            ${state.invites.length} unredeemed invite(s):${" "}
            ${state.invites.map((i) => `${i.note || "no note"} (expires ${i.expires_at.slice(0, 10)})`).join(", ")}
          </p>`}
      <//>
      ${current && html`<${Editor} key=${current.id} a=${current} self=${current.id === me.id}
                          act=${act} onDeleted=${() => setPicked(null)} />`}
    </div>`;
}
