// Sales screen: cart, split payments, M-Pesa prompt and checkout.
(function () {
  "use strict";

  var data = window.POS;
  var cart = [];
  var payments = [];
  var byId = {};
  data.catalogue.forEach(function (item) { byId[item.id] = item; });

  var tiles = document.getElementById("tiles");
  var linesBox = document.getElementById("lines");
  var paymentsBox = document.getElementById("payments");
  var search = document.getElementById("search");
  var category = document.getElementById("category");
  var discount = document.getElementById("discount");
  var customer = document.getElementById("customer");
  var errorBox = document.getElementById("pos-error");
  var checkoutButton = document.getElementById("checkout");
  var csrf = document.querySelector('meta[name="csrf"]').content;

  function format(amount) {
    return amount.toLocaleString("en-KE", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function round(amount) {
    return Math.round(amount * 100) / 100;
  }

  function element(tag, className, text) {
    var node = document.createElement(tag);
    if (className) { node.className = className; }
    if (text !== undefined) { node.textContent = text; }
    return node;
  }

  function showError(message) {
    errorBox.textContent = message || "";
    errorBox.classList.toggle("hidden", !message);
  }

  function subtotal() {
    return round(cart.reduce(function (sum, line) {
      return sum + round(byId[line.id].price * line.qty);
    }, 0));
  }

  function total() {
    return Math.max(round(subtotal() - (parseFloat(discount.value) || 0)), 0);
  }

  function paid() {
    return round(payments.reduce(function (sum, p) { return sum + (parseFloat(p.amount) || 0); }, 0));
  }

  // ---- catalogue tiles -------------------------------------------------
  function renderTiles() {
    var term = search.value.trim().toLowerCase();
    tiles.textContent = "";
    data.catalogue.forEach(function (item) {
      if (category.value && item.category !== category.value) { return; }
      if (term && item.name.toLowerCase().indexOf(term) === -1) { return; }
      var tile = element("button", "tile " + item.kind);
      tile.type = "button";
      tile.appendChild(element("span", "", item.name));
      var note = "KES " + format(item.price);
      if (item.kind === "product") { note += " · " + item.stock + " in stock"; }
      tile.appendChild(element("small", "", note));
      tile.disabled = item.kind === "product" && item.stock <= 0;
      tile.addEventListener("click", function () { addItem(item.id); });
      tiles.appendChild(tile);
    });
    if (!tiles.children.length) {
      tiles.appendChild(element("p", "muted", "No items. Add services under Services & products."));
    }
  }

  function addItem(id) {
    var existing = cart.filter(function (line) { return line.id === id; })[0];
    if (existing) {
      existing.qty += 1;
    } else {
      cart.push({ id: id, qty: 1, staff: "" });
    }
    renderCart();
  }

  // ---- cart ------------------------------------------------------------
  function staffSelect(line) {
    var select = element("select");
    select.appendChild(new Option("Served by… (for commission)", ""));
    data.staff.forEach(function (person) {
      select.appendChild(new Option(person.name, person.id));
    });
    select.value = line.staff || "";
    select.addEventListener("change", function () { line.staff = select.value; });
    return select;
  }

  function renderCart() {
    linesBox.textContent = "";
    cart.forEach(function (line, index) {
      var item = byId[line.id];
      var row = element("div", "cart-line");
      row.appendChild(element("span", "", item.name));

      var qty = element("input");
      qty.type = "number";
      qty.min = "0.01";
      qty.step = "any";
      qty.value = line.qty;
      qty.setAttribute("aria-label", "Quantity of " + item.name);
      row.appendChild(qty);

      var amount = element("span", "num", format(round(item.price * line.qty)));
      row.appendChild(amount);
      qty.addEventListener("input", function () {
        line.qty = parseFloat(qty.value) || 0;
        amount.textContent = format(round(item.price * line.qty));
        renderTotals();
      });

      var remove = element("button", "btn ghost", "✕");
      remove.type = "button";
      remove.addEventListener("click", function () {
        cart.splice(index, 1);
        renderCart();
      });
      row.appendChild(remove);
      if (item.kind === "service") { row.appendChild(staffSelect(line)); }
      linesBox.appendChild(row);
    });
    if (!cart.length) { linesBox.appendChild(element("p", "muted", "Tap an item to add it.")); }
    renderTotals();
  }

  function renderTotals() {
    document.getElementById("subtotal").textContent = format(subtotal());
    document.getElementById("total").textContent = format(total());
    var difference = round(total() - paid());
    document.getElementById("due-label").textContent = difference < 0 ? "Change" : "Balance due";
    document.getElementById("due").textContent = format(Math.abs(difference));
  }

  // ---- payments --------------------------------------------------------
  function addPayment(method) {
    var remaining = Math.max(round(total() - paid()), 0);
    payments.push({ method: method, amount: remaining || "", reference: "", stk_id: null });
    renderPayments();
  }

  function mpesaControls(payment) {
    // keeps the amount fixed while a prompt for it is waiting or paid
    function lock(value) {
      payment.locked = value;
      if (payment.input) { payment.input.readOnly = value; }
    }

    var box = element("div", "extra");
    var code = element("input");
    code.placeholder = "M-Pesa code" + (data.till ? " (Till " + data.till + ")" : "");
    code.maxLength = 10;
    code.value = payment.reference;
    code.addEventListener("input", function () {
      payment.reference = code.value.toUpperCase();
    });
    box.appendChild(code);
    if (!data.stk) { return box; }

    var phone = element("input");
    phone.type = "tel";
    phone.placeholder = "07XX XXX XXX";
    var chosen = customer.options[customer.selectedIndex];
    phone.value = chosen.dataset.phone || "";
    var send = element("button", "btn", "Send prompt");
    send.type = "button";
    var status = element("small", "", "");
    send.addEventListener("click", function () {
      showError("");
      send.disabled = true;
      status.textContent = "Sending…";
      post("/mpesa/stk", { phone: phone.value, amount: payment.amount }).then(function (reply) {
        if (!reply.ok) { throw new Error(reply.error); }
        status.textContent = "Waiting for the customer's PIN…";
        lock(true);
        poll(reply.id, 0);
      }).catch(function (error) {
        send.disabled = false;
        status.textContent = "";
        showError(error.message);
      });
    });

    function poll(id, tries) {
      if (tries > 40) {
        status.textContent = "No reply. Check the M-Pesa message and type the code.";
        send.disabled = false;
        lock(false);
        return;
      }
      fetch("/mpesa/status/" + id).then(function (r) { return r.json(); }).then(function (result) {
        if (result.status === "paid") {
          payment.stk_id = id;
          payment.reference = result.receipt;
          code.value = result.receipt;
          code.readOnly = true;
          status.textContent = "Paid ✔";
        } else if (result.status === "failed") {
          status.textContent = result.message || "Payment failed.";
          send.disabled = false;
          lock(false);
        } else {
          setTimeout(function () { poll(id, tries + 1); }, 3000);
        }
      }).catch(function () {
        setTimeout(function () { poll(id, tries + 1); }, 3000);
      });
    }

    box.appendChild(phone);
    box.appendChild(send);
    box.appendChild(status);
    return box;
  }

  function renderPayments() {
    paymentsBox.textContent = "";
    var names = { cash: "Cash", mpesa: "M-Pesa", card: "Card", credit: "Pay later" };
    payments.forEach(function (payment, index) {
      var row = element("div", "pay-line");
      row.appendChild(element("strong", "", names[payment.method]));
      var amount = element("input");
      amount.type = "number";
      amount.min = "0";
      amount.step = "0.01";
      amount.value = payment.amount;
      amount.readOnly = !!payment.locked;
      payment.input = amount;
      amount.addEventListener("input", function () {
        payment.amount = amount.value;
        renderTotals();
      });
      row.appendChild(amount);
      var remove = element("button", "btn ghost", "✕");
      remove.type = "button";
      remove.addEventListener("click", function () {
        payments.splice(index, 1);
        renderPayments();
      });
      row.appendChild(remove);
      if (payment.method === "mpesa") {
        // rows are re-drawn often, so keep the same controls for each payment
        if (!payment.controls) { payment.controls = mpesaControls(payment); }
        row.appendChild(payment.controls);
      }
      if (payment.method === "card") {
        var slip = element("div", "extra");
        var reference = element("input");
        reference.placeholder = "Card slip number";
        reference.value = payment.reference;
        reference.addEventListener("input", function () { payment.reference = reference.value; });
        slip.appendChild(reference);
        row.appendChild(slip);
      }
      paymentsBox.appendChild(row);
    });
    renderTotals();
  }

  // ---- checkout --------------------------------------------------------
  function post(url, body) {
    return fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify(body)
    }).then(function (response) {
      return response.json().catch(function () {
        throw new Error("Server error. Refresh and try again.");
      });
    });
  }

  function checkout() {
    showError("");
    if (!cart.length) { showError("The cart is empty."); return; }
    checkoutButton.disabled = true;
    post("/pos/checkout", {
      lines: cart,
      discount: discount.value,
      customer_id: customer.value || null,
      job_id: data.preload.job_id,
      booking_id: data.preload.booking_id,
      payments: payments.map(function (p) {
        return { method: p.method, amount: p.amount, reference: p.reference, stk_id: p.stk_id };
      })
    }).then(function (reply) {
      if (!reply.ok) { throw new Error(reply.error); }
      window.location.href = reply.url;
    }).catch(function (error) {
      checkoutButton.disabled = false;
      showError(error.message);
    });
  }

  data.preload.lines.forEach(function (line) {
    if (byId[line.id]) { cart.push({ id: line.id, qty: line.qty, staff: line.staff || "" }); }
  });
  if (data.preload.customer_id) { customer.value = data.preload.customer_id; }

  search.addEventListener("input", renderTiles);
  category.addEventListener("change", renderTiles);
  discount.addEventListener("input", renderTotals);
  checkoutButton.addEventListener("click", checkout);
  document.querySelectorAll("[data-pay]").forEach(function (button) {
    button.addEventListener("click", function () { addPayment(button.dataset.pay); });
  });

  renderTiles();
  renderCart();
})();
