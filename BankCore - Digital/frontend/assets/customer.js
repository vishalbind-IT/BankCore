const app = document.getElementById("app");
let meCache = null;

function navLink(hash, label) {
  const current = location.hash || "#/home";
  const active = current.split("?")[0] === hash ? "active" : "";
  return `<a class="${active}" href="${hash}">${label}</a>`;
}

function shell(inner, me) {
  const unread = me && me._unread ? ` <span class="pill">${me._unread}</span>` : "";
  return `
    <div class="layout">
      <aside class="sidebar" id="sidebar">
        <button class="menu-toggle secondary" type="button" id="menuBtn">Menu</button>
        <h1>BankCore</h1>
        <p class="sub">Customer portal · simulation</p>
        <nav>
          ${navLink("#/home", "Home")}
          ${navLink("#/accounts", "Accounts")}
          ${navLink("#/send", "Send / withdraw")}
          ${navLink("#/collect", "Collect")}
          ${navLink("#/upi", "UPI-style IDs")}
          ${navLink("#/qr", "QR")}
          ${navLink("#/history", "History")}
          ${navLink("#/beneficiaries", "Beneficiaries")}
          ${navLink("#/notifications", "Inbox" + unread)}
          ${navLink("#/profile", "Profile & KYC")}
          <button class="link" type="button" id="logoutBtn">Log out</button>
        </nav>
      </aside>
      <main class="content">${inner}</main>
    </div>`;
}

function bindShell() {
  document.getElementById("logoutBtn")?.addEventListener("click", logout);
  document.getElementById("menuBtn")?.addEventListener("click", () => {
    document.getElementById("sidebar")?.classList.toggle("open");
  });
}

async function loadMe() {
  const me = await api("/api/v1/me");
  try {
    const n = await api("/api/v1/notifications?unread=1");
    me._unread = n.unread_count || 0;
  } catch {
    me._unread = 0;
  }
  meCache = me;
  return me;
}

async function logout() {
  try {
    const rt = getRefresh();
    if (rt) await api("/api/v1/auth/logout", { method: "POST", body: { refresh_token: rt } });
  } catch {
    /* still clear local tokens */
  }
  clearTokens();
  location.hash = "#/login";
  render();
}

function formAuth(title, fields, submitLabel, footer) {
  return `<section class="auth">
    <p class="muted">Simulation only. No real money, not a real UPI network.</p>
    <h2>${title}</h2>
    <div id="formError"></div>
    <form class="stack" id="authForm">${fields}
      <button type="submit">${submitLabel}</button>
    </form>
    <p class="muted">${footer}</p>
  </section>`;
}

async function viewLogin() {
  app.innerHTML = formAuth(
    "Sign in",
    `<label>Email <input name="email" type="email" autocomplete="username" required></label>
     <label>Password <input name="password" type="password" autocomplete="current-password" required></label>`,
    "Sign in",
    `New here? <a href="#/register">Create an account</a> · Staff: <a href="/staff/">staff console</a>`
  );
  document.getElementById("authForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.target);
    try {
      const data = await api("/api/v1/auth/login", {
        method: "POST",
        body: { email: fd.get("email"), password: fd.get("password") },
      });
      setTokens(data.access_token, data.refresh_token);
      location.hash = "#/home";
      render();
    } catch (err) {
      document.getElementById("formError").innerHTML = `<div class="flash bad">${escapeHtml(errorText(err))}</div>`;
    }
  });
}

async function viewRegister() {
  app.innerHTML = formAuth(
    "Register",
    `<label>Email <input name="email" type="email" autocomplete="username" required></label>
     <label>Password <input name="password" type="password" autocomplete="new-password" required minlength="8">
       <span>8+ characters, not a common password.</span></label>`,
    "Create account",
    `Already registered? <a href="#/login">Sign in</a>`
  );
  document.getElementById("authForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.target);
    try {
      const data = await api("/api/v1/auth/register", {
        method: "POST",
        body: { email: fd.get("email"), password: fd.get("password") },
      });
      setTokens(data.access_token, data.refresh_token);
      location.hash = "#/profile";
      toast("Account created. Complete profile and KYC next.");
      render();
    } catch (err) {
      document.getElementById("formError").innerHTML = `<div class="flash bad">${escapeHtml(errorText(err))}</div>`;
    }
  });
}

