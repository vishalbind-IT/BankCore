const app = document.getElementById("app");

function navLink(hash, label) {
  const current = (location.hash || "#/home").split("?")[0];
  return `<a class="${current === hash ? "active" : ""}" href="${hash}">${label}</a>`;
}

function shell(inner, me) {
  return `<div class="layout">
    <aside class="sidebar" id="sidebar">
      <button class="menu-toggle secondary" type="button" id="menuBtn">Menu</button>
      <h1>BankCore Staff</h1>
      <p class="sub">${escapeHtml(me.email)} · simulation</p>
      <nav>
        ${navLink("#/home", "Overview")}
        ${navLink("#/users", "Users")}
        ${navLink("#/customers", "Customers")}
        ${navLink("#/kyc", "KYC queue")}
        ${navLink("#/accounts", "Accounts")}
        ${navLink("#/transactions", "Transactions")}
        ${navLink("#/payments", "Payments")}
        ${navLink("#/recon", "Reconciliation")}
        ${navLink("#/risk", "Risk")}
        ${navLink("#/audit", "Audit")}
        <a href="/">Customer portal</a>
        <button class="link" type="button" id="logoutBtn">Log out</button>
      </nav>
    </aside>
    <main class="content">${inner}</main>
  </div>`;
}

function bindShell() {
  document.getElementById("logoutBtn")?.addEventListener("click", async () => {
    try {
      const rt = getRefresh();
      if (rt) await api("/api/v1/auth/logout", { method: "POST", body: { refresh_token: rt } });
    } catch {
      /* ignore */
    }
    clearTokens();
    location.hash = "#/login";
    render();
  });
  document.getElementById("menuBtn")?.addEventListener("click", () => {
    document.getElementById("sidebar")?.classList.toggle("open");
  });
}

function filterBox(placeholder) {
  return `<div class="toolbar"><input id="q" type="search" placeholder="${placeholder}"></div>`;
}

async function viewLogin() {
  app.innerHTML = `<section class="auth">
    <p class="muted">Staff console · simulation only · no real customer funds.</p>
    <h2>Staff sign in</h2>
    <div id="formError"></div>
    <form class="stack" id="authForm">
      <label>Email <input name="email" type="email" required autocomplete="username"></label>
      <label>Password <input name="password" type="password" required autocomplete="current-password"></label>
      <button type="submit">Sign in</button>
    </form>
    <p class="muted">Customers use the <a href="/">customer portal</a>.</p>
  </section>`;
  document.getElementById("authForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.target);
    try {
      const data = await api("/api/v1/auth/login", {
        method: "POST",
        body: { email: fd.get("email"), password: fd.get("password") },
      });
      setTokens(data.access_token, data.refresh_token);
      if (!isStaff(data.user)) {
        clearTokens();
        document.getElementById("formError").innerHTML =
          `<div class="flash bad">This console is for employee/admin roles only.</div>`;
        return;
      }
      location.hash = "#/home";
      render();
    } catch (err) {
      document.getElementById("formError").innerHTML = `<div class="flash bad">${escapeHtml(errorText(err))}</div>`;
    }
  });
}

async function viewHome(me) {
  const [customers, accounts, txs] = await Promise.all([
    api("/api/v1/staff/customers").catch(() => ({ results: [] })),
    api("/api/v1/staff/accounts").catch(() => ({ results: [] })),
    api("/api/v1/transactions").catch(() => ({ results: [] })),
  ]);
  app.innerHTML = shell(
    `<div class="topbar"><h2>Overview</h2><span class="pill">simulation</span></div>
     <div class="cards">
       <article class="card"><h3>Customers</h3><div class="metric">${(customers.results || []).length}</div></article>
       <article class="card"><h3>Accounts (non-system)</h3><div class="metric">${(accounts.results || []).length}</div></article>
       <article class="card"><h3>Recent txs (page)</h3><div class="metric">${(txs.results || []).length}</div></article>
     </div>
     <p class="muted">Statistics are from live list APIs (latest page), not a warehouse. Risk scoring is Phase 12.</p>`,
    me
  );
  bindShell();
}

