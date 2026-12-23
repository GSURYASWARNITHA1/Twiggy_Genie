let token = localStorage.getItem("tg_token") || "";
let sessionId = null;
let isRegisterMode = false;

const $ = (id) => document.getElementById(id);

function authHeaders() {
  return token
    ? { "Content-Type": "application/json", Authorization: `Bearer ${token}` }
    : { "Content-Type": "application/json" };
}

function appendMessage(role, text) {
  const div = document.createElement("div");
  div.className = `msg ${role}`;
  const strong = document.createElement("strong");
  strong.textContent = role === "user" ? "You" : "Genie";
  const p = document.createElement("p");
  p.textContent = text;
  div.appendChild(strong);
  div.appendChild(p);
  $("messages").appendChild(div);
  $("messages").scrollTop = $("messages").scrollHeight;
  return p;
}

function renderTools(tools) {
  const bar = $("toolBar");
  if (!tools || !tools.length) { bar.hidden = true; return; }
  bar.hidden = false;
  bar.innerHTML = tools
    .map((t) => `<span class="tool-pill">MCP: ${t.tool}</span>`)
    .join("");
}

function renderDishes(dishes) {
  const area = $("cardsArea");
  area.innerHTML = "";
  (dishes || []).slice(0, 6).forEach((d) => {
    const card = document.createElement("div");
    card.className = "dish-card";
    const tagClass = d.veg_type === "veg" ? "veg" : "nonveg";
    card.innerHTML = `
      <div>
        <span class="tag ${tagClass}">${d.veg_type}</span>
        ${d.jain_friendly ? '<span class="tag jain">jain</span>' : ""}
      </div>
      <h4>${d.name}</h4>
      <div class="dish-meta">${d.restaurant_name || d.restaurant_id} · ★${d.rating} · ${d.prep_minutes}m</div>
      <div class="dish-meta">Allergens: ${(d.allergens || []).length ? d.allergens.join(", ") : "None listed"}</div>
      <div class="row-between mt8">
        <strong>₹${Math.round(d.price)}</strong>
        <button class="btn btn-primary" data-add="${d.id}">Add</button>
      </div>
    `;
    card.querySelector("[data-add]").addEventListener("click", () => addToCart(d.id));
    area.appendChild(card);
  });
}

function renderCart(cart) {
  if (!cart) return;
  const container = $("cartItems");
  if (!cart.items || !cart.items.length) {
    container.innerHTML = '<p class="muted">Your cart is empty.</p>';
  } else {
    container.innerHTML = cart.items
      .map(
        (it) => `
      <div class="cart-item">
        <div>
          <div><strong>${it.dish_name}</strong></div>
          <div class="muted">₹${Math.round(it.unit_price)} × ${it.quantity} = ₹${Math.round(it.line_total)}</div>
        </div>
        <div class="qty-controls">
          <button class="qty-btn" onclick="updateQty('${it.dish_id}', ${it.quantity - 1})">−</button>
          <span>${it.quantity}</span>
          <button class="qty-btn" onclick="updateQty('${it.dish_id}', ${it.quantity + 1})">+</button>
        </div>
      </div>`
      )
      .join("");
  }
  $("cartSubtotal").textContent = `₹${Math.round(cart.subtotal || 0)}`;
  $("cartDelivery").textContent = `₹${Math.round(cart.delivery_fee || 0)}`;
  $("cartTotal").textContent = `₹${Math.round(cart.total || 0)}`;
}

async function ensureAuth() {
  if (!token) {
    openAuthModal();
    return false;
  }
  return true;
}

async function loadMe() {
  if (!token) return;
  const res = await fetch("/api/auth/me", { headers: authHeaders() });
  if (!res.ok) {
    token = "";
    localStorage.removeItem("tg_token");
    $("userBadge").textContent = "Not signed in";
    $("authBtn").textContent = "Sign In";
    return;
  }
  const data = await res.json();
  $("userBadge").textContent = data.name;
  $("authBtn").textContent = "Sign Out";
  if (data.profile) {
    $("profDiet").value = data.profile.diet || "veg";
    $("profCity").value = data.profile.city || "Bengaluru";
    $("profAllergens").value = (data.profile.allergens || []).join(", ");
    if (data.profile.delivery_address) $("deliveryAddr").value = data.profile.delivery_address;
  }
  refreshCart();
}