async function viewHome(me) {
  let accounts = { results: [] };
  try {
    accounts = await api("/api/v1/accounts");
  } catch {
    accounts = { results: [] };
  }
  const rows = accounts.results || [];
  const total = rows.reduce((s, a) => s + Number(a.balance || 0), 0);
  const kyc = me.customer && me.customer.kyc_status;
  app.innerHTML = shell(
    `<div class="topbar"><h2>Home</h2><span class="pill">simulation</span></div>
     <div class="cards">
       <article class="card"><h3>Signed in as</h3><div class="metric">${escapeHtml(me.email)}</div>
         <p class="muted">${escapeHtml((me.roles || []).join(", "))}</p></article>
       <article class="card"><h3>Accounts</h3><div class="metric">${rows.length}</div>
         <p class="muted">Total cached balance ${escapeHtml(total.toFixed(2))} INR</p></article>
       <article class="card"><h3>KYC</h3><div class="metric">${escapeHtml(kyc || "none")}</div>
         <p class="muted">${me.customer ? escapeHtml(me.customer.full_name) : "Create a profile to continue."}</p></article>
     </div>
     ${!me.customer ? `<p class="flash warn">Add your profile, then submit KYC, then open an account.</p>` : ""}
     ${kyc && kyc !== "VERIFIED" ? `<p class="flash warn">KYC status is ${escapeHtml(kyc)}. Staff must verify before you can open an account.</p>` : ""}
     ${rows.length === 0 && kyc === "VERIFIED" ? `<p class="flash warn">No accounts yet. Open a savings or current account.</p>` : ""}
     <h3>Accounts</h3>
     ${accountTable(rows)}`,
    me
  );
  bindShell();
}

function accountTable(rows) {
  if (!rows.length) return `<div class="empty">No accounts to show.</div>`;
  return `<div class="table-wrap"><table>
    <thead><tr><th>Number</th><th>Type</th><th>Status</th><th>Balance</th><th>Available</th></tr></thead>
    <tbody>${rows
      .map(
        (a) => `<tr>
      <td>${escapeHtml(a.account_number)}</td>
      <td>${escapeHtml(a.type)}</td>
      <td>${escapeHtml(a.status)}</td>
      <td>${fmtMoney(a.balance)}</td>
      <td>${fmtMoney(a.available_balance)}</td></tr>`
      )
      .join("")}</tbody></table></div>`;
}

async function viewAccounts(me) {
  const accounts = await api("/api/v1/accounts");
  const rows = accounts.results || [];
  app.innerHTML = shell(
    `<div class="topbar"><h2>Accounts</h2></div>
     <form class="stack" id="openForm">
       <label>Open a new account
         <select name="type"><option value="SAVINGS">SAVINGS</option><option value="CURRENT">CURRENT</option></select>
       </label>
       <button type="submit">Open account</button>
     </form>
     <p class="muted">Balance cannot be set here. Staff simulate deposits after KYC.</p>
     ${accountTable(rows)}`,
    me
  );
  bindShell();
  document.getElementById("openForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const type = new FormData(ev.target).get("type");
    try {
      await api("/api/v1/accounts", { method: "POST", body: { type } });
      toast("Account opened at 0.00 INR");
      render();
    } catch (err) {
      toast(errorText(err), "bad");
    }
  });
}