async function viewUsers(me) {
  if (!hasPerm(me, "identity.user.read")) {
    app.innerHTML = shell(`<div class="flash bad">identity.user.read required.</div>`, me);
    return bindShell();
  }
  const rows = (await api("/api/v1/staff/users")).results || [];
  const html = (list) =>
    list.length
      ? `<div class="table-wrap"><table><thead><tr><th>Email</th><th>Roles</th><th>Locked</th></tr></thead><tbody>
      ${list
        .map(
          (u) => `<tr><td>${escapeHtml(u.email)}</td><td>${escapeHtml((u.roles || []).join(", "))}</td>
        <td>${u.locked ? "yes" : ""}</td></tr>`
        )
        .join("")}</tbody></table></div>`
      : `<div class="empty">No users.</div>`;
  app.innerHTML = shell(`<div class="topbar"><h2>Users</h2></div>${filterBox("Search email")}
     <div id="tbl">${html(rows)}</div>`, me);
  bindShell();
  document.getElementById("q").addEventListener("input", () => {
    const q = document.getElementById("q").value.toLowerCase();
    document.getElementById("tbl").innerHTML = html(rows.filter((u) => (u.email || "").toLowerCase().includes(q)));
  });
}

async function viewCustomers(me) {
  const rows = (await api("/api/v1/staff/customers")).results || [];
  const html = (list) =>
    list.length
      ? `<div class="table-wrap"><table><thead><tr><th>Name</th><th>Status</th><th>KYC</th><th></th></tr></thead><tbody>
      ${list
        .map(
          (c) => `<tr>
        <td>${escapeHtml(c.full_name)}<div class="muted">${escapeHtml(c.id)}</div></td>
        <td>${escapeHtml(c.status)}</td>
        <td>${escapeHtml(c.kyc_status)}</td>
        <td>
          <button class="secondary" data-act="suspend" data-id="${escapeHtml(c.id)}" type="button">Suspend</button>
          <button class="secondary" data-act="activate" data-id="${escapeHtml(c.id)}" type="button">Activate</button>
        </td></tr>`
        )
        .join("")}</tbody></table></div>`
      : `<div class="empty">No customers.</div>`;
  app.innerHTML = shell(`<div class="topbar"><h2>Customers</h2></div>${filterBox("Search name")}
     <div id="tbl">${html(rows)}</div>`, me);
  bindShell();
  document.getElementById("q").addEventListener("input", () => {
    const q = document.getElementById("q").value.toLowerCase();
    document.getElementById("tbl").innerHTML = html(
      rows.filter((c) => (c.full_name || "").toLowerCase().includes(q))
    );
    bindCustomerActions();
  });
  bindCustomerActions();
}

function bindCustomerActions() {
  document.querySelectorAll("[data-act]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      try {
        await api(`/api/v1/staff/customers/${btn.dataset.id}/${btn.dataset.act}`, { method: "POST", body: {} });
        toast("Customer updated");
        render();
      } catch (err) {
        toast(errorText(err), "bad");
      }
    })
  );
}

async function viewKyc(me) {
  const rows = (await api("/api/v1/staff/kyc?status=SUBMITTED")).results || [];
  app.innerHTML = shell(
    `<div class="topbar"><h2>KYC queue (SUBMITTED)</h2></div>
     ${
       rows.length
         ? `<div class="table-wrap"><table><thead><tr><th>Customer</th><th>Doc</th><th>Last4</th><th></th></tr></thead><tbody>
        ${rows
          .map(
            (k) => `<tr>
          <td>${escapeHtml(k.customer_id)}</td>
          <td>${escapeHtml(k.document_type)}</td>
          <td>${escapeHtml(k.document_last4)}</td>
          <td>
            <button data-ok="${escapeHtml(k.id)}" type="button">Approve</button>
            <button class="danger" data-no="${escapeHtml(k.id)}" type="button">Reject</button>
          </td></tr>`
          )
          .join("")}</tbody></table></div>`
         : `<div class="empty">No SUBMITTED KYC records.</div>`
     }`,
    me
  );
  bindShell();
  document.querySelectorAll("[data-ok]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      try {
        await api(`/api/v1/staff/kyc/${btn.dataset.ok}/approve`, { method: "POST", body: {} });
        toast("KYC approved");
        render();
      } catch (err) {
        toast(errorText(err), "bad");
      }
    })
  );
  document.querySelectorAll("[data-no]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      const reason = prompt("Rejection reason?");
      if (!reason) return;
      try {
        await api(`/api/v1/staff/kyc/${btn.dataset.no}/reject`, { method: "POST", body: { reason } });
        toast("KYC rejected");
        render();
      } catch (err) {
        toast(errorText(err), "bad");
      }
    })
  );
}