async function refreshCart() {
  if (!token) return;
  const res = await fetch("/api/cart", { headers: authHeaders() });
  if (res.ok) renderCart(await res.json());
}

async function addToCart(dishId) {
  if (!(await ensureAuth())) return;
  const res = await fetch("/api/cart/items", {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify({ dish_id: dishId, quantity: 1 }),
  });
  const data = await res.json();
  if (!res.ok) {
    appendMessage("assistant", `Guardrail: ${data.detail}`);
    return;
  }
  renderCart(data);
}

window.updateQty = async function (dishId, qty) {
  if (!(await ensureAuth())) return;
  const res = await fetch(`/api/cart/items/${dishId}`, {
    method: "PUT",
    headers: authHeaders(),
    body: JSON.stringify({ quantity: qty }),
  });
  const data = await res.json();
  if (res.ok) renderCart(data);
  else appendMessage("assistant", `Guardrail: ${data.detail}`);
};

async function sendChat(text) {
  if (!(await ensureAuth())) return;
  appendMessage("user", text);
  const pEl = appendMessage("assistant", "Thinking...");
  const res = await fetch("/api/chat/stream", {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify({
      message: text,
      session_id: sessionId,
      delivery_address: $("deliveryAddr").value.trim() || null,
    }),
  });
  if (!res.ok) {
    pEl.textContent = "Error communicating with Genie backend.";
    return;
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  let streamed = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    const parts = buf.split("\n\n");
    buf = parts.pop();
    for (const part of parts) {
      if (!part.startsWith("data: ")) continue;
      const evt = JSON.parse(part.slice(6));
      if (evt.type === "token") {
        streamed += evt.text;
        pEl.textContent = streamed;
      } else if (evt.type === "done") {
        sessionId = evt.payload.session_id;
        pEl.textContent = evt.payload.reply;
        renderTools(evt.payload.tool_events);
        renderDishes(evt.payload.dishes);
        renderCart(evt.payload.cart);
      }
    }
  }
}

$("chatForm").addEventListener("submit", (e) => {
  e.preventDefault();
  const val = $("chatInput").value.trim();
  if (!val) return;
  $("chatInput").value = "";
  sendChat(val);
});

document.querySelectorAll(".chip").forEach((c) => {
  c.addEventListener("click", () => sendChat(c.dataset.prompt));
});

$("saveProfileBtn").addEventListener("click", async () => {
  if (!(await ensureAuth())) return;
  const allergens = $("profAllergens").value
    .split(",")
    .map((s) => s.trim().toLowerCase())
    .filter(Boolean);
  const res = await fetch("/api/profile", {
    method: "PUT",
    headers: authHeaders(),
    body: JSON.stringify({
      diet: $("profDiet").value,
      city: $("profCity").value,
      allergens,
      delivery_address: $("deliveryAddr").value.trim() || null,
    }),
  });
  if (res.ok) appendMessage("assistant", "Dietary profile saved and active on all backend guardrails.");
});

$("clearCartBtn").addEventListener("click", async () => {
  if (!(await ensureAuth())) return;
  const res = await fetch("/api/cart", { method: "DELETE", headers: authHeaders() });
  if (res.ok) renderCart(await res.json());
});