async function viewSend(me) {
  const [accounts, upis] = await Promise.all([api("/api/v1/accounts"), api("/api/v1/upi-ids")]);
  const accOpts = (accounts.results || [])
    .map((a) => `<option value="${escapeHtml(a.id)}">${escapeHtml(a.account_number)} (${escapeHtml(a.balance)})</option>`)
    .join("");
  const vpaOpts = (upis.results || [])
    .filter((u) => u.status === "ACTIVE")
    .map((u) => `<option value="${escapeHtml(u.vpa)}">${escapeHtml(u.vpa)}</option>`)
    .join("");
  app.innerHTML = shell(
    `<div class="topbar"><h2>Send / withdraw / transfer</h2></div>
     <div class="cards">
       <article class="card">
         <h3>UPI-style send</h3>
         <form class="stack" id="upiForm">
           <label>From VPA <select name="payer_vpa" required>${vpaOpts || "<option value=''>Create a VPA first</option>"}</select></label>
           <label>To VPA <input name="payee_vpa" placeholder="bob@bankcore" required></label>
           <label>Amount <input name="amount" inputmode="decimal" required placeholder="10.00"></label>
           <label>Note <input name="note" maxlength="140"></label>
           <button type="submit">Pay</button>
         </form>
       </article>
       <article class="card">
         <h3>Internal transfer</h3>
         <form class="stack" id="trForm">
           <label>From <select name="source_account_id">${accOpts}</select></label>
           <label>To account id <input name="destination_account_id" required></label>
           <label>Amount <input name="amount" inputmode="decimal" required></label>
           <button class="secondary" type="submit">Transfer</button>
         </form>
       </article>
       <article class="card">
         <h3>Withdraw</h3>
         <form class="stack" id="wdForm">
           <label>Account <select name="account_id">${accOpts}</select></label>
           <label>Amount <input name="amount" inputmode="decimal" required></label>
           <button class="secondary" type="submit">Withdraw</button>
         </form>
       </article>
     </div>`,
    me
  );
  bindShell();
  document.getElementById("upiForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.target);
    try {
      const data = await api("/gateway/v1/payments", {
        method: "POST",
        idem: uuid(),
        body: {
          payer_vpa: fd.get("payer_vpa"),
          payee_vpa: fd.get("payee_vpa"),
          amount: fd.get("amount"),
          note: fd.get("note") || undefined,
        },
      });
      toast(`Payment ${data.status} ${data.reference || ""}`);
      render();
    } catch (err) {
      toast(errorText(err), "bad");
    }
  });
  document.getElementById("trForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.target);
    try {
      await api("/api/v1/transfers", {
        method: "POST",
        idem: uuid(),
        body: {
          source_account_id: fd.get("source_account_id"),
          destination_account_id: fd.get("destination_account_id"),
          amount: fd.get("amount"),
        },
      });
      toast("Transfer posted");
      render();
    } catch (err) {
      toast(errorText(err), "bad");
    }
  });
  document.getElementById("wdForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.target);
    try {
      await api("/api/v1/withdrawals", {
        method: "POST",
        idem: uuid(),
        body: { account_id: fd.get("account_id"), amount: fd.get("amount") },
      });
      toast("Withdrawal posted");
      render();
    } catch (err) {
      toast(errorText(err), "bad");
    }
  });
}

async function viewCollect(me) {
  const [upis, payments] = await Promise.all([
    api("/api/v1/upi-ids"),
    api("/gateway/v1/payments?kind=COLLECT&limit=50"),
  ]);
  const vpaOpts = (upis.results || [])
    .filter((u) => u.status === "ACTIVE")
    .map((u) => `<option value="${escapeHtml(u.vpa)}">${escapeHtml(u.vpa)}</option>`)
    .join("");
  const rows = payments.results || [];
  app.innerHTML = shell(
    `<div class="topbar"><h2>Collect</h2></div>
     <form class="stack" id="colForm">
       <label>Your VPA (payee) <select name="requester_vpa">${vpaOpts}</select></label>
       <label>Payer VPA <input name="payer_vpa" required placeholder="alice@bankcore"></label>
       <label>Amount <input name="amount" inputmode="decimal" required></label>
       <button type="submit">Create request</button>
     </form>
     <h3>Inbox</h3>
     ${collectTable(rows)}`,
    me
  );
  bindShell();
  document.getElementById("colForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.target);
    try {
      await api("/gateway/v1/collect", {
        method: "POST",
        idem: uuid(),
        body: {
          requester_vpa: fd.get("requester_vpa"),
          payer_vpa: fd.get("payer_vpa"),
          amount: fd.get("amount"),
        },
      });
      toast("Collect INITIATED");
      render();
    } catch (err) {
      toast(errorText(err), "bad");
    }
  });
  document.querySelectorAll("[data-accept]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      try {
        await api(`/gateway/v1/collect/${btn.dataset.accept}/accept`, { method: "POST", idem: uuid(), body: {} });
        toast("Collect accepted");
        render();
      } catch (err) {
        toast(errorText(err), "bad");
      }
    })
  );
  document.querySelectorAll("[data-reject]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      try {
        await api(`/gateway/v1/collect/${btn.dataset.reject}/reject`, { method: "POST" });
        toast("Collect rejected");
        render();
      } catch (err) {
        toast(errorText(err), "bad");
      }
    })
  );
}