async function viewAccounts(me) {
  const rows = (await api("/api/v1/staff/accounts")).results || [];
  app.innerHTML = shell(
    `<div class="topbar"><h2>Accounts</h2></div>
     ${filterBox("Search account number")}
     <div id="tbl"></div>`,
    me
  );
  bindShell();
  const html = (list) =>
    list.length
      ? `<div class="table-wrap"><table><thead><tr><th>Number</th><th>Type</th><th>Status</th><th>Balance</th><th></th></tr></thead><tbody>
      ${list
        .map(
          (a) => `<tr>
        <td>${escapeHtml(a.account_number)}<div class="muted">${escapeHtml(a.id)}</div></td>
        <td>${escapeHtml(a.type)}</td>
        <td>${escapeHtml(a.status)}</td>
        <td>${fmtMoney(a.balance)}</td>
        <td>
          <button class="secondary" data-dep="${escapeHtml(a.id)}" type="button">Deposit</button>
          <button class="secondary" data-fz="${escapeHtml(a.id)}" type="button">Freeze</button>
          <button class="secondary" data-uf="${escapeHtml(a.id)}" type="button">Unfreeze</button>
        </td></tr>`
        )
        .join("")}</tbody></table></div>`
      : `<div class="empty">No customer accounts.</div>`;
  const paint = () => {
    const q = (document.getElementById("q").value || "").toLowerCase();
    const list = rows.filter((a) => (a.account_number || "").toLowerCase().includes(q) || (a.id || "").includes(q));
    document.getElementById("tbl").innerHTML = html(list);
    document.querySelectorAll("[data-dep]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        const amount = prompt("Deposit amount (INR)?", "50.00");
        if (!amount) return;
        try {
          await api(`/api/v1/staff/accounts/${btn.dataset.dep}/deposit`, {
            method: "POST",
            idem: uuid(),
            body: { amount },
          });
          toast("Deposit posted");
          render();
        } catch (err) {
          toast(errorText(err), "bad");
        }
      })
    );
    document.querySelectorAll("[data-fz]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        const reason = prompt("Freeze reason?");
        if (!reason) return;
        try {
          await api(`/api/v1/staff/accounts/${btn.dataset.fz}/freeze`, { method: "POST", body: { reason } });
          render();
        } catch (err) {
          toast(errorText(err), "bad");
        }
      })
    );
    document.querySelectorAll("[data-uf]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        try {
          await api(`/api/v1/staff/accounts/${btn.dataset.uf}/unfreeze`, { method: "POST", body: {} });
          render();
        } catch (err) {
          toast(errorText(err), "bad");
        }
      })
    );
  };
  document.getElementById("q").addEventListener("input", paint);
  paint();
}

async function viewTx(me) {
  const rows = (await api("/api/v1/transactions")).results || [];
  app.innerHTML = shell(
    `<div class="topbar"><h2>Transactions</h2></div>
     ${filterBox("Filter type/reference")}
     <div id="tbl"></div>
     <p class="muted">Unified money history (latest page). Not editable.</p>`,
    me
  );
  bindShell();
  const html = (list) =>
    list.length
      ? `<div class="table-wrap"><table><thead><tr><th>When</th><th>Type</th><th>Ref</th><th>Amount</th></tr></thead><tbody>
      ${list
        .map(
          (t) => `<tr><td>${fmtWhen(t.posted_at)}</td><td>${escapeHtml(t.type)}</td>
        <td>${escapeHtml(t.reference)}</td><td>${fmtMoney(t.amount)}</td></tr>`
        )
        .join("")}</tbody></table></div>`
      : `<div class="empty">No transactions.</div>`;
  const paint = () => {
    const q = (document.getElementById("q").value || "").toLowerCase();
    document.getElementById("tbl").innerHTML = html(
      rows.filter(
        (t) =>
          (t.type || "").toLowerCase().includes(q) || (t.reference || "").toLowerCase().includes(q)
      )
    );
  };
  document.getElementById("q").addEventListener("input", paint);
  paint();
}