$("checkoutBtn").addEventListener("click", async () => {
  if (!(await ensureAuth())) return;
  const addr = $("deliveryAddr").value.trim();
  const res = await fetch("/api/checkout/prepare", {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify({ delivery_address: addr || null }),
  });
  const data = await res.json();
  const box = $("checkoutBox");
  box.hidden = false;
  if (data.blocking_issues && data.blocking_issues.length) {
    box.innerHTML = `<strong style="color:#b91c1c">Blocked:</strong><br>${data.blocking_issues.join("<br>")}`;
    return;
  }
  if (data.missing_fields && data.missing_fields.length) {
    box.innerHTML = `Please enter a <strong>delivery address</strong> above before confirming.`;
    return;
  }
  const etaHtml = data.eta
    ? `<div style="margin:6px 0; padding:6px 8px; background:#fff; border:1px solid #e2e6ec; border-radius:6px;">
        <strong>Delivery ETA:</strong> ${data.eta.estimated_eta_minutes} min total<br>
        <span class="muted">Prep: ${data.eta.prep_minutes} min · Travel: ${data.eta.travel_minutes} min · Dispatch: ${data.eta.dispatch_minutes} min (${data.eta.distance_km} km)</span>
      </div>`
    : `<div class="muted" style="margin:6px 0;">ETA unavailable (add delivery coordinates for travel time).</div>`;
  box.innerHTML = `
    <strong>${data.restaurant_name}</strong><br>
    Total: <strong>₹${Math.round(data.total)}</strong><br>
    ${etaHtml}
    ${data.requires_high_value_reconfirm ? '<span style="color:#b45309">High-value order (&gt;₹2,000) requires extra confirmation.</span><br>' : ""}
    <button id="confirmOrderBtn" class="btn btn-primary full mt8">Confirm Order</button>
  `;
  $("confirmOrderBtn").addEventListener("click", async () => {
    const cRes = await fetch("/api/orders/confirm", {
      method: "POST",
      headers: authHeaders(),
      body: JSON.stringify({
        confirmed: true,
        high_value_confirmed: data.requires_high_value_reconfirm,
        delivery_address: addr,
        idempotency_key: `ui-${Date.now()}`,
      }),
    });
    const cData = await cRes.json();
    if (cRes.ok) {
      box.innerHTML = `<strong style="color:#15803d">Order Confirmed!</strong><br>ID: ${cData.id}<br>Total: ₹${Math.round(cData.total_amount)}`;
      refreshCart();
    } else {
      box.innerHTML = `<strong style="color:#b91c1c">Error:</strong> ${cData.detail}`;
    }
  });
});

// Auth modal logic
function openAuthModal() { $("authModal").hidden = false; }
function closeAuthModal() { $("authModal").hidden = true; $("authError").hidden = true; }
$("authBtn").addEventListener("click", () => {
  if (token) {
    token = "";
    localStorage.removeItem("tg_token");
    $("userBadge").textContent = "Not signed in";
    $("authBtn").textContent = "Sign In";
    renderCart({ items: [], subtotal: 0, delivery_fee: 0, total: 0 });
  } else openAuthModal();
});
$("closeAuthModal").addEventListener("click", closeAuthModal);
$("toggleAuthMode").addEventListener("click", () => {
  isRegisterMode = !isRegisterMode;
  $("authTitle").textContent = isRegisterMode ? "Create Twiggy Genie Account" : "Sign In to Twiggy Genie";
  $("authSubmitBtn").textContent = isRegisterMode ? "Register" : "Sign In";
  $("toggleAuthMode").textContent = isRegisterMode ? "Have an account? Sign In" : "Need an account? Register";
  $("nameLabel").hidden = !isRegisterMode;
});
$("authForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const url = isRegisterMode ? "/api/auth/register" : "/api/auth/login";
  const body = isRegisterMode
    ? { name: $("authName").value.trim(), email: $("authEmail").value.trim(), password: $("authPass").value }
    : { email: $("authEmail").value.trim(), password: $("authPass").value };
  const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const data = await res.json();
  if (!res.ok) {
    $("authError").textContent = data.detail || "Authentication failed";
    $("authError").hidden = false;
    return;
  }
  token = data.access_token;
  localStorage.setItem("tg_token", token);
  closeAuthModal();
  loadMe();
});

loadMe();