function collectTable(rows) {
  if (!rows.length) return `<div class="empty">No collect requests.</div>`;
  return `<div class="table-wrap"><table>
    <thead><tr><th>Status</th><th>Amount</th><th>Payer</th><th>Payee</th><th></th></tr></thead>
    <tbody>${rows
      .map((p) => {
        const open = p.status === "INITIATED";
        return `<tr>
        <td>${escapeHtml(p.status)}</td>
        <td>${fmtMoney(p.amount)}</td>
        <td>${escapeHtml(p.payer_vpa)}</td>
        <td>${escapeHtml(p.payee_vpa)}</td>
        <td>${
          open
            ? `<button type="button" data-accept="${escapeHtml(p.id)}">Accept</button>
               <button class="secondary" type="button" data-reject="${escapeHtml(p.id)}">Reject</button>`
            : ""
        }</td></tr>`;
      })
      .join("")}</tbody></table></div>`;
}

async function viewUpi(me) {
  const [upis, accounts] = await Promise.all([api("/api/v1/upi-ids"), api("/api/v1/accounts")]);
  const accOpts = (accounts.results || [])
    .map((a) => `<option value="${escapeHtml(a.id)}">${escapeHtml(a.account_number)}</option>`)
    .join("");
  const rows = upis.results || [];
  app.innerHTML = shell(
    `<div class="topbar"><h2>UPI-style IDs</h2></div>
     <p class="muted">Handles are <code>name@bankcore</code> — not NPCI VPAs.</p>
     <form class="stack" id="upiCreate">
       <label>Handle <input name="handle" required minlength="3" placeholder="ada"></label>
       <label>Account <select name="account_id">${accOpts}</select></label>
       <button type="submit">Create ID</button>
     </form>
     ${
       rows.length
         ? `<div class="table-wrap"><table><thead><tr><th>VPA</th><th>Primary</th><th>Status</th><th></th></tr></thead><tbody>
         ${rows
           .map(
             (u) => `<tr>
           <td>${escapeHtml(u.vpa)}</td>
           <td>${u.is_primary ? "yes" : ""}</td>
           <td>${escapeHtml(u.status)}</td>
           <td>${
             u.status === "ACTIVE"
               ? `<button class="secondary" data-off="${escapeHtml(u.id)}" type="button">Deactivate</button>`
               : ""
           }</td></tr>`
           )
           .join("")}</tbody></table></div>`
         : `<div class="empty">No UPI-style IDs yet.</div>`
     }`,
    me
  );
  bindShell();
  document.getElementById("upiCreate").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.target);
    try {
      await api("/api/v1/upi-ids", {
        method: "POST",
        body: { handle: fd.get("handle"), account_id: fd.get("account_id") },
      });
      toast("UPI-style ID created");
      render();
    } catch (err) {
      toast(errorText(err), "bad");
    }
  });
  document.querySelectorAll("[data-off]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      try {
        await api(`/api/v1/upi-ids/${btn.dataset.off}/deactivate`, { method: "POST", body: {} });
        render();
      } catch (err) {
        toast(errorText(err), "bad");
      }
    })
  );
}

async function viewQr(me) {
  const upis = await api("/api/v1/upi-ids");
  const vpaOpts = (upis.results || [])
    .filter((u) => u.status === "ACTIVE")
    .map((u) => `<option value="${escapeHtml(u.vpa)}">${escapeHtml(u.vpa)}</option>`)
    .join("");
  app.innerHTML = shell(
    `<div class="topbar"><h2>QR</h2></div>
     <form class="stack" id="qrForm">
       <label>Your VPA <select name="vpa">${vpaOpts}</select></label>
       <label>Amount (optional) <input name="amount" inputmode="decimal"></label>
       <button type="submit">Generate QR</button>
     </form>
     <div id="qrOut"></div>
     <h3>Pay a QR payload</h3>
     <form class="stack wide" id="qrPay">
       <label>Your VPA <select name="payer_vpa">${vpaOpts}</select></label>
       <label>QR JSON <textarea name="qr_payload" required placeholder='{"vpa":"...","sig":"..."}'></textarea></label>
       <label>Amount <input name="amount" inputmode="decimal" required></label>
       <button type="submit">Pay QR</button>
     </form>`,
    me
  );
  bindShell();
  document.getElementById("qrForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.target);
    try {
      const body = { vpa: fd.get("vpa") };
      if (fd.get("amount")) body.amount = fd.get("amount");
      const qr = await api("/gateway/v1/qr", { method: "POST", body });
      document.getElementById("qrOut").innerHTML = `
        <div class="card"><div class="qr"><img alt="Payment QR" src="data:image/png;base64,${qr.png_base64}"></div>
        <p class="muted">Expires ${escapeHtml(qr.expires_at)}</p>
        <textarea readonly>${escapeHtml(JSON.stringify(qr.payload))}</textarea></div>`;
    } catch (err) {
      toast(errorText(err), "bad");
    }
  });
  document.getElementById("qrPay").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.target);
    try {
      const payload = JSON.parse(fd.get("qr_payload"));
      const data = await api("/gateway/v1/payments", {
        method: "POST",
        idem: uuid(),
        body: { payer_vpa: fd.get("payer_vpa"), qr_payload: payload, amount: fd.get("amount") },
      });
      toast(`QR pay ${data.status}`);
    } catch (err) {
      toast(errorText(err), "bad");
    }
  });
}