async function viewPayments(me) {
  const rows = (await api("/api/v1/staff/payments")).results || [];
  app.innerHTML = shell(
    `<div class="topbar"><h2>Payments</h2></div>
     ${filterBox("Filter status/VPA")}
     <div id="tbl"></div>`,
    me
  );
  bindShell();
  const html = (list) =>
    list.length
      ? `<div class="table-wrap"><table><thead><tr><th>Status</th><th>Kind</th><th>Amount</th><th>VPAs</th><th></th></tr></thead><tbody>
      ${list
        .map(
          (p) => `<tr>
        <td>${escapeHtml(p.status)}</td><td>${escapeHtml(p.kind)}</td>
        <td>${fmtMoney(p.amount)}</td>
        <td>${escapeHtml(p.payer_vpa || "")} → ${escapeHtml(p.payee_vpa || "")}</td>
        <td>${
          p.status === "SUCCESS"
            ? `<button class="danger" data-rev="${escapeHtml(p.id)}" type="button">Reverse</button>`
            : ""
        }</td></tr>`
        )
        .join("")}</tbody></table></div>`
      : `<div class="empty">No payments.</div>`;
  const paint = () => {
    const q = (document.getElementById("q").value || "").toLowerCase();
    document.getElementById("tbl").innerHTML = html(
      rows.filter(
        (p) =>
          (p.status || "").toLowerCase().includes(q) ||
          (p.payer_vpa || "").toLowerCase().includes(q) ||
          (p.payee_vpa || "").toLowerCase().includes(q)
      )
    );
    document.querySelectorAll("[data-rev]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        const reason = prompt("Reversal reason?");
        if (!reason) return;
        try {
          await api(`/api/v1/staff/payments/${btn.dataset.rev}/reverse`, {
            method: "POST",
            idem: uuid(),
            body: { reason },
          });
          toast("Reversal posted");
          render();
        } catch (err) {
          toast(errorText(err), "bad");
        }
      })
    );
  };
  document.getElementById("q").addEventListener("input", paint);
  paint();
}

async function viewRecon(me) {
  let listed = { results: [] };
  try {
    listed = await api("/api/v1/staff/reconciliation");
  } catch (err) {
    listed = { results: [], error: errorText(err) };
  }
  const rows = listed.results || [];
  app.innerHTML = shell(
    `<div class="topbar"><h2>Reconciliation</h2>
       <button type="button" id="runBtn">Run recon</button></div>
     <p class="muted">Read-only. Never rewrites balances or ledger lines.</p>
     ${
       rows.length
         ? `<div class="table-wrap"><table><thead><tr><th>When</th><th>Status</th><th>Accounts</th><th>Mismatches</th></tr></thead><tbody>
        ${rows
          .map(
            (r) => `<tr><td>${fmtWhen(r.started_at)}</td><td>${escapeHtml(r.status)}</td>
          <td>${escapeHtml(r.accounts_checked)}</td><td>${escapeHtml(r.mismatch_count)}</td></tr>`
          )
          .join("")}</tbody></table></div>`
         : `<div class="empty">No runs yet.</div>`
     }`,
    me
  );
  bindShell();
  document.getElementById("runBtn").addEventListener("click", async () => {
    try {
      const run = await api("/api/v1/staff/reconciliation", { method: "POST", body: {} });
      toast(`Recon ${run.status} · mismatches ${run.mismatch_count}`);
      render();
    } catch (err) {
      toast(errorText(err), "bad");
    }
  });
}