async function viewHistory(me) {
  const txs = await api("/api/v1/transactions");
  let rows = txs.results || [];
  app.innerHTML = shell(
    `<div class="topbar"><h2>History</h2></div>
     <div class="toolbar">
       <input id="q" placeholder="Filter type/reference">
       <select id="sort"><option value="new">Newest</option><option value="old">Oldest</option><option value="amt">Amount</option></select>
     </div>
     <div id="tbl">${txTable(rows)}</div>
     <p class="muted">Latest rows from MySQL transactions (unified history). Collect status is under Collect.</p>`,
    me
  );
  bindShell();
  const paint = () => {
    const q = (document.getElementById("q").value || "").toLowerCase();
    const sort = document.getElementById("sort").value;
    let list = rows.filter(
      (t) =>
        !q ||
        (t.type || "").toLowerCase().includes(q) ||
        (t.reference || "").toLowerCase().includes(q)
    );
    if (sort === "old") list = [...list].reverse();
    if (sort === "amt") list = [...list].sort((a, b) => Number(b.amount) - Number(a.amount));
    document.getElementById("tbl").innerHTML = txTable(list);
  };
  document.getElementById("q").addEventListener("input", paint);
  document.getElementById("sort").addEventListener("change", paint);
}

function txTable(rows) {
  if (!rows.length) return `<div class="empty">No transactions yet.</div>`;
  return `<div class="table-wrap"><table>
    <thead><tr><th>When</th><th>Type</th><th>Ref</th><th>Amount</th><th>Status</th></tr></thead>
    <tbody>${rows
      .map(
        (t) => `<tr>
      <td>${fmtWhen(t.posted_at)}</td>
      <td>${escapeHtml(t.type)}</td>
      <td>${escapeHtml(t.reference)}</td>
      <td>${fmtMoney(t.amount)}</td>
      <td>${escapeHtml(t.status)}</td></tr>`
      )
      .join("")}</tbody></table></div>`;
}

async function viewBeneficiaries(me) {
  const rows = (await api("/api/v1/beneficiaries")).results || [];
  app.innerHTML = shell(
    `<div class="topbar"><h2>Beneficiaries</h2></div>
     <form class="stack" id="benForm">
       <label>Nickname <input name="nickname" required maxlength="64"></label>
       <label>Account number <input name="account_number" required maxlength="12"></label>
       <button type="submit">Add</button>
     </form>
     ${
       rows.length
         ? `<div class="table-wrap"><table><thead><tr><th>Name</th><th>Account</th><th></th></tr></thead><tbody>
        ${rows
          .map(
            (b) => `<tr><td>${escapeHtml(b.nickname)}</td><td>${escapeHtml(b.account_number)}</td>
          <td><button class="danger" data-del="${escapeHtml(b.id)}" type="button">Remove</button></td></tr>`
          )
          .join("")}</tbody></table></div>`
         : `<div class="empty">No beneficiaries saved.</div>`
     }`,
    me
  );
  bindShell();
  document.getElementById("benForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.target);
    try {
      await api("/api/v1/beneficiaries", {
        method: "POST",
        body: { nickname: fd.get("nickname"), account_number: fd.get("account_number") },
      });
      render();
    } catch (err) {
      toast(errorText(err), "bad");
    }
  });
  document.querySelectorAll("[data-del]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      try {
        await api(`/api/v1/beneficiaries/${btn.dataset.del}`, { method: "DELETE" });
        render();
      } catch (err) {
        toast(errorText(err), "bad");
      }
    })
  );
}