async function viewRisk(me) {
  const data = await api("/api/v1/staff/risk-reviews?status=OPEN").catch(() => ({ results: [] }));
  const rows = data.results || [];
  app.innerHTML = shell(
    `<div class="topbar"><h2>Risk reviews</h2>
       <select id="st">
         <option value="OPEN">OPEN</option>
         <option value="ACKNOWLEDGED">ACKNOWLEDGED</option>
         <option value="DISMISSED">DISMISSED</option>
         <option value="ESCALATED">ESCALATED</option>
       </select></div>
     <p class="muted">Educational rules only. Flags never auto-block, reverse, or freeze. Workflow is MySQL; Mongo stores FRAUD_FLAG copies.</p>
     <div id="tbl"></div>`,
    me
  );
  bindShell();
  const html = (list) =>
    list.length
      ? `<div class="table-wrap"><table><thead><tr><th>Rule</th><th>Score</th><th>Severity</th><th>Reason</th><th></th></tr></thead><tbody>
      ${list
        .map(
          (r) => `<tr>
        <td>${escapeHtml(r.rule_id)}</td>
        <td>${escapeHtml(r.score)}</td>
        <td>${escapeHtml(r.severity)}</td>
        <td>${escapeHtml(r.reason)}</td>
        <td>${
          r.status === "OPEN"
            ? `<button class="secondary" data-res="${escapeHtml(r.id)}" data-st="ACKNOWLEDGED" type="button">Ack</button>
               <button class="secondary" data-res="${escapeHtml(r.id)}" data-st="DISMISSED" type="button">Dismiss</button>
               <button class="danger" data-res="${escapeHtml(r.id)}" data-st="ESCALATED" type="button">Escalate</button>`
            : escapeHtml(r.status)
        }</td></tr>`
        )
        .join("")}</tbody></table></div>`
      : `<div class="empty">No reviews in this status. Rules never stop a posted transfer.</div>`;
  const load = async () => {
    const st = document.getElementById("st").value;
    const page = await api(`/api/v1/staff/risk-reviews?status=${encodeURIComponent(st)}`);
    document.getElementById("tbl").innerHTML = html(page.results || []);
    document.querySelectorAll("[data-res]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        try {
          await api(`/api/v1/staff/risk-reviews/${btn.dataset.res}/resolve`, {
            method: "POST",
            body: { status: btn.dataset.st },
          });
          toast("Review updated");
          load();
        } catch (err) {
          toast(errorText(err), "bad");
        }
      })
    );
  };
  document.getElementById("st").addEventListener("change", load);
  document.getElementById("tbl").innerHTML = html(rows);
  document.querySelectorAll("[data-res]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      try {
        await api(`/api/v1/staff/risk-reviews/${btn.dataset.res}/resolve`, {
          method: "POST",
          body: { status: btn.dataset.st },
        });
        toast("Review updated");
        load();
      } catch (err) {
        toast(errorText(err), "bad");
      }
    })
  );
}

async function viewAudit(me) {
  app.innerHTML = shell(
    `<div class="topbar"><h2>Audit</h2></div>
     <div class="card">
       <p>Money audit is MySQL: transactions + insert-only ledger (see Transactions).</p>
       <p>Login and API diaries are Mongo collections with TTL (Phase 9). They are not a second ledger and are not writable from this UI.</p>
     </div>`,
    me
  );
  bindShell();
}

const routes = {
  "#/login": viewLogin,
  "#/home": viewHome,
  "#/users": viewUsers,
  "#/customers": viewCustomers,
  "#/kyc": viewKyc,
  "#/accounts": viewAccounts,
  "#/transactions": viewTx,
  "#/payments": viewPayments,
  "#/recon": viewRecon,
  "#/risk": viewRisk,
  "#/audit": viewAudit,
};

async function render() {
  const hash = location.hash || (getAccess() ? "#/home" : "#/login");
  if (!location.hash) location.hash = hash;
  const route = hash.split("?")[0];
  if (!getAccess() && route !== "#/login") {
    location.hash = "#/login";
    return viewLogin();
  }
  const view = routes[route] || viewHome;
  try {
    if (route === "#/login") return await view();
    const me = await api("/api/v1/me");
    if (!isStaff(me)) {
      clearTokens();
      location.hash = "#/login";
      app.innerHTML = `<section class="auth"><div class="flash bad">Staff role required.</div></section>`;
      return;
    }
    await view(me);
  } catch (err) {
    if (err.status === 401) {
      clearTokens();
      location.hash = "#/login";
      return viewLogin();
    }
    app.innerHTML = `<main class="content"><div class="flash bad">${escapeHtml(errorText(err))}</div></main>`;
  }
}

window.addEventListener("hashchange", render);
render();