async function viewInbox(me) {
  const data = await api("/api/v1/notifications");
  const rows = data.results || [];
  app.innerHTML = shell(
    `<div class="topbar"><h2>Inbox</h2><span class="pill">${data.unread_count || 0} unread</span></div>
     ${
       rows.length
         ? `<div class="table-wrap"><table><thead><tr><th>When</th><th>Title</th><th>Body</th><th></th></tr></thead><tbody>
        ${rows
          .map(
            (n) => `<tr>
          <td>${fmtWhen(n.created_at)}</td>
          <td>${escapeHtml(n.title)}</td>
          <td>${escapeHtml(n.body)}</td>
          <td>${n.read_at ? "read" : `<button data-read="${escapeHtml(n.id)}" type="button">Mark read</button>`}</td>
        </tr>`
          )
          .join("")}</tbody></table></div>`
         : `<div class="empty">No notifications.</div>`
     }`,
    me
  );
  bindShell();
  document.querySelectorAll("[data-read]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      await api(`/api/v1/notifications/${btn.dataset.read}/read`, { method: "POST", body: {} });
      render();
    })
  );
}

async function viewProfile(me) {
  const c = me.customer || {};
  let kycRows = [];
  try {
    kycRows = (await api("/api/v1/kyc")).results || [];
  } catch {
    kycRows = [];
  }
  app.innerHTML = shell(
    `<div class="topbar"><h2>Profile & KYC</h2></div>
     <form class="stack wide" id="profileForm">
       <label>Full name <input name="full_name" required value="${escapeHtml(c.full_name || "")}"></label>
       <label>Date of birth <input name="date_of_birth" type="date" required value="${escapeHtml(c.date_of_birth || "")}"></label>
       <label>Address <input name="address_line1" required value="${escapeHtml(c.address_line1 || "")}"></label>
       <label>City <input name="city" required value="${escapeHtml(c.city || "")}"></label>
       <div class="row">
         <label>State <input name="state" required value="${escapeHtml(c.state || "")}"></label>
         <label>Postal code <input name="postal_code" required value="${escapeHtml(c.postal_code || "")}"></label>
       </div>
       <button type="submit">Save profile</button>
     </form>
     <h3>KYC</h3>
     <form class="stack" id="kycForm">
       <label>Document type
         <select name="document_type">
           <option>PAN</option><option>AADHAAR</option><option>PASSPORT</option><option>OTHER</option>
         </select>
       </label>
       <label>Document reference (hashed; only last-4 stored)
         <input name="document_ref" required minlength="4" autocomplete="off"></label>
       <button type="submit">Submit KYC</button>
     </form>
     ${
       kycRows.length
         ? `<ul>${kycRows.map((k) => `<li>${escapeHtml(k.document_type)} · ${escapeHtml(k.status)} · last4 ${escapeHtml(k.document_last4)}</li>`).join("")}</ul>`
         : `<div class="empty">No KYC records.</div>`
     }`,
    me
  );
  bindShell();
  document.getElementById("profileForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.target);
    try {
      await api("/api/v1/customers/profile", {
        method: "PUT",
        body: Object.fromEntries(fd.entries()),
      });
      toast("Profile saved");
      render();
    } catch (err) {
      toast(errorText(err), "bad");
    }
  });
  document.getElementById("kycForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fd = new FormData(ev.target);
    try {
      await api("/api/v1/kyc", {
        method: "POST",
        body: { document_type: fd.get("document_type"), document_ref: fd.get("document_ref") },
      });
      toast("KYC submitted");
      ev.target.reset();
      render();
    } catch (err) {
      toast(errorText(err), "bad");
    }
  });
}

const routes = {
  "#/login": viewLogin,
  "#/register": viewRegister,
  "#/home": viewHome,
  "#/accounts": viewAccounts,
  "#/send": viewSend,
  "#/collect": viewCollect,
  "#/upi": viewUpi,
  "#/qr": viewQr,
  "#/history": viewHistory,
  "#/beneficiaries": viewBeneficiaries,
  "#/notifications": viewInbox,
  "#/profile": viewProfile,
};

async function render() {
  const hash = location.hash || (getAccess() ? "#/home" : "#/login");
  if (!location.hash) location.hash = hash;
  const route = hash.split("?")[0];
  const publicRoute = route === "#/login" || route === "#/register";
  if (!getAccess() && !publicRoute) {
    location.hash = "#/login";
    return viewLogin();
  }
  if (getAccess() && publicRoute) {
    location.hash = "#/home";
  }
  const view = routes[route] || viewHome;
  try {
    if (publicRoute) return await view();
    const me = await loadMe();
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
